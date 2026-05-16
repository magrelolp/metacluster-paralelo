# -*- coding: utf-8 -*-
"""
ClusterAnalyzer - Análise de clusters Delta.

Identifica padrões e estruturas em sequências de clusters:
- Swings (topos/fundos de 3 clusters)
- Cruzamentos de POC
- Excesso no topo/fundo (EX.SAI)
- Progressões e regressões (PC/RC/PV/RV)
- Excesso/ausência de volume (EC/AC/EV/AV)
- Progressões/regressões intra-cluster (PCI/RCI/PVI/RVI)

Mantém paridade com cluster_strategy.py mas em estrutura modular.
"""

from dataclasses import dataclass, field
from typing import List, Dict, Tuple, Optional, Any
from enum import Enum


class AnalysisType(Enum):
    """Tipos de análise disponíveis."""
    SWING_HIGH = 'swing_high'
    SWING_LOW = 'swing_low'
    POC_CROSS_UP = 'poc_cross_up'
    POC_CROSS_DOWN = 'poc_cross_down'
    EXCESS_TOP = 'excess_top'
    EXCESS_BOTTOM = 'excess_bottom'
    EC = 'ec'  # Excesso Compra
    AC = 'ac'  # Ausência Compra
    EV = 'ev'  # Excesso Venda
    AV = 'av'  # Ausência Venda
    PC = 'pc'  # Progressão Compra
    RC = 'rc'  # Regressão Compra
    PV = 'pv'  # Progressão Venda
    RV = 'rv'  # Regressão Venda
    PCI = 'pci'  # Progressão Compra Intra
    RCI = 'rci'  # Regressão Compra Intra
    PVI = 'pvi'  # Progressão Venda Intra
    RVI = 'rvi'  # Regressão Venda Intra


@dataclass
class Zone:
    """Zona de perigo (EX.SAI, EC, EV)."""
    type: str
    idx: int
    low: float
    high: float
    active: bool = True
    invalidated_by: Optional[int] = None
    reason: str = ""


def nps(price: float, step: float) -> float:
    """Normalize Price Step - snap price to nearest step grid."""
    if step <= 0:
        return price
    return round(round(price / step) * step, 10)


class ClusterAnalyzer:
    """
    Analisador de clusters.

    Processa sequência de clusters e identifica:
    - Swings (pivot points de 3 clusters)
    - Cruzamentos de POC
    - Padrões de exaustão (EX.SAI Topo/Fundo)
    - Progressões/Regressões de volume
    - Excesso/Ausência de volume
    - Progressões intra-cluster

    REGRA: Todos os cálculos usam CLOSE para consistência.
    """

    def __init__(
        self,
        clusters: List[Dict[str, Any]],
        excess_lookback: int = 3,
        price_step: Optional[float] = None
    ):
        """
        Inicializa o analyzer.

        Args:
            clusters: Lista de dicts com dados dos clusters
            excess_lookback: Quantos clusters de compra/venda antes do pico
            price_step: Passo de preço (opcional, inferido se não fornecido)
        """
        self.clusters = clusters
        self.excess_lookback = excess_lookback
        # price_step opcional: passado pelo caller (Oraculo/Morpheus) pra
        # evitar inferência via levels[1]-levels[0]. level_data pode pular
        # níveis com volume zero — então a inferência pode inflar o ps.
        self.price_step = price_step if (price_step and price_step > 0) else None

        # Resultados da análise
        self.swing_highs: List[Tuple[int, float]] = []
        self.swing_lows: List[Tuple[int, float]] = []
        self.poc_crossings: List[Tuple[int, str, float]] = []
        self.excess_top: List[Tuple[int, float]] = []
        self.excess_bottom: List[Tuple[int, float]] = []
        self.progressions: List[Tuple[int, str]] = []  # (idx, tipo) PC/RC/PV/RV
        self.exc_aus: List[Tuple[int, str, float]] = []  # (idx, tipo, pct)

        # Prog/reg INTRA-cluster pre-computado
        # Key = cluster_idx, value = [(level_idx, type, price), ...]
        self.intra_prog_reg: Dict[int, List[Tuple[int, str, float]]] = {}

        # Executa análise
        self.analyze()

    def analyze(self) -> None:
        """Executa todas as análises."""
        self._find_swings()
        self._find_poc_crossings()
        self._find_excess()
        self._find_progression()
        self._find_exc_aus()
        self._find_intra_prog_reg_all(self.price_step)

    # =========================================================================
    # SWINGS
    # =========================================================================

    def _find_swings(self) -> None:
        """
        Detecta swing highs e swing lows.

        Usa CLOSE (não high/low) para consistência.
        """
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

    def get_last_swing_high(self) -> Optional[Tuple[int, float]]:
        """Retorna o último swing high."""
        return self.swing_highs[-1] if self.swing_highs else None

    def get_last_swing_low(self) -> Optional[Tuple[int, float]]:
        """Retorna o último swing low."""
        return self.swing_lows[-1] if self.swing_lows else None

    # =========================================================================
    # POC CROSSINGS
    # =========================================================================

    def _find_poc_crossings(self) -> None:
        """
        Detecta cruzamentos de POC.

        Compara open/close do cluster atual com POC do cluster anterior.
        """
        self.poc_crossings = []
        for i in range(1, len(self.clusters)):
            prev_poc = self.clusters[i-1]['poc']
            curr = self.clusters[i]

            if curr['open'] <= prev_poc and curr['close'] > prev_poc:
                self.poc_crossings.append((i, 'UP', prev_poc))
            elif curr['open'] >= prev_poc and curr['close'] < prev_poc:
                self.poc_crossings.append((i, 'DOWN', prev_poc))

    # =========================================================================
    # EXCESS (EX.SAI)
    # =========================================================================

    def _find_excess(self) -> None:
        """
        Detecta padrões EX.SAI Topo e Fundo.

        Padrão de 4 clusters:
        - TOPO: compra → compra (pico, vol maior) → venda → venda
        - FUNDO: venda → venda (vale, vol maior) → compra → compra
        """
        self.excess_top = []
        self.excess_bottom = []
        n = len(self.clusters)
        lb = self.excess_lookback

        for i in range(lb + 1, n):
            cl0 = self.clusters[i]
            cl1 = self.clusters[i-1]
            cl2 = self.clusters[i-2]
            vol1 = cl1['ask_vol'] + cl1['bid_vol']
            vol2 = cl2['ask_vol'] + cl2['bid_vol']

            # EXCESSO NO TOPO
            # cl0: venda, cl1: venda, cl2: compra (pico), cl3+: compras
            if (cl0['delta'] < 0 and
                cl1['delta'] > 0 and
                vol1 > vol2 and
                all(self.clusters[i-k]['delta'] > 0 for k in range(2, lb + 2))):
                self.excess_top.append((i, cl1['high']))

            # EXCESSO NO FUNDO
            # cl0: compra, cl1: compra, cl2: venda (vale), cl3+: vendas
            if (cl0['delta'] > 0 and
                cl1['delta'] < 0 and
                vol1 > vol2 and
                all(self.clusters[i-k]['delta'] < 0 for k in range(2, lb + 2))):
                self.excess_bottom.append((i, cl1['low']))

    # =========================================================================
    # PROGRESSÕES E REGRESSÕES
    # =========================================================================

    def _find_progression(self) -> None:
        """
        Detecta progressões e regressões.

        3 clusters da mesma direção onde o meio tem volume maior (prog)
        ou menor (reg) que os vizinhos.
        """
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

    # =========================================================================
    # EXCESSO/AUSÊNCIA DE VOLUME
    # =========================================================================

    def _find_exc_aus(self) -> None:
        """
        Detecta excesso/ausência de volume entre clusters consecutivos.

        EC = excesso compra (vol atual > vol anterior, ambos compra)
        AC = ausência compra (vol atual < vol anterior, ambos compra)
        EV = excesso venda (vol atual > vol anterior, ambos venda)
        AV = ausência venda (vol atual < vol anterior, ambos venda)
        """
        self.exc_aus = []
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

    # =========================================================================
    # PROGRESSÕES INTRA-CLUSTER
    # =========================================================================

    def _find_intra_prog_reg_all(self, price_step: Optional[float] = None) -> None:
        """
        Pré-computa prog/reg intra-cluster para TODOS os clusters.

        Popula self.intra_prog_reg = {cluster_idx: [(lv_idx, type, price)]}

        Custo: O(n_clusters * n_levels_avg) = ~7.5ms por 1500 clusters.
        """
        self.intra_prog_reg = {}
        ps = price_step if (price_step and price_step > 0) else self.price_step

        for idx, cl in enumerate(self.clusters):
            # Não processa forming no eager pass
            if cl is None or cl.get('_forming'):
                continue

            res = self.find_intra_cluster_prog_reg(cl, ps)
            if res:
                self.intra_prog_reg[idx] = res

    def find_intra_cluster_prog_reg(
        self,
        cluster: Optional[Dict[str, Any]],
        price_step: Optional[float] = None
    ) -> List[Tuple[int, str, float]]:
        """
        Detecta progressões/regressões INTRA-cluster usando os níveis.

        Para cada trio de níveis CONSECUTIVOS por preço da MESMA COR:
          - PCI: 3 buys (ASK>BID), meio com volume > prev E > next
          - RCI: 3 buys, meio com volume < prev E < next
          - PVI: 3 sells (BID>ASK), meio com volume > prev E > next
          - RVI: 3 sells, meio com volume < prev E < next

        Retorna lista de tuplas (level_idx, type, price).
        """
        if cluster is None:
            return []

        # Cache check - pula cache pra forming (dict mutável a cada tick)
        is_forming = bool(cluster.get('_forming'))
        if not is_forming:
            cached = cluster.get('_intra_prog_reg')
            if cached is not None:
                return cached

        levels = cluster.get('level_data') or []
        if len(levels) < 3:
            if not is_forming:
                cluster['_intra_prog_reg'] = []
            return []

        ps = price_step if (price_step is not None and price_step > 0) else None
        if ps is None:
            # Fallback: infere price_step da diferença entre dois níveis
            try:
                p0 = levels[0].get('price', levels[0].get('p', 0))
                p1 = levels[1].get('price', levels[1].get('p', 0))
                ps = abs(p1 - p0)
            except Exception:
                ps = 0.150
            if ps <= 0:
                ps = 0.150

        eps = ps * 0.01  # tolerância 1% do passo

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

            # Níveis devem ser CONSECUTIVOS por preço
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

        # Só cacheia pra closed
        if not is_forming:
            cluster['_intra_prog_reg'] = results

        return results

    # =========================================================================
    # ZONAS DE PERIGO
    # =========================================================================

    def get_all_zones(self) -> List[Zone]:
        """
        Retorna todas as zonas de perigo com status de invalidação.

        Cada zona: type, idx, low, high, active, invalidated_by, reason
        """
        zones = []
        n = len(self.clusters)

        # EX.SAI Topo - idx aponta para pico (compra), não reversão
        for ex_idx, ex_price in self.excess_top:
            if ex_idx >= 1:
                cl0 = self.clusters[ex_idx]      # reversão (venda)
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

                    # Condição A: sobreposição + POC acima
                    cond_a = (cj['high'] >= z_low and cj['low'] <= z_high and
                              cj['poc'] > pico_poc)
                    # Condição B: close acima do pico + POC acima
                    cond_b = (cj['close'] > pico_close and cj['poc'] > pico_poc)

                    if cond_a or cond_b:
                        inv_by = j
                        if cond_a:
                            reason = (f"Cluster COMPRA #{j} sobrepõe zona "
                                      f"e POC {cj['poc']:.3f} > pico POC {pico_poc:.3f}")
                        else:
                            reason = (f"Cluster COMPRA #{j} fechou em {cj['close']:.3f} > "
                                      f"pico close {pico_close:.3f} e POC {cj['poc']:.3f} > "
                                      f"pico POC {pico_poc:.3f}")
                        break

                zones.append(Zone(
                    type='EX.SAI Topo',
                    idx=ex_idx - 1,  # pico de compra
                    low=z_low,
                    high=z_high,
                    active=inv_by is None,
                    invalidated_by=inv_by,
                    reason=reason
                ))

        # EX.SAI Fundo - idx aponta para vale (venda), não reversão
        for ex_idx, ex_price in self.excess_bottom:
            if ex_idx >= 1:
                cl0 = self.clusters[ex_idx]      # reversão (compra)
                cl1 = self.clusters[ex_idx - 1]  # vale (venda)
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

                    # Condição A: sobreposição + POC abaixo
                    cond_a = (cj['high'] >= z_low and cj['low'] <= z_high and
                              cj['poc'] < pico_poc)
                    # Condição B: close abaixo do vale + POC abaixo
                    cond_b = (cj['close'] < pico_close and cj['poc'] < pico_poc)

                    if cond_a or cond_b:
                        inv_by = j
                        if cond_a:
                            reason = (f"Cluster VENDA #{j} sobrepõe zona "
                                      f"e POC {cj['poc']:.3f} < vale POC {pico_poc:.3f}")
                        else:
                            reason = (f"Cluster VENDA #{j} fechou em {cj['close']:.3f} < "
                                      f"vale close {pico_close:.3f} e POC {cj['poc']:.3f} < "
                                      f"vale POC {pico_poc:.3f}")
                        break

                zones.append(Zone(
                    type='EX.SAI Fundo',
                    idx=ex_idx - 1,  # vale de venda
                    low=z_low,
                    high=z_high,
                    active=inv_by is None,
                    invalidated_by=inv_by,
                    reason=reason
                ))

        # Clusters que são pico de EX.SAI (excluir de EC/EV)
        exsai_picos = set()
        for ex_idx, _ in self.excess_top:
            if ex_idx >= 1:
                exsai_picos.add(ex_idx - 1)
        for ex_idx, _ in self.excess_bottom:
            if ex_idx >= 1:
                exsai_picos.add(ex_idx - 1)

        # EC (Excesso de Compra)
        for ea_idx, ea_type, ea_pct in self.exc_aus:
            if ea_type == 'EC':
                if ea_idx in exsai_picos:
                    continue

                cl = self.clusters[ea_idx]
                z_low, z_high = cl['low'], cl['high']
                inv_by = None
                reason = ""

                for j in range(ea_idx + 1, n):
                    if (self.clusters[j]['delta'] < 0 and
                        self.clusters[j]['high'] >= z_low and
                        self.clusters[j]['low'] <= z_high):
                        inv_by = j
                        reason = f"Cluster VENDA #{j} sobrepõe zona"
                        break

                zones.append(Zone(
                    type=f'EC ({ea_pct:+.0f}%)',
                    idx=ea_idx,
                    low=z_low,
                    high=z_high,
                    active=inv_by is None,
                    invalidated_by=inv_by,
                    reason=reason
                ))

        # EV (Excesso de Venda)
        for ea_idx, ea_type, ea_pct in self.exc_aus:
            if ea_type == 'EV':
                if ea_idx in exsai_picos:
                    continue

                cl = self.clusters[ea_idx]
                z_low, z_high = cl['low'], cl['high']
                inv_by = None
                reason = ""

                for j in range(ea_idx + 1, n):
                    if (self.clusters[j]['delta'] > 0 and
                        self.clusters[j]['high'] >= z_low and
                        self.clusters[j]['low'] <= z_high):
                        inv_by = j
                        reason = f"Cluster COMPRA #{j} sobrepõe zona"
                        break

                zones.append(Zone(
                    type=f'EV ({ea_pct:+.0f}%)',
                    idx=ea_idx,
                    low=z_low,
                    high=z_high,
                    active=inv_by is None,
                    invalidated_by=inv_by,
                    reason=reason
                ))

        return zones

    # =========================================================================
    # SEGMENTOS DE TOPO/FUNDO
    # =========================================================================

    def get_top_segments(self) -> List[Tuple[int, int, float]]:
        """
        Retorna lista de segmentos de topo: [(start_idx, end_idx, price)]

        Cada segmento começa no cluster com close mais alto e vai até ser rompido.
        Usa CLOSE para consistência.
        """
        n = len(self.clusters)
        if n < 1:
            return []

        segments = []
        top_idx = 0
        top_price = self.clusters[0]['close']

        for i in range(1, n):
            if self.clusters[i]['close'] > top_price:
                # Rompeu: salva segmento anterior, começa novo
                segments.append((top_idx, i - 1, top_price))
                top_idx = i
                top_price = self.clusters[i]['close']

        # Segmento final (ativo, vai até o fim)
        segments.append((top_idx, n - 1, top_price))
        return segments

    def get_bottom_segments(self) -> List[Tuple[int, int, float]]:
        """
        Retorna lista de segmentos de fundo: [(start_idx, end_idx, price)]

        Cada segmento começa no cluster com close mais baixo e vai até ser rompido.
        Usa CLOSE para consistência.
        """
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

    # =========================================================================
    # ESTRUTURA E TENDÊNCIA
    # =========================================================================

    def get_structure(self) -> List[Tuple[str, int, float]]:
        """
        Retorna eventos de estrutura ordenados por índice.

        Cada evento: ('HIGH'|'LOW', idx, price)
        """
        events = []
        for idx, price in self.swing_highs:
            events.append(('HIGH', idx, price))
        for idx, price in self.swing_lows:
            events.append(('LOW', idx, price))
        events.sort(key=lambda x: x[1])
        return events

    def get_trend(self) -> str:
        """
        Determina a tendência baseada nos últimos swings.

        Retorna: 'ALTA', 'BAIXA', 'LATERAL' ou 'INDEFINIDO'
        """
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


def rebuild_clusters(
    raw_clusters: List[Dict[str, Any]],
    delta_crit: int,
    price_step: float
) -> List[Dict[str, Any]]:
    """
    Reagrupa clusters crus com novo delta criterion e price step.

    Merge clusters adjacentes até |delta acumulado| >= delta_crit.
    Re-normaliza preços com novo price_step.

    Args:
        raw_clusters: Clusters originais
        delta_crit: Novo critério de delta para fechamento
        price_step: Novo passo de preço

    Returns:
        Lista de clusters reagrupados
    """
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

    # Cluster aberto (não fechou) - incluir como parcial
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


# =============================================================================
# EXTRA CONDITION TYPES (migrados de Engine_master.py)
# =============================================================================

# Tipos combinados (OU lógico) adicionados ao StrategyBuilder
EXTRA_CONDITION_TYPES = [
    # Combinados por direção (herdados do sistema de promoção EC->PC)
    "EC ou PC",
    "AC ou RC",
    "EV ou PV",
    "AV ou RV",
    # Combinados por TIPO (qualquer direção)
    "EC ou EV",      # qualquer excesso
    "AC ou AV",      # qualquer ausência
    "PC ou PV",      # qualquer progressão
    "RC ou RV",      # qualquer regressão
    # Combinados QUADRUPLOS (qualquer evento de compra ou venda)
    # Sintaxe: AC/RC/EC/PC na ordem - ex "36/0/50/0"
    "AC ou RC ou EC ou PC",
    "AV ou RV ou EV ou PV",
    # Níveis grandes (barrinha horizontal >= min_pct da largura do cluster)
    # vs POC do cluster referência (poc_ref_cluster).
    # cluster_num = cluster onde procurar o nível (C0 = atual, C1 = anterior...)
    # poc_ref_cluster = cluster da POC de referência
    # min_pct = % mínima da largura do cluster (0-100)
    "Nivel Grande Abaixo POC",        # qualquer direção
    "Nivel Grande Acima POC",         # qualquer direção
    "Nivel Grande Compra Abaixo POC", # ASK > BID no nível
    "Nivel Grande Compra Acima POC",
    "Nivel Grande Venda Abaixo POC",  # BID > ASK no nível
    "Nivel Grande Venda Acima POC",
    # Variantes "OU POC": também aceita se o nível grande for a própria POC do cluster
    "Nivel Grande Abaixo OU POC",
    "Nivel Grande Acima OU POC",
    "Nivel Grande Compra Abaixo OU POC",
    "Nivel Grande Compra Acima OU POC",
    "Nivel Grande Venda Abaixo OU POC",
    "Nivel Grande Venda Acima OU POC",
    # Análise nível-a-nível e características do cluster (condições NOVAS)
    # min_pct reutilizado como parâmetro da condição (ver docs em cada tipo)
    "Corpo Grande",          # |close-open| > (min_pct/100) * media_corpo(5 anteriores). Default 1.5x (min_pct=150)
    "POC no Terco Baixo",    # POC na 1/3 inferior do range do cluster
    "POC no Terco Medio",    # POC na 1/3 central
    "POC no Terco Alto",     # POC na 1/3 superior
    "Maioria Niveis Venda",  # >= min_pct% dos níveis tem BID>ASK (default 60)
    "Maioria Niveis Compra", # >= min_pct% dos níveis tem ASK>BID
    # Proximidade a zonas de suporte/resistência
    # Checa se QUALQUER campo do cluster (open, close, high, low) está
    # dentro de min_pct PASSOS da zona. Default 3 passos.
    "Perto do Ultimo Topo",    # OHLC do cluster perto do último topo
    "Perto do Ultimo Fundo",   # OHLC perto do último fundo
    "Perto do Proximo Topo",   # OHLC perto do próximo swing high
    "Perto do Proximo Fundo",  # OHLC perto do próximo swing low
    # Comparação de POCs entre clusters (cluster_num vs poc_ref_cluster)
    # min_pct reutilizado como % do volume (default 50 na condição de Vol)
    "POC Vol >= X% da POC do C#",    # vol da POC de C# >= X% do vol da POC de ref
    "POC <= POC do C#",              # preço da POC de C# <= preço da POC de ref
    "POC no Terco Medio ou Baixo",   # POC nos 2/3 inferiores do range (NÃO no terço alto)
    # POC com direção + posição no terço médio/baixo
    "POC Compra no Terco Medio ou Baixo",   # POC ask>=bid E posição <=0.66
    "POC Venda no Terco Medio ou Baixo",    # POC bid>=ask E posição <=0.66
    # Pavio analysis - pattern por nível. Field novo: wick_pattern (string)
    # Formato: "V,C,C,*" (venda, compra, compra, qualquer). Número de tokens
    # = número de níveis esperados no pavio. "*" = qualquer direção.
    # Contagem dos níveis começa do mais próximo ao corpo em direção ao extremo.
    "Pavio Superior com Padrao",     # pavio de cima (max(O,C) -> high)
    "Pavio Inferior com Padrao",     # pavio de baixo (min(O,C) -> low)
    # Pavio só com contagem de níveis (direção tanto faz). min_pct = N níveis.
    "Pavio Superior com N Niveis",   # pavio superior tem exatamente N níveis
    "Pavio Inferior com N Niveis",   # pavio inferior tem exatamente N níveis
    "Sem Pavio Superior",            # high == max(open, close)
    "Sem Pavio Inferior",            # low == min(open, close)
    # Quebra de liquidez: procura PV passada com POC não rompida, checa se C0
    # de compra abre acima da ref da PV + N passos, + POC/níveis com direções.
    # Campos: pv_offset_steps, pv_ref_point (abertura|pavio), poc_dir
    # (compra|venda|qualquer), after_poc_dir (compra|venda|qualquer).
    # Invalidação: qualquer cluster fechando acima da POC da PV a anula.
    "Quebra Liq PV",
    # Retração POC PV: cluster de COMPRA (C0) toca ou rompe a linha da POC de
    # uma PV passada pela PRIMEIRA VEZ. Abre ordem de VENDA. min_pct = número
    # mínimo de níveis do C0 no ou acima da POC da PV (default 1 = só tocou
    # com pavio). PV é consumida (marcada como usada) ao disparar.
    "Retracao POC PV",
    # Retração POC PC: espelho da Retração POC PV. Cluster de VENDA (C0)
    # toca/aproxima/rompe a linha da POC de uma PC passada (suporte).
    # Abre ordem de COMPRA. Mesmos campos que POC PV mas com c0_dir='venda'
    # default. PC invalidada por close < POC (rompimento do suporte).
    "Retracao POC PC",
    # Forming Toca Topo: forming cluster encosta/rompe Último Topo ou
    # Swing High ativo. Condição FORMING-ONLY. Para disparar, exige que
    # o último cluster FECHADO seja AC (Ausência de Compra) por padrão.
    # Ordem abre no EXATO preço da linha tocada (entry = line_price).
    "Forming Toca Topo",
    # Forming Toca Fundo: espelho da anterior. Forming toca Último Fundo
    # ou Swing Low ativo. Exige último fechado = AV (Ausência de Venda).
    "Forming Toca Fundo",
    # Ausência Compra na PV: C0 é cluster AC (Ausência Compra) cujo range
    # [low, high] sobrepõe o range [low, high] de uma PV passada (resistência)
    # ainda válida (close posterior não rompeu o POC). Sinaliza fade do
    # buy weak dentro da estrutura de venda — típico setup SELL no fechamento.
    # Limite de distância: 80 clusters anteriores. PV invalidada (close > POC)
    # não gera sinal.
    "Ausencia Compra na PV",
]

# Tipos extras de order_conditions (bloqueio de TP) via swings ativos
EXTRA_ORDER_COND_BUY = [
    "Proximo Swing pra Cima",    # swing high ativo acima - bloqueia TP de BUY
    "Proximo Swing pra Baixo",   # swing low ativo abaixo
]
EXTRA_ORDER_COND_SELL = [
    "Proximo Swing pra Cima",
    "Proximo Swing pra Baixo",   # swing low ativo abaixo - bloqueia TP de SELL
]

# Sets para verificação rápida na UI
EXTRA_MIN_PCT_TYPES = {
    'EC ou PC', 'AC ou RC', 'EV ou PV', 'AV ou RV',
    'EC ou EV', 'AC ou AV', 'PC ou PV', 'RC ou RV',
    'AC ou RC ou EC ou PC', 'AV ou RV ou EV ou PV',
}
NIVEL_GRANDE_TYPES = {
    'Nivel Grande Abaixo POC', 'Nivel Grande Acima POC',
    'Nivel Grande Compra Abaixo POC', 'Nivel Grande Compra Acima POC',
    'Nivel Grande Venda Abaixo POC', 'Nivel Grande Venda Acima POC',
    'Nivel Grande Abaixo OU POC', 'Nivel Grande Acima OU POC',
    'Nivel Grande Compra Abaixo OU POC', 'Nivel Grande Compra Acima OU POC',
    'Nivel Grande Venda Abaixo OU POC', 'Nivel Grande Venda Acima OU POC',
}
POC_VOL_TYPES = {'POC Vol >= X% da POC do C#'}
POC_REF_ONLY_TYPES = {'POC <= POC do C#'}
WICK_PATTERN_TYPES = {'Pavio Superior com Padrao', 'Pavio Inferior com Padrao'}
WICK_COUNT_TYPES = {'Pavio Superior com N Niveis', 'Pavio Inferior com N Niveis'}


def get_retracao_eval_mode(cond: dict) -> str:
    """Resolve o modo de avaliação da Retração POC PV:
    'closed' (só cluster fechado) | 'forming' (só forming) | 'both' (ambos).
    Default: 'closed'. Compat retroativo: se eval_mode ausente mas
    use_forming=True, retorna 'both' (o que era o comportamento antigo
    depois do fix de rede de segurança)."""
    em = cond.get('eval_mode')
    if em in ('closed', 'forming', 'both'):
        return em
    # Compat: use_forming antigo
    if cond.get('use_forming', False):
        return 'both'
    return 'closed'


# =============================================================================
# MÉTODOS PATCHEADOS DO STRATEGY BUILDER (migrados de Engine_master.py)
# =============================================================================

def patched_update_cond_min_pct(sb, idx: int, val) -> None:
    """
    Atualiza o campo min_pct de uma condição.

    Suporta sintaxe X/Y para tipos combinados OR (ex: "36/57").
    Se contém '/', salva como string. Senão, converte para int.

    Args:
        sb: Instância do StrategyBuilder (self)
        idx: Índice da condição na lista current_conditions
        val: Valor do min_pct (int, string ou string com '/')
    """
    if not (0 <= idx < len(sb.current_conditions)):
        return
    s = str(val).strip()
    if '/' in s:
        # Sintaxe X/Y - salva string intacta
        sb.current_conditions[idx]['min_pct'] = s
        return
    try:
        sb.current_conditions[idx]['min_pct'] = int(s) if s else 0
    except ValueError:
        sb.current_conditions[idx]['min_pct'] = 0


def patched_update_cond_wick_pattern(sb, idx: int, val) -> None:
    """
    Atualiza o campo wick_pattern de uma condição.

    Converte para uppercase e salva string limpa.
    Usado pelos tipos "Pavio Superior/Inferior com Padrao".

    Args:
        sb: Instância do StrategyBuilder (self)
        idx: Índice da condição
        val: Padrão do pavio (ex: "V,C,C,*")
    """
    if not (0 <= idx < len(sb.current_conditions)):
        return
    sb.current_conditions[idx]['wick_pattern'] = str(val).strip().upper()


def patched_update_cond_field(sb, idx: int, key: str, val, as_int: bool = False) -> None:
    """
    Atualiza um campo arbitrário de uma condição.

    Método genérico para campos customizados que não são min_pct nem wick_pattern.
    Usado pelos tipos Nivel Grande, Quebra Liq PV, Retracao POC PV/PC, etc.

    Args:
        sb: Instância do StrategyBuilder (self)
        idx: Índice da condição
        key: Nome do campo (ex: 'poc_ref_cluster', 'romper_levels')
        val: Valor do campo
        as_int: Se True, converte para int (default 0 em caso de erro)
    """
    if not (0 <= idx < len(sb.current_conditions)):
        return
    if as_int:
        try:
            val = int(val) if val != '' else 0
        except (ValueError, TypeError):
            val = 0
    sb.current_conditions[idx][key] = val
