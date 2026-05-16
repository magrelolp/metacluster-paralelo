"""
Cluster Strategy Analyzer - UI para analise de clusters Delta.
Le CSV de clusters e identifica: topos, fundos, cruzamentos de POC,
excesso no topo/fundo. Visualizacao interativa com filtros.
Preparado para futuramente receber dados em tempo real via servidor.
"""
import tkinter as tk
from tkinter import ttk
import csv
import json
import os
from datetime import datetime

# -----------------------------------------------------------------------------
# Import de tipos extras da arquitetura modular app/
# Esses types sao a "fonte da verdade" — este arquivo apenas estende as listas.
# -----------------------------------------------------------------------------
try:
    from app.core.analyzer import (
        EXTRA_CONDITION_TYPES,
        EXTRA_ORDER_COND_BUY,
        EXTRA_ORDER_COND_SELL,
        EXTRA_MIN_PCT_TYPES,
        NIVEL_GRANDE_TYPES,
        POC_VOL_TYPES,
        POC_REF_ONLY_TYPES,
        WICK_PATTERN_TYPES,
        WICK_COUNT_TYPES,
        get_retracao_eval_mode,
        patched_update_cond_min_pct,
        patched_update_cond_wick_pattern,
        patched_update_cond_field,
    )
    _HAS_APP_ANALYZER = True
except ImportError:
    # Fallback: app/ nao esta disponivel (ex: execucao standalone)
    EXTRA_CONDITION_TYPES = []
    EXTRA_ORDER_COND_BUY = []
    EXTRA_ORDER_COND_SELL = []
    EXTRA_MIN_PCT_TYPES = set()
    NIVEL_GRANDE_TYPES = set()
    POC_VOL_TYPES = set()
    POC_REF_ONLY_TYPES = set()
    WICK_PATTERN_TYPES = set()
    WICK_COUNT_TYPES = set()
    get_retracao_eval_mode = None
    patched_update_cond_min_pct = None
    patched_update_cond_wick_pattern = None
    patched_update_cond_field = None
    _HAS_APP_ANALYZER = False

# ============================================================
# DATA LOADER
# ============================================================
def load_clusters_csv(path):
    """Carrega clusters do CSV. Usa indice sequencial como ID."""
    clusters = []
    with open(path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader, 1):
            clusters.append({
                'id': idx,
                'time': row['TIME'],
                'delta': int(row['DELTA']),
                'ask_vol': int(row['ASK_VOL']),
                'bid_vol': int(row['BID_VOL']),
                'open': float(row['OPEN']),
                'close': float(row['CLOSE']),
                'high': float(row['HIGH']),
                'low': float(row['LOW']),
                'poc': float(row['POC']),
                'count': int(row['COUNT']),
            })
    return clusters


def nps(price, step):
    """Normalize Price Step - snap price to nearest step grid."""
    if step <= 0:
        return price
    return round(round(price / step) * step, 10)


def rebuild_clusters(raw_clusters, delta_crit, price_step):
    """Reagrupa clusters crus com novo delta criterion e price step.
    Merge clusters adjacentes ate |delta acumulado| >= delta_crit.
    Re-normaliza precos com novo price_step."""
    if not raw_clusters:
        return []

    merged = []
    acc_delta = 0
    acc_ask = 0
    acc_bid = 0
    acc_count = 0
    cl_open = 0.0
    cl_high = -1e9
    cl_low = 1e9
    cl_close = 0.0
    cl_time = ""
    poc_best_vol = 0
    poc_price = 0.0
    started = False

    for cl in raw_clusters:
        if not started:
            cl_open = nps(cl['open'], price_step)
            cl_time = cl['time']
            cl_high = -1e9
            cl_low = 1e9
            started = True

        acc_delta += cl['delta']
        acc_ask += cl['ask_vol']
        acc_bid += cl['bid_vol']
        acc_count += cl['count']
        cl_close = nps(cl['close'], price_step)

        h = nps(cl['high'], price_step)
        l = nps(cl['low'], price_step)
        if h > cl_high:
            cl_high = h
        if l < cl_low:
            cl_low = l

        # POC = do sub-cluster com maior volume total
        sub_vol = cl['ask_vol'] + cl['bid_vol']
        if sub_vol > poc_best_vol:
            poc_best_vol = sub_vol
            poc_price = nps(cl['poc'], price_step)

        # Fechar quando |delta| >= criterion
        if abs(acc_delta) >= delta_crit:
            merged.append({
                'id': len(merged) + 1,
                'time': cl_time,
                'delta': acc_delta,
                'ask_vol': acc_ask,
                'bid_vol': acc_bid,
                'open': cl_open,
                'close': cl_close,
                'high': cl_high,
                'low': cl_low,
                'poc': poc_price,
                'count': acc_count,
            })
            # Reset
            acc_delta = 0
            acc_ask = 0
            acc_bid = 0
            acc_count = 0
            poc_best_vol = 0
            started = False

    # Cluster aberto (nao fechou) - incluir como parcial
    if started and acc_count > 0:
        merged.append({
            'id': len(merged) + 1,
            'time': cl_time,
            'delta': acc_delta,
            'ask_vol': acc_ask,
            'bid_vol': acc_bid,
            'open': cl_open,
            'close': cl_close,
            'high': cl_high,
            'low': cl_low,
            'poc': poc_price,
            'count': acc_count,
        })

    return merged


# ============================================================
# ANALYSIS ENGINE
# ============================================================
class ClusterAnalyzer:
    def __init__(self, clusters, excess_lookback=3, price_step=None):
        self.clusters = clusters
        self.excess_lookback = excess_lookback
        # price_step opcional: passado pelo caller (Oraculo/Morpheus) pra
        # evitar inferencia via levels[1]-levels[0]. level_data pode pular
        # niveis com volume zero (super_terminal._finalize_cluster so adiciona
        # niveis com total>0, exceto primeiro/ultimo) — entao a inferencia
        # pode inflar o ps e gerar falsos negativos no detector intra-cluster.
        self.price_step = price_step if (price_step and price_step > 0) else None
        self.swing_highs = []
        self.swing_lows = []
        self.poc_crossings = []
        self.excess_top = []
        self.excess_bottom = []
        self.progressions = []  # [(cluster_idx, type)] type: 'PC','RC','PV','RV'
        self.exc_aus = []       # [(cluster_idx, type)] type: 'EC','AC','EV','AV'
        # Prog/reg INTRA-cluster pre-computado (disponivel pra estrategias).
        # Key = cluster_idx (global), value = [(level_idx, type, price), ...]
        # Eager: rodado em analyze() via _find_intra_prog_reg_all() —
        # custo ~5us por cluster, total ~7.5ms por 1500 clusters.
        # Nao bloqueia abertura/gerenciamento de ordens (analyze() ja roda
        # sincrono em main thread junto com swings/progressions/etc).
        self.intra_prog_reg = {}
        self.analyze()

    def analyze(self):
        self._find_swings()
        self._find_poc_crossings()
        self._find_excess()
        self._find_progression()
        self._find_exc_aus()
        self._find_intra_prog_reg_all(self.price_step)

    def _find_intra_prog_reg_all(self, price_step=None):
        """Eager: pre-computa prog/reg intra-cluster pra TODOS os clusters.
        Popula self.intra_prog_reg = {cluster_idx: [(lv_idx, type, price)]}
        e tambem cacheia em cluster['_intra_prog_reg'] (mesmo cache da
        chamada lazy via find_intra_cluster_prog_reg).

        Custo: O(n_clusters * n_levels_avg) = ~7.5ms por 1500 clusters.

        price_step: se None, usa self.price_step (do __init__). Como ultimo
        recurso o helper lazy infere de levels[1]-levels[0] — porem level_data
        pode pular niveis zero, entao a inferencia e imprecisa. Sempre que
        possivel, o caller deve passar engine.price_step ao construir o
        analyzer.
        """
        self.intra_prog_reg = {}
        ps = price_step if (price_step and price_step > 0) else self.price_step
        for idx, cl in enumerate(self.clusters):
            # Defensive: nao processa forming no eager pass (nao tem idx
            # estavel; lazy helper trata forming separado, sem cache).
            if cl is None or cl.get('_forming'):
                continue
            # Reusa o helper lazy (cacheia em cluster['_intra_prog_reg']
            # quando nao e forming).
            res = self.find_intra_cluster_prog_reg(cl, ps)
            if res:
                self.intra_prog_reg[idx] = res

    def _find_swings(self):
        self.swing_highs = []
        self.swing_lows = []
        n = len(self.clusters)
        if n < 3:
            return
        for i in range(1, n - 1):
            prev_c = self.clusters[i-1]['close']
            curr_c = self.clusters[i]['close']
            next_c = self.clusters[i+1]['close']
            if curr_c > prev_c and curr_c > next_c:
                self.swing_highs.append((i, curr_c))
            if curr_c < prev_c and curr_c < next_c:
                self.swing_lows.append((i, curr_c))

    def _find_poc_crossings(self):
        self.poc_crossings = []
        for i in range(1, len(self.clusters)):
            prev_poc = self.clusters[i-1]['poc']
            curr = self.clusters[i]
            if curr['open'] <= prev_poc and curr['close'] > prev_poc:
                self.poc_crossings.append((i, 'UP', prev_poc))
            elif curr['open'] >= prev_poc and curr['close'] < prev_poc:
                self.poc_crossings.append((i, 'DOWN', prev_poc))

    def _find_excess(self):
        """Ver .claude/rules/excess.md"""
        self.excess_top = []
        self.excess_bottom = []
        n = len(self.clusters)
        lb = self.excess_lookback  # quantos clusters antes do 1

        for i in range(lb + 1, n):
            cl0 = self.clusters[i]
            cl1 = self.clusters[i-1]
            cl2 = self.clusters[i-2]
            vol1 = cl1['ask_vol'] + cl1['bid_vol']
            vol2 = cl2['ask_vol'] + cl2['bid_vol']

            # EXCESSO NO TOPO
            if (cl0['delta'] < 0 and
                cl1['delta'] > 0 and
                vol1 > vol2 and
                all(self.clusters[i-k]['delta'] > 0 for k in range(2, lb + 2))):
                self.excess_top.append((i, cl1['high']))

            # EXCESSO NO FUNDO
            if (cl0['delta'] > 0 and
                cl1['delta'] < 0 and
                vol1 > vol2 and
                all(self.clusters[i-k]['delta'] < 0 for k in range(2, lb + 2))):
                self.excess_bottom.append((i, cl1['low']))

    def _find_progression(self):
        """Ver .claude/rules/progressao-regressao.md"""
        self.progressions = []
        n = len(self.clusters)
        if n < 3:
            return
        for i in range(1, n - 1):
            prev = self.clusters[i-1]
            curr = self.clusters[i]
            nxt = self.clusters[i+1]
            vol_prev = prev['ask_vol'] + prev['bid_vol']
            vol_curr = curr['ask_vol'] + curr['bid_vol']
            vol_nxt = nxt['ask_vol'] + nxt['bid_vol']

            # 3 clusters de COMPRA
            if prev['delta'] > 0 and curr['delta'] > 0 and nxt['delta'] > 0:
                if vol_curr > vol_prev and vol_curr > vol_nxt:
                    self.progressions.append((i, 'PC'))
                elif vol_curr < vol_prev and vol_curr < vol_nxt:
                    self.progressions.append((i, 'RC'))

            # 3 clusters de VENDA
            if prev['delta'] < 0 and curr['delta'] < 0 and nxt['delta'] < 0:
                if vol_curr > vol_prev and vol_curr > vol_nxt:
                    self.progressions.append((i, 'PV'))
                elif vol_curr < vol_prev and vol_curr < vol_nxt:
                    self.progressions.append((i, 'RV'))

    def _find_exc_aus(self):
        """Excesso/Ausencia de volume entre clusters consecutivos da mesma direcao.
        EC = excesso compra (vol atual > vol anterior, ambos compra)
        AC = ausencia compra (vol atual < vol anterior, ambos compra)
        EV = excesso venda (vol atual > vol anterior, ambos venda)
        AV = ausencia venda (vol atual < vol anterior, ambos venda)"""
        self.exc_aus = []  # [(idx, type, pct)]
        n = len(self.clusters)
        for i in range(1, n):
            curr = self.clusters[i]
            prev = self.clusters[i-1]
            vol_curr = curr['ask_vol'] + curr['bid_vol']
            vol_prev = prev['ask_vol'] + prev['bid_vol']
            pct = round((vol_curr - vol_prev) / vol_prev * 100, 1) if vol_prev > 0 else 0

            # Dois clusters de COMPRA consecutivos
            if curr['delta'] > 0 and prev['delta'] > 0:
                if vol_curr > vol_prev:
                    self.exc_aus.append((i, 'EC', pct))
                elif vol_curr < vol_prev:
                    self.exc_aus.append((i, 'AC', pct))

            # Dois clusters de VENDA consecutivos
            if curr['delta'] < 0 and prev['delta'] < 0:
                if vol_curr > vol_prev:
                    self.exc_aus.append((i, 'EV', pct))
                elif vol_curr < vol_prev:
                    self.exc_aus.append((i, 'AV', pct))

    def get_all_zones(self):
        """Retorna todas as zonas de perigo com status de invalidacao.
        Cada zona: {type, idx, low, high, active, invalidated_by, reason}"""
        zones = []
        n = len(self.clusters)

        # EX.SAI Topo - idx aponta para pico (compra), nao reversao
        for ex_idx, ex_price in self.excess_top:
            if ex_idx >= 1:
                cl0 = self.clusters[ex_idx]      # reversao (venda)
                cl1 = self.clusters[ex_idx - 1]  # pico (compra)
                z_low = min(cl0['low'], cl1['low'])
                z_high = max(cl0['high'], cl1['high'])
                pico_poc = cl1['poc']
                pico_close = cl1['close']
                inv_by = None
                reason = ""
                for j in range(ex_idx + 1, n):
                    cj = self.clusters[j]
                    if cj['delta'] <= 0:
                        continue  # apenas COMPRA invalida
                    # Condicao A: sobreposicao + POC acima
                    cond_a = (cj['high'] >= z_low and cj['low'] <= z_high and
                              cj['poc'] > pico_poc)
                    # Condicao B: close acima do pico + POC acima
                    cond_b = (cj['close'] > pico_close and cj['poc'] > pico_poc)
                    if cond_a or cond_b:
                        inv_by = j
                        if cond_a:
                            reason = (f"Cluster COMPRA #{j} sobrepoe zona "
                                      f"e POC {cj['poc']:.3f} > pico POC {pico_poc:.3f}")
                        else:
                            reason = (f"Cluster COMPRA #{j} fechou em {cj['close']:.3f} > "
                                      f"pico close {pico_close:.3f} e POC {cj['poc']:.3f} > "
                                      f"pico POC {pico_poc:.3f}")
                        break
                zones.append({'type': 'EX.SAI Topo', 'idx': ex_idx - 1,  # pico de compra
                             'low': z_low, 'high': z_high,
                             'active': inv_by is None,
                             'invalidated_by': inv_by, 'reason': reason})

        # EX.SAI Fundo - idx aponta para pico (venda), nao reversao
        for ex_idx, ex_price in self.excess_bottom:
            if ex_idx >= 1:
                cl0 = self.clusters[ex_idx]      # reversao (compra)
                cl1 = self.clusters[ex_idx - 1]  # pico (venda)
                z_low = min(cl0['low'], cl1['low'])
                z_high = max(cl0['high'], cl1['high'])
                pico_poc = cl1['poc']
                pico_close = cl1['close']
                inv_by = None
                reason = ""
                for j in range(ex_idx + 1, n):
                    cj = self.clusters[j]
                    if cj['delta'] >= 0:
                        continue  # apenas VENDA invalida
                    # Condicao A: sobreposicao + POC abaixo
                    cond_a = (cj['high'] >= z_low and cj['low'] <= z_high and
                              cj['poc'] < pico_poc)
                    # Condicao B: close abaixo do pico + POC abaixo
                    cond_b = (cj['close'] < pico_close and cj['poc'] < pico_poc)
                    if cond_a or cond_b:
                        inv_by = j
                        if cond_a:
                            reason = (f"Cluster VENDA #{j} sobrepoe zona "
                                      f"e POC {cj['poc']:.3f} < pico POC {pico_poc:.3f}")
                        else:
                            reason = (f"Cluster VENDA #{j} fechou em {cj['close']:.3f} < "
                                      f"pico close {pico_close:.3f} e POC {cj['poc']:.3f} < "
                                      f"pico POC {pico_poc:.3f}")
                        break
                zones.append({'type': 'EX.SAI Fundo', 'idx': ex_idx - 1,  # pico de venda
                             'low': z_low, 'high': z_high,
                             'active': inv_by is None,
                             'invalidated_by': inv_by, 'reason': reason})

        # Clusters que sao pico de EX.SAI (excluir de EC/EV para evitar conflito)
        exsai_picos = set()
        for ex_idx, _ in self.excess_top:
            if ex_idx >= 1:
                exsai_picos.add(ex_idx - 1)  # pico de compra
        for ex_idx, _ in self.excess_bottom:
            if ex_idx >= 1:
                exsai_picos.add(ex_idx - 1)  # pico de venda

        # EC (Excesso de Compra) - excluir se faz parte de EX.SAI
        for ea_idx, ea_type, ea_pct in self.exc_aus:
            if ea_type == 'EC':
                if ea_idx in exsai_picos:
                    continue  # pico de EX.SAI, nao tratar como EC
                cl = self.clusters[ea_idx]
                z_low, z_high = cl['low'], cl['high']
                inv_by = None
                reason = ""
                for j in range(ea_idx + 1, n):
                    if (self.clusters[j]['delta'] < 0 and
                        self.clusters[j]['high'] >= z_low and
                        self.clusters[j]['low'] <= z_high):
                        inv_by = j
                        reason = f"Cluster VENDA #{j} sobrepoe zona"
                        break
                zones.append({'type': f'EC ({ea_pct:+.0f}%)', 'idx': ea_idx,
                             'low': z_low, 'high': z_high,
                             'active': inv_by is None,
                             'invalidated_by': inv_by, 'reason': reason})

        # EV (Excesso de Venda) - excluir se faz parte de EX.SAI
        for ea_idx, ea_type, ea_pct in self.exc_aus:
            if ea_type == 'EV':
                if ea_idx in exsai_picos:
                    continue  # pico de EX.SAI, nao tratar como EV
                cl = self.clusters[ea_idx]
                z_low, z_high = cl['low'], cl['high']
                inv_by = None
                reason = ""
                for j in range(ea_idx + 1, n):
                    if (self.clusters[j]['delta'] > 0 and
                        self.clusters[j]['high'] >= z_low and
                        self.clusters[j]['low'] <= z_high):
                        inv_by = j
                        reason = f"Cluster COMPRA #{j} sobrepoe zona"
                        break
                zones.append({'type': f'EV ({ea_pct:+.0f}%)', 'idx': ea_idx,
                             'low': z_low, 'high': z_high,
                             'active': inv_by is None,
                             'invalidated_by': inv_by, 'reason': reason})

        return zones

    def get_last_swing_high(self):
        return self.swing_highs[-1] if self.swing_highs else None

    def get_last_swing_low(self):
        return self.swing_lows[-1] if self.swing_lows else None

    def get_top_segments(self):
        """Retorna lista de segmentos de topo: [(start_idx, end_idx, price)]
        Cada segmento comeca no cluster com close mais alto e vai ate ser rompido.
        Usa CLOSE (igual aos swings) para consistencia."""
        n = len(self.clusters)
        if n < 1:
            return []
        segments = []
        top_idx = 0
        top_price = self.clusters[0]['close']
        for i in range(1, n):
            if self.clusters[i]['close'] > top_price:
                # Rompeu: salva segmento anterior, comeca novo
                segments.append((top_idx, i - 1, top_price))
                top_idx = i
                top_price = self.clusters[i]['close']
        # Segmento final (ativo, vai ate o fim)
        segments.append((top_idx, n - 1, top_price))
        return segments

    def get_bottom_segments(self):
        """Retorna lista de segmentos de fundo: [(start_idx, end_idx, price)]
        Cada segmento comeca no cluster com close mais baixo e vai ate ser rompido.
        Usa CLOSE (igual aos swings) para consistencia."""
        n = len(self.clusters)
        if n < 1:
            return []
        segments = []
        bot_idx = 0
        bot_price = self.clusters[0]['close']
        for i in range(1, n):
            if self.clusters[i]['close'] < bot_price:
                segments.append((bot_idx, i - 1, bot_price))
                bot_idx = i
                bot_price = self.clusters[i]['close']
        segments.append((bot_idx, n - 1, bot_price))
        return segments

    def find_intra_cluster_prog_reg(self, cluster, price_step=None):
        """Detecta progressoes/regressoes INTRA-cluster usando os niveis.
        Espelho do PC/RC/PV/RV mas em escala de niveis dentro de UM cluster.

        Pra cada trio de niveis CONSECUTIVOS por preco da MESMA COR:
          - PCI: 3 buys (ASK>BID), meio com volume > prev E > next
          - RCI: 3 buys, meio com volume < prev E < next
          - PVI: 3 sells (BID>ASK), meio com volume > prev E > next
          - RVI: 3 sells, meio com volume < prev E < next

        Niveis com ASK==BID (neutros) NAO contam como buy nem sell.
        Se algum nivel do trio e neutro/cor diferente, o trio e pulado.

        Lazy cache: resultado armazenado em cluster['_intra_prog_reg'] na
        primeira chamada. Subsequentes retornam cache. Pra forming
        (cluster mutavel) o caller pode passar use_cache=False — porem
        o custo e O(n_levels) ~ microssegundos.

        Retorna lista de tuplas (level_idx_no_level_data, type, price).
        """
        if cluster is None:
            return []
        # Cache check — pula cache pra forming (dict mutavel a cada tick).
        # Closed clusters podem cachear pra sempre (level_data nao muda).
        is_forming = bool(cluster.get('_forming'))
        if not is_forming:
            cached = cluster.get('_intra_prog_reg')
            if cached is not None:
                return cached
        levels = cluster.get('level_data') or []
        if len(levels) < 3:
            # So cacheia pra closed (forming muta a cada tick — se cachearmos
            # vazio agora num forming com 2 niveis, na proxima chamada ele
            # ja tem 3+ e o cache estaria desatualizado)
            if not is_forming:
                cluster['_intra_prog_reg'] = []
            return []
        ps = price_step if (price_step is not None and price_step > 0) else None
        if ps is None:
            # Fallback: infere price_step da diferenca entre dois niveis
            try:
                p0 = levels[0].get('price', levels[0].get('p', 0))
                p1 = levels[1].get('price', levels[1].get('p', 0))
                ps = abs(p1 - p0)
            except Exception:
                ps = 0.150
            if ps <= 0:
                ps = 0.150
        eps = ps * 0.01  # tolerancia 1% do passo pra comparacao de float

        def _vol(lv):
            return int(lv.get('ask', 0) or 0) + int(lv.get('bid', 0) or 0)

        def _is_buy(lv):
            return int(lv.get('ask', 0) or 0) > int(lv.get('bid', 0) or 0)

        def _is_sell(lv):
            return int(lv.get('bid', 0) or 0) > int(lv.get('ask', 0) or 0)

        def _price(lv):
            return lv.get('price', lv.get('p', 0))

        results = []
        for i in range(1, len(levels) - 1):
            prev_lv = levels[i - 1]
            curr_lv = levels[i]
            next_lv = levels[i + 1]
            # Niveis devem ser CONSECUTIVOS por preco (sem gap de zeros)
            if abs(_price(curr_lv) - _price(prev_lv) - ps) > eps:
                continue
            if abs(_price(next_lv) - _price(curr_lv) - ps) > eps:
                continue
            buy_p = _is_buy(prev_lv)
            buy_c = _is_buy(curr_lv)
            buy_n = _is_buy(next_lv)
            sell_p = _is_sell(prev_lv)
            sell_c = _is_sell(curr_lv)
            sell_n = _is_sell(next_lv)
            v_p = _vol(prev_lv)
            v_c = _vol(curr_lv)
            v_n = _vol(next_lv)
            if buy_p and buy_c and buy_n:
                if v_c > v_p and v_c > v_n:
                    results.append((i, 'PCI', _price(curr_lv)))
                elif v_c < v_p and v_c < v_n:
                    results.append((i, 'RCI', _price(curr_lv)))
            elif sell_p and sell_c and sell_n:
                if v_c > v_p and v_c > v_n:
                    results.append((i, 'PVI', _price(curr_lv)))
                elif v_c < v_p and v_c < v_n:
                    results.append((i, 'RVI', _price(curr_lv)))
        # So cacheia pra closed (forming muta a cada tick)
        if not is_forming:
            cluster['_intra_prog_reg'] = results
        return results

    def get_structure(self):
        events = []
        for idx, price in self.swing_highs:
            events.append(('HIGH', idx, price))
        for idx, price in self.swing_lows:
            events.append(('LOW', idx, price))
        events.sort(key=lambda x: x[1])
        return events

    def get_trend(self):
        structure = self.get_structure()
        if len(structure) < 4:
            return 'INDEFINIDO'
        last_highs = [(e[1], e[2]) for e in structure if e[0] == 'HIGH']
        last_lows = [(e[1], e[2]) for e in structure if e[0] == 'LOW']
        if len(last_highs) < 2 or len(last_lows) < 2:
            return 'INDEFINIDO'
        h1, h2 = last_highs[-2][1], last_highs[-1][1]
        l1, l2 = last_lows[-2][1], last_lows[-1][1]
        if h2 > h1 and l2 > l1:
            return 'ALTA'
        elif h2 < h1 and l2 < l1:
            return 'BAIXA'
        return 'LATERAL'


# ============================================================
# UI
# ============================================================
class ClusterStrategyUI:
    def __init__(self, root, all_clusters, analyzer):
        self.root = root
        self.raw_clusters = all_clusters   # clusters originais do CSV (nunca muda)
        self.all_clusters = all_clusters   # apos rebuild com novo delta/step
        self.clusters = all_clusters       # subset ativo (pode ser slice)
        self.analyzer = analyzer
        self.root.title("Cluster Strategy Analyzer")
        self.root.configure(bg='#1a1a2e')

        self.view_start = max(0, len(self.clusters) - 60)
        self.view_count = min(60, len(self.clusters))
        self.selected_cluster = None

        # Filtros visuais
        self.show_candles = tk.BooleanVar(value=True)
        self.show_delta = tk.BooleanVar(value=True)
        self.show_volume = tk.BooleanVar(value=True)
        self.show_poc = tk.BooleanVar(value=True)
        self.show_swings = tk.BooleanVar(value=True)
        self.show_poc_cross = tk.BooleanVar(value=True)
        self.show_ult_topo = tk.BooleanVar(value=True)
        self.show_ult_fundo = tk.BooleanVar(value=True)
        self.show_excess_top = tk.BooleanVar(value=True)
        self.show_excess_bot = tk.BooleanVar(value=True)
        self.show_ec = tk.BooleanVar(value=True)
        self.show_ac = tk.BooleanVar(value=True)
        self.show_ev = tk.BooleanVar(value=True)
        self.show_av = tk.BooleanVar(value=True)
        self.show_pc = tk.BooleanVar(value=True)
        self.show_rc = tk.BooleanVar(value=True)
        self.show_pv = tk.BooleanVar(value=True)
        self.show_rv = tk.BooleanVar(value=True)
        self.show_cluster_num = tk.BooleanVar(value=True)
        self.show_zones = tk.BooleanVar(value=False)

        # Blink system
        self._blink_ids = set()      # indices dos clusters piscando
        self._blink_visible = True   # toggle on/off
        self._blink_timer = None

        self._build_ui()
        self._draw()

    def _build_ui(self):
        # ========== PAINEL DE CONFIGURACOES (esquerda) ==========
        config_outer = tk.Frame(self.root, bg='#0a0a1a', width=200)
        config_outer.pack(side='left', fill='y')
        config_outer.pack_propagate(False)

        config_canvas = tk.Canvas(config_outer, bg='#0a0a1a', highlightthickness=0, width=195)
        config_scroll = tk.Scrollbar(config_outer, orient='vertical', command=config_canvas.yview)
        config_frame = tk.Frame(config_canvas, bg='#0a0a1a')
        config_frame.bind('<Configure>',
            lambda e: config_canvas.configure(scrollregion=config_canvas.bbox('all')))
        config_canvas.create_window((0, 0), window=config_frame, anchor='nw')
        config_canvas.configure(yscrollcommand=config_scroll.set)
        config_scroll.pack(side='right', fill='y')
        config_canvas.pack(side='left', fill='both', expand=True)

        # Scroll com mouse wheel no painel
        def _on_config_scroll(event):
            config_canvas.yview_scroll(int(-1*(event.delta/120)), 'units')
        config_canvas.bind('<MouseWheel>', _on_config_scroll)
        config_frame.bind('<MouseWheel>', _on_config_scroll)

        # Titulo
        tk.Label(config_frame, text="CONFIGURACOES",
                 font=('Consolas', 11, 'bold'), bg='#0a0a1a', fg='#aaa'
                 ).pack(fill='x', pady=(8, 4), padx=8)

        # --- Dados ---
        sec_data = tk.LabelFrame(config_frame, text=" Dados ",
                                  font=('Consolas', 9, 'bold'),
                                  bg='#0a0a1a', fg='#666', padx=8, pady=4)
        sec_data.pack(fill='x', padx=8, pady=4)

        tk.Label(sec_data, text=f"CSV: {len(self.all_clusters)} clusters",
                 font=('Consolas', 9), bg='#0a0a1a', fg='#888').pack(anchor='w')

        row_usar = tk.Frame(sec_data, bg='#0a0a1a')
        row_usar.pack(fill='x', pady=2)
        tk.Label(row_usar, text="Usar:", font=('Consolas', 9),
                 bg='#0a0a1a', fg='#888').pack(side='left')
        self.cluster_count_var = tk.StringVar(value=str(len(self.all_clusters)))
        e = tk.Entry(row_usar, textvariable=self.cluster_count_var, width=6,
                     font=('Consolas', 10, 'bold'), bg='#1a1a3e', fg='#fff',
                     insertbackground='#fff', relief='flat', justify='center')
        e.pack(side='left', padx=4)
        e.bind('<Return>', self._on_cluster_count_change)
        tk.Button(row_usar, text="OK", command=self._on_cluster_count_change,
                  bg='#16213e', fg='white', relief='flat', padx=8,
                  font=('Consolas', 9)).pack(side='left')

        # --- Visualizacao ---
        sec_vis = tk.LabelFrame(config_frame, text=" Visualizacao ",
                                 font=('Consolas', 9, 'bold'),
                                 bg='#0a0a1a', fg='#666', padx=8, pady=4)
        sec_vis.pack(fill='x', padx=8, pady=4)

        cb_style = {'bg': '#0a0a1a', 'fg': '#ccc', 'selectcolor': '#333',
                     'activebackground': '#0a0a1a', 'activeforeground': '#fff',
                     'font': ('Consolas', 9), 'anchor': 'w'}

        for text, var in [
            ("Candles",      self.show_candles),
            ("Delta",        self.show_delta),
            ("Volume Bars",  self.show_volume),
            ("POC",          self.show_poc),
            ("Swings",       self.show_swings),
            ("POC Cross",    self.show_poc_cross),
            ("Ult. Topo",    self.show_ult_topo),
            ("Ult. Fundo",   self.show_ult_fundo),
            ("EX.SAI Topo",  self.show_excess_top),
            ("EX.SAI Fundo", self.show_excess_bot),
            ("Exc. Compra (EC)", self.show_ec),
            ("Aus. Compra (AC)", self.show_ac),
            ("Exc. Venda (EV)",  self.show_ev),
            ("Aus. Venda (AV)",  self.show_av),
            ("Prog. Compra (PC)", self.show_pc),
            ("Reg. Compra (RC)",  self.show_rc),
            ("Prog. Venda (PV)",  self.show_pv),
            ("Reg. Venda (RV)",   self.show_rv),
            ("Cluster #",    self.show_cluster_num),
            ("Zonas",        self.show_zones),
        ]:
            tk.Checkbutton(sec_vis, text=text, variable=var,
                           command=self._draw, **cb_style).pack(fill='x')

        # --- Parametros do Indicador ---
        sec_ind = tk.LabelFrame(config_frame, text=" Indicador ",
                                 font=('Consolas', 9, 'bold'),
                                 bg='#0a0a1a', fg='#666', padx=8, pady=4)
        sec_ind.pack(fill='x', padx=8, pady=4)

        entry_style = {'width': 7, 'font': ('Consolas', 10, 'bold'),
                        'bg': '#1a1a3e', 'fg': '#fff', 'insertbackground': '#fff',
                        'relief': 'flat', 'justify': 'center'}

        row_ps = tk.Frame(sec_ind, bg='#0a0a1a')
        row_ps.pack(fill='x', pady=2)
        tk.Label(row_ps, text="Price Step:", font=('Consolas', 9),
                 bg='#0a0a1a', fg='#888').pack(side='left')
        self.price_step_var = tk.StringVar(value="0.150")
        tk.Entry(row_ps, textvariable=self.price_step_var, **entry_style).pack(side='left', padx=4)

        row_delta = tk.Frame(sec_ind, bg='#0a0a1a')
        row_delta.pack(fill='x', pady=2)
        tk.Label(row_delta, text="Delta Crit:", font=('Consolas', 9),
                 bg='#0a0a1a', fg='#888').pack(side='left')
        self.delta_crit_var = tk.StringVar(value="1500")
        e_dc = tk.Entry(row_delta, textvariable=self.delta_crit_var, **entry_style)
        e_dc.pack(side='left', padx=4)
        e_dc.bind('<Return>', self._on_indicator_change)

        tk.Button(sec_ind, text="Aplicar", command=self._on_indicator_change,
                  bg='#16213e', fg='white', relief='flat', padx=10,
                  font=('Consolas', 9, 'bold')).pack(fill='x', pady=(4, 2))

        tk.Label(sec_ind, text="Reagrupa clusters com\nnovo delta e renormaliza\nprecos com novo price step",
                 font=('Consolas', 7), bg='#0a0a1a', fg='#555',
                 justify='left').pack(anchor='w', pady=(2, 0))

        # --- Parametros Excess ---
        sec_excess = tk.LabelFrame(config_frame, text=" Excess ",
                                    font=('Consolas', 9, 'bold'),
                                    bg='#0a0a1a', fg='#666', padx=8, pady=4)
        sec_excess.pack(fill='x', padx=8, pady=4)

        row_lb = tk.Frame(sec_excess, bg='#0a0a1a')
        row_lb.pack(fill='x', pady=2)
        tk.Label(row_lb, text="Clusters antes:", font=('Consolas', 9),
                 bg='#0a0a1a', fg='#888').pack(side='left')
        self.excess_lb_var = tk.StringVar(value="1")
        e_lb = tk.Entry(row_lb, textvariable=self.excess_lb_var, width=3,
                        font=('Consolas', 10, 'bold'), bg='#1a1a3e', fg='#fff',
                        insertbackground='#fff', relief='flat', justify='center')
        e_lb.pack(side='left', padx=4)
        e_lb.bind('<Return>', self._on_excess_lb_change)
        tk.Button(row_lb, text="OK", command=self._on_excess_lb_change,
                  bg='#16213e', fg='white', relief='flat', padx=6,
                  font=('Consolas', 9)).pack(side='left')

        tk.Label(sec_excess, text="Min clusters de compra\n(topo) ou venda (fundo)\nconsecutivos antes do\ncluster 1 (pico)",
                 font=('Consolas', 7), bg='#0a0a1a', fg='#555',
                 justify='left').pack(anchor='w', pady=(2, 0))

        # --- Botao Estrategias ---
        tk.Button(config_frame, text="ESTRATEGIAS",
                  command=self._open_strategy_builder,
                  bg='#1a4a1a', fg='#44ff44', relief='flat', padx=10, pady=6,
                  font=('Consolas', 11, 'bold')).pack(fill='x', padx=8, pady=(8, 4))

        # --- Modo Simular ---
        sec_sim = tk.LabelFrame(config_frame, text=" Simular ",
                                 font=('Consolas', 9, 'bold'),
                                 bg='#0a0a1a', fg='#666', padx=8, pady=4)
        sec_sim.pack(fill='x', padx=8, pady=4)

        self.sim_mode = tk.BooleanVar(value=False)
        tk.Checkbutton(sec_sim, text="Modo Simular",
                       variable=self.sim_mode, command=self._on_sim_toggle,
                       bg='#0a0a1a', fg='#ff8800', selectcolor='#333',
                       activebackground='#0a0a1a', activeforeground='#ff8800',
                       font=('Consolas', 10, 'bold')).pack(fill='x')

        self.sim_strat_var = tk.StringVar(value="")
        self.sim_strat_combo = ttk.Combobox(sec_sim, textvariable=self.sim_strat_var,
                                             values=[], width=18,
                                             font=('Consolas', 9), state='readonly')
        self.sim_strat_combo.pack(fill='x', pady=2)

        cb_sim_style = {'bg': '#0a0a1a', 'fg': '#aaa', 'selectcolor': '#333',
                        'activebackground': '#0a0a1a', 'activeforeground': '#fff',
                        'font': ('Consolas', 8), 'anchor': 'w'}

        self.sim_show_all_tp = tk.BooleanVar(value=True)
        tk.Checkbutton(sec_sim, text="Mostrar todos os TPs",
                       variable=self.sim_show_all_tp,
                       **cb_sim_style).pack(fill='x')

        self.sim_cut_future = tk.BooleanVar(value=True)
        tk.Checkbutton(sec_sim, text="Barreira (ignorar futuros)",
                       variable=self.sim_cut_future,
                       **cb_sim_style).pack(fill='x')
        tk.Label(sec_sim, text="Barreira: analisa como se nao\nexistissem clusters apos o clicado",
                 font=('Consolas', 7), bg='#0a0a1a', fg='#444').pack(anchor='w')

        self.lbl_sim_status = tk.Label(sec_sim, text="Desativado",
                                        font=('Consolas', 8), bg='#0a0a1a',
                                        fg='#555', justify='left', anchor='w')
        self.lbl_sim_status.pack(fill='x')

        # Resultado da simulacao (desenhado no grafico)
        self.sim_result = None  # {entry, tp, sl, msg, ok}

        # --- Stats (atualizado no draw) ---
        sec_stats = tk.LabelFrame(config_frame, text=" Estatisticas ",
                                   font=('Consolas', 9, 'bold'),
                                   bg='#0a0a1a', fg='#666', padx=8, pady=4)
        sec_stats.pack(fill='x', padx=8, pady=4)

        self.lbl_stats = tk.Label(sec_stats, text="", font=('Consolas', 8),
                                   bg='#0a0a1a', fg='#888', justify='left', anchor='w')
        self.lbl_stats.pack(fill='x')

        # ========== AREA PRINCIPAL (direita) ==========
        main_frame = tk.Frame(self.root, bg='#1a1a2e')
        main_frame.pack(side='left', fill='both', expand=True)

        # Info bar
        top = tk.Frame(main_frame, bg='#16213e', padx=10, pady=4)
        top.pack(fill='x')

        self.lbl_info = tk.Label(top, text="", font=('Consolas', 10),
                                 bg='#16213e', fg='#e0e0e0', anchor='w')
        self.lbl_info.pack(fill='x')
        self.lbl_trend = tk.Label(top, text="", font=('Consolas', 12, 'bold'),
                                  bg='#16213e', fg='#00ff88', anchor='w')
        self.lbl_trend.pack(fill='x')

        # Canvas
        self.canvas = tk.Canvas(main_frame, bg='#0f0f23', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True, padx=5, pady=5)

        # Bottom nav
        bot = tk.Frame(main_frame, bg='#1a1a2e', pady=4)
        bot.pack(fill='x')
        tk.Button(bot, text="<< Anterior", command=self._scroll_left,
                  bg='#16213e', fg='white', relief='flat', padx=15).pack(side='left', padx=10)
        tk.Button(bot, text="Proximo >>", command=self._scroll_right,
                  bg='#16213e', fg='white', relief='flat', padx=15).pack(side='left', padx=10)
        self.lbl_range = tk.Label(bot, text="", font=('Consolas', 10),
                                  bg='#1a1a2e', fg='#888')
        self.lbl_range.pack(side='right', padx=10)

        # Binds
        self.canvas.bind('<Configure>', lambda e: self._draw())
        self.root.bind('<MouseWheel>', self._on_mousewheel)
        self.canvas.bind('<Button-1>', self._on_click)
        self.canvas.bind('<Double-Button-1>', self._on_double_click)

    # --- Handlers ---
    def _on_indicator_change(self, event=None):
        """Rebuild clusters com novo delta criterion e price step."""
        try:
            delta_crit = int(self.delta_crit_var.get())
        except ValueError:
            delta_crit = 1500
        try:
            price_step = float(self.price_step_var.get())
        except ValueError:
            price_step = 0.150
        delta_crit = max(100, delta_crit)
        price_step = max(0.001, price_step)
        self.delta_crit_var.set(str(delta_crit))
        self.price_step_var.set(f"{price_step:.3f}")

        # Rebuild a partir dos clusters RAW do CSV
        self.all_clusters = rebuild_clusters(self.raw_clusters, delta_crit, price_step)
        # Aplicar o filtro de quantidade
        try:
            n = int(self.cluster_count_var.get())
        except ValueError:
            n = len(self.all_clusters)
        n = min(n, len(self.all_clusters))
        self.cluster_count_var.set(str(len(self.all_clusters)))
        self.clusters = self.all_clusters[-n:] if n < len(self.all_clusters) else self.all_clusters
        lb = int(self.excess_lb_var.get()) if self.excess_lb_var.get().isdigit() else 3
        self.analyzer = ClusterAnalyzer(self.clusters, excess_lookback=lb)
        self.view_start = max(0, len(self.clusters) - 60)
        self.selected_cluster = None
        self._draw()

    def _on_cluster_count_change(self, event=None):
        try:
            n = int(self.cluster_count_var.get())
        except ValueError:
            n = len(self.all_clusters)
        n = max(5, min(n, len(self.all_clusters)))
        self.cluster_count_var.set(str(n))
        self.clusters = self.all_clusters[-n:]
        lb = int(self.excess_lb_var.get()) if self.excess_lb_var.get().isdigit() else 3
        self.analyzer = ClusterAnalyzer(self.clusters, excess_lookback=lb)
        self.view_start = max(0, len(self.clusters) - 60)
        self.selected_cluster = None
        self._draw()

    def _on_excess_lb_change(self, event=None):
        try:
            lb = int(self.excess_lb_var.get())
        except ValueError:
            lb = 3
        lb = max(1, min(lb, 20))
        self.excess_lb_var.set(str(lb))
        self.analyzer = ClusterAnalyzer(self.clusters, excess_lookback=lb)
        self._draw()

    def _scroll_left(self):
        self.view_start = max(0, self.view_start - 30)
        self._draw()

    def _scroll_right(self):
        self.view_start = min(len(self.clusters) - self.view_count,
                              self.view_start + 30)
        self._draw()

    def _on_mousewheel(self, event):
        delta = -3 if event.delta > 0 else 3
        self.view_start = max(0, min(len(self.clusters) - self.view_count,
                                     self.view_start + delta))
        self._draw()

    def _on_click(self, event):
        if not hasattr(self, '_bar_positions'):
            return
        for idx, x1, x2 in self._bar_positions:
            if x1 <= event.x <= x2:
                self.selected_cluster = idx
                if self.sim_mode.get():
                    self._run_simulation(idx)
                # Check if clicked on invalidated zone → start blink
                if self.show_zones.get() and hasattr(self, '_cached_zones'):
                    found_zone = False
                    for z in self._cached_zones:
                        if z['idx'] == idx and not z['active'] and z['invalidated_by'] is not None:
                            self._start_blink(idx, z['invalidated_by'])
                            self._show_cluster_info(idx)
                            found_zone = True
                            break
                    if not found_zone:
                        self._stop_blink()
                else:
                    self._stop_blink()
                self._draw()
                return

    def _show_block_popup(self, errors, cluster_idx, block_clusters, entry, tp, sl, strat):
        """Popup detalhado explicando o bloqueio."""
        if hasattr(self, '_block_popup') and self._block_popup:
            try:
                self._block_popup.destroy()
            except Exception:
                pass

        pop = tk.Toplevel(self.root)
        pop.title("BLOQUEADO")
        pop.configure(bg='#2a1a1a')
        pop.resizable(False, False)
        pop.geometry(f"+{self.root.winfo_pointerx()+20}+{self.root.winfo_pointery()-150}")
        self._block_popup = pop

        # Titulo
        tk.Label(pop, text="ORDEM BLOQUEADA", font=('Consolas', 14, 'bold'),
                 bg='#2a1a1a', fg='#ff4444', padx=15, pady=8).pack(fill='x')

        # Info da ordem
        direction = strat.get('direction', 'BUY')
        info_frame = tk.Frame(pop, bg='#2a1a1a', padx=15)
        info_frame.pack(fill='x')

        fields = [
            ('Estrategia', strat.get('name', '')),
            ('Direcao', direction),
            ('Cluster #', str(len(self.clusters) - 1 - cluster_idx)),
            ('Entrada', f"{entry:.3f}" if entry else "N/A"),
            ('Take Profit', f"{tp:.3f}" if tp else "N/A"),
            ('Stop Loss', f"{sl:.3f}" if sl else "Desabilitado"),
        ]
        for i, (label, value) in enumerate(fields):
            tk.Label(info_frame, text=f"{label}:", font=('Consolas', 9),
                     bg='#2a1a1a', fg='#888', anchor='e'
                     ).grid(row=i, column=0, sticky='e', padx=(0, 8), pady=1)
            fg = '#ccc'
            if label == 'Direcao':
                fg = '#44ff44' if direction == 'BUY' else '#ff4444'
            tk.Label(info_frame, text=value, font=('Consolas', 10, 'bold'),
                     bg='#2a1a1a', fg=fg, anchor='w'
                     ).grid(row=i, column=1, sticky='w', pady=1)

        # Separador
        tk.Frame(pop, bg='#ff4444', height=2).pack(fill='x', padx=15, pady=8)

        # Motivos do bloqueio
        tk.Label(pop, text="MOTIVOS DO BLOQUEIO:",
                 font=('Consolas', 11, 'bold'), bg='#2a1a1a', fg='#ff8844',
                 padx=15).pack(anchor='w')

        for i, err in enumerate(errors):
            tecnico, simples, tipo = err
            # Cor do tipo
            tipo_cor = '#ff8844' if tipo == 'zona' else '#ffcc44' if tipo == 'cond' else '#ff6666'
            tipo_label = {'zona': 'REGIAO PERIGOSA', 'cond': 'CONDICAO',
                         'tp_dir': 'DIRECAO TP', 'sl_dir': 'DIRECAO SL'}.get(tipo, 'ERRO')

            err_frame = tk.Frame(pop, bg='#221111', padx=10, pady=6)
            err_frame.pack(fill='x', padx=15, pady=2)

            # Header: numero + tipo
            header = tk.Frame(err_frame, bg='#221111')
            header.pack(fill='x')
            tk.Label(header, text=f"#{i+1}", font=('Consolas', 10, 'bold'),
                     bg='#221111', fg='#ff6666').pack(side='left', padx=(0, 8))
            tk.Label(header, text=tipo_label, font=('Consolas', 9, 'bold'),
                     bg='#221111', fg=tipo_cor).pack(side='left')

            # Mensagem tecnica
            tk.Label(err_frame, text=tecnico, font=('Consolas', 9),
                     bg='#221111', fg='#ffffff', wraplength=450, justify='left',
                     anchor='w').pack(fill='x', pady=(2, 0))

            # Explicacao simples
            tk.Label(err_frame, text=simples, font=('Consolas', 8),
                     bg='#221111', fg='#aaaaaa', wraplength=450, justify='left',
                     anchor='w').pack(fill='x', pady=(2, 0))

        # Clusters envolvidos
        if block_clusters:
            tk.Frame(pop, bg='#444', height=1).pack(fill='x', padx=15, pady=6)
            tk.Label(pop, text="CLUSTERS ENVOLVIDOS (piscando):",
                     font=('Consolas', 9, 'bold'), bg='#2a1a1a', fg='#cc88ff',
                     padx=15).pack(anchor='w')
            for bc in sorted(block_clusters):
                if 0 <= bc < len(self.clusters):
                    cl = self.clusters[bc]
                    num = len(self.clusters) - 1 - bc
                    side = "BUY" if cl['delta'] > 0 else "SELL"
                    tk.Label(pop, text=f"  C{num} (#{cl['id']}) {side} D={cl['delta']:+d} "
                             f"H={cl['high']:.3f} L={cl['low']:.3f}",
                             font=('Consolas', 8), bg='#2a1a1a', fg='#aa88cc',
                             padx=15).pack(anchor='w')

        # Padding inferior
        tk.Frame(pop, bg='#2a1a1a', height=10).pack()

    def _start_blink_set(self, idx_set):
        """Inicia blink para um conjunto de clusters."""
        self._stop_blink()
        self._blink_ids = set(idx_set)
        self._blink_visible = True
        self._blink_tick()

    def _start_blink(self, idx1, idx2):
        self._stop_blink()
        self._blink_ids = {idx1, idx2}
        self._blink_visible = True
        self._blink_tick()

    def _stop_blink(self):
        if self._blink_timer:
            self.root.after_cancel(self._blink_timer)
            self._blink_timer = None
        self._blink_ids = set()
        self._blink_visible = True

    def _blink_tick(self):
        self._blink_visible = not self._blink_visible
        self._draw()
        self._blink_timer = self.root.after(400, self._blink_tick)

    def _on_double_click(self, event):
        if not hasattr(self, '_bar_positions'):
            return
        for idx, x1, x2 in self._bar_positions:
            if x1 <= event.x <= x2:
                self._show_cluster_info(idx)
                return

    def _show_cluster_info(self, idx):
        """Popup com informacoes detalhadas do cluster."""
        n = len(self.clusters)
        if idx < 0 or idx >= n:
            return
        cl = self.clusters[idx]

        if hasattr(self, '_info_popup') and self._info_popup:
            try:
                self._info_popup.destroy()
            except Exception:
                pass

        pop = tk.Toplevel(self.root)
        pop.title("Dados do cluster")
        pop.configure(bg='#2a2a2a')
        pop.resizable(False, False)
        pop.geometry(f"+{self.root.winfo_pointerx()+20}+{self.root.winfo_pointery()-100}")
        self._info_popup = pop

        num = n - 1 - idx
        side = "BUY" if cl['delta'] > 0 else "SELL"

        fields = [
            ('Date', cl['time'].split(' ')[0] if ' ' in cl['time'] else cl['time']),
            ('Time', cl['time'].split(' ')[1] if ' ' in cl['time'] else ''),
            ('Open', f"{cl['open']:.3f}"),
            ('Close', f"{cl['close']:.3f}"),
            ('High', f"{cl['high']:.3f}"),
            ('Low', f"{cl['low']:.3f}"),
            ('ASK', str(cl['ask_vol'])),
            ('BID', str(cl['bid_vol'])),
            ('Volume', str(cl['ask_vol'] + cl['bid_vol'])),
            ('Delta', f"{cl['delta']:+d}"),
            ('Count', str(cl['count'])),
            ('POC', f"{cl['poc']:.3f}"),
            ('Cluster #', str(num)),
            ('ID', str(cl['id'])),
        ]

        for i, (label, value) in enumerate(fields):
            tk.Label(pop, text=label, font=('Consolas', 10),
                     bg='#2a2a2a', fg='#888', anchor='e', padx=8
                     ).grid(row=i, column=0, sticky='e', pady=1)
            fg = '#ccc'
            if label == 'Delta':
                fg = '#44ff44' if cl['delta'] > 0 else '#ff4444'
            tk.Label(pop, text=value, font=('Consolas', 11, 'bold'),
                     bg='#2a2a2a', fg=fg, anchor='w', padx=8
                     ).grid(row=i, column=1, sticky='w', pady=1)

        # Zonas que este cluster invalida
        zones = self.analyzer.get_all_zones()
        invalidates = [z for z in zones if z['invalidated_by'] == idx]
        has_zone = [z for z in zones if z['idx'] == idx]

        row_offset = len(fields)

        if has_zone or invalidates:
            tk.Frame(pop, bg='#444', height=1).grid(row=row_offset, column=0,
                     columnspan=2, sticky='ew', pady=4)
            row_offset += 1

        if has_zone:
            tk.Label(pop, text="ZONA DESTE CLUSTER:", font=('Consolas', 8, 'bold'),
                     bg='#2a2a2a', fg='#88aaff').grid(row=row_offset, column=0,
                     columnspan=2, sticky='w', padx=8)
            row_offset += 1
            for z in has_zone:
                status = "ATIVO" if z['active'] else "INVALIDADO"
                sc = '#44ff44' if z['active'] else '#ff4444'
                tk.Label(pop, text=f"{z['type']} [{status}]",
                         font=('Consolas', 9), bg='#2a2a2a', fg=sc
                         ).grid(row=row_offset, column=0, columnspan=2, sticky='w', padx=12)
                row_offset += 1
                if not z['active']:
                    tk.Label(pop, text=z['reason'], font=('Consolas', 7),
                             bg='#2a2a2a', fg='#888'
                             ).grid(row=row_offset, column=0, columnspan=2, sticky='w', padx=16)
                    row_offset += 1

        if invalidates:
            tk.Label(pop, text="ZONAS QUE ESTE CLUSTER INVALIDA:",
                     font=('Consolas', 8, 'bold'), bg='#2a2a2a', fg='#ff8844'
                     ).grid(row=row_offset, column=0, columnspan=2, sticky='w', padx=8)
            row_offset += 1
            for z in invalidates:
                tk.Label(pop, text=f"{z['type']} #{z['idx']} ({z['low']:.3f}-{z['high']:.3f})",
                         font=('Consolas', 9), bg='#2a2a2a', fg='#ff8844'
                         ).grid(row=row_offset, column=0, columnspan=2, sticky='w', padx=12)
                row_offset += 1

    def _on_sim_toggle(self):
        if self.sim_mode.get():
            self._refresh_sim_strategies()
            self.lbl_sim_status.config(text="Clique num cluster", fg='#ff8800')
            self.sim_result = None
        else:
            self.lbl_sim_status.config(text="Desativado", fg='#555')
            self.sim_result = None
            self._draw()

    def _refresh_sim_strategies(self):
        path = os.path.join(os.path.dirname(__file__), "strategies.json")
        strats = []
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                strats = json.load(f)
        names = [s['name'] for s in strats if s.get('enabled', True)]
        self.sim_strat_combo['values'] = names
        if names:
            self.sim_strat_combo.set(names[0])
        self._sim_strategies = strats

    def _get_sim_strategy(self):
        name = self.sim_strat_var.get()
        for s in getattr(self, '_sim_strategies', []):
            if s['name'] == name:
                return s
        return None

    def _run_simulation(self, cluster_idx):
        """Executa simulacao no cluster clicado."""
        strat = self._get_sim_strategy()
        if not strat:
            self.sim_result = {'ok': False, 'msg': "Nenhuma estrategia selecionada"}
            self.lbl_sim_status.config(text="Sem estrategia!", fg='#ff4444')
            return

        n = len(self.clusters)
        if cluster_idx < 0 or cluster_idx >= n:
            return

        # Se "Ignorar clusters futuros" ativo: usar analyzer com clusters ate o clicado
        _cut_active = self.sim_cut_future.get()
        _orig_analyzer = self.analyzer
        _orig_clusters = self.clusters
        _orig_ci = cluster_idx
        if _cut_active:
            lb = int(self.excess_lb_var.get()) if self.excess_lb_var.get().isdigit() else 3
            cut_clusters = self.clusters[:cluster_idx + 1]
            self.analyzer = ClusterAnalyzer(cut_clusters, excess_lookback=lb)
            self.clusters = cut_clusters
            n = len(self.clusters)
            cluster_idx = n - 1

        errors = []
        direction = strat.get('direction', 'BUY')

        # === VERIFICAR CONDICOES ===
        for ci, cond in enumerate(strat.get('conditions', [])):
            ctype = cond.get('type', '')
            cn = cond.get('cluster_num', 0)
            target_idx = cluster_idx - cn  # C0 = cluster clicado, C1 = anterior, etc

            if target_idx < 0 or target_idx >= n:
                errors.append(f"Cond #{ci+1}: Cluster C{cn} fora do range")
                continue

            cl = self.clusters[target_idx]
            vol = cl['ask_vol'] + cl['bid_vol']

            if ctype == "Cluster Direcao":
                expected = "COMPRA" if cl['delta'] > 0 else "VENDA"
                # Para BUY esperamos compra no C0 geralmente
                # Nao tem como saber o esperado sem mais info, pula

            elif ctype in ("Excesso Compra (EC)", "Excesso Venda (EV)",
                           "Ausencia Compra (AC)", "Ausencia Venda (AV)"):
                sigla = ctype.split('(')[1].rstrip(')')
                req_pct = cond.get('min_pct', 0)
                found = any(ea_idx == target_idx and ea_type == sigla
                           and (req_pct == 0 or round(abs(ea_pct)) >= req_pct)
                           for ea_idx, ea_type, ea_pct in self.analyzer.exc_aus)
                if not found:
                    pct_txt = f" com >={req_pct}%" if req_pct > 0 else ""
                    errors.append(f"Cond #{ci+1}: C{cn} nao tem {sigla}{pct_txt}")

            elif ctype in ("Progressao Compra (PC)", "Regressao Compra (RC)",
                           "Progressao Venda (PV)", "Regressao Venda (RV)"):
                sigla = ctype.split('(')[1].rstrip(')')
                found = any(pr_idx == target_idx and pr_type == sigla
                           for pr_idx, pr_type in self.analyzer.progressions)
                if not found:
                    errors.append(f"Cond #{ci+1}: C{cn} nao tem {sigla}")

            elif ctype == "EX.SAI Topo":
                found = any(ex_idx == target_idx for ex_idx, _ in self.analyzer.excess_top)
                if not found:
                    errors.append(f"Cond #{ci+1}: C{cn} nao tem EX.SAI Topo")

            elif ctype == "EX.SAI Fundo":
                found = any(ex_idx == target_idx for ex_idx, _ in self.analyzer.excess_bottom)
                if not found:
                    errors.append(f"Cond #{ci+1}: C{cn} nao tem EX.SAI Fundo")

            elif ctype == "POC Cross UP":
                poc_ref = cond.get('poc_ref_cluster', -1)
                if poc_ref == -1:
                    # Padrao: cruzou POC do cluster anterior
                    found = any(pc_idx == target_idx and pc_dir == 'UP'
                               for pc_idx, pc_dir, _ in self.analyzer.poc_crossings)
                else:
                    # Cruzou POC: POC do cluster atual > POC do cluster referencia
                    ref_idx = cluster_idx - poc_ref
                    if 0 <= ref_idx < n:
                        ref_poc = self.clusters[ref_idx]['poc']
                        cl_poc = self.clusters[target_idx]['poc']
                        found = cl_poc > ref_poc
                    else:
                        found = False
                if not found:
                    if poc_ref != -1 and 0 <= (cluster_idx - poc_ref) < n:
                        ri = cluster_idx - poc_ref
                        rp = self.clusters[ri]['poc']
                        ct = self.clusters[target_idx]
                        errors.append(f"C{cn}(#{self.clusters[target_idx]['id']}) "
                                     f"POC={ct['poc']:.3f} vs "
                                     f"POC C{poc_ref}(#{self.clusters[ri]['id']})={rp:.3f}")
                    else:
                        errors.append(f"Cond #{ci+1}: C{cn} nao cruzou POC {'do anterior' if poc_ref == -1 else f'do C{poc_ref}'} UP")

            elif ctype == "POC Cross DOWN":
                poc_ref = cond.get('poc_ref_cluster', -1)
                if poc_ref == -1:
                    found = any(pc_idx == target_idx and pc_dir == 'DOWN'
                               for pc_idx, pc_dir, _ in self.analyzer.poc_crossings)
                else:
                    # Cruzou POC: POC do cluster atual < POC do cluster referencia
                    ref_idx = cluster_idx - poc_ref
                    if 0 <= ref_idx < n:
                        ref_poc = self.clusters[ref_idx]['poc']
                        cl_poc = self.clusters[target_idx]['poc']
                        found = cl_poc < ref_poc
                    else:
                        found = False
                if not found:
                    errors.append(f"Cond #{ci+1}: C{cn} nao cruzou POC {'do anterior' if poc_ref == -1 else f'do C{poc_ref}'} DOWN")

            elif ctype == "Delta >":
                val = cond.get('value', 0)
                if cl['delta'] <= val:
                    errors.append(f"Cond #{ci+1}: C{cn} delta {cl['delta']} nao > {val}")

            elif ctype == "Delta <":
                val = cond.get('value', 0)
                if cl['delta'] >= val:
                    errors.append(f"Cond #{ci+1}: C{cn} delta {cl['delta']} nao < {val}")

            elif ctype == "Volume >":
                val = cond.get('value', 0)
                if vol <= val:
                    errors.append(f"Cond #{ci+1}: C{cn} vol {vol} nao > {val}")

            elif ctype == "Volume <":
                val = cond.get('value', 0)
                if vol >= val:
                    errors.append(f"Cond #{ci+1}: C{cn} vol {vol} nao < {val}")

        # === CALCULAR TP e SL ===
        cl0 = self.clusters[cluster_idx]
        entry_price = self._calc_entry_price(strat, cluster_idx)
        if entry_price is None:
            entry_price = cl0['close']

        # Calcular TODOS os TPs
        all_tp_prices = []  # [(preco, label)]
        tp_price = None
        tp_conditions = strat.get('tp_conditions', [])
        if not tp_conditions and strat.get('tp_type'):
            tp_conditions = [{'type': strat['tp_type'], 'value': int(strat.get('tp_value', 0))}]
        for tpc in tp_conditions:
            p = self._calc_tp_from_condition(tpc, cluster_idx, direction, entry_price)
            if p is not None:
                all_tp_prices.append((p, tpc.get('type', '')))
                if tp_price is None:
                    tp_price = p
                else:
                    if direction == "BUY":
                        tp_price = min(tp_price, p)
                    else:
                        tp_price = max(tp_price, p)
        # Calcular SL (multi-condição, para SELL o mais proximo = maior, para BUY = menor)
        sl_price = None
        if strat.get('sl_enabled', True):
            sl_conditions = strat.get('sl_conditions', [])
            if not sl_conditions and strat.get('sl_type'):
                sl_conditions = [{'type': strat['sl_type'], 'value': int(strat.get('sl_value', 0))}]
            for slc in sl_conditions:
                # Reutilizar _calc_tp_from_condition mas inverter direção para SL
                p = self._calc_tp_from_condition(slc, cluster_idx, direction, entry_price)
                if p is not None:
                    # Para SL: inverter pips/passos (subtrair em vez de somar)
                    if slc.get('type') in ('Pips fixos', 'Passos'):
                        # _calc_tp_from_condition ja calcula na direcao do TP
                        # Para SL precisamos inverter
                        diff = abs(p - entry_price)
                        if direction == "BUY":
                            p = entry_price - diff
                        else:
                            p = entry_price + diff
                    if sl_price is None:
                        sl_price = p
                    else:
                        if direction == "BUY":
                            sl_price = max(sl_price, p)  # SL mais proximo = maior
                        else:
                            sl_price = min(sl_price, p)  # SL mais proximo = menor

        # === VALIDAR DIRECAO DO TP e SL ===
        # errors agora sao tuplas: (msg_tecnica, msg_simples, tipo)
        # tipo: 'tp_dir', 'sl_dir', 'cond', 'zona'
        if tp_price is not None:
            if direction == "BUY" and tp_price < entry_price:
                errors.append((
                    f"TP {tp_price:.3f} abaixo da entrada {entry_price:.3f}",
                    f"Voce quer COMPRAR mas o alvo de lucro esta abaixo do preco de entrada. "
                    f"Para compra, o TP precisa estar ACIMA da entrada.",
                    'tp_dir'))
            elif direction == "SELL" and tp_price > entry_price:
                errors.append((
                    f"TP {tp_price:.3f} acima da entrada {entry_price:.3f}",
                    f"Voce quer VENDER mas o alvo de lucro esta acima do preco de entrada. "
                    f"Para venda, o TP precisa estar ABAIXO da entrada.",
                    'tp_dir'))

        if sl_price is not None:
            if direction == "BUY" and sl_price > entry_price:
                errors.append((
                    f"SL {sl_price:.3f} acima da entrada {entry_price:.3f}",
                    f"O stop loss esta acima da entrada. Para compra, o SL precisa estar ABAIXO.",
                    'sl_dir'))
            elif direction == "SELL" and sl_price < entry_price:
                errors.append((
                    f"SL {sl_price:.3f} abaixo da entrada {entry_price:.3f}",
                    f"O stop loss esta abaixo da entrada. Para venda, o SL precisa estar ACIMA.",
                    'sl_dir'))

        # === VERIFICAR CONDICOES DE ABERTURA (zonas de perigo) ===
        import re
        block_clusters = set()
        if tp_price is not None:
            for oc in strat.get('order_conditions', []):
                zone = self._get_danger_zone(oc.get('type', ''), cluster_idx,
                                             min_pct=oc.get('min_pct', 0))
                if zone:
                    z_low, z_high, z_name = zone
                    if tp_price >= z_low and tp_price <= z_high:
                        errors.append((
                            f"TP {tp_price:.3f} dentro da zona {z_name} ({z_low:.3f}-{z_high:.3f})",
                            f"O alvo de lucro ({tp_price:.3f}) cai dentro de uma regiao perigosa: "
                            f"{oc.get('type', '')}. Essa regiao vai de {z_low:.3f} ate {z_high:.3f}. "
                            f"O TP precisa estar FORA dessa regiao (acima ou abaixo).",
                            'zona'))
                        m = re.search(r'#(\d+)', z_name)
                        if m:
                            block_clusters.add(int(m.group(1)))

        # === RESULTADO ===
        # Normalizar erros: strings antigas → tuplas
        norm_errors = []
        for e in errors:
            if isinstance(e, tuple):
                norm_errors.append(e)
            else:
                # Gerar explicacao simples automatica
                simple = e
                if 'nao tem' in e:
                    simple = f"A condicao da estrategia exige um sinal que nao existe neste cluster. {e}"
                elif 'nao cruzou POC' in e:
                    simple = f"A POC nao cruzou na direcao esperada. {e}"
                elif 'delta' in e and 'nao' in e:
                    simple = f"O delta do cluster nao atende o valor minimo/maximo exigido. {e}"
                elif 'vol' in e and 'nao' in e:
                    simple = f"O volume do cluster nao atende o valor exigido. {e}"
                elif 'fora do range' in e:
                    simple = f"O cluster referenciado nao existe no grafico. {e}"
                norm_errors.append((e, simple, 'cond'))
        errors = norm_errors

        if errors:
            self.sim_result = {
                'ok': False, 'msg': "\n".join(e[0] for e in errors),
                'cluster_idx': _orig_ci,
                'block_clusters': block_clusters,
            }
            self.lbl_sim_status.config(
                text=f"BLOQUEADO ({len(errors)} erros)", fg='#ff4444')
            self._show_block_popup(errors, cluster_idx, block_clusters, entry_price, tp_price, sl_price, strat)
            self._start_blink_set(block_clusters | {cluster_idx})
        else:
            self.sim_result = {
                'ok': True, 'cluster_idx': _orig_ci,
                'direction': direction, 'entry': entry_price,
                'tp': tp_price, 'sl': sl_price,
                'all_tp': all_tp_prices,
                'strat_name': strat['name'],
                'msg': f"{direction} @ {entry_price:.3f}"
            }
            self.lbl_sim_status.config(
                text=f"{direction} @ {entry_price:.3f}", fg='#44ff44')

        # Restaurar analyzer/clusters originais se cortou
        if _cut_active:
            self.analyzer = _orig_analyzer
            self.clusters = _orig_clusters

    def _calc_tp_from_condition(self, tpc, cluster_idx, direction, entry):
        """Calcula preco TP de uma condicao individual."""
        tp_type = tpc.get('type', '')
        n = len(self.clusters)
        step_val = float(self.price_step_var.get()) if hasattr(self, 'price_step_var') else 0.150

        # Pips fixos
        if tp_type == 'Pips fixos':
            pips = tpc.get('value', 0) * 0.001
            if direction == "BUY":
                return entry + pips
            else:
                return entry - pips

        # Passos
        if tp_type == 'Passos':
            steps = tpc.get('value', 0)
            if direction == "BUY":
                return entry + steps * step_val
            else:
                return entry - steps * step_val

        # Close/High/Low do Cluster N
        if tp_type in ('Close do Cluster N', 'High do Cluster N', 'Low do Cluster N'):
            cn = tpc.get('cluster_num', 0)
            idx = cluster_idx - cn
            if 0 <= idx < n:
                key = {'Close do Cluster N': 'close', 'High do Cluster N': 'high',
                       'Low do Cluster N': 'low'}[tp_type]
                return self.clusters[idx][key]
            return None

        # Tipos que usam referencia (onde no cluster alvo)
        ref = tpc.get('reference', 'POC')
        steps = tpc.get('steps', 0)

        # Encontrar o cluster alvo
        target_cl = None
        if tp_type == 'Proximo Topo':
            top_segs = self.analyzer.get_top_segments()
            if top_segs:
                target_cl = self.clusters[top_segs[-1][0]]
        elif tp_type == 'Proximo Fundo':
            bot_segs = self.analyzer.get_bottom_segments()
            if bot_segs:
                target_cl = self.clusters[bot_segs[-1][0]]
        elif tp_type == 'Ultimo Topo':
            top_segs = self.analyzer.get_top_segments()
            if top_segs:
                target_cl = self.clusters[top_segs[-1][0]]
        elif tp_type == 'Ultimo Fundo':
            bot_segs = self.analyzer.get_bottom_segments()
            if bot_segs:
                target_cl = self.clusters[bot_segs[-1][0]]
        elif tp_type == 'Progressao Compra':
            for pr_idx, pr_type in self.analyzer.progressions:
                if pr_type == 'PC' and pr_idx <= cluster_idx:
                    target_cl = self.clusters[pr_idx]
        elif tp_type == 'Progressao Venda':
            for pr_idx, pr_type in self.analyzer.progressions:
                if pr_type == 'PV' and pr_idx <= cluster_idx:
                    target_cl = self.clusters[pr_idx]
        elif tp_type == 'Regressao Compra':
            for pr_idx, pr_type in self.analyzer.progressions:
                if pr_type == 'RC' and pr_idx <= cluster_idx:
                    target_cl = self.clusters[pr_idx]
        elif tp_type == 'Regressao Venda':
            for pr_idx, pr_type in self.analyzer.progressions:
                if pr_type == 'RV' and pr_idx <= cluster_idx:
                    target_cl = self.clusters[pr_idx]
        elif tp_type == 'EX.SAI Topo':
            for ex_idx, _ in self.analyzer.excess_top:
                if ex_idx <= cluster_idx and ex_idx >= 1:
                    target_cl = self.clusters[ex_idx - 1]  # pico
        elif tp_type == 'EX.SAI Fundo':
            for ex_idx, _ in self.analyzer.excess_bottom:
                if ex_idx <= cluster_idx and ex_idx >= 1:
                    target_cl = self.clusters[ex_idx - 1]  # pico

        if target_cl is None:
            return None

        # Aplicar referencia
        base = target_cl.get('poc', target_cl['close'])
        if ref == 'POC':
            base = target_cl.get('poc', target_cl['close'])
        elif ref == 'Abertura':
            base = target_cl['open']
        elif ref == 'Fechamento':
            base = target_cl['close']
        elif ref == 'POC + N passos':
            base = target_cl.get('poc', target_cl['close']) + steps * step_val
        elif ref == 'POC - N passos':
            base = target_cl.get('poc', target_cl['close']) - steps * step_val
        elif ref == 'Abertura + N passos':
            base = target_cl['open'] + steps * step_val
        elif ref == 'Abertura - N passos':
            base = target_cl['open'] - steps * step_val
        elif ref == 'Fechamento + N passos':
            base = target_cl['close'] + steps * step_val
        elif ref == 'Fechamento - N passos':
            base = target_cl['close'] - steps * step_val

        return base

    def _calc_entry_price(self, strat, cluster_idx):
        """Calcula preco de entrada baseado no tipo escolhido."""
        n = len(self.clusters)
        et = strat.get('entry_type', 'POC do Cluster')
        try:
            cn = int(strat.get('entry_cluster', 0))
        except (ValueError, TypeError):
            cn = 0
        try:
            steps = int(strat.get('entry_steps', 0))
        except (ValueError, TypeError):
            steps = 0

        target_idx = cluster_idx - cn
        if target_idx < 0 or target_idx >= n:
            return None

        cl = self.clusters[target_idx]
        step_val = float(self.price_step_var.get()) if hasattr(self, 'price_step_var') else 0.150

        if et == "POC do Cluster":
            return cl['poc']
        elif et == "Fechamento do Cluster N":
            return cl['close']
        elif et == "Abertura do Cluster N":
            return cl['open']
        elif et == "POC + N passos acima":
            return cl['poc'] + steps * step_val
        elif et == "POC - N passos abaixo":
            return cl['poc'] - steps * step_val
        elif et == "Fechamento + N passos acima":
            return cl['close'] + steps * step_val
        elif et == "Fechamento - N passos abaixo":
            return cl['close'] - steps * step_val
        elif et == "Abertura + N passos acima":
            return cl['open'] + steps * step_val
        elif et == "Abertura - N passos abaixo":
            return cl['open'] - steps * step_val
        return None

    def _calc_price_target(self, tp_type, tp_value, cluster_idx, direction, is_tp=True, entry=None):
        """Calcula preco do TP ou SL baseado no tipo."""
        try:
            val = int(tp_value)
        except (ValueError, TypeError):
            val = 0

        n = len(self.clusters)
        top_segs = self.analyzer.get_top_segments()
        bot_segs = self.analyzer.get_bottom_segments()

        if tp_type == "Proximo Topo" and top_segs:
            return top_segs[-1][2]
        elif tp_type == "Proximo Fundo" and bot_segs:
            return bot_segs[-1][2]
        elif tp_type == "Ultimo Topo" and top_segs:
            return top_segs[-1][2]
        elif tp_type == "Ultimo Fundo" and bot_segs:
            return bot_segs[-1][2]
        elif tp_type == "Close do Cluster N":
            idx = cluster_idx - val
            if 0 <= idx < n:
                return self.clusters[idx]['close']
        elif tp_type == "High do Cluster N":
            idx = cluster_idx - val
            if 0 <= idx < n:
                return self.clusters[idx]['high']
        elif tp_type == "Low do Cluster N":
            idx = cluster_idx - val
            if 0 <= idx < n:
                return self.clusters[idx]['low']
        elif tp_type == "Pips fixos":
            base = entry if entry else self.clusters[cluster_idx]['close']
            pips = val * 0.001  # assumindo tick_size 0.001
            if direction == "BUY":
                return base + pips if is_tp else base - pips
            else:
                return base - pips if is_tp else base + pips
        return None

    def _get_danger_zone(self, oc_type, cluster_idx, min_pct=0):
        """Retorna (low, high, nome) da zona de perigo ou None.
        min_pct: porcentagem minima de excesso para considerar a zona."""
        n = len(self.clusters)

        if oc_type == "Excesso que Sai no Topo":
            for ex_idx, ex_price in self.analyzer.excess_top:
                if ex_idx <= cluster_idx and ex_idx >= 2:
                    cl0 = self.clusters[ex_idx]      # reversao (venda)
                    cl1 = self.clusters[ex_idx - 1]  # pico (compra)
                    cl2 = self.clusters[ex_idx - 2]  # anterior ao pico
                    # Checar porcentagem minima
                    vol1 = cl1['ask_vol'] + cl1['bid_vol']
                    vol2 = cl2['ask_vol'] + cl2['bid_vol']
                    pct = ((vol1 - vol2) / vol2 * 100) if vol2 > 0 else 0
                    if min_pct > 0 and pct < min_pct:
                        continue
                    z_low = min(cl0['low'], cl1['low'])
                    z_high = max(cl0['high'], cl1['high'])
                    pico_poc = cl1['poc']
                    pico_close = cl1['close']
                    invalidado = False
                    for j in range(ex_idx + 1, cluster_idx + 1):
                        cj = self.clusters[j]
                        if cj['delta'] <= 0:
                            continue
                        cond_a = (cj['high'] >= z_low and cj['low'] <= z_high and
                                  cj['poc'] > pico_poc)
                        cond_b = (cj['close'] > pico_close and cj['poc'] > pico_poc)
                        if cond_a or cond_b:
                            invalidado = True
                            break
                    if not invalidado:
                        return (z_low, z_high, f"EX.SAI Topo #{ex_idx} ({pct:.0f}%)")

        elif oc_type == "Excesso que Sai no Fundo":
            for ex_idx, ex_price in self.analyzer.excess_bottom:
                if ex_idx <= cluster_idx and ex_idx >= 2:
                    cl0 = self.clusters[ex_idx]
                    cl1 = self.clusters[ex_idx - 1]
                    cl2 = self.clusters[ex_idx - 2]
                    vol1 = cl1['ask_vol'] + cl1['bid_vol']
                    vol2 = cl2['ask_vol'] + cl2['bid_vol']
                    pct = ((vol1 - vol2) / vol2 * 100) if vol2 > 0 else 0
                    if min_pct > 0 and pct < min_pct:
                        continue
                    z_low = min(cl0['low'], cl1['low'])
                    z_high = max(cl0['high'], cl1['high'])
                    pico_poc = cl1['poc']
                    pico_close = cl1['close']
                    invalidado = False
                    for j in range(ex_idx + 1, cluster_idx + 1):
                        cj = self.clusters[j]
                        if cj['delta'] >= 0:
                            continue
                        cond_a = (cj['high'] >= z_low and cj['low'] <= z_high and
                                  cj['poc'] < pico_poc)
                        cond_b = (cj['close'] < pico_close and cj['poc'] < pico_poc)
                        if cond_a or cond_b:
                            invalidado = True
                            break
                    if not invalidado:
                        return (z_low, z_high, f"EX.SAI Fundo #{ex_idx} ({pct:.0f}%)")

        elif oc_type == "Excesso de Oferta":
            # Excluir picos de EX.SAI
            exsai_picos = set()
            for ex_idx, _ in self.analyzer.excess_top:
                if ex_idx >= 1: exsai_picos.add(ex_idx - 1)
            for ex_idx, _ in self.analyzer.excess_bottom:
                if ex_idx >= 1: exsai_picos.add(ex_idx - 1)
            for ea_idx, ea_type, ea_pct in self.analyzer.exc_aus:
                if ea_type == 'EV' and ea_idx <= cluster_idx and ea_idx not in exsai_picos:
                    if min_pct > 0 and ea_pct < min_pct:
                        continue
                    cl = self.clusters[ea_idx]
                    z_low, z_high = cl['low'], cl['high']
                    invalidado = any(
                        self.clusters[j]['delta'] > 0 and
                        self.clusters[j]['high'] >= z_low and
                        self.clusters[j]['low'] <= z_high
                        for j in range(ea_idx + 1, cluster_idx + 1))
                    if not invalidado:
                        return (z_low, z_high, f"Exc Oferta(EV) #{ea_idx}")

        elif oc_type == "Excesso de Compra":
            exsai_picos = set()
            for ex_idx, _ in self.analyzer.excess_top:
                if ex_idx >= 1: exsai_picos.add(ex_idx - 1)
            for ex_idx, _ in self.analyzer.excess_bottom:
                if ex_idx >= 1: exsai_picos.add(ex_idx - 1)
            for ea_idx, ea_type, ea_pct in self.analyzer.exc_aus:
                if ea_type == 'EC' and ea_idx <= cluster_idx and ea_idx not in exsai_picos:
                    if min_pct > 0 and ea_pct < min_pct:
                        continue
                    cl = self.clusters[ea_idx]
                    z_low, z_high = cl['low'], cl['high']
                    invalidado = any(
                        self.clusters[j]['delta'] < 0 and
                        self.clusters[j]['high'] >= z_low and
                        self.clusters[j]['low'] <= z_high
                        for j in range(ea_idx + 1, cluster_idx + 1))
                    if not invalidado:
                        return (z_low, z_high, f"Exc Compra(EC) #{ea_idx}")

        elif oc_type in ("Ultimo Topo", "Proximo Topo"):
            top_segs = self.analyzer.get_top_segments()
            if top_segs:
                s_idx = top_segs[-1][0]
                cl = self.clusters[s_idx]
                return (cl['low'], cl['high'], f"Ult.Topo #{s_idx}")

        elif oc_type in ("Ultimo Fundo", "Proximo Fundo"):
            bot_segs = self.analyzer.get_bottom_segments()
            if bot_segs:
                s_idx = bot_segs[-1][0]
                cl = self.clusters[s_idx]
                return (cl['low'], cl['high'], f"Ult.Fundo #{s_idx}")

        return None

    # --- Draw ---
    def _draw(self):
        c = self.canvas
        c.delete('all')
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 50 or h < 50:
            return

        end = min(self.view_start + self.view_count, len(self.clusters))
        start = self.view_start
        visible = self.clusters[start:end]
        n = len(visible)
        if n == 0:
            return

        self.lbl_range.config(text=f"Clusters {start+1}-{end} de {len(self.clusters)}")

        price_max = max(cl['high'] for cl in visible)
        price_min = min(cl['low'] for cl in visible)
        price_range = price_max - price_min
        if price_range < 0.001:
            price_range = 1.0

        show_vol = self.show_volume.get()
        margin_top = 30
        margin_bot = 85 if show_vol else 35
        margin_left = 75
        margin_right = 20
        chart_w = w - margin_left - margin_right
        chart_h = h - margin_top - margin_bot

        def price_to_y(price):
            return margin_top + chart_h * (1 - (price - price_min) / price_range)

        def idx_to_x(i):
            return margin_left + (i + 0.5) * chart_w / n

        bar_w = max(2, chart_w / n - 2)
        bw = bar_w * 0.4

        # Grid
        for i in range(9):
            p = price_min + price_range * i / 8
            y = price_to_y(p)
            c.create_line(margin_left, y, w - margin_right, y,
                         fill='#1a1a3e', dash=(2, 4))
            c.create_text(margin_left - 5, y, text=f"{p:.3f}",
                         font=('Consolas', 8), fill='#555', anchor='e')

        # ULTIMO TOPO / ULTIMO FUNDO (apenas o segmento ativo atual)
        top_segs = self.analyzer.get_top_segments()
        bot_segs = self.analyzer.get_bottom_segments()

        if self.show_ult_topo.get() and top_segs:
            seg_start, seg_end, seg_price = top_segs[-1]
            if seg_start < end and seg_end >= start:
                y = price_to_y(seg_price)
                x1 = idx_to_x(max(0, seg_start - start))
                x2 = w - margin_right
                c.create_line(x1, y, x2, y, fill='#ff4444', dash=(6, 3), width=1)
                c.create_text(x1 + 4, y - 8, text=f"ULTIMO TOPO {seg_price:.3f}",
                             font=('Consolas', 7, 'bold'), fill='#ff4444', anchor='w')

        if self.show_ult_fundo.get() and bot_segs:
            seg_start, seg_end, seg_price = bot_segs[-1]
            if seg_start < end and seg_end >= start:
                y = price_to_y(seg_price)
                x1 = idx_to_x(max(0, seg_start - start))
                x2 = w - margin_right
                c.create_line(x1, y, x2, y, fill='#44ff44', dash=(6, 3), width=1)
                c.create_text(x1 + 4, y + 10, text=f"ULTIMO FUNDO {seg_price:.3f}",
                             font=('Consolas', 7, 'bold'), fill='#44ff44', anchor='w')

        self._bar_positions = []

        # --- Zonas de perigo (retangulos) ---
        if self.show_zones.get():
            zones = self.analyzer.get_all_zones()
            self._cached_zones = zones
            for z in zones:
                zi = z['idx']
                if zi < start or zi >= end:
                    # Zona fora da tela mas seta pode estar visivel
                    if not z['active'] and z['invalidated_by'] is not None:
                        inv = z['invalidated_by']
                        if inv >= start and inv < end:
                            # Seta do invalidador visivel, zona fora
                            vi_inv = inv - start
                            x_inv = idx_to_x(vi_inv)
                            y_inv = price_to_y((z['high'] + z['low']) / 2)
                            c.create_text(x_inv, y_inv - 8,
                                         text=f"INV {z['type'][:6]}",
                                         font=('Consolas', 5), fill='#884488')
                    continue

                vi = zi - start
                x_z = idx_to_x(vi)
                y_zt = price_to_y(z['high'])
                y_zb = price_to_y(z['low'])

                if z['active']:
                    # Zona ativa - azul (EX.SAI) ou amarelo (EC/EV)
                    if 'EX.SAI' in z['type']:
                        fill_c = '#1a2a4a'
                        out_c = '#4488ff'
                    else:
                        fill_c = '#2a2a1a'
                        out_c = '#aaaa44'
                    c.create_rectangle(x_z - bw - 5, y_zt, x_z + bw + 5, y_zb,
                                      fill=fill_c, outline=out_c, width=1, dash=(3, 2))
                    c.create_text(x_z, y_zt - 6, text=z['type'],
                                 font=('Consolas', 6), fill=out_c)
                else:
                    # Zona invalidada - ROXO com seta para o cluster que invalidou
                    c.create_rectangle(x_z - bw - 5, y_zt, x_z + bw + 5, y_zb,
                                      fill='#1a0a2a', outline='#8844aa', width=1)
                    c.create_text(x_z, y_zt - 6, text=z['type'],
                                 font=('Consolas', 6), fill='#8844aa')

                    # Seta do cluster invalidado → cluster que invalidou
                    inv = z['invalidated_by']
                    if inv is not None and inv >= start and inv < end:
                        vi_inv = inv - start
                        x_inv = idx_to_x(vi_inv)
                        mid_y = (y_zt + y_zb) / 2
                        # Linha com seta
                        c.create_line(x_z, mid_y, x_inv, mid_y,
                                     fill='#8844aa', width=1, dash=(4, 3),
                                     arrow='last', arrowshape=(8, 10, 4))

        # --- Clusters ---
        for i, cl in enumerate(visible):
            global_idx = start + i
            x = idx_to_x(i)

            y_high = price_to_y(cl['high'])
            y_low = price_to_y(cl['low'])
            y_open = price_to_y(cl['open'])
            y_close = price_to_y(cl['close'])
            y_poc = price_to_y(cl['poc'])
            is_bull = cl['delta'] > 0

            # Blink highlight
            is_blinking = global_idx in self._blink_ids
            if is_blinking and self._blink_visible:
                c.create_rectangle(x - bw - 6, y_high - 3, x + bw + 6, y_low + 3,
                                  fill='', outline='#ff44ff', width=3)

            # Selection
            if self.selected_cluster == global_idx:
                c.create_rectangle(x - bw - 3, margin_top, x + bw + 3,
                                  h - margin_bot, fill='#1a1a3e', outline='#4488ff')

            # Candles
            if self.show_candles.get():
                body_color = '#22aa44' if is_bull else '#cc3333'
                wick_color = '#338844' if is_bull else '#883333'
                c.create_line(x, y_high, x, y_low, fill=wick_color, width=1)
                y_top = min(y_open, y_close)
                y_bot = max(y_open, y_close)
                if y_bot - y_top < 1:
                    y_bot = y_top + 1
                c.create_rectangle(x - bw, y_top, x + bw, y_bot,
                                  fill=body_color, outline=body_color)

            # POC
            if self.show_poc.get():
                c.create_line(x - bw - 2, y_poc, x + bw + 2, y_poc,
                             fill='#ffaa00', width=2)

            self._bar_positions.append((global_idx, x - bw - 3, x + bw + 3))

            # Cluster number (0 = ultimo, 1 = anterior, etc)
            if self.show_cluster_num.get():
                num_from_end = len(self.clusters) - 1 - global_idx
                c.create_text(x, h - margin_bot + 2 if not show_vol else h - margin_bot - 2,
                             text=str(num_from_end), font=('Consolas', 6),
                             fill='#444', anchor='n')

            # Delta
            if self.show_delta.get():
                dv = cl['delta']
                dc = '#55cc77' if dv > 0 else '#cc5555'
                dt = f"{dv:+d}" if abs(dv) < 10000 else f"{dv//1000:+d}K"
                dy = y_high - 14 if dv > 0 else y_low + 14
                c.create_text(x, dy, text=dt, font=('Consolas', 7),
                             fill=dc, angle=90)

            # Swings
            if self.show_swings.get():
                for sw_idx, _ in self.analyzer.swing_highs:
                    if sw_idx == global_idx:
                        c.create_text(x, y_high - 8, text="▼", fill='#ff4444',
                                    font=('Arial', 9, 'bold'))
                for sw_idx, _ in self.analyzer.swing_lows:
                    if sw_idx == global_idx:
                        c.create_text(x, y_low + 10, text="▲", fill='#44ff44',
                                    font=('Arial', 9, 'bold'))

            # Excess sai topo
            if self.show_excess_top.get():
                for ex_idx, ex_price in self.analyzer.excess_top:
                    if ex_idx == global_idx and i > 0:
                        x_prev = idx_to_x(i - 1)
                        x_mid = (x + x_prev) / 2
                        y_ex = price_to_y(ex_price)
                        c.create_text(x_mid, y_ex - 10, text="EX.SAI",
                                     font=('Consolas', 7, 'bold'), fill='#88ccff')
                        c.create_line(x_prev, y_ex - 2, x, y_ex - 2,
                                     fill='#88ccff', width=2, dash=(4, 2))
            # Excess sai fundo
            if self.show_excess_bot.get():
                for ex_idx, ex_price in self.analyzer.excess_bottom:
                    if ex_idx == global_idx and i > 0:
                        x_prev = idx_to_x(i - 1)
                        x_mid = (x + x_prev) / 2
                        y_ex = price_to_y(ex_price)
                        c.create_text(x_mid, y_ex + 12, text="EX.SAI",
                                     font=('Consolas', 7, 'bold'), fill='#88ccff')
                        c.create_line(x_prev, y_ex + 2, x, y_ex + 2,
                                     fill='#88ccff', width=2, dash=(4, 2))

            # EC / AC / EV / AV com porcentagem
            for ea_entry in self.analyzer.exc_aus:
                ea_idx, ea_type, ea_pct = ea_entry
                if ea_idx == global_idx:
                    show = ((ea_type == 'EC' and self.show_ec.get()) or
                            (ea_type == 'AC' and self.show_ac.get()) or
                            (ea_type == 'EV' and self.show_ev.get()) or
                            (ea_type == 'AV' and self.show_av.get()))
                    if show:
                        is_buy = ea_type in ('EC', 'AC')
                        py = y_high - 55 if is_buy else y_low + 55
                        color = '#ffcc00' if ea_type in ('EC', 'EV') else '#666688'
                        pct_txt = f"{ea_pct:+.0f}%" if ea_pct != 0 else ""
                        c.create_text(x, py, text=f"{ea_type} {pct_txt}",
                                     font=('Consolas', 8, 'bold'), fill=color)

            # Progressao / Regressao
            for pr_idx, pr_type in self.analyzer.progressions:
                if pr_idx == global_idx:
                    show = ((pr_type == 'PC' and self.show_pc.get()) or
                            (pr_type == 'RC' and self.show_rc.get()) or
                            (pr_type == 'PV' and self.show_pv.get()) or
                            (pr_type == 'RV' and self.show_rv.get()))
                    if show:
                        is_buy = pr_type in ('PC', 'RC')
                        py = y_high - 38 if is_buy else y_low + 38
                        c.create_text(x, py, text=pr_type,
                                     font=('Consolas', 9, 'bold'),
                                     fill='#ffffff')

            # POC cross
            if self.show_poc_cross.get():
                for pc_idx, pc_dir, _ in self.analyzer.poc_crossings:
                    if pc_idx == global_idx:
                        color = '#00ccff' if pc_dir == 'UP' else '#ff66cc'
                        c.create_oval(x - 3, y_poc - 3, x + 3, y_poc + 3,
                                     fill=color, outline=color)

        # --- Volume bars ---
        if show_vol:
            vol_top = h - margin_bot + 15
            vol_bot = h - 5
            vol_h = vol_bot - vol_top
            if vol_h > 10:
                c.create_line(margin_left, vol_top - 3, w - margin_right,
                             vol_top - 3, fill='#333')
                max_vol = max((cl['ask_vol'] + cl['bid_vol']) for cl in visible)
                if max_vol < 1:
                    max_vol = 1
                for i, cl in enumerate(visible):
                    x = idx_to_x(i)
                    bw_v = bar_w * 0.35
                    ask_vol, bid_vol = cl['ask_vol'], cl['bid_vol']
                    ask_h = vol_h * ask_vol / max_vol
                    bid_h = vol_h * bid_vol / max_vol
                    y_bid_top = vol_bot - bid_h
                    if bid_h > 0.5:
                        c.create_rectangle(x - bw_v, y_bid_top, x + bw_v, vol_bot,
                                          fill='#992222', outline='')
                    y_ask_top = y_bid_top - ask_h
                    if ask_h > 0.5:
                        c.create_rectangle(x - bw_v, y_ask_top, x + bw_v, y_bid_top,
                                          fill='#229944', outline='')
                    fv = ('Consolas', 8)
                    if ask_h > 8:
                        c.create_text(x, y_ask_top + ask_h / 2,
                                    text=str(ask_vol), font=fv, fill='#88dd88', angle=90)
                    if bid_h > 8:
                        c.create_text(x, y_bid_top + bid_h / 2,
                                    text=str(bid_vol), font=fv, fill='#dd8888', angle=90)

        # --- Simulacao: desenhar resultado ---
        sim = self.sim_result
        if sim and sim.get('cluster_idx') is not None:
            ci = sim['cluster_idx']
            vi = ci - start  # indice visual
            if 0 <= vi < n:
                x_sim = idx_to_x(vi)

                if sim.get('ok'):
                    entry = sim['entry']
                    tp = sim.get('tp')
                    sl = sim.get('sl')
                    y_entry = price_to_y(entry)

                    # Linha de entrada (branca)
                    c.create_line(x_sim - 30, y_entry, x_sim + 50, y_entry,
                                 fill='#ffffff', width=2)
                    c.create_text(x_sim + 52, y_entry,
                                 text=f"ENTRY {entry:.3f}",
                                 font=('Consolas', 8, 'bold'), fill='#ffffff', anchor='w')

                    # Todos os TPs (linhas finas amarelas)
                    all_tp = sim.get('all_tp', [])
                    if self.sim_show_all_tp.get() and all_tp:
                        for tp_p, tp_lbl in all_tp:
                            if tp_p is not None and tp_p != tp:
                                y_atp = price_to_y(tp_p)
                                c.create_line(x_sim - 20, y_atp, x_sim + 50, y_atp,
                                             fill='#aaaa44', width=1, dash=(4, 4))
                                c.create_text(x_sim + 52, y_atp,
                                             text=f"{tp_lbl} {tp_p:.3f}",
                                             font=('Consolas', 7), fill='#aaaa44', anchor='w')

                    if tp is not None:
                        y_tp = price_to_y(tp)
                        c.create_rectangle(x_sim - 20, min(y_entry, y_tp),
                                          x_sim + 40, max(y_entry, y_tp),
                                          fill='#114422', outline='', stipple='gray25')
                        c.create_line(x_sim - 30, y_tp, x_sim + 50, y_tp,
                                     fill='#44ff44', width=2, dash=(6, 3))
                        c.create_text(x_sim + 52, y_tp,
                                     text=f"TP {tp:.3f}",
                                     font=('Consolas', 8, 'bold'), fill='#44ff44', anchor='w')

                    if sl is not None:
                        y_sl = price_to_y(sl)
                        # Area sombreada entry→sl
                        c.create_rectangle(x_sim - 20, min(y_entry, y_sl),
                                          x_sim + 40, max(y_entry, y_sl),
                                          fill='#441111', outline='', stipple='gray25')
                        # Linha SL (vermelha)
                        c.create_line(x_sim - 30, y_sl, x_sim + 50, y_sl,
                                     fill='#ff4444', width=2, dash=(6, 3))
                        c.create_text(x_sim + 52, y_sl,
                                     text=f"SL {sl:.3f}",
                                     font=('Consolas', 8, 'bold'), fill='#ff4444', anchor='w')

                    # Label da estrategia
                    c.create_text(x_sim, price_to_y(entry) - 25,
                                 text=f"{sim['direction']} | {sim['strat_name']}",
                                 font=('Consolas', 9, 'bold'), fill='#ffcc00')

                else:
                    # Bloqueado
                    y_mid = price_to_y(self.clusters[ci]['close'])
                    c.create_text(x_sim, y_mid - 25, text="BLOQUEADO",
                                 font=('Consolas', 13, 'bold'), fill='#ff4444')
                    errs = sim.get('msg', '').split('\n')
                    for ei, err in enumerate(errs[:5]):
                        c.create_text(x_sim, y_mid + ei * 16, text=err,
                                     font=('Consolas', 10), fill='#ffffff')

        self._update_info()

    def _update_info(self):
        n = len(self.clusters)
        last = self.clusters[-1]

        trend = self.analyzer.get_trend()
        tc = '#00ff88' if trend == 'ALTA' else ('#ff4444' if trend == 'BAIXA' else '#ffaa00')

        self.lbl_info.config(
            text=f"Total: {n} clusters | Ultimo: #{last['id']} {last['time']} | "
                 f"Close={last['close']:.3f} | Delta={last['delta']:+d}")
        self.lbl_trend.config(text=f"Tendencia: {trend}", fg=tc)

        # Stats no painel esquerdo
        top_segs = self.analyzer.get_top_segments()
        bot_segs = self.analyzer.get_bottom_segments()
        vt = top_segs[-1] if top_segs else None
        vb = bot_segs[-1] if bot_segs else None
        sh_txt = f"Ult. Topo: #{self.clusters[vt[0]]['id']} @ {vt[2]:.3f}" if vt else "Sem topo"
        sl_txt = f"Ult. Fundo: #{self.clusters[vb[0]]['id']} @ {vb[2]:.3f}" if vb else "Sem fundo"

        pr = self.analyzer.progressions
        pc = sum(1 for _, t in pr if t == 'PC')
        rc = sum(1 for _, t in pr if t == 'RC')
        pv = sum(1 for _, t in pr if t == 'PV')
        rv = sum(1 for _, t in pr if t == 'RV')
        ea = self.analyzer.exc_aus
        ec = sum(1 for _, t, *_ in ea if t == 'EC')
        ac = sum(1 for _, t, *_ in ea if t == 'AC')
        ev = sum(1 for _, t, *_ in ea if t == 'EV')
        av = sum(1 for _, t, *_ in ea if t == 'AV')

        stats = (f"Swings: {len(self.analyzer.swing_highs)} topos, "
                 f"{len(self.analyzer.swing_lows)} fundos\n"
                 f"{sh_txt}\n{sl_txt}\n\n"
                 f"POC Cross: {len(self.analyzer.poc_crossings)}\n"
                 f"EX.SAI Topo: {len(self.analyzer.excess_top)}\n"
                 f"EX.SAI Fundo: {len(self.analyzer.excess_bottom)}\n\n"
                 f"Exc Compra: {ec} | Aus: {ac}\n"
                 f"Exc Venda: {ev} | Aus: {av}\n\n"
                 f"Prog Compra: {pc} | Reg: {rc}\n"
                 f"Prog Venda: {pv} | Reg: {rv}")
        self.lbl_stats.config(text=stats)

        # Selected cluster
        if self.selected_cluster is not None and 0 <= self.selected_cluster < n:
            cl = self.clusters[self.selected_cluster]
            num_from_end = n - 1 - self.selected_cluster
            side = "BUY" if cl['delta'] > 0 else "SELL"
            # POC info: cruzamento com POC do anterior
            poc_info = ""
            if self.selected_cluster > 0:
                prev_poc = self.clusters[self.selected_cluster - 1]['poc']
                if cl['open'] <= prev_poc and cl['close'] > prev_poc:
                    poc_info = f" | POC Cross UP (prev POC={prev_poc:.3f})"
                elif cl['open'] >= prev_poc and cl['close'] < prev_poc:
                    poc_info = f" | POC Cross DOWN (prev POC={prev_poc:.3f})"
                else:
                    poc_info = f" | Sem cross (prev POC={prev_poc:.3f})"
            self.lbl_info.config(
                text=f"[#{cl['id']} | C{num_from_end}] {cl['time']} | {side} D={cl['delta']:+d} | "
                     f"O={cl['open']:.3f} C={cl['close']:.3f} H={cl['high']:.3f} "
                     f"L={cl['low']:.3f} | POC={cl['poc']:.3f} | "
                     f"ASK={cl['ask_vol']} BID={cl['bid_vol']} "
                     f"Vol={cl['ask_vol']+cl['bid_vol']} Cnt={cl['count']}"
                     f"{poc_info}")


    def _open_strategy_builder(self):
        if hasattr(self, '_strat_builder_win') and self._strat_builder_win:
            try:
                self._strat_builder_win.win.lift()
                return
            except Exception:
                pass
        sb = StrategyBuilder(self.root, on_save_callback=self._on_strategy_saved)
        self._strat_builder_win = sb
        sb.win.bind('<Destroy>', lambda e: setattr(self, '_strat_builder_win', None))

    def _on_strategy_saved(self):
        """Callback quando estrategia e salva - atualiza simulador."""
        if self.sim_mode.get():
            self._refresh_sim_strategies()


# ============================================================
# STRATEGY BUILDER - Painel de criacao de estrategias
# ============================================================
CONDITION_TYPES = [
    "Cluster Direcao",       # cluster N eh COMPRA ou VENDA
    "Excesso Compra (EC)",   # cluster N tem EC
    "Ausencia Compra (AC)",
    "Excesso Venda (EV)",
    "Ausencia Venda (AV)",
    "Progressao Compra (PC)",
    "Regressao Compra (RC)",
    "Progressao Venda (PV)",
    "Regressao Venda (RV)",
    "EX.SAI Topo",
    "EX.SAI Fundo",
    "POC Cross UP",
    "POC Cross DOWN",
    "Delta >",
    "Delta <",
    "Volume >",
    "Volume <",
    "Preco > Ultimo Topo",
    "Preco < Ultimo Fundo",
]

ORDER_OPEN_COND_BUY = [
    "Excesso que Sai no Topo",     # zona = 2 clusters (pico compra + reversao venda)
    "Excesso de Oferta",           # zona = 1 cluster EC (excesso de compra/oferta)
    "Proximo Topo",                # zona = cluster do proximo topo
    "Ultimo Topo",                 # zona = cluster do ultimo topo
]

ORDER_OPEN_COND_SELL = [
    "Excesso que Sai no Fundo",    # zona = 2 clusters (pico venda + reversao compra)
    "Excesso de Compra",           # zona = 1 cluster EV (excesso de compra/demanda)
    "Proximo Fundo",               # zona = cluster do proximo fundo
    "Ultimo Fundo",                # zona = cluster do ultimo fundo
]

# -----------------------------------------------------------------------------
# Extensao automatica com types da arquitetura modular (app/core/analyzer.py)
# Se app/ estiver disponivel, adiciona ~98 condition types + order conditions.
# -----------------------------------------------------------------------------
if _HAS_APP_ANALYZER and EXTRA_CONDITION_TYPES:
    CONDITION_TYPES.extend(EXTRA_CONDITION_TYPES)
if _HAS_APP_ANALYZER and EXTRA_ORDER_COND_BUY:
    ORDER_OPEN_COND_BUY.extend(EXTRA_ORDER_COND_BUY)
if _HAS_APP_ANALYZER and EXTRA_ORDER_COND_SELL:
    ORDER_OPEN_COND_SELL.extend(EXTRA_ORDER_COND_SELL)

TP_TYPES = [
    "Pips fixos",
    "Proximo Topo",
    "Proximo Fundo",
    "Ultimo Topo",
    "Ultimo Fundo",
    "Progressao Compra",
    "Progressao Venda",
    "Regressao Compra",
    "Regressao Venda",
    "EX.SAI Topo",
    "EX.SAI Fundo",
    "Close do Cluster N",
    "High do Cluster N",
    "Low do Cluster N",
    "Passos",
]

TP_REFERENCES = [
    "POC",
    "Abertura",
    "Fechamento",
    "POC + N passos",
    "POC - N passos",
    "Abertura + N passos",
    "Abertura - N passos",
    "Fechamento + N passos",
    "Fechamento - N passos",
]

SL_TYPES = [
    "Ultimo Topo",
    "Ultimo Fundo",
    "High do Cluster N",
    "Low do Cluster N",
    "Pips fixos",
]


class StrategyBuilder:
    def __init__(self, parent, on_save_callback=None, strategies_path=None):
        self.win = tk.Toplevel(parent)
        self.win.title("Estrategias de Operacao")
        self.win.geometry("1400x750")
        self.win.configure(bg='#0a0a1a')
        self.win.minsize(1100, 550)
        self.on_save_callback = on_save_callback
        self._strategies_path = strategies_path

        self.strategies = []
        self.current_conditions = []
        self.current_order_conditions = []
        self.current_tp_conditions = []
        self.current_sl_conditions = []
        self.editing_idx = None  # None = nova, int = editando existente
        self._load_strategies()
        self._build_ui()

    # ---------- Textos de ajuda das secoes ----------
    _HELP_CONDICOES = (
        "CONDIÇÕES (todas devem ser verdadeiras)\n\n"
        "Lista de condições que o cluster fechado deve satisfazer para\n"
        "que a estratégia dispare. TODAS precisam ser verdadeiras (AND).\n\n"
        "Cada condição tem:\n"
        "• Tipo: EC, AC, EV, AV, PC, PV, RC, RV, EX.SAI, POC Cross,\n"
        "  Cluster Direção, Delta >, Volume >, combinados OR, Nível Grande\n"
        "• C#: qual cluster avaliar (0=atual, 1=anterior, 2=dois atrás...)\n"
        "• Min %: porcentagem mínima de excesso/ausência para disparar\n\n"
        "Exemplo: EC no C#0 com Min% 36 + AV no C#1 com Min% 50\n"
        "→ Dispara quando o cluster atual é Excesso de Compra ≥36%\n"
        "  E o cluster anterior é Ausência de Venda ≥50%"
    )
    _HELP_ORDER_COND = (
        "CONDIÇÕES PARA NÃO ABRIR A ORDEM (Danger Zones)\n\n"
        "Zonas de perigo que BLOQUEIAM a abertura da ordem.\n"
        "O TP E/OU SL não pode cair dentro da zona (OHLC) destes sinais.\n\n"
        "Cada condição tem um campo 'Checa':\n"
        "• TP    → bloqueia se o Take Profit cair na zona\n"
        "• SL    → bloqueia se o Stop Loss cair na zona\n"
        "• Ambos → bloqueia se QUALQUER um cair na zona (mais rigoroso)\n\n"
        "Tipos disponíveis:\n"
        "• Excesso que Sai no Topo/Fundo: zona dos 2 clusters do padrão\n"
        "• Excesso de Compra (EC): zona do cluster com EC ativo\n"
        "• Excesso de Oferta (EV): zona do cluster com EV ativo\n"
        "• Último Topo/Fundo: zona do cluster do topo/fundo atual\n"
        "• Próximo Swing pra Cima/Baixo: zona do swing ativo mais próximo\n\n"
        "Se TP (ou SL, conforme Checa) está DENTRO da zona → ordem NÃO abre.\n"
        "Se está FORA da zona → ordem abre normalmente.\n\n"
        "As zonas são invalidadas automaticamente quando um cluster\n"
        "posterior sobrepõe a zona (ver agentes de invalidação)."
    )
    _HELP_ONDE_ABRIR = (
        "ONDE ABRIR A ORDEM (Preço de Entrada)\n\n"
        "Define em que preço a ordem será aberta.\n\n"
        "Tipos:\n"
        "• POC do Cluster: Point of Control (nível de maior volume)\n"
        "• Fechamento/Abertura do Cluster N: preço de close/open\n"
        "• POC/Fech/Abert + N passos acima/abaixo: offset em passos\n\n"
        "C#: qual cluster usar (0=atual, 1=anterior...)\n"
        "Passos: múltiplos do passo do preço (ex: 3 passos = 3 × 0.150)\n\n"
        "Exemplo: 'POC - N passos abaixo' com C#0 e Passos=3\n"
        "→ Entrada = POC do cluster atual - 3 × 0.150 = POC - 0.450"
    )
    _HELP_TP = (
        "TAKE PROFIT (primeiro que atingir)\n\n"
        "Define o preço-alvo de lucro. Pode ter múltiplas condições.\n"
        "Se houver várias, o TP será o PRIMEIRO preço atingido:\n"
        "• BUY: o menor TP (mais conservador)\n"
        "• SELL: o maior TP (mais conservador)\n\n"
        "Tipos:\n"
        "• Pips fixos: distância em pips da entrada (1 pip = 0.001)\n"
        "• Passos: múltiplos do passo do preço\n"
        "• Close/High/Low do Cluster N: preço direto do cluster\n\n"
        "Exemplo: 'Pips fixos' com valor 1000\n"
        "→ BUY: TP = entrada + 1.000 | SELL: TP = entrada - 1.000"
    )
    _HELP_SL = (
        "STOP LOSS\n\n"
        "Define o preço máximo de perda. Checkbox liga/desliga.\n"
        "Mesma lógica do TP mas na direção oposta.\n\n"
        "Tipos:\n"
        "• Pips fixos: distância em pips da entrada\n"
        "• Passos: múltiplos do passo do preço\n"
        "• Close/High/Low do Cluster N: preço direto do cluster\n\n"
        "Se houver várias condições:\n"
        "• BUY: o maior SL (mais conservador, mais distante)\n"
        "• SELL: o menor SL (mais conservador, mais distante)\n\n"
        "Se desabilitado, a ordem fica aberta até atingir TP\n"
        "ou ser fechada por Close Conditions (emergência)."
    )

    def _show_section_help(self, title, text):
        """Mostra popup de ajuda para uma secao do StrategyBuilder."""
        popup = tk.Toplevel(self.win)
        popup.title(f"Ajuda: {title}")
        popup.configure(bg='#0a0a1a')
        popup.geometry("620x420")
        popup.resizable(True, True)
        popup.transient(self.win)
        popup.grab_set()
        tk.Label(popup, text=f"  {title}", font=('Consolas', 12, 'bold'),
                 bg='#0a0a1a', fg='#ffcc00', anchor='w').pack(fill='x', padx=10, pady=(10, 4))
        txt = tk.Text(popup, bg='#111122', fg='#cccccc', font=('Consolas', 9),
                      wrap='word', relief='flat', padx=10, pady=8)
        txt.pack(fill='both', expand=True, padx=10, pady=(0, 6))
        txt.insert('1.0', text)
        txt.config(state='disabled')
        tk.Button(popup, text="Fechar", command=popup.destroy,
                  bg='#333', fg='#fff', font=('Consolas', 10),
                  relief='flat').pack(pady=(0, 10))

    def _make_section_header(self, parent, title, color, help_text, bg='#0a0a1a'):
        """Cria header de secao com titulo + botao ? de ajuda."""
        hdr = tk.Frame(parent, bg=bg)
        hdr.pack(anchor='w', padx=10)
        tk.Label(hdr, text=title, font=('Consolas', 11, 'bold'),
                 bg=bg, fg=color).pack(side='left')
        tk.Button(hdr, text=" ? ", font=('Consolas', 9, 'bold'),
                  fg='#ffcc00', bg='#1a1a3a', bd=0, padx=4, pady=0,
                  command=lambda: self._show_section_help(title, help_text)
                  ).pack(side='left', padx=6)
        return hdr

    def _build_ui(self):
        bg = '#0a0a1a'
        fg = '#ccc'

        # ===== LEFT: Lista de estrategias =====
        left = tk.Frame(self.win, bg='#0d0d20', width=250)
        left.pack(side='left', fill='y', padx=(5, 0), pady=5)
        left.pack_propagate(False)

        tk.Label(left, text="ESTRATEGIAS", font=('Consolas', 12, 'bold'),
                 bg='#0d0d20', fg='#aaa').pack(fill='x', pady=(8, 4), padx=8)

        # Botoes embaixo (pack ANTES da lista pra garantir espaço)
        bot_left = tk.Frame(left, bg='#0d0d20')
        bot_left.pack(side='bottom', fill='x', padx=8, pady=(0, 6))

        tk.Button(bot_left, text="REGRAS DE INVALIDACAO",
                  command=self._show_invalidation_rules,
                  bg='#2a1a3a', fg='#cc88ff', relief='flat', padx=8, pady=5,
                  font=('Consolas', 9, 'bold')).pack(fill='x', pady=(0, 4))

        btn_frame = tk.Frame(bot_left, bg='#0d0d20')
        btn_frame.pack(fill='x')
        tk.Button(btn_frame, text="+ Nova", command=self._new_strategy,
                  bg='#1a4a1a', fg='#44ff44', relief='flat',
                  font=('Consolas', 10)).pack(side='left', expand=True, fill='x', padx=2)
        tk.Button(btn_frame, text="Deletar", command=self._delete_strategy,
                  bg='#4a1a1a', fg='#ff4444', relief='flat',
                  font=('Consolas', 10)).pack(side='left', expand=True, fill='x', padx=2)

        # Lista scrollable de estrategias (ocupa o restante)
        list_frame = tk.Frame(left, bg='#111133')
        list_frame.pack(fill='both', expand=True, padx=8, pady=4)

        list_canvas = tk.Canvas(list_frame, bg='#111133', highlightthickness=0)
        list_scroll = tk.Scrollbar(list_frame, orient='vertical', command=list_canvas.yview)
        self.strat_list_frame = tk.Frame(list_canvas, bg='#111133')
        self.strat_list_frame.bind('<Configure>',
            lambda e: list_canvas.configure(scrollregion=list_canvas.bbox('all')))
        list_canvas.create_window((0, 0), window=self.strat_list_frame, anchor='nw')
        list_canvas.configure(yscrollcommand=list_scroll.set)
        list_scroll.pack(side='right', fill='y')
        list_canvas.pack(side='left', fill='both', expand=True)

        self._refresh_list()

        # ===== RIGHT: Editor =====
        right = tk.Frame(self.win, bg=bg)
        right.pack(side='left', fill='both', expand=True, padx=5, pady=5)

        # Scrollable frame
        canvas = tk.Canvas(right, bg=bg, highlightthickness=0)
        scrollbar = tk.Scrollbar(right, orient='vertical', command=canvas.yview)
        self.editor_frame = tk.Frame(canvas, bg=bg)
        self.editor_frame.bind('<Configure>',
            lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.create_window((0, 0), window=self.editor_frame, anchor='nw')
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        canvas.bind_all('<MouseWheel>',
            lambda e: canvas.yview_scroll(int(-1*(e.delta/120)), 'units')
                      if canvas.winfo_exists() else None)

        self._build_editor()

    def _build_editor(self):
        f = self.editor_frame
        for w in f.winfo_children():
            w.destroy()

        bg = '#0a0a1a'
        lbl_style = {'font': ('Consolas', 10), 'bg': bg, 'fg': '#888'}
        entry_style = {'font': ('Consolas', 11, 'bold'), 'bg': '#1a1a3e',
                       'fg': '#fff', 'insertbackground': '#fff', 'relief': 'flat'}

        # --- Nome ---
        tk.Label(f, text="NOME DA ESTRATEGIA", **lbl_style).pack(anchor='w', padx=10, pady=(10, 2))
        self.name_var = tk.StringVar(value="Nova Estrategia")
        tk.Entry(f, textvariable=self.name_var, width=40, **entry_style).pack(fill='x', padx=10)

        # --- Direcao ---
        tk.Label(f, text="DIRECAO DA ORDEM", **lbl_style).pack(anchor='w', padx=10, pady=(10, 2))
        self.direction_var = tk.StringVar(value="BUY")
        dir_frame = tk.Frame(f, bg=bg)
        dir_frame.pack(fill='x', padx=10)
        for d, color in [("BUY", '#22aa44'), ("SELL", '#cc3333')]:
            tk.Radiobutton(dir_frame, text=d, variable=self.direction_var, value=d,
                          bg=bg, fg=color, selectcolor='#333',
                          activebackground=bg, font=('Consolas', 11, 'bold'),
                          command=self._on_direction_change
                          ).pack(side='left', padx=10)

        # --- Condicoes ---
        sep = tk.Frame(f, bg='#7a4ab8', height=3)
        sep.pack(fill='x', padx=10, pady=10)

        self._make_section_header(f, "CONDICOES (todas devem ser verdadeiras)",
                                  '#ffaa00', self._HELP_CONDICOES, bg)

        self.conditions_frame = tk.Frame(f, bg=bg)
        self.conditions_frame.pack(fill='x', padx=10, pady=4)
        self._rebuild_conditions_ui()

        tk.Button(f, text="+ Adicionar Condicao", command=self._add_condition,
                  bg='#1a3a5a', fg='#88ccff', relief='flat', padx=10,
                  font=('Consolas', 10)).pack(anchor='w', padx=10, pady=4)

        # --- Condicao Para Abrir a Ordem ---
        sep_oc = tk.Frame(f, bg='#7a4ab8', height=3)
        sep_oc.pack(fill='x', padx=10, pady=10)

        self._make_section_header(f, "CONDICOES PARA NAO ABRIR A ORDEM",
                                  '#ff88ff', self._HELP_ORDER_COND, bg)
        tk.Label(f, text="TP e/ou SL nao podem cair dentro da zona (OHLC) destes sinais:",
                 font=('Consolas', 8), bg=bg, fg='#555'
                 ).pack(anchor='w', padx=10)

        self.order_cond_frame = tk.Frame(f, bg=bg)
        self.order_cond_frame.pack(fill='x', padx=10, pady=4)
        self._rebuild_order_cond_ui()

        tk.Button(f, text="+ Adicionar Condicao de Abertura",
                  command=self._add_order_condition,
                  bg='#3a1a5a', fg='#cc88ff', relief='flat', padx=10,
                  font=('Consolas', 10)).pack(anchor='w', padx=10, pady=4)

        # --- Onde Abrir a Ordem ---
        sep_entry = tk.Frame(f, bg='#7a4ab8', height=3)
        sep_entry.pack(fill='x', padx=10, pady=10)

        self._make_section_header(f, "ONDE ABRIR A ORDEM",
                                  '#ff9944', self._HELP_ONDE_ABRIR, bg)

        entry_frame = tk.Frame(f, bg=bg)
        entry_frame.pack(fill='x', padx=10, pady=4)

        self.entry_type_var = tk.StringVar(value="POC do Cluster")
        entry_types = [
            "POC do Cluster",
            "Fechamento do Cluster N",
            "Abertura do Cluster N",
            "POC + N passos acima",
            "POC - N passos abaixo",
            "Fechamento + N passos acima",
            "Fechamento - N passos abaixo",
            "Abertura + N passos acima",
            "Abertura - N passos abaixo",
            # Usados com a condicao 'Retracao POC PV': entry e o POC da
            # PV referenciada pela condicao (nao do cluster atual)
            "POC da PV (Retracao)",
            "POC da PV + N passos",
            "POC da PV - N passos",
            # Espelho para 'Retracao POC PC'
            "POC da PC (Retracao)",
            "POC da PC + N passos",
            "POC da PC - N passos",
            # Usado com 'Forming Toca Topo' / 'Forming Toca Fundo':
            # entry = preco EXATO da linha tocada (Ultimo Topo/Fundo
            # ou Swing ativo).
            "Preco do Toque",
        ]
        ttk.Combobox(entry_frame, textvariable=self.entry_type_var,
                     values=entry_types, width=30, font=('Consolas', 10),
                     state='readonly').pack(side='left', padx=(0, 8))

        tk.Label(entry_frame, text="C#:", font=('Consolas', 9),
                 bg=bg, fg='#888').pack(side='left')
        self.entry_cluster_var = tk.StringVar(value="0")
        tk.Entry(entry_frame, textvariable=self.entry_cluster_var, width=3,
                 font=('Consolas', 10, 'bold'), bg='#1a1a3e', fg='#fff',
                 insertbackground='#fff', relief='flat', justify='center'
                 ).pack(side='left', padx=4)

        tk.Label(entry_frame, text="Passos:", font=('Consolas', 9),
                 bg=bg, fg='#888').pack(side='left')
        self.entry_steps_var = tk.StringVar(value="0")
        tk.Entry(entry_frame, textvariable=self.entry_steps_var, width=5,
                 font=('Consolas', 10, 'bold'), bg='#1a1a3e', fg='#fff',
                 insertbackground='#fff', relief='flat', justify='center'
                 ).pack(side='left', padx=4)

        tk.Label(f, text="Passos = multiplos do passo do preco (ex: 1 passo = 0.150)",
                 font=('Consolas', 7), bg=bg, fg='#555'
                 ).pack(anchor='w', padx=10)

        # --- Take Profit ---
        sep2 = tk.Frame(f, bg='#7a4ab8', height=3)
        sep2.pack(fill='x', padx=10, pady=10)

        self._make_section_header(f, "TAKE PROFIT (primeiro que atingir)",
                                  '#44ff44', self._HELP_TP, bg)
        tk.Label(f, text="Adicione multiplas condicoes. O TP sera o primeiro preco atingido.",
                 font=('Consolas', 7), bg=bg, fg='#555').pack(anchor='w', padx=10)

        self.tp_cond_frame = tk.Frame(f, bg=bg)
        self.tp_cond_frame.pack(fill='x', padx=10, pady=4)
        self._rebuild_tp_cond_ui()

        tk.Button(f, text="+ Adicionar Take Profit",
                  command=self._add_tp_condition,
                  bg='#1a4a1a', fg='#44ff44', relief='flat', padx=10,
                  font=('Consolas', 10)).pack(anchor='w', padx=10, pady=4)

        # --- Stop Loss ---
        sl_header = tk.Frame(f, bg=bg)
        sl_header.pack(fill='x', padx=10, pady=(10, 0))
        self.sl_enabled_var = tk.BooleanVar(value=True)
        tk.Checkbutton(sl_header, text="STOP LOSS", variable=self.sl_enabled_var,
                       font=('Consolas', 11, 'bold'), bg=bg, fg='#ff4444',
                       selectcolor='#333', activebackground=bg,
                       activeforeground='#ff4444').pack(side='left')
        tk.Button(sl_header, text=" ? ", font=('Consolas', 9, 'bold'),
                  fg='#ffcc00', bg='#1a1a3a', bd=0, padx=4, pady=0,
                  command=lambda: self._show_section_help("STOP LOSS", self._HELP_SL)
                  ).pack(side='left', padx=6)

        self.sl_cond_frame = tk.Frame(f, bg=bg)
        self.sl_cond_frame.pack(fill='x', padx=10, pady=4)
        self._rebuild_sl_cond_ui()

        tk.Button(f, text="+ Adicionar Stop Loss",
                  command=self._add_sl_condition,
                  bg='#4a1a1a', fg='#ff6666', relief='flat', padx=10,
                  font=('Consolas', 10)).pack(anchor='w', padx=10, pady=4)

        # --- Salvar ---
        sep3 = tk.Frame(f, bg='#7a4ab8', height=3)
        sep3.pack(fill='x', padx=10, pady=10)

        btn_row = tk.Frame(f, bg=bg)
        btn_row.pack(fill='x', padx=10, pady=10)

        tk.Button(btn_row, text="SALVAR ESTRATEGIA", command=self._save_strategy,
                  bg='#1a4a1a', fg='#44ff44', relief='flat', padx=20, pady=8,
                  font=('Consolas', 12, 'bold')).pack(side='left', expand=True, fill='x', padx=4)

        tk.Button(btn_row, text="VER LOG", command=self._open_log_viewer,
                  bg='#1a1a4a', fg='#88aaff', relief='flat', padx=20, pady=8,
                  font=('Consolas', 12, 'bold')).pack(side='left', expand=True, fill='x', padx=4)

    def _rebuild_conditions_ui(self):
        for w in self.conditions_frame.winfo_children():
            w.destroy()

        bg = '#0a0a1a'
        for idx, cond in enumerate(self.current_conditions):
            row = tk.Frame(self.conditions_frame, bg='#111133', pady=4, padx=6)
            row.pack(fill='x', pady=2)

            # Numero da condicao
            tk.Label(row, text=f"#{idx+1}", font=('Consolas', 9, 'bold'),
                     bg='#111133', fg='#666').pack(side='left', padx=(0, 6))

            # Tipo da condicao
            type_var = tk.StringVar(value=cond.get('type', CONDITION_TYPES[0]))
            cb = ttk.Combobox(row, textvariable=type_var, values=CONDITION_TYPES,
                             width=22, font=('Consolas', 9), state='readonly')
            cb.pack(side='left', padx=2)
            cb.bind('<<ComboboxSelected>>',
                    lambda e, i=idx, v=type_var: self._update_cond_type(i, v.get()))

            # Cluster N
            tk.Label(row, text="C#", font=('Consolas', 9),
                     bg='#111133', fg='#888').pack(side='left', padx=(8, 2))
            cn_var = tk.StringVar(value=str(cond.get('cluster_num', 0)))
            e = tk.Entry(row, textvariable=cn_var, width=3,
                        font=('Consolas', 10, 'bold'), bg='#1a1a3e', fg='#fff',
                        insertbackground='#fff', relief='flat', justify='center')
            e.pack(side='left', padx=2)
            e.bind('<FocusOut>', lambda ev, i=idx, v=cn_var: self._update_cond_cn(i, v.get()))

            # Valor (para Delta >, Volume >, etc)
            ctype = cond.get('type', '')
            if ctype in ('Delta >', 'Delta <', 'Volume >', 'Volume <'):
                tk.Label(row, text="Val:", font=('Consolas', 9),
                         bg='#111133', fg='#888').pack(side='left', padx=(8, 2))
                val_var = tk.StringVar(value=str(cond.get('value', 0)))
                ev = tk.Entry(row, textvariable=val_var, width=7,
                             font=('Consolas', 10), bg='#1a1a3e', fg='#fff',
                             insertbackground='#fff', relief='flat', justify='center')
                ev.pack(side='left', padx=2)
                ev.bind('<FocusOut>', lambda e, i=idx, v=val_var: self._update_cond_val(i, v.get()))

            # Min % (para EC, AC, EV, AV)
            if ctype in ('Excesso Compra (EC)', 'Ausencia Compra (AC)',
                         'Excesso Venda (EV)', 'Ausencia Venda (AV)'):
                tk.Label(row, text="Min %:", font=('Consolas', 8),
                         bg='#111133', fg='#cc88ff').pack(side='left', padx=(8, 2))
                pct_var = tk.StringVar(value=str(cond.get('min_pct', 0)))
                e_pct = tk.Entry(row, textvariable=pct_var, width=4,
                                 font=('Consolas', 10, 'bold'), bg='#1a1a3e',
                                 fg='#fff', insertbackground='#fff',
                                 relief='flat', justify='center')
                e_pct.pack(side='left', padx=2)
                e_pct.bind('<FocusOut>',
                           lambda e, i=idx, v=pct_var: self._update_cond_min_pct(i, v.get()))
                e_pct.bind('<Return>',
                           lambda e, i=idx, v=pct_var: self._update_cond_min_pct(i, v.get()))
                e_pct.bind('<KeyRelease>',
                           lambda e, i=idx, v=pct_var: self._update_cond_min_pct(i, v.get()))

            # POC ref cluster (para POC Cross UP/DOWN)
            if ctype in ('POC Cross UP', 'POC Cross DOWN'):
                tk.Label(row, text="POC do C#", font=('Consolas', 9),
                         bg='#111133', fg='#88ccff').pack(side='left', padx=(8, 2))
                poc_ref_var = tk.StringVar(value=str(cond.get('poc_ref_cluster', -1)))
                pr = tk.Entry(row, textvariable=poc_ref_var, width=3,
                             font=('Consolas', 10, 'bold'), bg='#1a1a3e', fg='#88ccff',
                             insertbackground='#fff', relief='flat', justify='center')
                pr.pack(side='left', padx=2)
                pr.bind('<FocusOut>', lambda e, i=idx, v=poc_ref_var: self._update_cond_poc_ref(i, v.get()))
                tk.Label(row, text="(-1=anterior)", font=('Consolas', 7),
                         bg='#111133', fg='#555').pack(side='left', padx=2)

            # Botao remover
            tk.Button(row, text="X", command=lambda i=idx: self._remove_condition(i),
                      bg='#4a1a1a', fg='#ff6666', relief='flat',
                      font=('Consolas', 9, 'bold'), padx=4).pack(side='right')

        if not self.current_conditions:
            tk.Label(self.conditions_frame, text="Nenhuma condicao. Clique + para adicionar.",
                     font=('Consolas', 9), bg=bg, fg='#555').pack(pady=8)

    def _add_condition(self):
        self.current_conditions.append({
            'type': CONDITION_TYPES[0],
            'cluster_num': 0,
            'value': 0,
            'min_pct': 0,
            'poc_ref_cluster': -1,
        })
        self._rebuild_conditions_ui()

    def _remove_condition(self, idx):
        if 0 <= idx < len(self.current_conditions):
            self.current_conditions.pop(idx)
            self._rebuild_conditions_ui()

    def _update_cond_type(self, idx, val):
        if 0 <= idx < len(self.current_conditions):
            self.current_conditions[idx]['type'] = val
            self._rebuild_conditions_ui()

    def _update_cond_cn(self, idx, val):
        if 0 <= idx < len(self.current_conditions):
            try:
                self.current_conditions[idx]['cluster_num'] = int(val)
            except ValueError:
                pass

    def _update_cond_val(self, idx, val):
        if 0 <= idx < len(self.current_conditions):
            try:
                self.current_conditions[idx]['value'] = int(val)
            except ValueError:
                pass

    def _update_cond_min_pct(self, idx, val):
        if 0 <= idx < len(self.current_conditions):
            try:
                self.current_conditions[idx]['min_pct'] = int(val)
            except ValueError:
                self.current_conditions[idx]['min_pct'] = 0

    def _update_cond_poc_ref(self, idx, val):
        if 0 <= idx < len(self.current_conditions):
            try:
                self.current_conditions[idx]['poc_ref_cluster'] = int(val)
            except ValueError:
                pass

    def _rebuild_tp_cond_ui(self):
        for w in self.tp_cond_frame.winfo_children():
            w.destroy()
        bg = '#0a0a1a'

        # Tipos que precisam de referencia (onde no cluster)
        needs_ref = {'Proximo Topo', 'Proximo Fundo', 'Ultimo Topo', 'Ultimo Fundo',
                     'Progressao Compra', 'Progressao Venda',
                     'Regressao Compra', 'Regressao Venda',
                     'EX.SAI Topo', 'EX.SAI Fundo'}

        for idx, tp in enumerate(self.current_tp_conditions):
            row = tk.Frame(self.tp_cond_frame, bg='#113311', pady=4, padx=6)
            row.pack(fill='x', pady=2)

            tk.Label(row, text=f"#{idx+1}", font=('Consolas', 9, 'bold'),
                     bg='#113311', fg='#666').pack(side='left', padx=(0, 4))

            # Tipo
            type_var = tk.StringVar(value=tp.get('type', TP_TYPES[0]))
            cb = ttk.Combobox(row, textvariable=type_var, values=TP_TYPES,
                             width=18, font=('Consolas', 9), state='readonly')
            cb.pack(side='left', padx=2)
            cb.bind('<<ComboboxSelected>>',
                    lambda e, i=idx, v=type_var: self._update_tp_type(i, v.get()))

            tp_type = tp.get('type', '')

            if tp_type == 'Pips fixos':
                tk.Label(row, text="Pips:", font=('Consolas', 8),
                         bg='#113311', fg='#888').pack(side='left', padx=(6, 2))
                val_var = tk.StringVar(value=str(tp.get('value', 0)))
                e = tk.Entry(row, textvariable=val_var, width=6,
                            font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                            insertbackground='#fff', relief='flat', justify='center')
                e.pack(side='left', padx=2)
                e.bind('<KeyRelease>', lambda ev, i=idx, v=val_var: self._update_tp_val(i, 'value', v.get()))

            elif tp_type == 'Passos':
                tk.Label(row, text="N:", font=('Consolas', 8),
                         bg='#113311', fg='#888').pack(side='left', padx=(6, 2))
                val_var = tk.StringVar(value=str(tp.get('value', 0)))
                e = tk.Entry(row, textvariable=val_var, width=4,
                            font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                            insertbackground='#fff', relief='flat', justify='center')
                e.pack(side='left', padx=2)
                e.bind('<KeyRelease>', lambda ev, i=idx, v=val_var: self._update_tp_val(i, 'value', v.get()))

            elif tp_type in ('Close do Cluster N', 'High do Cluster N', 'Low do Cluster N'):
                tk.Label(row, text="C#:", font=('Consolas', 8),
                         bg='#113311', fg='#888').pack(side='left', padx=(6, 2))
                cn_var = tk.StringVar(value=str(tp.get('cluster_num', 0)))
                e = tk.Entry(row, textvariable=cn_var, width=3,
                            font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                            insertbackground='#fff', relief='flat', justify='center')
                e.pack(side='left', padx=2)
                e.bind('<KeyRelease>', lambda ev, i=idx, v=cn_var: self._update_tp_val(i, 'cluster_num', v.get()))

            elif tp_type in needs_ref:
                # Referencia: onde no cluster
                ref_var = tk.StringVar(value=tp.get('reference', 'POC'))
                ref_cb = ttk.Combobox(row, textvariable=ref_var, values=TP_REFERENCES,
                                      width=20, font=('Consolas', 8), state='readonly')
                ref_cb.pack(side='left', padx=4)
                ref_cb.bind('<<ComboboxSelected>>',
                            lambda e, i=idx, v=ref_var: self._update_tp_val(i, 'reference', v.get()))

                # Passos (se referencia tem passos)
                ref_val = tp.get('reference', 'POC')
                if 'passos' in ref_val.lower():
                    tk.Label(row, text="N:", font=('Consolas', 8),
                             bg='#113311', fg='#888').pack(side='left', padx=(4, 2))
                    steps_var = tk.StringVar(value=str(tp.get('steps', 0)))
                    e = tk.Entry(row, textvariable=steps_var, width=3,
                                font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                                insertbackground='#fff', relief='flat', justify='center')
                    e.pack(side='left', padx=2)
                    e.bind('<KeyRelease>', lambda ev, i=idx, v=steps_var: self._update_tp_val(i, 'steps', v.get()))

            # Remover
            tk.Button(row, text="X", command=lambda i=idx: self._remove_tp_condition(i),
                      bg='#4a1a1a', fg='#ff6666', relief='flat',
                      font=('Consolas', 9, 'bold'), padx=4).pack(side='right')

        if not self.current_tp_conditions:
            tk.Label(self.tp_cond_frame, text="Nenhum TP. Clique + para adicionar.",
                     font=('Consolas', 9), bg=bg, fg='#555').pack(pady=8)

    def _add_tp_condition(self):
        self.current_tp_conditions.append({
            'type': TP_TYPES[0],
            'value': 0,
            'cluster_num': 0,
            'reference': 'POC',
            'steps': 0,
        })
        self._rebuild_tp_cond_ui()

    def _remove_tp_condition(self, idx):
        if 0 <= idx < len(self.current_tp_conditions):
            self.current_tp_conditions.pop(idx)
            self._rebuild_tp_cond_ui()

    def _update_tp_type(self, idx, val):
        if 0 <= idx < len(self.current_tp_conditions):
            self.current_tp_conditions[idx]['type'] = val
            self._rebuild_tp_cond_ui()

    def _update_tp_val(self, idx, key, val):
        if 0 <= idx < len(self.current_tp_conditions):
            try:
                self.current_tp_conditions[idx][key] = int(val) if key != 'reference' else val
            except (ValueError, TypeError):
                if key != 'reference':
                    self.current_tp_conditions[idx][key] = 0
            # Rebuild se mudou referencia (para mostrar/esconder campo passos)
            if key == 'reference':
                self._rebuild_tp_cond_ui()

    def _rebuild_sl_cond_ui(self):
        for w in self.sl_cond_frame.winfo_children():
            w.destroy()
        bg = '#0a0a1a'
        needs_ref = {'Proximo Topo', 'Proximo Fundo', 'Ultimo Topo', 'Ultimo Fundo',
                     'Progressao Compra', 'Progressao Venda',
                     'Regressao Compra', 'Regressao Venda',
                     'EX.SAI Topo', 'EX.SAI Fundo'}

        for idx, sl in enumerate(self.current_sl_conditions):
            row = tk.Frame(self.sl_cond_frame, bg='#331111', pady=4, padx=6)
            row.pack(fill='x', pady=2)
            tk.Label(row, text=f"#{idx+1}", font=('Consolas', 9, 'bold'),
                     bg='#331111', fg='#666').pack(side='left', padx=(0, 4))
            type_var = tk.StringVar(value=sl.get('type', TP_TYPES[0]))
            cb = ttk.Combobox(row, textvariable=type_var, values=TP_TYPES,
                             width=18, font=('Consolas', 9), state='readonly')
            cb.pack(side='left', padx=2)
            cb.bind('<<ComboboxSelected>>',
                    lambda e, i=idx, v=type_var: self._update_sl_type(i, v.get()))
            sl_type = sl.get('type', '')
            if sl_type == 'Pips fixos':
                tk.Label(row, text="Pips:", font=('Consolas', 8),
                         bg='#331111', fg='#888').pack(side='left', padx=(6, 2))
                val_var = tk.StringVar(value=str(sl.get('value', 0)))
                e = tk.Entry(row, textvariable=val_var, width=6,
                            font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                            insertbackground='#fff', relief='flat', justify='center')
                e.pack(side='left', padx=2)
                e.bind('<KeyRelease>', lambda ev, i=idx, v=val_var: self._update_sl_val(i, 'value', v.get()))
            elif sl_type == 'Passos':
                tk.Label(row, text="N:", font=('Consolas', 8),
                         bg='#331111', fg='#888').pack(side='left', padx=(6, 2))
                val_var = tk.StringVar(value=str(sl.get('value', 0)))
                e = tk.Entry(row, textvariable=val_var, width=4,
                            font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                            insertbackground='#fff', relief='flat', justify='center')
                e.pack(side='left', padx=2)
                e.bind('<KeyRelease>', lambda ev, i=idx, v=val_var: self._update_sl_val(i, 'value', v.get()))
            elif sl_type in ('Close do Cluster N', 'High do Cluster N', 'Low do Cluster N'):
                tk.Label(row, text="C#:", font=('Consolas', 8),
                         bg='#331111', fg='#888').pack(side='left', padx=(6, 2))
                cn_var = tk.StringVar(value=str(sl.get('cluster_num', 0)))
                e = tk.Entry(row, textvariable=cn_var, width=3,
                            font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                            insertbackground='#fff', relief='flat', justify='center')
                e.pack(side='left', padx=2)
                e.bind('<KeyRelease>', lambda ev, i=idx, v=cn_var: self._update_sl_val(i, 'cluster_num', v.get()))
            elif sl_type in needs_ref:
                ref_var = tk.StringVar(value=sl.get('reference', 'POC'))
                ref_cb = ttk.Combobox(row, textvariable=ref_var, values=TP_REFERENCES,
                                      width=20, font=('Consolas', 8), state='readonly')
                ref_cb.pack(side='left', padx=4)
                ref_cb.bind('<<ComboboxSelected>>',
                            lambda e, i=idx, v=ref_var: self._update_sl_val(i, 'reference', v.get()))
                ref_val = sl.get('reference', 'POC')
                if 'passos' in ref_val.lower():
                    tk.Label(row, text="N:", font=('Consolas', 8),
                             bg='#331111', fg='#888').pack(side='left', padx=(4, 2))
                    steps_var = tk.StringVar(value=str(sl.get('steps', 0)))
                    e = tk.Entry(row, textvariable=steps_var, width=3,
                                font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                                insertbackground='#fff', relief='flat', justify='center')
                    e.pack(side='left', padx=2)
                    e.bind('<KeyRelease>', lambda ev, i=idx, v=steps_var: self._update_sl_val(i, 'steps', v.get()))
            tk.Button(row, text="X", command=lambda i=idx: self._remove_sl_condition(i),
                      bg='#4a1a1a', fg='#ff6666', relief='flat',
                      font=('Consolas', 9, 'bold'), padx=4).pack(side='right')
        if not self.current_sl_conditions:
            tk.Label(self.sl_cond_frame, text="Nenhum SL. Clique + para adicionar.",
                     font=('Consolas', 9), bg=bg, fg='#555').pack(pady=8)

    def _add_sl_condition(self):
        self.current_sl_conditions.append({
            'type': TP_TYPES[0], 'value': 0, 'cluster_num': 0,
            'reference': 'POC', 'steps': 0,
        })
        self._rebuild_sl_cond_ui()

    def _remove_sl_condition(self, idx):
        if 0 <= idx < len(self.current_sl_conditions):
            self.current_sl_conditions.pop(idx)
            self._rebuild_sl_cond_ui()

    def _update_sl_type(self, idx, val):
        if 0 <= idx < len(self.current_sl_conditions):
            self.current_sl_conditions[idx]['type'] = val
            self._rebuild_sl_cond_ui()

    def _update_sl_val(self, idx, key, val):
        if 0 <= idx < len(self.current_sl_conditions):
            try:
                self.current_sl_conditions[idx][key] = int(val) if key != 'reference' else val
            except (ValueError, TypeError):
                if key != 'reference':
                    self.current_sl_conditions[idx][key] = 0
            if key == 'reference':
                self._rebuild_sl_cond_ui()

    def _on_direction_change(self):
        """Ao mudar BUY/SELL, limpar condicoes de abertura (lista diferente)."""
        self.current_order_conditions = []
        self._rebuild_order_cond_ui()

    def _rebuild_order_cond_ui(self):
        for w in self.order_cond_frame.winfo_children():
            w.destroy()

        bg = '#0a0a1a'
        for idx, oc in enumerate(self.current_order_conditions):
            row = tk.Frame(self.order_cond_frame, bg='#221133', pady=4, padx=6)
            row.pack(fill='x', pady=2)

            tk.Label(row, text=f"#{idx+1}", font=('Consolas', 9, 'bold'),
                     bg='#221133', fg='#666').pack(side='left', padx=(0, 6))

            cond_list = ORDER_OPEN_COND_BUY if self.direction_var.get() == 'BUY' else ORDER_OPEN_COND_SELL
            type_var = tk.StringVar(value=oc.get('type', cond_list[0]))
            cb = ttk.Combobox(row, textvariable=type_var, values=cond_list,
                             width=28, font=('Consolas', 9), state='readonly')
            cb.pack(side='left', padx=2)
            cb.bind('<<ComboboxSelected>>',
                    lambda e, i=idx, v=type_var: self._update_oc_type(i, v.get()))

            # Campo Min % para excessos
            oc_type = oc.get('type', '')
            has_pct = ('Sai' in oc_type or 'Oferta' in oc_type or 'Compra' in oc_type)
            if has_pct:
                tk.Label(row, text="Min %:", font=('Consolas', 8),
                         bg='#221133', fg='#cc88ff').pack(side='left', padx=(8, 2))
                pct_var = tk.StringVar(value=str(oc.get('min_pct', 0)))
                e_pct = tk.Entry(row, textvariable=pct_var, width=4,
                                 font=('Consolas', 10, 'bold'), bg='#1a1a3e',
                                 fg='#fff', insertbackground='#fff',
                                 relief='flat', justify='center')
                e_pct.pack(side='left', padx=2)
                e_pct.bind('<FocusOut>',
                           lambda e, i=idx, v=pct_var: self._update_oc_pct(i, v.get()))
            else:
                # Topo/Fundo nao tem porcentagem
                zone_txt = "Zona: cluster do topo/fundo"
                tk.Label(row, text=zone_txt, font=('Consolas', 7),
                         bg='#221133', fg='#555').pack(side='left', padx=6)

            # Dropdown "Checa": TP, SL ou Ambos.
            # Default TP (backwards compat: entries antigos sem 'check' = TP).
            tk.Label(row, text="Checa:", font=('Consolas', 8),
                     bg='#221133', fg='#ffcc66').pack(side='left', padx=(10, 2))
            check_var = tk.StringVar(value=oc.get('check', 'TP'))
            check_cb = ttk.Combobox(row, textvariable=check_var,
                                    values=['TP', 'SL', 'Ambos'],
                                    width=6, font=('Consolas', 9),
                                    state='readonly')
            check_cb.pack(side='left', padx=2)
            check_cb.bind('<<ComboboxSelected>>',
                          lambda e, i=idx, v=check_var:
                          self._update_oc_check(i, v.get()))

            tk.Button(row, text="X", command=lambda i=idx: self._remove_order_condition(i),
                      bg='#4a1a1a', fg='#ff6666', relief='flat',
                      font=('Consolas', 9, 'bold'), padx=4).pack(side='right')

        if not self.current_order_conditions:
            tk.Label(self.order_cond_frame,
                     text="Nenhuma. TP e SL podem estar em qualquer regiao.",
                     font=('Consolas', 9), bg=bg, fg='#555').pack(pady=8)

    def _update_oc_pct(self, idx, val):
        if 0 <= idx < len(self.current_order_conditions):
            try:
                self.current_order_conditions[idx]['min_pct'] = int(val)
            except ValueError:
                self.current_order_conditions[idx]['min_pct'] = 0

    def _update_oc_check(self, idx, val):
        """Atualiza o modo Checa (TP / SL / Ambos) da condicao de abertura."""
        if 0 <= idx < len(self.current_order_conditions):
            if val not in ('TP', 'SL', 'Ambos'):
                val = 'TP'
            self.current_order_conditions[idx]['check'] = val

    def _add_order_condition(self):
        cond_list = ORDER_OPEN_COND_BUY if self.direction_var.get() == 'BUY' else ORDER_OPEN_COND_SELL
        self.current_order_conditions.append({
            'type': cond_list[0],
            'min_pct': 0,
            'check': 'TP',
        })
        self._rebuild_order_cond_ui()

    def _remove_order_condition(self, idx):
        if 0 <= idx < len(self.current_order_conditions):
            self.current_order_conditions.pop(idx)
            self._rebuild_order_cond_ui()

    def _update_oc_type(self, idx, val):
        if 0 <= idx < len(self.current_order_conditions):
            self.current_order_conditions[idx]['type'] = val
            self._rebuild_order_cond_ui()

    def _new_strategy(self):
        self.editing_idx = None
        self.current_conditions = []
        self.current_order_conditions = []
        self.name_var.set("Nova Estrategia")
        self.direction_var.set("BUY")
        self.entry_type_var.set("POC do Cluster")
        self.entry_cluster_var.set("0")
        self.entry_steps_var.set("0")
        self.current_tp_conditions = []
        self.current_sl_conditions = []
        self.sl_enabled_var.set(True)
        self._rebuild_conditions_ui()
        self._rebuild_order_cond_ui()
        self._rebuild_tp_cond_ui()
        self._rebuild_sl_cond_ui()
        self._refresh_list()

    def _delete_strategy(self):
        if self.editing_idx is not None and 0 <= self.editing_idx < len(self.strategies):
            from tkinter import messagebox
            if messagebox.askyesno("Deletar", f"Deletar '{self.strategies[self.editing_idx]['name']}'?"):
                self.strategies.pop(self.editing_idx)
                self._save_to_file()
                self._new_strategy()

    def _save_strategy(self):
        from tkinter import messagebox
        strat = {
            'name': self.name_var.get(),
            'direction': self.direction_var.get(),
            'conditions': list(self.current_conditions),
            'order_conditions': list(self.current_order_conditions),
            'entry_type': self.entry_type_var.get(),
            'entry_cluster': self.entry_cluster_var.get(),
            'entry_steps': self.entry_steps_var.get(),
            'tp_conditions': list(self.current_tp_conditions),
            'sl_enabled': self.sl_enabled_var.get(),
            'sl_conditions': list(self.current_sl_conditions),
            'enabled': True,
        }

        if self.editing_idx is not None and 0 <= self.editing_idx < len(self.strategies):
            # Editando existente: perguntar
            strat['enabled'] = self.strategies[self.editing_idx].get('enabled', True)
            if messagebox.askyesno("Salvar", f"Salvar alteracoes em '{strat['name']}'?"):
                self.strategies[self.editing_idx] = strat
        else:
            # Nova estrategia
            self.strategies.append(strat)
            self.editing_idx = len(self.strategies) - 1

        self._save_to_file()
        self._refresh_list()
        if self.on_save_callback:
            self.on_save_callback()
        self.win.destroy()

    def _select_strategy(self, idx):
        if 0 <= idx < len(self.strategies):
            self.editing_idx = idx
            strat = self.strategies[idx]
            self.name_var.set(strat.get('name', ''))
            self.direction_var.set(strat.get('direction', 'BUY'))
            self.current_conditions = [dict(c) for c in strat.get('conditions', [])]
            self.current_order_conditions = [dict(c) for c in strat.get('order_conditions', [])]
            self.entry_type_var.set(strat.get('entry_type', 'POC do Cluster'))
            self.entry_cluster_var.set(strat.get('entry_cluster', '0'))
            self.entry_steps_var.set(strat.get('entry_steps', '0'))
            self.current_tp_conditions = [dict(c) for c in strat.get('tp_conditions', [])]
            # Compatibilidade com formato antigo (tp_type/tp_value)
            if not self.current_tp_conditions and strat.get('tp_type'):
                self.current_tp_conditions = [{'type': strat['tp_type'],
                    'value': int(strat.get('tp_value', 0)), 'cluster_num': 0,
                    'reference': 'POC', 'steps': 0}]
            self.sl_enabled_var.set(strat.get('sl_enabled', True))
            self.current_sl_conditions = [dict(c) for c in strat.get('sl_conditions', [])]
            # Compatibilidade formato antigo
            if not self.current_sl_conditions and strat.get('sl_type'):
                self.current_sl_conditions = [{'type': strat['sl_type'],
                    'value': int(strat.get('sl_value', 0)), 'cluster_num': 0,
                    'reference': 'POC', 'steps': 0}]
            self._rebuild_conditions_ui()
            self._rebuild_order_cond_ui()
            self._rebuild_tp_cond_ui()
            self._rebuild_sl_cond_ui()
            self._refresh_list()

    def _toggle_strategy(self, idx):
        if 0 <= idx < len(self.strategies):
            self.strategies[idx]['enabled'] = not self.strategies[idx].get('enabled', True)
            self._save_to_file()
            self._refresh_list()

    def _refresh_list(self):
        for w in self.strat_list_frame.winfo_children():
            w.destroy()

        for i, s in enumerate(self.strategies):
            enabled = s.get('enabled', True)
            is_selected = (i == self.editing_idx)
            row_bg = '#1a1a4a' if is_selected else '#111133'

            row = tk.Frame(self.strat_list_frame, bg=row_bg, pady=3, padx=4)
            row.pack(fill='x', pady=1)

            # Botao ON/OFF
            on_text = "ON" if enabled else "OFF"
            on_bg = '#1a4a1a' if enabled else '#3a1a1a'
            on_fg = '#44ff44' if enabled else '#ff4444'
            tk.Button(row, text=on_text, command=lambda idx=i: self._toggle_strategy(idx),
                      bg=on_bg, fg=on_fg, relief='flat', width=3,
                      font=('Consolas', 8, 'bold')).pack(side='left', padx=(0, 4))

            # Nome (clicavel)
            name_fg = '#ccc' if enabled else '#666'
            lbl = tk.Label(row, text=s['name'], font=('Consolas', 9),
                          bg=row_bg, fg=name_fg, cursor='hand2', anchor='w')
            lbl.pack(side='left', fill='x', expand=True)
            lbl.bind('<Button-1>', lambda e, idx=i: self._select_strategy(idx))
            lbl.bind('<Enter>', lambda e, t=s['name']: self._show_tooltip(e, t))
            lbl.bind('<Leave>', lambda e: self._hide_tooltip())

            # Direcao
            dir_txt = s.get('direction', 'BUY')
            dir_fg = '#22aa44' if dir_txt == 'BUY' else '#cc3333'
            tk.Label(row, text=dir_txt, font=('Consolas', 8, 'bold'),
                     bg=row_bg, fg=dir_fg).pack(side='right', padx=4)

    def _show_tooltip(self, event, text):
        self._hide_tooltip()
        x = event.widget.winfo_rootx() + 20
        y = event.widget.winfo_rooty() + 20
        self._tooltip = tk.Toplevel(self.win)
        self._tooltip.wm_overrideredirect(True)
        self._tooltip.wm_geometry(f"+{x}+{y}")
        tk.Label(self._tooltip, text=text, font=('Consolas', 10),
                 bg='#222244', fg='#fff', padx=8, pady=4, relief='solid',
                 borderwidth=1).pack()

    def _hide_tooltip(self):
        if hasattr(self, '_tooltip') and self._tooltip:
            self._tooltip.destroy()
            self._tooltip = None

    def _show_invalidation_rules(self):
        popup = tk.Toplevel(self.win)
        popup.title("Regras de Invalidacao")
        popup.geometry("620x420")
        popup.configure(bg='#0a0a1a')

        txt = tk.Text(popup, bg='#0a0a1a', fg='#ccc', font=('Consolas', 10),
                      relief='flat', padx=15, pady=15, wrap='word',
                      highlightthickness=0)
        txt.pack(fill='both', expand=True)

        txt.tag_configure('title', font=('Consolas', 12, 'bold'), foreground='#ffaa00')
        txt.tag_configure('type', font=('Consolas', 10, 'bold'), foreground='#88ccff')
        txt.tag_configure('note', font=('Consolas', 9), foreground='#888')

        txt.insert('end', "Invalidacoes\n", 'title')
        txt.insert('end', "(so afetam regras de abertura, NAO o grafico)\n\n", 'note')

        txt.insert('end', "EC (Excesso de Compra)\n", 'type')
        txt.insert('end', "Cluster de compra com volume maior que o anterior de compra. "
                   "Invalidado quando um cluster de VENDA posterior fecha com sua regiao "
                   "[low,high] sobrepondo a regiao do EC. Apos invalidado, nao bloqueia "
                   "mais TP de SELL.\n\n")

        txt.insert('end', "EV (Excesso de Venda)\n", 'type')
        txt.insert('end', "Cluster de venda com volume maior que o anterior de venda. "
                   "Invalidado quando um cluster de COMPRA posterior fecha com sua regiao "
                   "[low,high] sobrepondo a regiao do EV. Apos invalidado, nao bloqueia "
                   "mais TP de BUY.\n\n")

        txt.insert('end', "EX.SAI Topo\n", 'type')
        txt.insert('end', "Formado por 2 clusters: pico de compra + reversao de venda. "
                   "Invalidado quando um cluster de COMPRA posterior sobrepoe a zona dos "
                   "2 clusters E sua POC cruza ACIMA da POC do cluster pico compra, "
                   "OU se um cluster de compra fechar acima do fechamento do cluster "
                   "pico de compra e com a POC acima da POC do pico. "
                   "Apos invalidado, nao bloqueia mais TP de BUY. "
                   "Um cluster de venda nao surte efeito nessa logica.\n\n")

        txt.insert('end', "EX.SAI Fundo\n", 'type')
        txt.insert('end', "Formado por 2 clusters: pico de venda + reversao de compra. "
                   "Invalidado quando um cluster de VENDA posterior sobrepoe a zona dos "
                   "2 clusters E sua POC cruza ABAIXO da POC do cluster pico venda, "
                   "OU se um cluster de venda fechar abaixo do fechamento do cluster "
                   "pico de venda e com a POC abaixo da POC do pico. "
                   "Apos invalidado, nao bloqueia mais TP de SELL. "
                   "Um cluster de compra nao surte efeito nessa logica.\n\n")

        txt.insert('end', "Sobreposicao\n", 'type')
        txt.insert('end', "cluster posterior tem high >= zona low E low <= zona high "
                   "(ranges se cruzam).\n")

        txt.config(state='disabled')

    def _open_log_viewer(self):
        LogViewer(self.win)

    def _save_to_file(self):
        path = getattr(self, '_strategies_path', None) or \
               os.path.join(os.path.dirname(__file__), "strategies.json")
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(self.strategies, f, indent=2, ensure_ascii=False)

    def _load_strategies(self):
        path = getattr(self, '_strategies_path', None) or \
               os.path.join(os.path.dirname(__file__), "strategies.json")
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                self.strategies = json.load(f)
        else:
            self.strategies = []


# ============================================================
# TRADE LOG - Registro de entradas executadas
# ============================================================
LOG_HEADERS = [
    "data_local", "hora_local", "hora_ativo",
    "estrategia", "direcao", "resultado", "gain_loss",
    "tp_tipo", "tp_valor", "sl_tipo", "sl_valor",
    # Cluster que disparou (C0)
    "c0_num", "c0_time", "c0_delta", "c0_ask_vol", "c0_bid_vol",
    "c0_open", "c0_close", "c0_high", "c0_low", "c0_poc", "c0_count",
    # Cluster anterior (C1)
    "c1_num", "c1_time", "c1_delta", "c1_ask_vol", "c1_bid_vol",
    "c1_open", "c1_close", "c1_high", "c1_low", "c1_poc", "c1_count",
    # Cluster C2
    "c2_num", "c2_time", "c2_delta", "c2_ask_vol", "c2_bid_vol",
    "c2_open", "c2_close", "c2_high", "c2_low", "c2_poc", "c2_count",
    # POC crossings envolvidos
    "poc_cross_dir", "poc_cross_price", "poc_de_cluster",
    # Contexto
    "ultimo_topo", "ultimo_fundo", "tendencia",
    "notas",
]

LOG_FILE = "trade_log.csv"


class TradeLog:
    """Gerencia o log de operacoes em CSV."""

    @staticmethod
    def _path():
        return os.path.join(os.path.dirname(__file__), LOG_FILE)

    @staticmethod
    def log_entry(strategy_name, direction, clusters, extra=None):
        """Registra uma entrada no log CSV.
        clusters: dict com chaves 'c0', 'c1', 'c2' (dicts de cluster data)
        extra: dict com campos adicionais (poc_cross_dir, etc)"""
        path = TradeLog._path()
        file_exists = os.path.exists(path)

        now = datetime.now()
        row = {
            "data_local": now.strftime("%Y-%m-%d"),
            "hora_local": now.strftime("%H:%M:%S"),
            "hora_ativo": clusters.get('c0', {}).get('time', ''),
            "estrategia": strategy_name,
            "direcao": direction,
            "resultado": "ABERTA",
            "gain_loss": "0",
            "tp_tipo": extra.get('tp_tipo', '') if extra else '',
            "tp_valor": extra.get('tp_valor', '') if extra else '',
            "sl_tipo": extra.get('sl_tipo', '') if extra else '',
            "sl_valor": extra.get('sl_valor', '') if extra else '',
        }

        # Clusters envolvidos (C0, C1, C2)
        for prefix in ['c0', 'c1', 'c2']:
            cl = clusters.get(prefix, {})
            for field in ['time', 'delta', 'ask_vol', 'bid_vol', 'open',
                          'close', 'high', 'low', 'poc', 'count']:
                row[f"{prefix}_{field}"] = cl.get(field, '')
            row[f"{prefix}_num"] = cl.get('id', '')

        # POC e contexto
        if extra:
            row["poc_cross_dir"] = extra.get('poc_cross_dir', '')
            row["poc_cross_price"] = extra.get('poc_cross_price', '')
            row["poc_de_cluster"] = extra.get('poc_de_cluster', '')
            row["ultimo_topo"] = extra.get('ultimo_topo', '')
            row["ultimo_fundo"] = extra.get('ultimo_fundo', '')
            row["tendencia"] = extra.get('tendencia', '')
            row["notas"] = extra.get('notas', '')

        with open(path, 'a', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=LOG_HEADERS)
            if not file_exists:
                writer.writeheader()
            writer.writerow(row)

    @staticmethod
    def load_all():
        """Carrega todos os registros do log."""
        path = TradeLog._path()
        if not os.path.exists(path):
            return []
        rows = []
        with open(path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                rows.append(row)
        return rows

    @staticmethod
    def update_result(row_idx, resultado, gain_loss):
        """Atualiza resultado (GAIN/LOSS) de uma entrada."""
        rows = TradeLog.load_all()
        if 0 <= row_idx < len(rows):
            rows[row_idx]['resultado'] = resultado
            rows[row_idx]['gain_loss'] = str(gain_loss)
            path = TradeLog._path()
            with open(path, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=LOG_HEADERS)
                writer.writeheader()
                for r in rows:
                    writer.writerow(r)


class LogViewer:
    """Janela para visualizar o log de operacoes."""

    def __init__(self, parent):
        self.win = tk.Toplevel(parent)
        self.win.title("Log de Operacoes")
        self.win.geometry("1200x500")
        self.win.configure(bg='#0a0a1a')

        self.rows = TradeLog.load_all()
        self._build_ui()

    def _build_ui(self):
        bg = '#0a0a1a'

        # Top bar
        top = tk.Frame(self.win, bg='#0d0d20', pady=6, padx=10)
        top.pack(fill='x')

        tk.Label(top, text=f"LOG DE OPERACOES ({len(self.rows)} entradas)",
                 font=('Consolas', 12, 'bold'), bg='#0d0d20', fg='#aaa'
                 ).pack(side='left')

        tk.Button(top, text="Exportar CSV", command=self._export,
                  bg='#1a3a5a', fg='#88ccff', relief='flat',
                  font=('Consolas', 10)).pack(side='right', padx=4)

        tk.Button(top, text="Atualizar", command=self._refresh,
                  bg='#16213e', fg='white', relief='flat',
                  font=('Consolas', 10)).pack(side='right', padx=4)

        # Treeview com scroll
        tree_frame = tk.Frame(self.win, bg=bg)
        tree_frame.pack(fill='both', expand=True, padx=5, pady=5)

        cols = ("data", "hora", "estrategia", "dir", "resultado", "gain",
                "c0_delta", "c0_vol", "c0_poc", "c1_delta", "c1_vol",
                "poc_cross", "topo", "fundo", "trend")

        self.tree = ttk.Treeview(tree_frame, columns=cols, show='headings',
                                  style='Dark.Treeview')

        headers = {
            "data": "Data", "hora": "Hora", "estrategia": "Estrategia",
            "dir": "Dir", "resultado": "Result", "gain": "G/L",
            "c0_delta": "C0 Delta", "c0_vol": "C0 Vol", "c0_poc": "C0 POC",
            "c1_delta": "C1 Delta", "c1_vol": "C1 Vol",
            "poc_cross": "POC Cross", "topo": "Ult.Topo",
            "fundo": "Ult.Fundo", "trend": "Trend"
        }

        for col in cols:
            self.tree.heading(col, text=headers.get(col, col))
            w = 60 if col in ('dir', 'gain', 'resultado') else 90
            self.tree.column(col, width=w, minwidth=50)

        scroll_y = tk.Scrollbar(tree_frame, orient='vertical', command=self.tree.yview)
        scroll_x = tk.Scrollbar(tree_frame, orient='horizontal', command=self.tree.xview)
        self.tree.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        scroll_y.pack(side='right', fill='y')
        scroll_x.pack(side='bottom', fill='x')
        self.tree.pack(fill='both', expand=True)

        # Clique para ver detalhes
        self.tree.bind('<Double-1>', self._on_double_click)

        # Detalhes embaixo
        self.detail_frame = tk.Frame(self.win, bg='#0d0d20', pady=6, padx=10)
        self.detail_frame.pack(fill='x')
        self.lbl_detail = tk.Label(self.detail_frame, text="Clique duplo para ver detalhes",
                                    font=('Consolas', 9), bg='#0d0d20', fg='#888',
                                    anchor='w', justify='left')
        self.lbl_detail.pack(fill='x')

        self._populate()

    def _populate(self):
        for item in self.tree.get_children():
            self.tree.delete(item)

        for r in self.rows:
            c0v = r.get('c0_ask_vol', '0')
            c1v = r.get('c1_ask_vol', '0')
            try:
                c0_vol = int(c0v) + int(r.get('c0_bid_vol', '0'))
                c1_vol = int(c1v) + int(r.get('c1_bid_vol', '0'))
            except ValueError:
                c0_vol = c1_vol = 0

            poc_txt = ""
            if r.get('poc_cross_dir'):
                poc_txt = f"{r['poc_cross_dir']} @{r.get('poc_cross_price', '')}"

            self.tree.insert('', 'end', values=(
                r.get('data_local', ''),
                r.get('hora_local', ''),
                r.get('estrategia', ''),
                r.get('direcao', ''),
                r.get('resultado', ''),
                r.get('gain_loss', ''),
                r.get('c0_delta', ''),
                str(c0_vol),
                r.get('c0_poc', ''),
                r.get('c1_delta', ''),
                str(c1_vol),
                poc_txt,
                r.get('ultimo_topo', ''),
                r.get('ultimo_fundo', ''),
                r.get('tendencia', ''),
            ))

    def _on_double_click(self, event):
        sel = self.tree.selection()
        if not sel:
            return
        idx = self.tree.index(sel[0])
        if 0 <= idx < len(self.rows):
            r = self.rows[idx]
            detail = (
                f"Estrategia: {r.get('estrategia', '')} | {r.get('direcao', '')} | "
                f"Resultado: {r.get('resultado', '')} | G/L: {r.get('gain_loss', '')}\n"
                f"Data: {r.get('data_local', '')} {r.get('hora_local', '')} | "
                f"Hora ativo: {r.get('hora_ativo', '')}\n"
                f"TP: {r.get('tp_tipo', '')} = {r.get('tp_valor', '')} | "
                f"SL: {r.get('sl_tipo', '')} = {r.get('sl_valor', '')}\n"
                f"---\n"
                f"C0 #{r.get('c0_num', '')}: D={r.get('c0_delta', '')} "
                f"A={r.get('c0_ask_vol', '')} B={r.get('c0_bid_vol', '')} "
                f"O={r.get('c0_open', '')} C={r.get('c0_close', '')} "
                f"H={r.get('c0_high', '')} L={r.get('c0_low', '')} "
                f"POC={r.get('c0_poc', '')} Cnt={r.get('c0_count', '')}\n"
                f"C1 #{r.get('c1_num', '')}: D={r.get('c1_delta', '')} "
                f"A={r.get('c1_ask_vol', '')} B={r.get('c1_bid_vol', '')} "
                f"O={r.get('c1_open', '')} C={r.get('c1_close', '')} "
                f"H={r.get('c1_high', '')} L={r.get('c1_low', '')} "
                f"POC={r.get('c1_poc', '')} Cnt={r.get('c1_count', '')}\n"
                f"C2 #{r.get('c2_num', '')}: D={r.get('c2_delta', '')} "
                f"A={r.get('c2_ask_vol', '')} B={r.get('c2_bid_vol', '')} "
                f"O={r.get('c2_open', '')} C={r.get('c2_close', '')} "
                f"H={r.get('c2_high', '')} L={r.get('c2_low', '')} "
                f"POC={r.get('c2_poc', '')} Cnt={r.get('c2_count', '')}\n"
                f"POC Cross: {r.get('poc_cross_dir', '')} @{r.get('poc_cross_price', '')} "
                f"(POC do C#{r.get('poc_de_cluster', '')})\n"
                f"Contexto: Topo={r.get('ultimo_topo', '')} Fundo={r.get('ultimo_fundo', '')} "
                f"Trend={r.get('tendencia', '')} | Notas: {r.get('notas', '')}"
            )
            self.lbl_detail.config(text=detail)

    def _refresh(self):
        self.rows = TradeLog.load_all()
        self._populate()
        self.lbl_detail.config(text=f"Atualizado: {len(self.rows)} entradas")

    def _export(self):
        from tkinter import filedialog
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            initialfile=f"trade_log_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        )
        if path:
            import shutil
            src = TradeLog._path()
            if os.path.exists(src):
                shutil.copy2(src, path)
                from tkinter import messagebox
                messagebox.showinfo("Exportado", f"Log exportado para:\n{path}")


# ============================================================
# MAIN
# ============================================================
def main():
    import os
    csv_path = os.path.join(os.path.dirname(__file__), "XAUUSD_DeltaClusters.csv")
    clusters = load_clusters_csv(csv_path)
    print(f"Carregados {len(clusters)} clusters")

    analyzer = ClusterAnalyzer(clusters)
    print(f"Tendencia: {analyzer.get_trend()}")
    sh = analyzer.get_last_swing_high()
    sl = analyzer.get_last_swing_low()
    if sh: print(f"Ultimo topo: cluster #{clusters[sh[0]]['id']} @ {sh[1]:.3f}")
    if sl: print(f"Ultimo fundo: cluster #{clusters[sl[0]]['id']} @ {sl[1]:.3f}")
    print(f"Excess topo: {len(analyzer.excess_top)} | Excess fundo: {len(analyzer.excess_bottom)}")

    root = tk.Tk()
    root.geometry("1400x700")
    root.minsize(900, 500)
    ClusterStrategyUI(root, clusters, analyzer)
    root.mainloop()


if __name__ == "__main__":
    main()
