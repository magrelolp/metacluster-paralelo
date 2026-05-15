"""
BacktesterVisual - Backtesting de estrategias usando CSV de ticks do MT5.

Usa as MESMAS funcoes do Oraculo.py:
- ClusterEngine (super_terminal.py)
- ClusterAnalyzer (cluster_strategy.py)
- adapt_clusters, _eval_condition, _calc_entry_price, _calc_tp_sl,
  _check_order_conditions, _get_danger_zone, _rebuild_exsai, etc.

100% identico ao super_terminal_visual em termos de logica de clusters,
analise, condicoes e estrategias.
"""
import os
import sys
import json
import time
import bisect
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from datetime import datetime, timezone, timedelta
import numpy as np
import threading

# Imports do projeto
from super_terminal import ClusterEngine, PRICE_STEP, CLUSTER_CRITERION
from cluster_strategy import ClusterAnalyzer, StrategyBuilder
from Oraculo import adapt_clusters
import delta_ideal


# ============================================================
# CSV LOADER
# ============================================================

def load_csv_ticks(path):
    """Carrega CSV de ticks exportado pelo MT5.
    Formato: DATE\tTIME\tBID\tASK\tLAST\tVOLUME\tFLAGS
    Retorna numpy structured array compativel com CopyTicks."""
    ticks = []
    with open(path, 'r', encoding='utf-8-sig') as f:
        header = f.readline()  # pula header
        for line in f:
            parts = line.strip().split('\t')
            if len(parts) < 7:
                continue
            date_str = parts[0]  # 2025.12.12
            time_str = parts[1]  # 00:00:00.058
            bid_str = parts[2]
            ask_str = parts[3]
            last_str = parts[4] if parts[4] else '0'
            vol_str = parts[5] if parts[5] else '0'
            flags_str = parts[6] if parts[6] else '0'

            try:
                # Parse datetime
                dt_str = f"{date_str} {time_str}"
                # Separa ms se houver
                if '.' in time_str and len(time_str.split('.')[-1]) == 3:
                    dt = datetime.strptime(dt_str, '%Y.%m.%d %H:%M:%S.%f')
                else:
                    dt = datetime.strptime(dt_str, '%Y.%m.%d %H:%M:%S')
                dt = dt.replace(tzinfo=timezone.utc)
                time_msc = int(dt.timestamp() * 1000)

                bid = float(bid_str) if bid_str else 0.0
                ask = float(ask_str) if ask_str else 0.0
                last = float(last_str) if last_str else 0.0
                volume = int(vol_str) if vol_str else 0
                flags = int(flags_str) if flags_str else 6

                ticks.append((time_msc, bid, ask, last, flags, volume, 0.0,
                              int(dt.timestamp())))
            except (ValueError, IndexError):
                continue

    if not ticks:
        return None

    dtype = np.dtype([
        ('time_msc', np.int64), ('bid', np.float64), ('ask', np.float64),
        ('last', np.float64), ('flags', np.int64), ('volume', np.int64),
        ('volume_real', np.float64), ('time', np.int64),
    ])
    return np.array(ticks, dtype=dtype)


# ============================================================
# BACKTEST ENGINE
# ============================================================

class BacktestEngine:
    """Processa ticks, gera clusters, avalia estrategias.
    Reutiliza as mesmas funcoes do super_terminal_visual."""

    def __init__(self, tick_size=0.001, price_step=0.150, criterion=1500,
                 point=0.001):
        self.tick_size = tick_size
        self.price_step = price_step
        self.criterion = criterion
        self.point = point
        self.clusters = []
        self.analysis_clusters = []
        self.analyzer = None
        self._cluster_day_ids = []
        self.cluster_spreads = []
        # gamma_levels e symbol sao injetados pelo BacktesterVisual antes
        # de rodar a avaliacao (necessarios para _eval_gamma_condition)
        self.gamma_levels = []
        self.symbol = ''

    def process_ticks(self, ticks_array, on_progress=None):
        """Processa todos os ticks e gera clusters.
        Retorna lista de clusters fechados."""
        import super_terminal as st
        st.CLUSTER_CRITERION = self.criterion

        eng = ClusterEngine(self.tick_size, self.point, self.price_step)
        self.clusters = []
        closed = eng.feed(ticks_array)
        for cl in closed:
            self.clusters.append(cl)

        if on_progress:
            on_progress(f"Processados {len(ticks_array)} ticks -> "
                       f"{len(self.clusters)} clusters")

        # Adapta e analisa
        self.analysis_clusters = adapt_clusters(self.clusters)
        self._rebuild_day_ids()
        self._run_analysis()
        self._build_cluster_spreads(ticks_array)
        return self.clusters

    def _build_cluster_spreads(self, ticks_array):
        """Constroi spread real por cluster a partir dos ticks originais."""
        if ticks_array is None or len(ticks_array) == 0:
            self.cluster_spreads = [0.280] * len(self.analysis_clusters)
            return
        tick_times = ticks_array['time_msc']
        tick_spreads = ticks_array['ask'] - ticks_array['bid']
        self.cluster_spreads = []
        for cl in self.analysis_clusters:
            t = cl.get('t_close') or cl.get('t_open')
            if t is None:
                self.cluster_spreads.append(0.280)
                continue
            ts_msc = int(t.timestamp() * 1000)
            idx = bisect.bisect_left(tick_times, ts_msc)
            if idx >= len(tick_times):
                idx = len(tick_times) - 1
            self.cluster_spreads.append(float(tick_spreads[idx]))

    def process_ticks_auto_sd(self, ticks_array, target_speed=25.0,
                              default_step=None, default_delta=None,
                              on_progress=None):
        """Processa ticks com auto-ajuste step/delta IDENTICO ao visual.

        Regras (do super_terminal_visual._maybe_auto_adjust):
        1. NAO ajusta se tem ordem aberta
        2. Cooldown: 60 segundos entre ajustes
        3. Velocidade normalizada = media ultimos 5 clusters * (1500/delta)
        4. Fator = target / vel, limitado a 0.5x-3.0x
        5. Threshold: so ajusta se diferenca > 20%
        6. Proporcao fixa: delta = step * ratio (dos defaults)
        7. Step nunca < 80% do spread medio
        8. Apos ajuste: cooldown de 3 segundos (simulado por N clusters)
           equivale a ~3-5 clusters de cooldown pos-rebuild
        9. Bloqueio de reentrada: apos ordem fechar, espera proximo cluster
        """
        import super_terminal as st

        if default_step is None:
            default_step = self.price_step
        if default_delta is None:
            default_delta = self.criterion
        ratio = default_delta / default_step if default_step > 0 else 10000.0

        cur_step = self.price_step
        cur_delta = self.criterion
        st.CLUSTER_CRITERION = cur_delta

        eng = ClusterEngine(self.tick_size, self.point, cur_step)
        self.clusters = []
        self._adjustments = []

        n_ticks = len(ticks_array)

        # === Processamento progressivo (identico ao visual) ===
        # Processa ticks segmento por segmento. Apos cada segmento,
        # calcula velocidade dos clusters REAIS (nao dos originais)
        # e decide se ajusta. Assim a velocidade reflete o step/delta
        # atual e nao escala infinitamente.

        self.clusters = []
        self._adjustments = []
        cur_seg_step = cur_step
        cur_seg_delta = cur_delta
        last_adjust_time = 0
        tick_offset = 0

        # Tamanho de cada batch: ~5000 ticks (gera ~10-30 clusters)
        batch_size = 5000
        n_batches = max(1, n_ticks // batch_size)

        for batch_i in range(0, n_ticks, batch_size):
            batch_end = min(batch_i + batch_size, n_ticks)
            batch_ticks = ticks_array[batch_i:batch_end]
            if len(batch_ticks) == 0:
                break

            # Processa este batch com step/delta atual
            st.CLUSTER_CRITERION = cur_seg_delta
            batch_eng = ClusterEngine(self.tick_size, self.point, cur_seg_step)
            batch_closed = batch_eng.feed(batch_ticks)

            for cl in batch_closed:
                cl['_step'] = cur_seg_step
                cl['_delta'] = cur_seg_delta
                self.clusters.append(cl)

            # Verifica se precisa ajustar (a cada batch)
            n_cl = len(self.clusters)
            if n_cl < 5:
                continue

            # Velocidade dos ultimos 5 clusters (REAIS, com step/delta atual)
            recent = self.clusters[-5:]
            times = []
            for rc in recent:
                t = rc.get('t_open')
                if t:
                    times.append(t.timestamp())
            if len(times) < 2:
                continue
            diffs = [times[j+1] - times[j] for j in range(len(times)-1)]
            avg_speed = sum(diffs) / len(diffs)
            vel = avg_speed * (1500.0 / cur_seg_delta) if cur_seg_delta > 0 else avg_speed

            # Timestamp atual
            cl_ts = times[-1] if times else 0

            # Cooldown: 60s + 8s rebuild + 3s pos-rebuild = 71s total
            if cl_ts - last_adjust_time < 71:
                continue

            if vel <= 0 or vel > 10000:
                continue

            factor = target_speed / vel
            factor = max(0.5, min(3.0, factor))

            if 0.8 < factor < 1.2:
                continue

            new_step = cur_seg_step * factor
            if new_step <= 0 or new_step > 10:
                continue
            new_step = round(new_step, 3)
            new_delta = max(500, int(new_step * ratio))

            if new_step == cur_seg_step and new_delta == cur_seg_delta:
                continue

            self._adjustments.append({
                'cluster_idx': n_cl,
                'old_step': cur_seg_step, 'new_step': new_step,
                'old_delta': cur_seg_delta, 'new_delta': new_delta,
                'vel': vel, 'factor': factor,
            })

            last_adjust_time = cl_ts
            cur_seg_step = new_step
            cur_seg_delta = new_delta

            if on_progress:
                pct = int(batch_i / n_ticks * 100)
                on_progress(
                    f"Auto S/D ({pct}%): ajuste #{len(self._adjustments)} "
                    f"step {self._adjustments[-1]['old_step']:.3f}->{new_step:.3f} "
                    f"delta {self._adjustments[-1]['old_delta']}->{new_delta} "
                    f"vel:{vel:.1f}s")

        self.price_step = cur_seg_step
        self.criterion = cur_seg_delta

        self._finalize_analysis(on_progress, n_ticks, ticks_array)
        return self.clusters

    def process_ticks_auto_di(self, ticks_array, mode_name='Padrao Scalp',
                               symbol='', stable_delta=0, on_progress=None):
        """Processa ticks com auto-ajuste Delta Ideal (ATR) PROGRESSIVO.

        Paridade com Oraculo._auto_update_delta_ideal:
        - Threshold 15% via delta_ideal.should_auto_update
        - Cooldown 30s em TEMPO SIMULADO (espelha o throttle wall-clock do Oraculo)
        - ATR recalculado por batch sobre janela de 24h dos ticks consumidos
        - Progressive: cada batch usa step/delta do batch anterior (sem cascata)
        """
        import super_terminal as st

        sym_info = delta_ideal.get_symbol_info(symbol) if symbol else {
            'point': 0.001, 'digits': 3, 'pSize': 0.01, 'mult': 10.0}

        cur_step = self.price_step
        cur_delta = self.criterion
        st.CLUSTER_CRITERION = cur_delta

        self.clusters = []
        self._adjustments = []
        cur_stable = stable_delta  # baseline para threshold 15%
        last_check_ts = 0.0        # tempo simulado do ultimo check ATR

        n_ticks = len(ticks_array)
        batch_size = 5000
        window_sec = 24 * 60 * 60  # 24h de ticks para ATR

        for batch_i in range(0, n_ticks, batch_size):
            batch_end = min(batch_i + batch_size, n_ticks)
            batch_ticks = ticks_array[batch_i:batch_end]
            if len(batch_ticks) == 0:
                break

            st.CLUSTER_CRITERION = cur_delta
            batch_eng = ClusterEngine(self.tick_size, self.point, cur_step)
            batch_closed = batch_eng.feed(batch_ticks)

            for cl in batch_closed:
                cl['_step'] = cur_step
                cl['_delta'] = cur_delta
                self.clusters.append(cl)

            ts_now = float(batch_ticks[-1]['time_msc']) / 1000.0

            # Cooldown 30s simulado entre checks
            if last_check_ts > 0 and ts_now - last_check_ts < 30:
                continue

            # Janela de ~24h de ticks consumidos para calcular ATR
            cutoff_msc = int((ts_now - window_sec) * 1000)
            win_start = int(np.searchsorted(
                ticks_array['time_msc'], cutoff_msc, side='left'))
            consumed_window = ticks_array[win_start:batch_end]
            if len(consumed_window) < 100:
                continue

            candles_m1 = delta_ideal.build_candles_from_ticks(
                consumed_window, 60)
            candles_m30 = delta_ideal.build_candles_from_ticks(
                consumed_window, 1800)
            if len(candles_m1) < 2 or len(candles_m30) < 2:
                continue

            atr_m1 = delta_ideal.calc_atr(
                candles_m1['high'], candles_m1['low'], candles_m1['close'])
            atr_m30 = delta_ideal.calc_atr(
                candles_m30['high'], candles_m30['low'], candles_m30['close'])
            if atr_m1 <= 0 or atr_m30 <= 0:
                continue

            new_delta, new_step = delta_ideal.calc_delta_ideal(
                atr_m1, atr_m30, sym_info, mode_name, symbol=symbol)
            if new_delta <= 0 or new_step <= 0:
                continue

            last_check_ts = ts_now

            if not delta_ideal.should_auto_update(new_delta, cur_stable):
                continue

            old_step = cur_step
            old_delta = cur_delta
            cur_step = max(0.001, round(float(new_step), 3))
            cur_delta = max(500, int(new_delta))
            cur_stable = cur_delta

            self._adjustments.append({
                'cluster_idx': len(self.clusters),
                'old_step': old_step, 'new_step': cur_step,
                'old_delta': old_delta, 'new_delta': cur_delta,
                'atr_m1': float(atr_m1), 'atr_m30': float(atr_m30),
                'source': 'delta_ideal',
            })

            if on_progress:
                pct = int(batch_i / n_ticks * 100) if n_ticks > 0 else 0
                on_progress(
                    f"Delta Ideal ({pct}%): ajuste #{len(self._adjustments)} "
                    f"step {old_step:.3f}->{cur_step:.3f} "
                    f"delta {old_delta}->{cur_delta} atr_m1={atr_m1:.2f}")

        self.price_step = cur_step
        self.criterion = cur_delta

        self._finalize_analysis(on_progress, n_ticks, ticks_array)
        return self.clusters

    def _finalize_analysis(self, on_progress, n_ticks, ticks_array=None):
        """Finaliza: adapta clusters e roda analise."""
        self.analysis_clusters = adapt_clusters(self.clusters)
        self._rebuild_day_ids()
        self._run_analysis()
        if ticks_array is not None:
            self._build_cluster_spreads(ticks_array)
        if on_progress:
            on_progress(f"Processados {n_ticks} ticks -> "
                       f"{len(self.clusters)} clusters "
                       f"({len(getattr(self, '_adjustments', []))} ajustes)")

    def _rebuild_day_ids(self):
        """IDs sequenciais por dia (identico ao super_terminal_visual)."""
        self._cluster_day_ids = []
        prev_day = None
        last_id = -1
        for cl in self.clusters:
            t = cl.get('t_open')
            if t is None:
                self._cluster_day_ids.append(0)
                continue
            cur_day = t.date()
            if cur_day != prev_day:
                last_id = 0
            else:
                last_id += 1
            self._cluster_day_ids.append(last_id)
            prev_day = cur_day

    def _run_analysis(self):
        """Roda ClusterAnalyzer + EX.SAI + progressoes."""
        if len(self.analysis_clusters) < 3:
            return
        # Passa price_step pro detector intra-cluster (eager pass) usar o
        # passo correto, nao a inferencia via levels[0..1] (level_data pode
        # pular niveis com volume zero).
        self.analyzer = ClusterAnalyzer(
            self.analysis_clusters, price_step=self.price_step)
        self._rebuild_exsai()
        self._filter_ec_ev_to_progression()

    def _rebuild_exsai(self):
        """Identico ao super_terminal_visual._rebuild_exsai()."""
        if not self.analyzer:
            return
        clusters = self.analysis_clusters
        n = len(clusters)
        self.analyzer.excess_top = []
        self.analyzer.excess_bottom = []
        if n < 4:
            return
        for i in range(3, n):
            c3 = clusters[i - 3]
            c2 = clusters[i - 2]
            c1 = clusters[i - 1]
            c0 = clusters[i]
            vol3 = c3['ask_vol'] + c3['bid_vol']
            vol2 = c2['ask_vol'] + c2['bid_vol']
            # EX.SAI Topo
            if (c3['delta'] > 0 and c2['delta'] > 0 and vol2 > vol3 and
                    c1['delta'] < 0 and c0['delta'] < 0):
                self.analyzer.excess_top.append((i, c2['high']))
            # EX.SAI Fundo
            if (c3['delta'] < 0 and c2['delta'] < 0 and vol2 > vol3 and
                    c1['delta'] > 0 and c0['delta'] > 0):
                self.analyzer.excess_bottom.append((i, c2['low']))

    def _filter_ec_ev_to_progression(self):
        """Identico ao super_terminal_visual._filter_ec_ev_to_progression()."""
        if not self.analyzer:
            return
        prog_indices = set()
        for idx, tp in self.analyzer.progressions:
            prog_indices.add(idx)
        if not prog_indices:
            return
        filtered = []
        for idx, tp, pct in self.analyzer.exc_aus:
            if idx in prog_indices:
                # Promove EC->PC, EV->PV, AC->RC, AV->RV
                continue
            filtered.append((idx, tp, pct))
        self.analyzer.exc_aus = filtered

    def get_unique_days(self):
        """Retorna lista de dias unicos nos clusters."""
        days = []
        seen = set()
        for cl in self.clusters:
            t = cl.get('t_open')
            if t and t.date() not in seen:
                seen.add(t.date())
                days.append(t.date())
        return sorted(days)


# ============================================================
# STRATEGY EVALUATOR (reutiliza logica do super_terminal_visual)
# ============================================================

class StrategyEvaluator:
    """Avalia estrategias contra clusters processados.
    Importa e usa as mesmas funcoes de avaliacao."""

    def __init__(self, backtest_engine):
        self.engine = backtest_engine
        self.orders = []  # ordens criadas pelo backtest
        self.stats = {}   # stats por estrategia

    def run(self, strategies, auto_sd=False, auto_sd_target=25.0,
            on_progress=None, spread=0.0, dynamic_spread=True,
            slippage_pts=0.0, slippage_std_pts=0.0,
            anomaly_guard=False, forming_safety=2.0):
        """Roda backtest com lista de estrategias.

        Args:
            strategies: lista de dicts de estrategia (do strategies.json)
            auto_sd: simula auto-ajuste step/delta
            auto_sd_target: alvo de velocidade normalizada
            on_progress: callback(msg) para UI
            spread: spread simulado em preco (ex: 0.10). Quando > 0, ajusta
                entry/tp/sl da mesma forma que Oraculo com spread toggle ON.
            dynamic_spread: se True, usa spread real por cluster (engine.cluster_spreads).
                Desconta spread da entrada e saida no PNL de cada trade.
            slippage_pts: slippage MEDIO em PONTOS (1 ponto = 0.001 em XAU,
                ex: 200 = 0.20). Aplicado contra o trader (BUY paga mais,
                SELL recebe menos).
            slippage_std_pts: desvio padrao do slippage em PONTOS. Random
                normal(slippage_pts, slippage_std_pts).
            anomaly_guard: se True, replica _detect_cluster_anomaly do Oraculo
                e bloqueia ordens em clusters anomalos (poucos niveis, range
                outlier, body outlier, sparse, delta overshoot).
            forming_safety: fator de seguranca pra aproximar forming_conditions.
                Forming dispara se cl.delta_pct <= delta_threshold * factor.
                Default 1.3 = aceita 30% de margem (final delta um pouco acima
                do threshold ainda passa, simulando o forming partial).
        """
        import random as _rnd
        clusters = self.engine.analysis_clusters
        analyzer = self.engine.analyzer
        n = len(clusters)
        if n < 4 or not analyzer:
            return

        self.orders = []
        self.stats = {}
        for s in strategies:
            self.stats[s['name']] = {
                'trades': 0, 'wins': 0, 'losses': 0, 'emergency': 0,
                'total_profit': 0.0, 'total_loss': 0.0,
                'max_dd': 0.0, 'durations': [],
                'total_spread_cost': 0.0,
            }

        cl_spreads = self.engine.cluster_spreads if dynamic_spread else []
        use_dynamic = dynamic_spread and len(cl_spreads) >= n

        open_order = None  # so 1 ordem por vez (identico ao visual)
        order_closed_at = 0  # bloqueio de reentrada

        last_pct = 0
        for idx in range(4, n):
            # Progresso real baseado no total de clusters
            if on_progress:
                pct = int((idx - 4) / max(1, n - 4) * 100)
                if pct >= last_pct + 5:  # atualiza a cada 5%
                    last_pct = pct
                    on_progress(f"Avaliando {idx}/{n} clusters ({pct}%)")

            # Bloqueio de reentrada (mesmo C0)
            if open_order is None and idx <= order_closed_at:
                continue

            # Verifica TP/SL da ordem aberta (walk-forward)
            if open_order is not None:
                cl = clusters[idx]
                h = cl['high']
                l = cl['low']
                d = open_order['direction']
                tp = open_order['tp']
                sl = open_order['sl']
                hit_tp = False
                hit_sl = False
                if d == 'BUY':
                    if h >= tp:
                        hit_tp = True
                    if sl is not None and l <= sl:
                        hit_sl = True
                else:
                    if l <= tp:
                        hit_tp = True
                    if sl is not None and h >= sl:
                        hit_sl = True

                if hit_sl or hit_tp:
                    oidx = open_order['opened_idx']
                    sp_entry = cl_spreads[oidx] if use_dynamic else spread
                    sp_exit = cl_spreads[idx] if use_dynamic else spread
                    spread_cost = (sp_entry + sp_exit) / 2.0
                    open_order['spread_entry'] = sp_entry
                    open_order['spread_exit'] = sp_exit
                    open_order['spread_cost'] = spread_cost

                if hit_sl:
                    open_order['result'] = 'LOSS'
                    open_order['closed_idx'] = idx
                    open_order['closed_price'] = sl
                    sname = open_order['strategy']
                    self.stats[sname]['losses'] += 1
                    raw_loss = abs(open_order['entry'] - sl)
                    loss = raw_loss + spread_cost
                    self.stats[sname]['total_loss'] += loss
                    self.stats[sname]['total_spread_cost'] += spread_cost
                    open_order['net_pnl'] = -(raw_loss + spread_cost)
                    self.stats[sname]['durations'].append(
                        idx - open_order['opened_idx'])
                    self.orders.append(open_order)
                    order_closed_at = idx
                    open_order = None
                elif hit_tp:
                    open_order['result'] = 'WIN'
                    open_order['closed_idx'] = idx
                    open_order['closed_price'] = tp
                    sname = open_order['strategy']
                    self.stats[sname]['wins'] += 1
                    raw_profit = abs(tp - open_order['entry'])
                    profit = max(0.0, raw_profit - spread_cost)
                    self.stats[sname]['total_profit'] += profit
                    self.stats[sname]['total_spread_cost'] += spread_cost
                    open_order['net_pnl'] = raw_profit - spread_cost
                    self.stats[sname]['durations'].append(
                        idx - open_order['opened_idx'])
                    self.orders.append(open_order)
                    order_closed_at = idx
                    open_order = None

                continue  # nao avalia estrategias com ordem aberta

            # ANOMALY GUARD: pula avaliacao se cluster atual eh anomalo
            if anomaly_guard and self._is_anomalous_cluster_bt(clusters, idx):
                continue

            # Avalia estrategias
            for strat_orig in strategies:
                conds = strat_orig.get('conditions', [])
                gamma_conds = strat_orig.get('gamma_conditions', [])
                merged_gammas = [gc for gc in gamma_conds if self._gamma_is_merged(gc)]
                standalone_gammas = [gc for gc in gamma_conds
                                     if not self._gamma_is_merged(gc)]

                # Helper: monta mini-strat a partir de uma gamma standalone
                def _mini_from_gamma(base, gc):
                    m = dict(base)
                    m['name'] = (f"{base.get('name', '?')} "
                                 f"[GAMMA #{standalone_gammas.index(gc)+1}]")
                    m['direction'] = gc.get('direction', 'SELL')
                    m['entry_type'] = gc.get('entry_type', 'POC do Cluster')
                    m['entry_cluster'] = int(gc.get('entry_cluster', 0) or 0)
                    m['entry_steps'] = int(gc.get('entry_steps', 0) or 0)
                    m['tp_conditions'] = [{
                        'type': gc.get('tp_type', 'Passos'),
                        'value': int(gc.get('tp_value', 5) or 0),
                        'cluster_num': 0, 'reference': 'POC', 'steps': 0,
                    }]
                    m['sl_enabled'] = bool(gc.get('sl_enabled', True))
                    m['sl_conditions'] = [{
                        'type': gc.get('sl_type', 'Passos'),
                        'value': int(gc.get('sl_value', 10) or 0),
                        'cluster_num': 0, 'reference': 'POC', 'steps': 0,
                    }] if m['sl_enabled'] else []
                    return m

                # Monta candidatos (path 1 + path 2)
                candidates = []
                if conds or merged_gammas:
                    regulares_ok = (not conds) or all(
                        self._eval_condition(c, idx, clusters) for c in conds)
                    merged_ok = (not merged_gammas or all(
                        self._eval_gamma_condition(gc, idx, clusters)
                        for gc in merged_gammas))
                    if regulares_ok and merged_ok:
                        candidates.append(strat_orig)
                for _gc in standalone_gammas:
                    if self._eval_gamma_condition(_gc, idx, clusters):
                        candidates.append(_mini_from_gamma(strat_orig, _gc))

                if not candidates:
                    continue

                # Tenta cada candidato em sequencia ate UM disparar (paridade
                # com Oraculo: paths multiplos quando ha gammas STANDALONE).
                strat = None
                direction = entry = tp = sl = None
                for _cand_strat in candidates:
                    _direction = _cand_strat.get('direction', 'BUY')
                    _entry = self._calc_entry_price(_cand_strat, idx, clusters)
                    if _entry is None:
                        continue
                    _tp, _sl = self._calc_tp_sl(_cand_strat, idx, _direction,
                                                _entry, clusters)
                    if _tp is None:
                        continue

                    # Ajuste por spread (simula custo real do broker).
                    # Identico ao Oraculo _apply_spread_adjustment.
                    if spread > 0:
                        if _direction == 'BUY':
                            _entry = _entry + spread
                            if _tp is not None: _tp = _tp + spread
                            if _sl is not None: _sl = _sl + spread
                        else:  # SELL
                            if _tp is not None: _tp = _tp + spread
                            if _sl is not None: _sl = _sl + spread

                    # SLIPPAGE: shift contra o trader (BUY paga mais, SELL recebe menos)
                    # No MT5 real (Fix B), SL/TP sao calculados a partir do fill REAL.
                    # Entao slippage desloca TUDO (entry + TP + SL) mantendo distancias.
                    if slippage_pts > 0:
                        slip = _rnd.gauss(slippage_pts, slippage_std_pts) / 1000.0
                        slip = max(0, slip)  # nunca a favor
                        if _direction == 'BUY':
                            _entry = _entry + slip
                            if _tp is not None: _tp = _tp + slip
                            if _sl is not None: _sl = _sl + slip
                        else:
                            _entry = _entry - slip
                            if _tp is not None: _tp = _tp - slip
                            if _sl is not None: _sl = _sl - slip

                    # Danger zones (TP e SL)
                    _blocks = self._check_order_conditions(
                        _cand_strat, idx, _tp, _sl)
                    if _blocks:
                        continue
                    # Candidato valido: adota
                    strat = _cand_strat
                    direction, entry, tp, sl = _direction, _entry, _tp, _sl
                    break
                if strat is None:
                    continue  # nenhum candidato deste strat conseguiu disparar

                # Cria ordem (com step/delta do cluster de abertura)
                cl_at = clusters[idx] if idx < len(clusters) else {}
                open_order = {
                    'strategy': strat['name'],
                    'direction': direction,
                    'entry': entry,
                    'tp': tp,
                    'sl': sl,
                    'opened_idx': idx,
                    'result': 'OPEN',
                    'closed_idx': None,
                    'closed_price': None,
                    'day_id': self.engine._cluster_day_ids[idx]
                        if idx < len(self.engine._cluster_day_ids) else 0,
                    'step': cl_at.get('_step', self.engine.price_step),
                    'delta': cl_at.get('_delta', self.engine.criterion),
                }
                self.stats[strat['name']]['trades'] += 1
                # Marca PV/PC como usada (Quebra Liq PV: queima 1x;
                # Retracao POC PV/PC: incrementa contador ate max_triggers)
                pending_pv = getattr(self, '_pending_pv_use', None)
                pending_retracao = getattr(self, '_pending_retracao_pv', None)
                pending_retracao_pc = getattr(self, '_pending_retracao_pc', None)
                if pending_pv is not None:
                    if not hasattr(self, '_used_pv_indices'):
                        self._used_pv_indices = set()
                    if pending_retracao == pending_pv:
                        if not hasattr(self, '_retracao_pv_fire_counts'):
                            self._retracao_pv_fire_counts = {}
                        self._retracao_pv_fire_counts[pending_pv] = \
                            self._retracao_pv_fire_counts.get(pending_pv, 0) + 1
                        mt = getattr(self, '_pending_retracao_max', 1) or 1
                        if self._retracao_pv_fire_counts[pending_pv] >= mt:
                            self._used_pv_indices.add(pending_pv)
                    else:
                        self._used_pv_indices.add(pending_pv)
                    self._pending_pv_use = None
                    self._pending_retracao_pv = None
                if pending_retracao_pc is not None:
                    if not hasattr(self, '_retracao_pc_fire_counts'):
                        self._retracao_pc_fire_counts = {}
                    self._retracao_pc_fire_counts[pending_retracao_pc] = \
                        self._retracao_pc_fire_counts.get(pending_retracao_pc, 0) + 1
                    mt = getattr(self, '_pending_retracao_max', 1) or 1
                    if self._retracao_pc_fire_counts[pending_retracao_pc] >= mt:
                        if not hasattr(self, '_used_pc_indices'):
                            self._used_pc_indices = set()
                        self._used_pc_indices.add(pending_retracao_pc)
                    self._pending_retracao_pc = None
                break  # so 1 ordem por cluster

            # Forming conditions (so se nenhuma ordem regular abriu)
            if open_order is None:
                # Anomaly guard tambem aplica em forming
                if anomaly_guard and self._is_anomalous_cluster_bt(clusters, idx):
                    pass  # ja pulou avaliacao
                else:
                  for strat in strategies:
                    fc_list = strat.get('forming_conditions', [])
                    if not fc_list:
                        continue
                    conds = strat.get('conditions', [])
                    if conds and idx > 0:
                        if not all(self._eval_condition(c, idx - 1, clusters)
                                   for c in conds):
                            continue
                    # Gamma conditions MESCLADAS no forming path (standalone
                    # tem fluxo proprio em _check_strategies_on_close)
                    gamma_conds = strat.get('gamma_conditions', [])
                    merged_gammas = [gc for gc in gamma_conds
                                     if self._gamma_is_merged(gc)]
                    if merged_gammas and idx > 0:
                        if not all(self._eval_gamma_condition(gc, idx - 1, clusters)
                                   for gc in merged_gammas):
                            continue
                    cl = clusters[idx]
                    # Seta proximo cluster para detectar inversao
                    cl['_next_cl'] = clusters[idx + 1] if idx + 1 < len(clusters) else None
                    criterion = cl.get('_delta', self.engine.criterion)
                    ps = self.engine.price_step
                    for fc in fc_list:
                        if not self._eval_forming_condition_bt(
                                fc, cl, clusters[:idx], criterion, ps):
                            continue
                        # APROXIMACAO FORMING (NOVO): em real-time o forming
                        # dispara com delta < threshold. No backtest temos
                        # delta final que sempre >= criterion. Aplicamos o
                        # filtro com factor de seguranca: aceita se delta_pct
                        # final <= delta_threshold * forming_safety.
                        delta_threshold = fc.get('delta_threshold_pct', 80)
                        if criterion > 0:
                            cl_delta_pct = (abs(cl['delta']) / criterion) * 100.0
                            if cl_delta_pct > delta_threshold * forming_safety:
                                continue  # cluster fechou forte, forming nao teve momento fraco
                        forming_dir = 'BUY' if cl['delta'] > 0 else 'SELL'
                        # Filtro de direcao do forming (only_forming_dir)
                        ofd = fc.get('only_forming_dir')
                        if ofd and ofd != forming_dir:
                            continue
                        fc_dir = fc.get('direction', 'Auto')
                        if fc_dir == 'Auto':
                            direction = 'SELL' if forming_dir == 'BUY' else 'BUY'
                        else:
                            direction = fc_dir
                        entry = cl['close']
                        tp = self._calc_forming_tp_sl_bt(
                            fc, 'tp', direction, entry, ps)
                        sl = self._calc_forming_tp_sl_bt(
                            fc, 'sl', direction, entry, ps)
                        if tp is None:
                            continue
                        # Spread + slippage tambem em forming
                        if spread > 0:
                            if direction == 'BUY':
                                entry = entry + spread
                                if tp is not None: tp = tp + spread
                                if sl is not None: sl = sl + spread
                            else:
                                if tp is not None: tp = tp + spread
                                if sl is not None: sl = sl + spread
                        if slippage_pts > 0:
                            slip = max(0, _rnd.gauss(slippage_pts, slippage_std_pts)) / 1000.0
                            if direction == 'BUY':
                                entry = entry + slip
                                if tp is not None: tp = tp + slip
                                if sl is not None: sl = sl + slip
                            else:
                                entry = entry - slip
                                if tp is not None: tp = tp - slip
                                if sl is not None: sl = sl - slip
                        blocks = self._check_order_conditions(strat, idx, tp, sl)
                        if blocks:
                            continue
                        cl_at = clusters[idx] if idx < len(clusters) else {}
                        open_order = {
                            'strategy': strat['name'],
                            'direction': direction,
                            'entry': entry,
                            'tp': tp, 'sl': sl,
                            'opened_idx': idx,
                            'result': 'OPEN',
                            'closed_idx': None,
                            'closed_price': None,
                            'day_id': self.engine._cluster_day_ids[idx]
                                if idx < len(self.engine._cluster_day_ids) else 0,
                            'step': cl_at.get('_step', self.engine.price_step),
                            'delta': cl_at.get('_delta', self.engine.criterion),
                        }
                        self.stats[strat['name']]['trades'] += 1
                        break

            if on_progress and idx % 100 == 0:
                on_progress(f"Avaliando cluster {idx}/{n}...")

        # Fecha ordem que ficou aberta no final
        if open_order is not None:
            open_order['result'] = 'OPEN'
            self.orders.append(open_order)

        if on_progress:
            on_progress(f"Backtest concluido: {len(self.orders)} ordens")

    def _is_anomalous_cluster_bt(self, clusters, idx):
        """Replica do _detect_cluster_anomaly do Oraculo (5 checks).
        Retorna True se cluster atual ou anterior eh anomalo.
        Usado pra bloquear avaliacao de estrategias em clusters aberrantes."""
        if idx < 1 or idx >= len(clusters):
            return False
        ps = self.engine.price_step if self.engine.price_step > 0 else 0.15
        criterion = self.engine.criterion if self.engine.criterion > 0 else 1500
        # Checa o cluster atual e o anterior (idx e idx-1)
        for check_idx in (idx, idx - 1):
            if check_idx < 0:
                continue
            cl = clusters[check_idx]
            levels = cl.get('level_data', [])
            n_levels = len(levels)
            # Check 1: poucos niveis
            if 0 < n_levels < 3:
                return True
            # Check 2: range outlier vs media 5 anteriores
            cur_r = cl.get('high', 0) - cl.get('low', 0)
            if check_idx >= 5:
                prev_r = [clusters[j].get('high', 0) - clusters[j].get('low', 0)
                          for j in range(check_idx - 5, check_idx)]
                if prev_r:
                    avg_r = sum(prev_r) / len(prev_r)
                    if avg_r > 0 and cur_r > avg_r * 4.0:
                        return True
            # Check 3: body outlier
            cur_body = abs(cl.get('close', 0) - cl.get('open', 0))
            if check_idx >= 5:
                prev_b = [abs(clusters[j].get('close', 0) - clusters[j].get('open', 0))
                          for j in range(check_idx - 5, check_idx)]
                if prev_b:
                    avg_b = sum(prev_b) / len(prev_b)
                    if avg_b > 0 and cur_body > avg_b * 1.8:
                        return True
            # Check 4: sparse (densidade baixa de niveis preenchidos)
            if ps > 0 and cur_r > 0:
                possible = int(cur_r / ps) + 1
                if possible >= 4 and n_levels > 0:
                    fill = n_levels / possible
                    if fill < 0.5:
                        return True
            # Check 5: delta overshoot (cluster fechou muito alem do criterion)
            cur_delta = abs(cl.get('delta', 0))
            if criterion > 0 and cur_delta > criterion * 1.5:
                return True
        return False

    def _retracao_pc_snap_anterior(self, pc_idx, target, clusters):
        """Paridade backtester: detector usado como FILTRO de bloqueio na
        Retracao POC PC quando flag snap_swing_fundo ON.

        Procura swing-low ativo OU ultimo fundo cuja LINHA (preco) esteja
        no range vertical [low, high] do cluster anterior a PC (pc_idx-1).
        Pivot do swing/fundo NAO precisa estar em pc_idx-1.

        Quando retorna preco != None, a Retracao POC PC e BLOQUEADA (a
        ordem nao abre nesse cluster).

        Prioridade: swing-low ativo mais recente > ultimo fundo ativo > None.
        Ver agente retracao-poc-pv.md / Oraculo._retracao_pc_snap_anterior.
        """
        analyzer = getattr(self.engine, 'analyzer', None)
        if analyzer is None:
            return None
        anterior_idx = pc_idx - 1
        if anterior_idx < 0 or anterior_idx >= len(clusters):
            return None
        ant_cl = clusters[anterior_idx]
        ant_low = ant_cl.get('low', 0)
        ant_high = ant_cl.get('high', 0)
        if ant_low <= 0 or ant_high <= 0 or ant_low > ant_high:
            return None
        # 1. Swing-lows ativos com linha no range vertical do anterior
        candidates = []
        for s_idx, s_price in getattr(analyzer, 'swing_lows', []):
            if s_idx > anterior_idx:
                continue
            if s_price < ant_low or s_price > ant_high:
                continue
            active = True
            for j in range(s_idx + 1, target):
                if j >= len(clusters):
                    break
                cj_close = clusters[j].get('close', 0)
                if cj_close > 0 and cj_close < s_price:
                    active = False
                    break
            if active:
                candidates.append((s_idx, s_price))
        if candidates:
            candidates.sort(key=lambda x: x[0], reverse=True)
            return candidates[0][1]
        # 2. Ultimo fundo: segmento ativo cuja linha esta no range do anterior
        try:
            bot_segs = analyzer.get_bottom_segments()
        except Exception:
            bot_segs = []
        for seg in bot_segs:
            seg_start, seg_end, seg_price = seg
            if seg_start > anterior_idx:
                continue
            if seg_end < target - 1:
                continue
            if seg_price < ant_low or seg_price > ant_high:
                continue
            return seg_price
        return None

    def _eval_condition(self, cond, cluster_idx, clusters):
        """Avalia UMA condicao. Reutiliza logica do super_terminal_visual."""
        ctype = cond.get('type', '')
        cn = int(cond.get('cluster_num', 0))
        target = cluster_idx - cn
        if target < 0 or target >= len(clusters):
            return False

        cl = clusters[target]
        analyzer = self.engine.analyzer

        # Cluster Direcao
        if ctype == 'Cluster Direcao':
            return cl['delta'] != 0
        if ctype == 'Cluster Compra':
            return cl['delta'] > 0
        if ctype == 'Cluster Venda':
            return cl['delta'] < 0

        # EC/AC/EV/AV
        mp_raw = cond.get('min_pct', 0) or 0
        try:
            min_pct = float(str(mp_raw).strip()) if str(mp_raw).strip() else 0
        except ValueError:
            min_pct = 0

        if ctype in ('Excesso Compra (EC)', 'Ausencia Compra (AC)',
                      'Excesso Venda (EV)', 'Ausencia Venda (AV)'):
            type_map = {
                'Excesso Compra (EC)': 'EC',
                'Ausencia Compra (AC)': 'AC',
                'Excesso Venda (EV)': 'EV',
                'Ausencia Venda (AV)': 'AV',
            }
            want = type_map[ctype]
            for eidx, etp, epct in analyzer.exc_aus:
                if eidx == target and etp == want:
                    if round(abs(epct)) >= min_pct:
                        return True
            return False

        # Progressao/Regressao
        if ctype in ('Progressao Compra (PC)', 'Regressao Compra (RC)',
                      'Progressao Venda (PV)', 'Regressao Venda (RV)'):
            type_map = {
                'Progressao Compra (PC)': 'PC',
                'Regressao Compra (RC)': 'RC',
                'Progressao Venda (PV)': 'PV',
                'Regressao Venda (RV)': 'RV',
            }
            want = type_map[ctype]
            for pidx, ptp in analyzer.progressions:
                if pidx == target and ptp == want:
                    return True
            return False

        # EX.SAI
        if ctype == 'EX.SAI Topo':
            for eidx, _ in analyzer.excess_top:
                if eidx - 2 == target:
                    return True
            return False
        if ctype == 'EX.SAI Fundo':
            for eidx, _ in analyzer.excess_bottom:
                if eidx - 2 == target:
                    return True
            return False

        # POC Cross
        if ctype == 'POC Cross UP':
            for cidx, d, _ in analyzer.poc_crossings:
                if cidx == target and d == 'UP':
                    return True
            return False
        if ctype == 'POC Cross DOWN':
            for cidx, d, _ in analyzer.poc_crossings:
                if cidx == target and d == 'DOWN':
                    return True
            return False

        # Delta / Volume
        if ctype == 'Delta >':
            return cl['delta'] > min_pct
        if ctype == 'Delta <':
            return cl['delta'] < -min_pct
        if ctype == 'Volume >':
            return (cl['ask_vol'] + cl['bid_vol']) > min_pct
        if ctype == 'Volume <':
            return (cl['ask_vol'] + cl['bid_vol']) < min_pct

        # Ultimo Topo / Fundo
        if ctype == 'Preco > Ultimo Topo':
            segs = analyzer.get_top_segments()
            if segs:
                last_seg = segs[-1]
                return cl['close'] > last_seg[2]  # price
            return False
        if ctype == 'Preco < Ultimo Fundo':
            segs = analyzer.get_bottom_segments()
            if segs:
                last_seg = segs[-1]
                return cl['close'] < last_seg[2]
            return False

        # === Tipos combinados OR (duplos e quadruplos) ===
        _OR_PAIRS = {
            'EC ou PC': (['EC'], ['PC']),
            'AC ou RC': (['AC'], ['RC']),
            'EV ou PV': (['EV'], ['PV']),
            'AV ou RV': (['AV'], ['RV']),
            'EC ou EV': (['EC', 'EV'], []),
            'AC ou AV': (['AC', 'AV'], []),
            'PC ou PV': ([], ['PC', 'PV']),
            'RC ou RV': ([], ['RC', 'RV']),
        }
        _OR_QUADS = {
            'AC ou RC ou EC ou PC': (['AC', 'EC'], ['RC', 'PC']),
            'AV ou RV ou EV ou PV': (['AV', 'EV'], ['RV', 'PV']),
        }

        if ctype in _OR_PAIRS:
            exc_types, prog_types = _OR_PAIRS[ctype]
            for eidx, etp, epct in analyzer.exc_aus:
                if eidx == target and etp in exc_types:
                    if round(abs(epct)) >= min_pct:
                        return True
            for pidx, ptp in analyzer.progressions:
                if pidx == target and ptp in prog_types:
                    return True
            return False

        if ctype in _OR_QUADS:
            exc_types, prog_types = _OR_QUADS[ctype]
            for eidx, etp, epct in analyzer.exc_aus:
                if eidx == target and etp in exc_types:
                    if round(abs(epct)) >= min_pct:
                        return True
            for pidx, ptp in analyzer.progressions:
                if pidx == target and ptp in prog_types:
                    return True
            return False

        # === Nivel Grande ===
        if ctype.startswith('Nivel Grande'):
            # Parse tipo
            above = 'Acima' in ctype
            buy_only = 'Compra' in ctype
            sell_only = 'Venda' in ctype
            ou_poc = 'OU POC' in ctype

            # Cluster alvo (onde procurar niveis)
            target_cl = cl
            # POC de referencia
            poc_ref_cn = int(cond.get('poc_ref_cluster', cn))
            poc_ref_idx = cluster_idx - poc_ref_cn
            if poc_ref_idx < 0 or poc_ref_idx >= len(clusters):
                return False
            ref_poc = clusters[poc_ref_idx].get('poc', clusters[poc_ref_idx]['close'])

            levels = target_cl.get('level_data', [])
            if not levels:
                return False
            max_vol = max((lv['ask'] + lv['bid']) for lv in levels) if levels else 1

            # Variante OU POC: checa se POC propria esta na posicao
            if ou_poc:
                own_poc = target_cl.get('poc', target_cl['close'])
                if above and own_poc > ref_poc:
                    return True
                if not above and own_poc < ref_poc:
                    return True

            # Checa niveis
            for lv in levels:
                total = lv['ask'] + lv['bid']
                if max_vol <= 0:
                    continue
                w_pct = (total / max_vol) * 100.0
                if w_pct < min_pct:
                    continue
                if buy_only and lv.get('ask', 0) <= lv.get('bid', 0):
                    continue
                if sell_only and lv.get('bid', 0) <= lv.get('ask', 0):
                    continue
                if above and lv['price'] <= ref_poc:
                    continue
                if not above and lv['price'] >= ref_poc:
                    continue
                return True
            return False

        # ========== Corpo Grande ==========
        if ctype == 'Corpo Grande':
            try:
                _mp = float(cond.get('min_pct', 150) or 150)
            except (ValueError, TypeError):
                _mp = 150.0
            mult = (_mp / 100.0) if _mp > 0 else 1.5
            cur_body = abs(cl.get('close', 0) - cl.get('open', 0))
            if cur_body <= 0:
                return False
            lookback = 5
            start = max(0, target - lookback)
            prev = clusters[start:target]
            if not prev:
                return False
            bodies = [abs(c.get('close', 0) - c.get('open', 0)) for c in prev]
            avg = sum(bodies) / len(bodies) if bodies else 0
            if avg <= 0:
                return False
            return cur_body > avg * mult

        # ========== POC no Terco ==========
        if ctype in ('POC no Terco Baixo', 'POC no Terco Medio', 'POC no Terco Alto'):
            hi = cl.get('high', 0)
            lo = cl.get('low', 0)
            poc = cl.get('poc', 0)
            rng = hi - lo
            if rng <= 0:
                return False
            pos = (poc - lo) / rng
            if ctype == 'POC no Terco Baixo':
                return pos < 0.33
            if ctype == 'POC no Terco Medio':
                return 0.33 <= pos <= 0.66
            return pos > 0.66  # Alto

        # ========== Maioria Niveis ==========
        if ctype in ('Maioria Niveis Venda', 'Maioria Niveis Compra'):
            try:
                _mp = float(cond.get('min_pct', 60) or 60)
            except (ValueError, TypeError):
                _mp = 60.0
            threshold = (_mp / 100.0) if _mp > 0 else 0.60
            levels = cl.get('level_data', [])
            if not levels:
                return False
            total = 0
            matches = 0
            for lv in levels:
                a = lv.get('ask', 0)
                b = lv.get('bid', 0)
                if a + b == 0:
                    continue
                total += 1
                if ctype == 'Maioria Niveis Venda' and b > a:
                    matches += 1
                elif ctype == 'Maioria Niveis Compra' and a > b:
                    matches += 1
            if total == 0:
                return False
            return (matches / total) >= threshold

        # ========== Proximidade a zonas ==========
        if ctype in ('Perto do Ultimo Topo', 'Perto do Ultimo Fundo',
                      'Perto do Proximo Topo', 'Perto do Proximo Fundo'):
            try:
                _mp = float(cond.get('min_pct', 3) or 3)
            except (ValueError, TypeError):
                _mp = 3.0
            ps = self.engine.price_step if self.engine.price_step > 0 else 0.15
            tolerance = _mp * ps
            zone_prices = []
            if ctype == 'Perto do Ultimo Topo':
                segs = analyzer.get_top_segments()
                if segs:
                    zone_prices.append(segs[-1][2])
                for s_idx, s_price in analyzer.swing_highs:
                    if s_idx <= target:
                        rompido = False
                        for j in range(s_idx + 1, min(target + 1, len(clusters))):
                            if clusters[j]['close'] > s_price:
                                rompido = True
                                break
                        if not rompido:
                            zone_prices.append(s_price)
            elif ctype == 'Perto do Ultimo Fundo':
                segs = analyzer.get_bottom_segments()
                if segs:
                    zone_prices.append(segs[-1][2])
                for s_idx, s_price in analyzer.swing_lows:
                    if s_idx <= target:
                        rompido = False
                        for j in range(s_idx + 1, min(target + 1, len(clusters))):
                            if clusters[j]['close'] < s_price:
                                rompido = True
                                break
                        if not rompido:
                            zone_prices.append(s_price)
            elif ctype == 'Perto do Proximo Topo':
                for s_idx, s_price in analyzer.swing_highs:
                    if s_idx <= target:
                        rompido = False
                        for j in range(s_idx + 1, min(target + 1, len(clusters))):
                            if clusters[j]['close'] > s_price:
                                rompido = True
                                break
                        if not rompido:
                            zone_prices.append(s_price)
            elif ctype == 'Perto do Proximo Fundo':
                for s_idx, s_price in analyzer.swing_lows:
                    if s_idx <= target:
                        rompido = False
                        for j in range(s_idx + 1, min(target + 1, len(clusters))):
                            if clusters[j]['close'] < s_price:
                                rompido = True
                                break
                        if not rompido:
                            zone_prices.append(s_price)
            if not zone_prices:
                return False
            for zp in zone_prices:
                for price in (cl.get('high', 0), cl.get('low', 0),
                              cl.get('open', 0), cl.get('close', 0)):
                    if abs(price - zp) <= tolerance:
                        return True
            return False

        # ========== POC no Terco Medio ou Baixo (+ direcao opcional) ==========
        if ctype in ('POC no Terco Medio ou Baixo',
                     'POC Compra no Terco Medio ou Baixo',
                     'POC Venda no Terco Medio ou Baixo'):
            hi = cl.get('high', 0)
            lo = cl.get('low', 0)
            poc = cl.get('poc', 0)
            rng = hi - lo
            if rng <= 0:
                return False
            if (poc - lo) / rng > 0.66:
                return False
            if ctype == 'POC no Terco Medio ou Baixo':
                return True
            ps = self.engine.price_step if getattr(self, 'engine', None) else 0.150
            for lv in cl.get('level_data', []):
                if abs(lv.get('p', 0) - poc) < ps * 0.5:
                    a = lv.get('ask', 0) or 0
                    b = lv.get('bid', 0) or 0
                    if ctype == 'POC Compra no Terco Medio ou Baixo':
                        return a >= b
                    return b >= a
            return False

        # ========== POC Vol >= X% da POC do C# ==========
        if ctype == 'POC Vol >= X% da POC do C#':
            try:
                _mp = float(cond.get('min_pct', 50) or 50)
            except (ValueError, TypeError):
                _mp = 50.0
            ref_cn = int(cond.get('poc_ref_cluster', 1) or 1)
            ref_target = cluster_idx - ref_cn
            if ref_target < 0 or ref_target >= len(clusters):
                return False
            ref_cl = clusters[ref_target]
            ps = self.engine.price_step if getattr(self, 'engine', None) else 0.150
            def _vol_at_poc(c):
                p = c.get('poc', None)
                if p is None:
                    return 0
                for lv in c.get('level_data', []):
                    if abs(lv.get('p', 0) - p) < ps * 0.5:
                        return (lv.get('ask', 0) or 0) + (lv.get('bid', 0) or 0)
                return 0
            v_tgt = _vol_at_poc(cl)
            v_ref = _vol_at_poc(ref_cl)
            if v_ref <= 0:
                return False
            return (v_tgt * 100.0 / v_ref) >= _mp

        # ========== POC <= POC do C# ==========
        if ctype == 'POC <= POC do C#':
            ref_cn = int(cond.get('poc_ref_cluster', 1) or 1)
            ref_target = cluster_idx - ref_cn
            if ref_target < 0 or ref_target >= len(clusters):
                return False
            ref_cl = clusters[ref_target]
            p_tgt = cl.get('poc', None)
            p_ref = ref_cl.get('poc', None)
            if p_tgt is None or p_ref is None:
                return False
            ps = self.engine.price_step if getattr(self, 'engine', None) else 0.150
            return p_tgt <= p_ref + ps * 0.5

        # ========== Sem Pavio Superior / Inferior ==========
        if ctype in ('Sem Pavio Superior', 'Sem Pavio Inferior'):
            ps = self.engine.price_step if getattr(self, 'engine', None) else 0.150
            hi = cl.get('high', 0)
            lo = cl.get('low', 0)
            op = cl.get('open', 0)
            cs = cl.get('close', 0)
            if ctype == 'Sem Pavio Superior':
                return hi <= max(op, cs) + ps * 0.5
            return lo >= min(op, cs) - ps * 0.5

        # ========== Quebra Liq PV ==========
        # PV fica ativa ate ser USADA via _used_pv_indices (ou expirar por
        # distancia maxima). Sem mais invalidacao por close > POC — essa
        # quebra e justamente o PREAMBULO do setup. Ver nota em Oraculo.py.
        if ctype == 'Quebra Liq PV':
            analyzer = self.engine.analyzer if getattr(self, 'engine', None) else None
            if analyzer is None:
                return False
            used = getattr(self, '_used_pv_indices', set())
            MAX_PV_DIST = 80
            pv_indices = [idx for idx, tp in getattr(analyzer, 'progressions', [])
                          if tp == 'PV' and idx < cluster_idx
                          and (cluster_idx - idx) <= MAX_PV_DIST]
            pv_indices.sort(reverse=True)
            valid_pv_idx = None
            for pv_idx in pv_indices:
                if pv_idx in used:
                    continue
                pv_cl = clusters[pv_idx]
                pv_poc = pv_cl.get('poc', 0)
                if pv_poc <= 0:
                    continue
                valid_pv_idx = pv_idx
                break
            if valid_pv_idx is None:
                return False
            pv_cl = clusters[valid_pv_idx]
            if cl.get('delta', 0) <= 0:
                return False
            ref_point = cond.get('pv_ref_point', 'abertura')
            try:
                offset_steps = int(cond.get('pv_offset_steps', 0) or 0)
            except (ValueError, TypeError):
                offset_steps = 0
            ps = self.engine.price_step if getattr(self, 'engine', None) else 0.150
            if ref_point == 'pavio':
                ref_price = pv_cl.get('high', pv_cl.get('open', 0))
            else:
                ref_price = pv_cl.get('open', 0)
            if cl.get('open', 0) < ref_price + offset_steps * ps:
                return False
            hi = cl.get('high', 0)
            lo = cl.get('low', 0)
            poc = cl.get('poc', 0)
            rng = hi - lo
            if rng <= 0:
                return False
            if (poc - lo) / rng < 0.33:
                return False
            poc_dir = cond.get('poc_dir', 'qualquer')
            if poc_dir != 'qualquer':
                poc_lv = None
                for lv in cl.get('level_data', []):
                    if abs(lv.get('p', 0) - poc) < ps * 0.5:
                        poc_lv = lv
                        break
                if poc_lv is None:
                    return False
                a = poc_lv.get('ask', 0) or 0
                b = poc_lv.get('bid', 0) or 0
                if poc_dir == 'compra' and a < b:
                    return False
                if poc_dir == 'venda' and b < a:
                    return False
            after_dir = cond.get('after_poc_dir', 'qualquer')
            if after_dir != 'qualquer':
                above = [lv for lv in cl.get('level_data', [])
                         if lv.get('p', 0) > poc + ps * 0.5]
                if not above:
                    return False
                buy_cnt = sum(1 for lv in above
                              if (lv.get('ask', 0) or 0) > (lv.get('bid', 0) or 0))
                sell_cnt = len(above) - buy_cnt
                if after_dir == 'compra' and buy_cnt <= sell_cnt:
                    return False
                if after_dir == 'venda' and sell_cnt <= buy_cnt:
                    return False
            self._pending_pv_use = valid_pv_idx
            return True

        # ========== Retracao POC PV / PC ==========
        # Paridade com Oraculo. Modos aproximar/tocar/romper combinaveis.
        # PV = resistencia (default c0_dir=compra, invalida se close>POC).
        # PC = suporte (default c0_dir=venda, invalida se close<POC).
        if ctype in ('Retracao POC PV', 'Retracao POC PC'):
            prog_type = 'PC' if ctype == 'Retracao POC PC' else 'PV'
            try:
                min_levels = int(cond.get('min_pct', 1) or 1)
            except (ValueError, TypeError):
                min_levels = 1
            if min_levels < 1:
                min_levels = 1
            has_any_mode = ('mode_aproximar' in cond or 'mode_tocar' in cond
                            or 'mode_romper' in cond)
            mode_aprox = bool(cond.get('mode_aproximar', False))
            mode_tocar = bool(cond.get('mode_tocar', False))
            mode_romper = bool(cond.get('mode_romper', False))
            if not has_any_mode:
                try:
                    old_prox = int(cond.get('proximity_levels', 0) or 0)
                except (ValueError, TypeError):
                    old_prox = 0
                if old_prox > 0:
                    mode_aprox = mode_tocar = mode_romper = True
                else:
                    mode_tocar = True
                    mode_romper = True
            try:
                aprox_n = int(cond.get('aproximar_levels',
                                        cond.get('proximity_levels', 3)) or 3)
            except (ValueError, TypeError):
                aprox_n = 3
            try:
                romper_m = int(cond.get('romper_levels', 1) or 1)
            except (ValueError, TypeError):
                romper_m = 1
            try:
                max_triggers = int(cond.get('max_triggers', 1) or 1)
            except (ValueError, TypeError):
                max_triggers = 1
            try:
                delta_block_pct = float(
                    cond.get('forming_delta_block_pct', 0) or 0)
            except (ValueError, TypeError):
                delta_block_pct = 0.0
            if aprox_n < 1:
                aprox_n = 1
            if romper_m < 1:
                romper_m = 1
            if max_triggers < 1:
                max_triggers = 1
            # Backtester nao tem forming — se eval_mode='forming' puro,
            # skip (condicao so avalia em tempo real no Oraculo).
            _em = cond.get('eval_mode')
            if _em not in ('closed', 'forming', 'both'):
                _em = 'both' if cond.get('use_forming', False) else 'closed'
            if _em == 'forming':
                return False
            if not (mode_aprox or mode_tocar or mode_romper):
                return False
            default_dir = 'venda' if prog_type == 'PC' else 'compra'
            c0_dir = str(cond.get('c0_dir', default_dir)).lower()
            delta = cl.get('delta', 0)
            # Filtro anti-breakout (paridade com Oraculo)
            if delta_block_pct > 0:
                crit = self.engine.criterion if getattr(self, 'engine', None) else 1500.0
                threshold = (delta_block_pct / 100.0) * crit
                if prog_type == 'PV' and delta >= threshold:
                    return False
                if prog_type == 'PC' and delta <= -threshold:
                    return False
            dir_ok = False
            if c0_dir == 'compra' and delta > 0:
                dir_ok = True
            elif c0_dir == 'venda' and delta < 0:
                dir_ok = True
            elif c0_dir == 'ambos':
                dir_ok = delta != 0
            if not dir_ok:
                return False
            is_buy = delta > 0
            analyzer = self.engine.analyzer if getattr(self, 'engine', None) else None
            if analyzer is None:
                return False
            if prog_type == 'PV':
                used = getattr(self, '_used_pv_indices', set())
                fire_counts = getattr(self, '_retracao_pv_fire_counts', {})
            else:
                used = getattr(self, '_used_pc_indices', set())
                fire_counts = getattr(self, '_retracao_pc_fire_counts', {})
            MAX_PROG_DIST = 80
            prog_indices = [idx for idx, tp in getattr(analyzer, 'progressions', [])
                            if tp == prog_type and idx < cluster_idx
                            and (cluster_idx - idx) <= MAX_PROG_DIST]
            prog_indices.sort(reverse=True)
            ps = self.engine.price_step if getattr(self, 'engine', None) else 0.150
            half = 0.5 * ps

            def _match(ref, poc, buy_side):
                if buy_side:
                    if mode_aprox:
                        if poc - (aprox_n + 0.5) * ps <= ref < poc - half:
                            return True
                    if mode_tocar:
                        if poc - half <= ref <= poc + half:
                            return True
                    if mode_romper:
                        if ref >= poc + (romper_m - 0.5) * ps:
                            return True
                else:
                    if mode_aprox:
                        if poc + half < ref <= poc + (aprox_n + 0.5) * ps:
                            return True
                    if mode_tocar:
                        if poc - half <= ref <= poc + half:
                            return True
                    if mode_romper:
                        if ref <= poc - (romper_m - 0.5) * ps:
                            return True
                return False

            valid_idx = None
            for prog_idx in prog_indices:
                if prog_idx in used:
                    continue
                if fire_counts.get(prog_idx, 0) >= max_triggers:
                    continue
                prog_cl = clusters[prog_idx]
                prog_poc = prog_cl.get('poc', 0)
                if prog_poc <= 0:
                    continue
                # Invalidacao espelhada por tipo
                invalidated = False
                if prog_type == 'PV':
                    for j in range(prog_idx + 1, cluster_idx):
                        if clusters[j].get('close', 0) > prog_poc:
                            invalidated = True
                            break
                else:  # PC
                    for j in range(prog_idx + 1, cluster_idx):
                        cj_close = clusters[j].get('close', 0)
                        if cj_close > 0 and cj_close < prog_poc:
                            invalidated = True
                            break
                if invalidated:
                    continue
                if prog_type == 'PV':
                    ref_c0 = cl.get('high', 0) if is_buy else cl.get('close', 0)
                else:
                    ref_c0 = cl.get('low', 0) if (not is_buy) else cl.get('close', 0)
                if not _match(ref_c0, prog_poc, is_buy):
                    continue
                levels = cl.get('level_data', [])
                if prog_type == 'PV':
                    cnt = sum(1 for lv in levels
                              if (lv.get('price', lv.get('p', 0))
                                  >= prog_poc - (aprox_n + 0.5) * ps))
                else:
                    cnt = sum(1 for lv in levels
                              if (lv.get('price', lv.get('p', 0)) > 0
                                  and lv.get('price', lv.get('p', 0))
                                  <= prog_poc + (aprox_n + 0.5) * ps))
                if cnt < min_levels:
                    continue
                buy_type = str(cond.get('buy_type', 'qualquer')).lower()
                if is_buy and buy_type != 'qualquer':
                    c0_tp = None
                    for e_idx, e_tp, _pct in getattr(analyzer, 'exc_aus', []):
                        if e_idx == cluster_idx and e_tp in ('EC', 'AC'):
                            c0_tp = e_tp
                            break
                    if buy_type == 'ec' and c0_tp != 'EC':
                        continue
                    if buy_type == 'ac' and c0_tp != 'AC':
                        continue
                    if buy_type == 'ambos' and c0_tp not in ('EC', 'AC'):
                        continue
                # Filtros do POC do PV/PC referenciado (paridade Oraculo)
                if not self._retracao_check_ref_poc_filters(cond, prog_cl, ps):
                    continue
                valid_idx = prog_idx
                break
            if valid_idx is None:
                return False
            if prog_type == 'PV':
                self._pending_pv_use = valid_idx
                self._pending_retracao_pv = valid_idx
            else:
                # Snap-block (paridade Oraculo): se flag ON e cluster
                # pc_idx-1 tem swing-low ativo ou ultimo fundo cuja linha
                # passa pelo seu range vertical, BLOQUEIA a ordem.
                if cond.get('snap_swing_fundo', False):
                    blk_price = self._retracao_pc_snap_anterior(
                        valid_idx, cluster_idx, clusters)
                    if blk_price is not None:
                        return False
                self._pending_retracao_pc = valid_idx
            self._pending_retracao_max = max_triggers
            return True

        # ========== Pavio Superior / Inferior com N Niveis (direcao tanto faz) ==========
        if ctype in ('Pavio Superior com N Niveis', 'Pavio Inferior com N Niveis'):
            try:
                n_expected = int(cond.get('min_pct', 0) or 0)
            except (ValueError, TypeError):
                n_expected = 0
            if n_expected <= 0:
                return False
            ps = self.engine.price_step if getattr(self, 'engine', None) else 0.150
            op = cl.get('open', 0)
            cs = cl.get('close', 0)
            body_top = max(op, cs)
            body_bot = min(op, cs)
            levels = cl.get('level_data', [])
            if ctype == 'Pavio Superior com N Niveis':
                count = sum(1 for lv in levels
                            if lv.get('p', 0) > body_top + ps * 0.5)
            else:
                count = sum(1 for lv in levels
                            if lv.get('p', 0) < body_bot - ps * 0.5)
            return count == n_expected

        # ========== Ausencia Compra na PV ==========
        # Paridade Oraculo. C0 e cluster AC cujo range vertical sobrepoe
        # range de PV passada ainda valida (close posterior nao rompeu POC).
        if ctype == 'Ausencia Compra na PV':
            is_ac = False
            for e_idx, e_tp, _pct in getattr(analyzer, 'exc_aus', []):
                if e_idx == target and e_tp == 'AC':
                    is_ac = True
                    break
            if not is_ac:
                return False
            c0_low = cl.get('low', 0)
            c0_high = cl.get('high', 0)
            if c0_low <= 0 or c0_high <= 0 or c0_low > c0_high:
                return False
            MAX_PV_DIST = 80
            progs = getattr(analyzer, 'progressions', [])
            for prog_idx, prog_tp in progs:
                if prog_tp != 'PV':
                    continue
                if prog_idx >= target:
                    continue
                if (target - prog_idx) > MAX_PV_DIST:
                    continue
                if prog_idx >= len(clusters):
                    continue
                pv_cl = clusters[prog_idx]
                pv_low = pv_cl.get('low', 0)
                pv_high = pv_cl.get('high', 0)
                pv_poc = pv_cl.get('poc', 0)
                if (pv_low <= 0 or pv_high <= 0 or pv_low > pv_high
                        or pv_poc <= 0):
                    continue
                invalidated = False
                for j in range(prog_idx + 1, target):
                    if j >= len(clusters):
                        break
                    cj_close = clusters[j].get('close', 0)
                    if cj_close > 0 and cj_close > pv_poc:
                        invalidated = True
                        break
                if invalidated:
                    continue
                if c0_low <= pv_high and c0_high >= pv_low:
                    return True
            return False

        # ========== Forming Toca Topo / Fundo (paridade aproximada) ==========
        # Backtester nao tem forming. Avalia como: "o cluster atual
        # tocou uma linha ativa AS OF o cluster anterior" — ou seja,
        # simula que o forming deste cluster encostou na linha antes
        # dele fechar. Entry = preco da linha via _pending_toque_price.
        if ctype in ('Forming Toca Topo', 'Forming Toca Fundo'):
            is_topo = (ctype == 'Forming Toca Topo')
            if cluster_idx <= 0:
                return False
            last_idx = cluster_idx - 1  # C0 = cluster anterior (ultimo fechado)
            analyzer = self.engine.analyzer if getattr(self, 'engine', None) else None
            if analyzer is None:
                return False
            # Requer AC (topo) ou AV (fundo) no ultimo fechado
            if bool(cond.get('require_ac_av', True)):
                need = 'AC' if is_topo else 'AV'
                has = any(
                    e_idx == last_idx and e_tp == need
                    for e_idx, e_tp, _pct in getattr(analyzer, 'exc_aus', []))
                if not has:
                    return False
            cur_high = cl.get('high', 0)
            cur_low = cl.get('low', 0)
            candidates = []
            n_prev = cluster_idx  # clusters[0:cluster_idx] existiam antes
            if is_topo:
                # Ultimo Topo ativo AS OF last_idx
                try:
                    segs = analyzer.get_top_segments() or []
                    for _s, _e, price in segs:
                        if _s <= last_idx and (_e is None or _e >= last_idx):
                            if price and cur_high >= price:
                                candidates.append(price)
                            break
                except Exception:
                    pass
                # Swing highs ativos (nao rompidos por cluster ate last_idx)
                for sw_idx, sw_price in getattr(analyzer, 'swing_highs', []):
                    if sw_idx > last_idx:
                        continue
                    rompido = False
                    for j in range(sw_idx + 1, n_prev):
                        if clusters[j].get('close', 0) > sw_price:
                            rompido = True
                            break
                    if rompido:
                        continue
                    if cur_high >= sw_price:
                        candidates.append(sw_price)
                if not candidates:
                    return False
                line_price = min(candidates)
            else:
                try:
                    segs = analyzer.get_bottom_segments() or []
                    for _s, _e, price in segs:
                        if _s <= last_idx and (_e is None or _e >= last_idx):
                            if price and cur_low <= price:
                                candidates.append(price)
                            break
                except Exception:
                    pass
                for sw_idx, sw_price in getattr(analyzer, 'swing_lows', []):
                    if sw_idx > last_idx:
                        continue
                    rompido = False
                    for j in range(sw_idx + 1, n_prev):
                        if clusters[j].get('close', 0) < sw_price:
                            rompido = True
                            break
                    if rompido:
                        continue
                    if cur_low <= sw_price:
                        candidates.append(sw_price)
                if not candidates:
                    return False
                line_price = max(candidates)
            self._pending_toque_price = line_price
            return True

        # ========== Pavio Superior/Inferior com Padrao ==========
        if ctype in ('Pavio Superior com Padrao', 'Pavio Inferior com Padrao'):
            pat_raw = str(cond.get('wick_pattern', '') or '').strip().upper()
            if not pat_raw:
                return False
            tokens = [t.strip() for t in pat_raw.split(',') if t.strip()]
            if not tokens:
                return False
            if any(t not in ('V', 'C', '*') for t in tokens):
                return False
            n_expected = len(tokens)
            ps = self.engine.price_step if getattr(self, 'engine', None) else 0.150
            levels = cl.get('level_data', [])
            if not levels:
                return False
            op = cl.get('open', 0)
            cs = cl.get('close', 0)
            body_top = max(op, cs)
            body_bot = min(op, cs)
            upper = ctype == 'Pavio Superior com Padrao'
            if upper:
                wick_lvs = [lv for lv in levels if lv.get('p', 0) > body_top + ps * 0.5]
                wick_lvs.sort(key=lambda lv: lv.get('p', 0))
            else:
                wick_lvs = [lv for lv in levels if lv.get('p', 0) < body_bot - ps * 0.5]
                wick_lvs.sort(key=lambda lv: -lv.get('p', 0))
            if len(wick_lvs) != n_expected:
                return False
            for tok, lv in zip(tokens, wick_lvs):
                a = lv.get('ask', 0) or 0
                b = lv.get('bid', 0) or 0
                if tok == '*':
                    continue
                if tok == 'C' and a < b:
                    return False
                if tok == 'V' and b < a:
                    return False
            return True

        return False  # tipo nao reconhecido

    def _retracao_check_ref_poc_filters(self, cond, prog_cl, ps):
        """Filtros do POC do PV/PC referenciado (paridade Oraculo).
        Retorna True se passa em todos, False se algum bloqueia.

        Filtros (todos opcionais; default = nao filtra):
        - ref_poc_position: 'qualquer'|'ultimo nivel'|'primeiro nivel'|
                            'pavio acima'|'pavio abaixo'
        - ref_poc_offset: int -3..+3
        - ref_poc_or_pavio: bool
        - ref_poc_dir: 'qualquer'|'compra'|'venda'
        - ref_poc_vol_pct: int 0-100
        - ref_empty_first_1/2/3, ref_empty_last_1/2/3: bool
        """
        poc = prog_cl.get('poc', 0)
        high = prog_cl.get('high', 0)
        low = prog_cl.get('low', 0)
        cl_open = prog_cl.get('open', 0)
        cl_close = prog_cl.get('close', 0)
        levels = prog_cl.get('level_data', [])
        if poc <= 0 or high <= low or ps <= 0:
            return True
        half = 0.5 * ps
        body_top = max(cl_open, cl_close)
        body_bot = min(cl_open, cl_close)
        if cl_close > cl_open:
            into_from_close = -1
            into_from_open = +1
        elif cl_close < cl_open:
            into_from_close = +1
            into_from_open = -1
        else:
            into_from_close = 0
            into_from_open = 0

        # Posicao + Offset + OU pavio
        position = str(cond.get('ref_poc_position', 'qualquer')).lower()
        try:
            offset = int(cond.get('ref_poc_offset', 0) or 0)
        except (ValueError, TypeError):
            offset = 0
        or_pavio = bool(cond.get('ref_poc_or_pavio', False))

        def _poc_in_pavio():
            return (poc > body_top + half) or (poc < body_bot - half)

        def _check_position():
            if position == 'qualquer':
                return True
            if position == 'pavio acima':
                return poc > body_top + half
            if position == 'pavio abaixo':
                return poc < body_bot - half
            if position == 'ultimo nivel':
                if cl_close > cl_open:
                    target = cl_close + offset * ps
                elif cl_close < cl_open:
                    target = cl_close - offset * ps
                else:
                    target = cl_close
                return abs(poc - target) <= half
            if position == 'primeiro nivel':
                if cl_close > cl_open:
                    target = cl_open - offset * ps
                elif cl_close < cl_open:
                    target = cl_open + offset * ps
                else:
                    target = cl_open
                return abs(poc - target) <= half
            return False

        if position != 'qualquer':
            position_ok = _check_position()
            if not position_ok:
                if or_pavio and _poc_in_pavio():
                    pass
                else:
                    return False

        # Tipo de POC
        ref_dir = str(cond.get('ref_poc_dir', 'qualquer')).lower()
        if ref_dir in ('compra', 'venda'):
            poc_lv = None
            for lv in levels:
                lv_price = lv.get('price', lv.get('p', 0))
                if abs(lv_price - poc) <= half:
                    poc_lv = lv
                    break
            if poc_lv is None:
                return False
            ask_v = int(poc_lv.get('ask', 0) or 0)
            bid_v = int(poc_lv.get('bid', 0) or 0)
            if ref_dir == 'compra' and not (ask_v > bid_v):
                return False
            if ref_dir == 'venda' and not (bid_v > ask_v):
                return False

        # Niveis vazios
        empty_flags = {
            'first_1': bool(cond.get('ref_empty_first_1', False)),
            'first_2': bool(cond.get('ref_empty_first_2', False)),
            'first_3': bool(cond.get('ref_empty_first_3', False)),
            'last_1': bool(cond.get('ref_empty_last_1', False)),
            'last_2': bool(cond.get('ref_empty_last_2', False)),
            'last_3': bool(cond.get('ref_empty_last_3', False)),
        }
        if any(empty_flags.values()):
            existing = set()
            for lv in levels:
                ask_v = int(lv.get('ask', 0) or 0)
                bid_v = int(lv.get('bid', 0) or 0)
                if (ask_v + bid_v) > 0:
                    lv_price = lv.get('price', lv.get('p', 0))
                    idx = round((lv_price - low) / ps)
                    existing.add(idx)
            high_idx = round((high - low) / ps)
            close_idx = round((cl_close - low) / ps)
            open_idx = round((cl_open - low) / ps)

            def _is_empty_at(grid_idx):
                if grid_idx < 0 or grid_idx > high_idx:
                    return True
                return grid_idx not in existing

            for n in (1, 2, 3):
                key = f'first_{n}'
                if not empty_flags[key]:
                    continue
                target_idx = open_idx + (n - 1) * into_from_open
                if not _is_empty_at(target_idx):
                    return False
            for n in (1, 2, 3):
                key = f'last_{n}'
                if not empty_flags[key]:
                    continue
                target_idx = close_idx + (n - 1) * into_from_close
                if not _is_empty_at(target_idx):
                    return False

        # Vol POC%
        try:
            need_vol_pct = float(cond.get('ref_poc_vol_pct', 0) or 0)
        except (ValueError, TypeError):
            need_vol_pct = 0.0
        if need_vol_pct > 0:
            total = 0
            poc_vol = 0
            for lv in levels:
                ask_v = int(lv.get('ask', 0) or 0)
                bid_v = int(lv.get('bid', 0) or 0)
                vol = ask_v + bid_v
                total += vol
                lv_price = lv.get('price', lv.get('p', 0))
                if abs(lv_price - poc) <= half:
                    poc_vol = vol
            if total <= 0:
                return False
            actual_pct = (poc_vol / total) * 100.0
            if actual_pct < need_vol_pct:
                return False

        return True

    @staticmethod
    def _gamma_is_merged(gc):
        """Paridade com Oraculo: True = mesclada com regulares, False = standalone.
        Retrocompat: condicoes antigas sem 'merged' nem 'direction' = mescladas."""
        if 'merged' in gc:
            return bool(gc.get('merged'))
        return 'direction' not in gc

    def _eval_gamma_condition(self, gc, cluster_idx, clusters):
        """Avalia condicao gamma (paridade com Oraculo._eval_gamma_condition).
        Usa self.engine.gamma_levels (setado em BacktesterVisual antes do run)."""
        # Leitura direta (single-threaded, sem necessidade de copia defensiva)
        gamma_levels = getattr(self.engine, 'gamma_levels', None) or []
        if not gamma_levels:
            return False

        try:
            cluster_num = int(gc.get('cluster_num', 0) or 0)
        except (ValueError, TypeError):
            cluster_num = 0
        target = cluster_idx - cluster_num
        if target < 0 or target >= len(clusters):
            return False
        cl = clusters[target]
        prev_cl = clusters[target - 1] if target > 0 else None

        line_type = gc.get('line_type', '')
        variant = gc.get('line_variant', 'qualquer')
        event = gc.get('event', 'Aproxima')
        if not line_type:
            return False

        matches = delta_ideal.find_matching_gamma_lines(
            gamma_levels, line_type, variant)
        if not matches:
            return False

        try:
            dist_val = float(gc.get('distance_value', 0) or 0)
        except (ValueError, TypeError):
            dist_val = 0.0
        dist_mode = gc.get('distance_mode', 'passos')
        ps = self.engine.price_step if self.engine.price_step > 0 else 0.15
        # pip_size e invariante por simbolo; cacheia para evitar custo por
        # cluster (get_symbol_info faz fallback potencialmente lento)
        symbol = getattr(self.engine, 'symbol', '') or 'XAUUSD'
        cache = getattr(self, '_pip_size_cache', None)
        if cache and cache[0] == symbol:
            pip_size = cache[1]
        else:
            try:
                sym_info = delta_ideal.get_symbol_info(symbol)
                pip_size = float(sym_info.get('pSize', 0.01) or 0.01)
            except Exception:
                pip_size = 0.01
            self._pip_size_cache = (symbol, pip_size)

        close = float(cl.get('close', 0) or 0)
        high = float(cl.get('high', 0) or 0)
        low = float(cl.get('low', 0) or 0)
        open_p = float(cl.get('open', 0) or 0)
        prev_close = float(prev_cl.get('close', 0) or 0) if prev_cl else 0

        for lv in matches:
            line_price = float(lv.get('price', 0) or 0)
            if line_price <= 0:
                continue

            if dist_mode == 'passos':
                threshold = dist_val * ps
                ref = close
            elif dist_mode == 'pips':
                threshold = dist_val * pip_size
                ref = close
            elif dist_mode == 'close':
                threshold = dist_val
                ref = close
            elif dist_mode == 'pavio':
                threshold = dist_val
                ref = high if line_price > close else low
            else:
                threshold = dist_val * ps
                ref = close

            ok = False
            if event == 'Aproxima':
                ok = abs(ref - line_price) <= threshold
            elif event == 'Toca':
                ok = low <= line_price <= high
            elif event == 'Rompe':
                if prev_cl is not None:
                    ok = ((prev_close <= line_price < close) or
                          (prev_close >= line_price > close))
            elif event == 'Reverte':
                touched = low <= line_price <= high
                if touched:
                    rejected_up = high >= line_price and close < line_price
                    rejected_dn = low <= line_price and close > line_price
                    ok = rejected_up or rejected_dn
            elif event == 'Preco Acima':
                ok = close > line_price
            elif event == 'Preco Abaixo':
                ok = close < line_price
            elif event == 'Cruza p/ cima':
                ok = open_p <= line_price < close
            elif event == 'Cruza p/ baixo':
                ok = open_p >= line_price > close

            if ok:
                return True
        return False

    def _calc_entry_price(self, strat, cluster_idx, clusters):
        """Calcula preco de entrada. Simplificado mas fiel."""
        entry_type = strat.get('entry_type', 'POC do Cluster')
        entry_cn = int(strat.get('entry_cluster', 0) or 0)
        target = cluster_idx - entry_cn
        if target < 0 or target >= len(clusters):
            return None
        cl = clusters[target]

        # Entry baseado no POC da PV da condicao Retracao POC PV
        if entry_type in ('POC da PV (Retracao)', 'POC da PV + N passos',
                          'POC da PV - N passos'):
            pv_idx = getattr(self, '_pending_retracao_pv', None)
            if pv_idx is None or pv_idx < 0 or pv_idx >= len(clusters):
                return None
            pv_poc = clusters[pv_idx].get('poc', 0)
            if pv_poc <= 0:
                return None
            steps = int(strat.get('entry_steps', 0) or 0)
            ps = self.engine.price_step
            if entry_type == 'POC da PV (Retracao)':
                return pv_poc
            if entry_type == 'POC da PV + N passos':
                return pv_poc + steps * ps
            if entry_type == 'POC da PV - N passos':
                return pv_poc - steps * ps

        # Entry no preco EXATO da linha tocada (Forming Toca Topo/Fundo)
        if entry_type == 'Preco do Toque':
            pt = getattr(self, '_pending_toque_price', None)
            if pt is None or pt <= 0:
                return None
            return pt

        # Espelho: entry baseado no POC da PC da condicao Retracao POC PC
        if entry_type in ('POC da PC (Retracao)', 'POC da PC + N passos',
                          'POC da PC - N passos'):
            pc_idx = getattr(self, '_pending_retracao_pc', None)
            if pc_idx is None or pc_idx < 0 or pc_idx >= len(clusters):
                return None
            pc_poc = clusters[pc_idx].get('poc', 0)
            if pc_poc <= 0:
                return None
            steps = int(strat.get('entry_steps', 0) or 0)
            ps = self.engine.price_step
            if entry_type == 'POC da PC (Retracao)':
                return pc_poc
            if entry_type == 'POC da PC + N passos':
                return pc_poc + steps * ps
            if entry_type == 'POC da PC - N passos':
                return pc_poc - steps * ps

        if 'POC' in entry_type:
            return cl.get('poc', cl['close'])
        if 'Abertura' in entry_type:
            return cl['open']
        if 'Fechamento' in entry_type:
            steps = int(strat.get('entry_steps', 0) or 0)
            ps = self.engine.price_step
            direction = strat.get('direction', 'BUY')
            base = cl['close']
            if direction == 'BUY':
                return base + steps * ps
            else:
                return base - steps * ps
        if 'High' in entry_type:
            return cl['high']
        if 'Low' in entry_type:
            return cl['low']
        return cl['close']

    def _calc_tp_sl(self, strat, cluster_idx, direction, entry, clusters):
        """Calcula TP e SL."""
        ps = self.engine.price_step
        tp_conds = strat.get('tp_conditions', [])
        sl_conds = strat.get('sl_conditions', [])

        # TP
        tp_prices = []
        for tpc in tp_conds:
            tp_type = tpc.get('type', '')
            val = int(tpc.get('value', 0) or 0)
            cn = int(tpc.get('cluster_num', 0) or 0)
            target = cluster_idx - cn
            if target < 0 or target >= len(clusters):
                continue
            cl = clusters[target]

            if tp_type == 'Pips fixos':
                pips = val * 0.001
                tp_prices.append(entry + pips if direction == 'BUY' else entry - pips)
            elif tp_type == 'Passos':
                tp_prices.append(entry + val * ps if direction == 'BUY' else entry - val * ps)
            elif tp_type == 'Close do Cluster N':
                tp_prices.append(cl['close'])
            elif tp_type == 'High do Cluster N':
                tp_prices.append(cl['high'])
            elif tp_type == 'Low do Cluster N':
                tp_prices.append(cl['low'])

        if not tp_prices:
            return None, None
        tp = min(tp_prices) if direction == 'BUY' else max(tp_prices)
        # Valida TP
        if direction == 'BUY' and tp <= entry:
            return None, None
        if direction == 'SELL' and tp >= entry:
            return None, None

        # SL
        if not strat.get('sl_enabled', True) or not sl_conds:
            return tp, None
        sl_prices = []
        for slc in sl_conds:
            sl_type = slc.get('type', '')
            val = int(slc.get('value', 0) or 0)
            cn = int(slc.get('cluster_num', 0) or 0)
            target = cluster_idx - cn
            if target < 0 or target >= len(clusters):
                continue
            cl = clusters[target]

            if sl_type == 'Pips fixos':
                pips = val * 0.001
                sl_prices.append(entry - pips if direction == 'BUY' else entry + pips)
            elif sl_type == 'Passos':
                sl_prices.append(entry - val * ps if direction == 'BUY' else entry + val * ps)
            elif sl_type == 'Close do Cluster N':
                sl_prices.append(cl['close'])
            elif sl_type == 'High do Cluster N':
                sl_prices.append(cl['high'])
            elif sl_type == 'Low do Cluster N':
                sl_prices.append(cl['low'])

        if not sl_prices:
            return tp, None
        sl = max(sl_prices) if direction == 'BUY' else min(sl_prices)
        return tp, sl

    def _eval_forming_condition_bt(self, fc, cl, prev_clusters, criterion, ps):
        """Avalia forming condition no backtester (APROXIMACAO).

        Clusters DELTA tem close == high (BUY) ou close == low (SELL),
        entao nao ha wick para detectar retrace. Em vez disso, checamos:
        1. O cluster atingiu a zona estimada de fechamento (range >= ref_body)
        2. O PROXIMO cluster inverte direcao (evidencia de retrace)

        cl = cluster atual, prev_clusters = anteriores.
        O campo _next_cl deve ser setado antes da chamada."""
        n = len(prev_clusters)
        if n < 1 or criterion <= 0:
            return False
        body_source = fc.get('body_source', 'C#0')
        body_type = fc.get('body_type', 'Corpo')
        if body_source.startswith('Media'):
            try:
                avg_n = int(body_source.split()[-1])
            except (ValueError, IndexError):
                avg_n = 5
            bodies = []
            for i in range(max(0, n - avg_n), n):
                ref = prev_clusters[i]
                if body_type == 'Corpo':
                    bodies.append(abs(ref['close'] - ref['open']))
                else:
                    bodies.append(ref['high'] - ref['low'])
            ref_body = sum(bodies) / len(bodies) if bodies else 0
        else:
            try:
                ref_cn = int(body_source.replace('C#', ''))
            except ValueError:
                ref_cn = 0
            ref_idx = n - 1 - ref_cn
            if ref_idx < 0 or ref_idx >= n:
                return False
            ref = prev_clusters[ref_idx]
            if body_type == 'Corpo':
                ref_body = abs(ref['close'] - ref['open'])
            else:
                ref_body = ref['high'] - ref['low']
        if ref_body <= 0:
            return False
        forming_dir = 'BUY' if cl['delta'] > 0 else 'SELL'
        if forming_dir == 'BUY':
            estimated_close = cl['open'] + ref_body
        else:
            estimated_close = cl['open'] - ref_body
        tolerance = fc.get('price_tolerance_steps', 1) * ps
        # NOTA: No backtester (APROXIMACAO), cl ja esta FECHADO. Clusters DELTA
        # fecham sempre com close == extremo (high em BUY, low em SELL) e com
        # delta >= criterion (100%+). Por isso NAO aplicamos:
        #   - overshoot check usando cl['close'] (sempre seria extremo, bloqueia)
        #   - delta_threshold_pct (cluster fechou, delta sempre >= criterion)
        # Essas checagens sao REALTIME-ONLY (Oraculo) onde o forming tem
        # delta parcial e close que ainda esta na zona.
        # 1. O cluster atingiu a zona estimada? (checa pelo high/low, nao close)
        if forming_dir == 'BUY':
            if cl['high'] < estimated_close - tolerance:
                return False
        else:
            if cl['low'] > estimated_close + tolerance:
                return False
        # 2. O proximo cluster inverte direcao? (evidencia de retrace)
        next_cl = cl.get('_next_cl')
        if next_cl is None:
            return False
        if forming_dir == 'BUY' and next_cl['delta'] >= 0:
            return False  # proximo tambem compra = sem retrace
        if forming_dir == 'SELL' and next_cl['delta'] <= 0:
            return False  # proximo tambem vende = sem retrace
        # 3. Trend filter: cluster anterior na mesma direcao com delta
        # forte = continuacao de tendencia, nao retrace.
        # Este filtro funciona no backtester porque checa PREV cluster,
        # nao o atual.
        trend_filter_pct = fc.get('trend_filter_pct', 80)
        if trend_filter_pct > 0 and n >= 1:
            prev = prev_clusters[n - 1]
            prev_delta = prev.get('delta', 0)
            prev_dir = 'BUY' if prev_delta > 0 else 'SELL'
            prev_pct = (abs(prev_delta) / criterion) * 100.0 if criterion > 0 else 0
            if prev_dir == forming_dir and prev_pct >= trend_filter_pct:
                return False  # trend continuation

        # 4. Absorcao explicita: mesmo check que no Oraculo. Usa level_data
        # do proprio cluster atual (que no backtester ja esta fechado, mas
        # os niveis sao os mesmos que o forming teria).
        try:
            min_abs = int(fc.get('min_absorption_levels', 0) or 0)
        except (ValueError, TypeError):
            min_abs = 0
        if min_abs > 0:
            region = fc.get('absorption_region', 'auto')
            levels = cl.get('level_data', []) or []
            hi = cl.get('high', 0)
            lo = cl.get('low', 0)
            rng = hi - lo
            if rng <= 0 or not levels:
                return False
            if region == 'auto':
                region_side = 'upper' if forming_dir == 'BUY' else 'lower'
                region_frac = 0.5
            else:
                parts = region.split('_')
                region_side = parts[0] if parts else 'upper'
                frac_str = parts[1] if len(parts) > 1 else 'half'
                region_frac = 1.0 / 3.0 if frac_str == 'third' else 0.5
            if region_side == 'upper':
                threshold = lo + rng * (1 - region_frac)
                level_filter = lambda p: p > threshold
                expected_is_red = (forming_dir == 'BUY')
            else:
                threshold = lo + rng * region_frac
                level_filter = lambda p: p < threshold
                expected_is_red = (forming_dir == 'BUY')
                if forming_dir == 'SELL':
                    expected_is_red = False
            count = 0
            for lv in levels:
                p = lv.get('price', lv.get('p', 0))
                if not level_filter(p):
                    continue
                a = lv.get('ask', 0) or 0
                b = lv.get('bid', 0) or 0
                if expected_is_red and b > a:
                    count += 1
                elif (not expected_is_red) and a > b:
                    count += 1
            if count < min_abs:
                return False

        return True

    def _calc_forming_tp_sl_bt(self, fc, which, direction, entry, ps):
        """Calcula TP ou SL para forming condition no backtester."""
        value = float(fc.get(f'{which}_value', 3) or 3)
        unit = fc.get(f'{which}_type', 'Passos')
        if unit == 'Passos':
            offset = value * ps
        elif unit == 'Pips fixos':
            offset = value * 0.001
        else:
            offset = value * ps
        if which == 'tp':
            return entry + offset if direction == 'BUY' else entry - offset
        else:
            return entry - offset if direction == 'BUY' else entry + offset

    def _check_order_conditions(self, strat, cluster_idx, tp, sl=None):
        """Verifica danger zones (paridade Oraculo). Cada condicao tem
        campo 'check' (TP / SL / Ambos) — default TP (backcompat).
        Retorna string da primeira zona bloqueadora ou None."""
        direction = strat.get('direction', 'BUY')
        order_conds = strat.get('order_conditions', [])
        if not order_conds:
            return None
        analyzer = self.engine.analyzer
        clusters = self.engine.analysis_clusters
        for oc in order_conds:
            oc_type = oc.get('type', '')
            check = str(oc.get('check', 'TP')).upper()
            if check not in ('TP', 'SL', 'AMBOS'):
                check = 'TP'
            zone = self._get_danger_zone(oc_type, cluster_idx, direction,
                                          clusters, analyzer)
            if zone:
                z_low, z_high = zone
                if check in ('TP', 'AMBOS') and tp is not None:
                    if z_low <= tp <= z_high:
                        return f"{oc_type} [TP {z_low:.3f}-{z_high:.3f}]"
                if check in ('SL', 'AMBOS') and sl is not None:
                    if z_low <= sl <= z_high:
                        return f"{oc_type} [SL {z_low:.3f}-{z_high:.3f}]"
        return None

    def _get_danger_zone(self, zone_type, cluster_idx, direction,
                          clusters, analyzer):
        """Resolve zona de perigo. Retorna (low, high) ou None."""
        n = len(clusters)
        if zone_type == 'EX.SAI Topo':
            for ex_idx, _ in analyzer.excess_top:
                pico_idx = ex_idx - 2
                if pico_idx >= cluster_idx:
                    continue
                if pico_idx < 0 or ex_idx >= n:
                    continue
                c_pico = clusters[pico_idx]
                c_v1 = clusters[ex_idx - 1] if ex_idx - 1 < n else c_pico
                c_v2 = clusters[ex_idx] if ex_idx < n else c_pico
                z_low = min(c_pico['low'], c_v1['low'], c_v2['low'])
                z_high = max(c_pico['high'], c_v1['high'], c_v2['high'])
                # Invalidacao
                invalidated = False
                for j in range(ex_idx + 1, min(cluster_idx + 1, n)):
                    cj = clusters[j]
                    if cj['delta'] > 0:
                        if (cj['high'] >= z_low and cj['low'] <= z_high and
                                cj.get('poc', cj['close']) > c_pico.get('poc', c_pico['close'])):
                            invalidated = True
                            break
                        if (cj['close'] > c_pico['close'] and
                                cj.get('poc', cj['close']) > c_pico.get('poc', c_pico['close'])):
                            invalidated = True
                            break
                if not invalidated:
                    return (z_low, z_high)

        elif zone_type == 'EX.SAI Fundo':
            for ex_idx, _ in analyzer.excess_bottom:
                vale_idx = ex_idx - 2
                if vale_idx >= cluster_idx:
                    continue
                if vale_idx < 0 or ex_idx >= n:
                    continue
                c_vale = clusters[vale_idx]
                c_c1 = clusters[ex_idx - 1] if ex_idx - 1 < n else c_vale
                c_c2 = clusters[ex_idx] if ex_idx < n else c_vale
                z_low = min(c_vale['low'], c_c1['low'], c_c2['low'])
                z_high = max(c_vale['high'], c_c1['high'], c_c2['high'])
                invalidated = False
                for j in range(ex_idx + 1, min(cluster_idx + 1, n)):
                    cj = clusters[j]
                    if cj['delta'] < 0:
                        if (cj['high'] >= z_low and cj['low'] <= z_high and
                                cj.get('poc', cj['close']) < c_vale.get('poc', c_vale['close'])):
                            invalidated = True
                            break
                        if (cj['close'] < c_vale['close'] and
                                cj.get('poc', cj['close']) < c_vale.get('poc', c_vale['close'])):
                            invalidated = True
                            break
                if not invalidated:
                    return (z_low, z_high)

        elif zone_type == 'Excesso de Compra':
            for eidx, etp, _ in analyzer.exc_aus:
                if etp != 'EC' or eidx >= cluster_idx:
                    continue
                cl = clusters[eidx]
                z_low, z_high = cl['low'], cl['high']
                invalidated = False
                for j in range(eidx + 1, min(cluster_idx + 1, n)):
                    cj = clusters[j]
                    if cj['delta'] < 0 and cj['high'] >= z_low and cj['low'] <= z_high:
                        invalidated = True
                        break
                if not invalidated:
                    return (z_low, z_high)

        elif zone_type == 'Excesso de Oferta':
            for eidx, etp, _ in analyzer.exc_aus:
                if etp != 'EV' or eidx >= cluster_idx:
                    continue
                cl = clusters[eidx]
                z_low, z_high = cl['low'], cl['high']
                invalidated = False
                for j in range(eidx + 1, min(cluster_idx + 1, n)):
                    cj = clusters[j]
                    if cj['delta'] > 0 and cj['high'] >= z_low and cj['low'] <= z_high:
                        invalidated = True
                        break
                if not invalidated:
                    return (z_low, z_high)

        elif zone_type == 'Ultimo Topo':
            segs = analyzer.get_top_segments()
            if segs:
                last = segs[-1]
                s_idx = last[0]
                if s_idx < cluster_idx and s_idx < n:
                    cl = clusters[s_idx]
                    return (cl['low'], cl['high'])

        elif zone_type == 'Ultimo Fundo':
            segs = analyzer.get_bottom_segments()
            if segs:
                last = segs[-1]
                s_idx = last[0]
                if s_idx < cluster_idx and s_idx < n:
                    cl = clusters[s_idx]
                    return (cl['low'], cl['high'])

        return None

    def _check_close_conditions(self, order, forming_levels, max_vol, clusters):
        """Verifica close conditions de emergencia contra forming levels."""
        strat = next((s for s in self._strategies
                      if s.get('name') == order.get('strategy')), None)
        if not strat:
            return False
        close_conds = strat.get('close_conditions', [])
        if not close_conds:
            return False

        for cc in close_conds:
            if self._eval_close_condition(cc, order, forming_levels,
                                           max_vol, clusters):
                return True
        return False

    def _eval_close_condition(self, cc, order, forming_levels, max_vol, clusters):
        """Avalia UMA close condition contra forming levels."""
        min_pct = cc.get('min_pct', 50)
        level_dir = cc.get('level_dir', 'qualquer')
        position = cc.get('position', 'acima')
        ref_type = cc.get('ref_type', 'POC')
        ref_cn = int(cc.get('ref_cluster', 0))
        opened_idx = order.get('opened_idx', 0)
        target = opened_idx - ref_cn
        if target < 0 or target >= len(clusters):
            return False
        cl = clusters[target]

        # Resolve ref price + offset de passos
        if ref_type == 'POC':
            ref_price = cl.get('poc', cl['close'])
        elif ref_type == 'Abertura':
            ref_price = cl['open']
        elif ref_type == 'Fechamento':
            ref_price = cl['close']
        elif ref_type == 'High':
            ref_price = cl['high']
        elif ref_type == 'Low':
            ref_price = cl['low']
        else:
            ref_price = cl['close']
        # Aplica offset de passos (+/- passos sobre a referencia)
        ref_steps = int(cc.get('ref_steps', 0) or 0)
        if ref_steps:
            ref_price += ref_steps * self.engine.price_step

        matching = []
        for lv in forming_levels:
            total = lv['ask'] + lv['bid']
            if max_vol <= 0:
                continue
            w = (total / max_vol) * 100.0
            if w < min_pct:
                continue
            if level_dir == 'compra' and lv['ask'] <= lv['bid']:
                continue
            if level_dir == 'venda' and lv['bid'] <= lv['ask']:
                continue
            if position == 'acima' and lv['price'] <= ref_price:
                continue
            if position == 'abaixo' and lv['price'] >= ref_price:
                continue
            if position == 'acima N passos':
                pos_steps = int(cc.get('position_steps', 1))
                ps = self.engine.price_step
                if lv['price'] <= ref_price + pos_steps * ps:
                    continue
            if position == 'abaixo N passos':
                pos_steps = int(cc.get('position_steps', 1))
                ps = self.engine.price_step
                if lv['price'] >= ref_price - pos_steps * ps:
                    continue
            matching.append(lv)

        if not matching:
            return False

        extras = cc.get('extra_levels', [])
        if not extras:
            return True

        def _chain(prev, remaining):
            if not remaining:
                return True
            ext = remaining[0]
            for plv in prev:
                nxt = []
                for lv in forming_levels:
                    if lv['price'] == plv['price']:
                        continue
                    total = lv['ask'] + lv['bid']
                    if max_vol <= 0:
                        continue
                    w = (total / max_vol) * 100.0
                    if w < ext.get('min_pct', 50):
                        continue
                    if ext.get('rel') == 'acima' and lv['price'] <= plv['price']:
                        continue
                    if ext.get('rel') == 'abaixo' and lv['price'] >= plv['price']:
                        continue
                    nxt.append(lv)
                if nxt and _chain(nxt, remaining[1:]):
                    return True
            return False

        return _chain(matching, extras)


# ============================================================
# UI PRINCIPAL
# ============================================================

class BacktesterVisual:
    """Interface grafica do backtester."""

    def __init__(self, root):
        self.root = root
        self.root.title("Morpheus - Backtester")
        self.root.configure(bg='#0a0a1a')
        self.root.geometry("1000x700")

        self._strat_builder = None
        self._strategies = []
        self._backtest_engine = None
        self._evaluator = None
        self._results = []
        self._gamma_levels = []
        self._symbol = ''

        self._build_ui()
        self._load_strategies()
        self._refresh_mt5_symbols()

    def _add_tooltip(self, widget, text):
        """Adiciona tooltip que aparece ~700ms apos o mouse parar no widget.
        Fecha ao sair (Leave), ao clicar (ButtonPress), ou quando o widget
        for destruido. Se um tooltip ja estiver aberto, fecha antes de abrir
        um novo pra nunca empilhar."""
        tip = {'id': None, 'win': None}

        def _close():
            if tip['id']:
                try:
                    widget.after_cancel(tip['id'])
                except Exception:
                    pass
                tip['id'] = None
            if tip['win']:
                try:
                    tip['win'].destroy()
                except Exception:
                    pass
                tip['win'] = None

        def _enter(_e):
            _close()  # garante que nao ha tooltip pendente nem aberto
            tip['id'] = widget.after(700, _show)

        def _leave(_e):
            _close()

        def _show():
            tip['id'] = None
            # Fecha se ja havia (paranoia) e recria
            if tip['win']:
                try:
                    tip['win'].destroy()
                except Exception:
                    pass
                tip['win'] = None
            try:
                tw = tk.Toplevel(widget)
                tw.wm_overrideredirect(True)
                tw.wm_geometry(f"+{widget.winfo_rootx()+20}+{widget.winfo_rooty()+28}")
                tk.Label(tw, text=text, font=('Consolas', 9), bg='#222244',
                         fg='#fff', padx=8, pady=5, relief='solid', borderwidth=1,
                         justify='left').pack()
                tip['win'] = tw
            except tk.TclError:
                pass

        widget.bind('<Enter>', _enter)
        widget.bind('<Leave>', _leave)
        # Clique em qualquer lugar do widget fecha o tooltip imediatamente
        widget.bind('<ButtonPress>', lambda _e: _close(), add='+')
        # Se o widget for destruido, limpa
        widget.bind('<Destroy>', lambda _e: _close(), add='+')

    def _build_ui(self):
        bg = '#0a0a1a'

        # Top bar
        top = tk.Frame(self.root, bg='#1a1a2e', pady=6)
        top.pack(fill='x')

        tk.Label(top, text="\U0001F4CA BACKTESTER VISUAL",
                 font=('Consolas', 14, 'bold'),
                 bg='#1a1a2e', fg='#88ccff').pack(side='left', padx=15)

        # CSV file
        file_frame = tk.Frame(top, bg='#1a1a2e')
        file_frame.pack(side='left', padx=10)
        tk.Label(file_frame, text="CSV:", font=('Consolas', 9),
                 bg='#1a1a2e', fg='#888').pack(side='left')
        self._csv_var = tk.StringVar(value="(nenhum)")
        tk.Label(file_frame, textvariable=self._csv_var, font=('Consolas', 9),
                 bg='#1a1a2e', fg='#ffcc66', width=40, anchor='w').pack(side='left', padx=4)
        btn_csv = tk.Button(file_frame, text="ABRIR CSV", command=self._open_csv,
                  bg='#1a4a1a', fg='#88ffaa', relief='flat', padx=8,
                  font=('Consolas', 9, 'bold'))
        btn_csv.pack(side='left', padx=4)
        self._add_tooltip(btn_csv,
            "Abre arquivo CSV de ticks para backtest offline.\n"
            "Formato esperado: time,bid,ask,last,volume,flags\n"
            "Util quando voce ja tem dados exportados (nao precisa do MT5).")

        tk.Frame(file_frame, bg='#333', width=1).pack(side='left', fill='y', padx=6)

        # Puxar do MT5 direto — seletor de servidor
        from super_terminal import find_all_mt5_installations
        self._mt5_installations = find_all_mt5_installations()
        _mt5_names = [name for name, path in self._mt5_installations]
        # Prefere EXNESS (tem mais historico em cache normalmente). Caso nao
        # exista, cai no primeiro da lista.
        _default_mt5 = ''
        if _mt5_names:
            _default_mt5 = _mt5_names[0]
            for _n in _mt5_names:
                if 'EXNESS' in _n.upper():
                    _default_mt5 = _n
                    break
        self._mt5_server_var = tk.StringVar(value=_default_mt5)
        _mt5_srv_combo = ttk.Combobox(file_frame, textvariable=self._mt5_server_var,
            width=16, font=('Consolas', 8), state='readonly', values=_mt5_names)
        _mt5_srv_combo.pack(side='left', padx=(4, 2))
        _mt5_srv_combo.bind('<<ComboboxSelected>>', lambda e: self._refresh_mt5_symbols())
        self._add_tooltip(_mt5_srv_combo,
            "Instalacao MT5 de onde puxar os ticks.\n"
            "Cada instalacao tem seu proprio cache local.\n"
            "Escolha a que esta logada no broker com historico disponivel.")

        tk.Label(file_frame, text="Ativo:", font=('Consolas', 8),
                 bg='#1a1a2e', fg='#888').pack(side='left', padx=(4, 2))
        self._mt5_sym_var = tk.StringVar(value='XAUUSDm')
        self._mt5_sym_combo = ttk.Combobox(file_frame, textvariable=self._mt5_sym_var,
                 width=10, font=('Consolas', 9))
        self._mt5_sym_combo.pack(side='left', padx=2)
        self._add_tooltip(self._mt5_sym_combo,
            "Simbolo do ativo a puxar (ex: XAUUSDm, BTCUSDm).\n"
            "Lista vem dos simbolos visiveis no Market Watch do MT5.\n"
            "Se nao aparece, adicione no Market Watch e clique no refresh.")

        btn_refresh = tk.Button(file_frame, text="\u21BB", command=self._refresh_mt5_symbols,
                  bg='#1a1a2e', fg='#88ccff', relief='flat',
                  font=('Consolas', 10))
        btn_refresh.pack(side='left', padx=0)
        self._add_tooltip(btn_refresh,
            "Recarrega a lista de simbolos do MT5 selecionado.\n"
            "Use apos trocar de servidor ou adicionar simbolos no Market Watch.")

        tk.Label(file_frame, text="De:", font=('Consolas', 8),
                 bg='#1a1a2e', fg='#888').pack(side='left', padx=(6, 2))
        self._mt5_from_var = tk.StringVar(value='01/04/2026')
        ent_from = tk.Entry(file_frame, textvariable=self._mt5_from_var, width=10,
                 font=('Consolas', 9), bg='#1a1a3e', fg='#fff',
                 insertbackground='#fff', relief='flat', justify='center')
        ent_from.pack(side='left', padx=2)
        self._add_tooltip(ent_from,
            "Data inicial do range de ticks (dd/mm/aaaa).\n"
            "Dias sem historico cacheado retornam 0 ticks silenciosamente.\n"
            "Limite real depende do broker e do cache do terminal MT5.")

        tk.Label(file_frame, text="Ate:", font=('Consolas', 8),
                 bg='#1a1a2e', fg='#888').pack(side='left', padx=(6, 2))
        self._mt5_to_var = tk.StringVar(value='10/04/2026')
        ent_to = tk.Entry(file_frame, textvariable=self._mt5_to_var, width=10,
                 font=('Consolas', 9), bg='#1a1a3e', fg='#fff',
                 insertbackground='#fff', relief='flat', justify='center')
        ent_to.pack(side='left', padx=2)
        self._add_tooltip(ent_to,
            "Data final do range de ticks (dd/mm/aaaa, inclusive).")

        btn_fetch = tk.Button(file_frame, text="PUXAR DO MT5", command=self._fetch_mt5,
                  bg='#4a1a4a', fg='#ff88ff', relief='flat', padx=8,
                  font=('Consolas', 9, 'bold'))
        btn_fetch.pack(side='left', padx=4)
        self._add_tooltip(btn_fetch,
            "Baixa ticks do range De/Ate usando mt5.copy_ticks_range.\n"
            "Puxa dia a dia pra nao estourar memoria.\n"
            "Se vier com poucos dias: o cache do MT5 so tem o que foi baixado la.\n"
            "Forcar download: abra o grafico do ativo no MT5, aperte Home pra rolar.")

        # Botao estrategias
        btn_strat = tk.Button(top, text="ESTRATEGIAS", command=self._open_strategies,
                  bg='#1a4a1a', fg='#88ffaa', relief='flat', padx=12,
                  font=('Consolas', 10, 'bold'))
        btn_strat.pack(side='right', padx=10)
        self._add_tooltip(btn_strat,
            "Abre o StrategyBuilder para criar/editar estrategias:\n"
            "conditions (EC/AC/PV/etc), TP/SL, BE/trailing,\n"
            "forming conditions, sons, close conditions.")

        btn_log = tk.Button(top, text="\U0001F4CB LOG", command=self._open_entry_log,
                  bg='#1a3a4a', fg='#88ccff', relief='flat', padx=10,
                  font=('Consolas', 10, 'bold'))
        btn_log.pack(side='right', padx=4)
        self._add_tooltip(btn_log,
            "Abre o LogViewer com historico de ordens dos backtests.\n"
            "Clique 2x numa ordem pra reproduzir no grafico.")

        # Settings bar
        settings = tk.Frame(self.root, bg='#16213e', pady=4)
        settings.pack(fill='x')

        tk.Label(settings, text="Passo:", font=('Consolas', 9),
                 bg='#16213e', fg='#888').pack(side='left', padx=(15, 4))
        self._step_var = tk.StringVar(value=f"{PRICE_STEP:.3f}")
        ent_step = tk.Entry(settings, textvariable=self._step_var, width=7,
                 font=('Consolas', 9), bg='#1a1a3e', fg='#fff',
                 insertbackground='#fff', relief='flat', justify='center')
        ent_step.pack(side='left', padx=2)
        self._add_tooltip(ent_step,
            "PASSO DO PRECO (price_step)\n"
            "Espacamento dos niveis dentro de cada cluster.\n"
            "Valor na unidade do ativo (ex: 0.150 = 15 centavos p/ XAUUSD).\n"
            "Menor = mais niveis por cluster, mais granular.\n"
            "Deve ser >= spread pra nao contaminar niveis.")

        tk.Label(settings, text="Delta:", font=('Consolas', 9),
                 bg='#16213e', fg='#888').pack(side='left', padx=(10, 4))
        self._delta_var = tk.StringVar(value=str(CLUSTER_CRITERION))
        ent_delta = tk.Entry(settings, textvariable=self._delta_var, width=6,
                 font=('Consolas', 9), bg='#1a1a3e', fg='#fff',
                 insertbackground='#fff', relief='flat', justify='center')
        ent_delta.pack(side='left', padx=2)
        self._add_tooltip(ent_delta,
            "DELTA CRITERIO (cluster_criterion)\n"
            "Quando |sum_ask - sum_bid| >= Delta, o cluster fecha.\n"
            "Controla o 'tamanho' temporal/volumetrico do cluster.\n"
            "Default 1500 = ~10-12 niveis por cluster em XAUUSD.\n"
            "Mantenha proporcao com Passo pra niveis consistentes.")

        # --- Delta Ideal (ATR) ---
        tk.Frame(settings, bg='#444', width=1).pack(side='left', fill='y', padx=4)
        self._di_mode_var = tk.StringVar(value='Padrao Scalp')
        _di_combo = ttk.Combobox(settings, textvariable=self._di_mode_var,
            width=14, font=('Consolas', 8), state='readonly',
            values=delta_ideal.CALC_MODE_NAMES)
        _di_combo.pack(side='left', padx=1)
        self._add_tooltip(_di_combo,
            "MODO DE CALCULO DELTA IDEAL (ATR)\n"
            "12 presets = 3 grupos (C1, Padrao, C3) x 4 velocidades:\n"
            " - Scalp: operacoes curtas padrao (ATR M1)\n"
            " - Ansioso: 3x mais sensivel (clusters menores)\n"
            " - Micro: 3x menos sensivel (clusters maiores)\n"
            " - Day Trade: usa ATR M30 (operacoes mais longas)\n"
            "C1 = 1.5x fator, Padrao = 1.0x, C3 = 0.67x.\n"
            "Usado pelo ATZ manual e pelo modo 'Delta Ideal' auto.")

        btn_atz = tk.Button(settings, text="ATZ", command=self._on_atz_click,
                  fg='#00cccc', font=('Consolas', 9, 'bold'),
                  bg='#16213e', bd=0, activebackground='#2a3a5e')
        btn_atz.pack(side='left', padx=1)
        self._add_tooltip(btn_atz,
            "APLICAR DELTA IDEAL MANUAL (uma vez)\n"
            "Calcula ATR M1/M30 dos ticks ja carregados e preenche\n"
            "os campos Passo/Delta automaticamente.\n"
            "Usa o modo selecionado no dropdown ao lado.\n"
            "Durante o backtest: usa esses valores como ponto de partida.")

        self._di_stable_delta = 0  # baseline para threshold 15% (paridade Oraculo)
        tk.Frame(settings, bg='#444', width=1).pack(side='left', fill='y', padx=4)

        tk.Label(settings, text="Lote:", font=('Consolas', 9),
                 bg='#16213e', fg='#888').pack(side='left', padx=(10, 4))
        self._lot_var = tk.StringVar(value="0.01")
        ent_lot = tk.Entry(settings, textvariable=self._lot_var, width=5,
                 font=('Consolas', 9), bg='#1a1a3e', fg='#fff',
                 insertbackground='#fff', relief='flat', justify='center')
        ent_lot.pack(side='left', padx=2)
        self._add_tooltip(ent_lot,
            "Tamanho da posicao em lotes MT5.\n"
            "XAUUSD: 0.01 = 1 oz, 0.10 = 10 oz, 1.00 = 100 oz.\n"
            "Usado so para calcular PnL em dolares.")

        tk.Frame(settings, bg='#333', width=1).pack(side='left', fill='y', padx=10)

        # Estrategia selecionada
        tk.Label(settings, text="Estrategia:", font=('Consolas', 9),
                 bg='#16213e', fg='#888').pack(side='left', padx=(0, 4))
        self._strat_combo = ttk.Combobox(settings, width=25, font=('Consolas', 9),
                                          state='readonly')
        self._strat_combo.pack(side='left', padx=2)
        self._add_tooltip(self._strat_combo,
            "Estrategia a testar no backtest.\n"
            "'(todas)' = roda todas as estrategias marcadas 'enabled'.\n"
            "Gerenciadas pelo botao ESTRATEGIAS (no topo).")

        tk.Frame(settings, bg='#333', width=1).pack(side='left', fill='y', padx=10)

        # Modo de backtest
        self._mode_var = tk.StringVar(value='fixo')
        modes_frame = tk.Frame(settings, bg='#16213e')
        modes_frame.pack(side='left', padx=4)
        _mode_tips = {
            'fixo': ("MODO FIXO\n"
                     "Usa Passo e Delta fixos (dos campos acima) durante todo\n"
                     "o backtest. Mais rapido. Reprodutivel."),
            'auto': ("MODO AUTO S/D\n"
                     "Auto-ajuste por VELOCIDADE de fechamento dos clusters.\n"
                     "Tenta manter ~25s/cluster ajustando Step/Delta.\n"
                     "Mesmo algoritmo do Oraculo em tempo real.\n"
                     "Cooldown 71s, fator 0.5x-3.0x, threshold 20%."),
            'auto_di': ("MODO DELTA IDEAL\n"
                        "Auto-ajuste por ATR (volatilidade).\n"
                        "Recalcula Step/Delta a cada 30s simulados usando o\n"
                        "modo do dropdown a esquerda. Threshold 15% para aplicar.\n"
                        "Paridade total com o Delta Ideal Auto do Oraculo."),
            'multi': ("MODO MULTI\n"
                      "Testa 5 combinacoes de Step/Delta na mesma estrategia:\n"
                      "  0.5x, 0.75x, 1x, 1.5x, 2x do valor atual.\n"
                      "Util pra encontrar o melhor Step/Delta.\n"
                      "Mais demorado: processa ticks 5 vezes.")
        }
        for val, txt in [('fixo', 'Fixo'), ('auto', 'Auto S/D'),
                          ('auto_di', 'Delta Ideal'), ('multi', 'Multi')]:
            rb = tk.Radiobutton(modes_frame, text=txt, variable=self._mode_var,
                          value=val, bg='#16213e', fg='#ccc',
                          selectcolor='#333', activebackground='#16213e',
                          font=('Consolas', 8))
            rb.pack(side='left', padx=2)
            self._add_tooltip(rb, _mode_tips[val])

        tk.Frame(settings, bg='#333', width=1).pack(side='left', fill='y', padx=10)

        # Spread dinamico (sempre ativo por padrao)
        self._spread_enabled_var = tk.BooleanVar(value=True)
        cb_spread = tk.Checkbutton(settings, text="Spread",
                       variable=self._spread_enabled_var,
                       bg='#16213e', fg='#ffaa66',
                       selectcolor='#333', activebackground='#16213e',
                       font=('Consolas', 8))
        cb_spread.pack(side='left', padx=2)
        self._add_tooltip(cb_spread,
            "LIGA SPREAD SIMULADO no custo das ordens.\n"
            "Desligado = entrada/saida sem spread (otimista, irreal).\n"
            "Ligado = ordens sofrem custo de spread no PnL.")

        self._spread_dynamic_var = tk.BooleanVar(value=True)
        cb_dyn = tk.Checkbutton(settings, text="Dinamico",
                       variable=self._spread_dynamic_var,
                       bg='#16213e', fg='#66ffaa',
                       selectcolor='#333', activebackground='#16213e',
                       font=('Consolas', 8))
        cb_dyn.pack(side='left', padx=2)
        self._add_tooltip(cb_dyn,
            "SPREAD DINAMICO (real por cluster)\n"
            "LIGADO: usa o spread REAL de cada cluster, extraido dos ticks\n"
            "    naquele momento. Mais fiel ao mercado real.\n"
            "DESLIGADO: usa o valor FIXO do campo ao lado pra todas as ordens.\n"
            "So tem efeito se 'Spread' estiver ligado.")

        self._spread_value_var = tk.StringVar(value='0.280')
        ent_spread = tk.Entry(settings, textvariable=self._spread_value_var, width=5,
                 font=('Consolas', 9), bg='#0a1a2a', fg='#ffaa66',
                 insertbackground='#ffaa66',
                 relief='flat')
        ent_spread.pack(side='left', padx=2)
        self._add_tooltip(ent_spread,
            "Valor FIXO do spread (na unidade do ativo).\n"
            "Ex: 0.280 = 28 centavos em XAUUSD.\n"
            "So usado se 'Dinamico' estiver DESLIGADO.")

        # Slippage (em pontos, ex: 200 = 0.20)
        self._slip_enabled_var = tk.BooleanVar(value=False)
        cb_slip = tk.Checkbutton(settings, text="Slip",
                       variable=self._slip_enabled_var,
                       bg='#16213e', fg='#ff8866',
                       selectcolor='#333', activebackground='#16213e',
                       font=('Consolas', 8))
        cb_slip.pack(side='left', padx=2)
        self._add_tooltip(cb_slip,
            "LIGA SLIPPAGE SIMULADO\n"
            "Simula desvio aleatorio do preco de entrada/saida\n"
            "por falha de execucao em mercado rapido.\n"
            "Deslizamento aleatorio com media igual ao valor, std = 50%.")

        self._slip_pts_var = tk.StringVar(value='200')
        ent_slip = tk.Entry(settings, textvariable=self._slip_pts_var, width=5,
                 font=('Consolas', 9), bg='#0a1a2a', fg='#ff8866',
                 insertbackground='#ff8866',
                 relief='flat')
        ent_slip.pack(side='left', padx=2)
        self._add_tooltip(ent_slip,
            "Slippage medio em PONTOS.\n"
            "1 ponto = tick_size (0.001 em XAUUSD).\n"
            "Ex: 200 = 0.200 de deslizamento medio (20 centavos).\n"
            "Std = 50% do valor (variabilidade razoavel).")

        tk.Label(settings, text="pts", font=('Consolas', 7),
                 bg='#16213e', fg='#666').pack(side='left')

        # Anomaly guard
        self._anomaly_guard_var = tk.BooleanVar(value=False)
        cb_anom = tk.Checkbutton(settings, text="Anomaly",
                       variable=self._anomaly_guard_var,
                       bg='#16213e', fg='#dd88ff',
                       selectcolor='#333', activebackground='#16213e',
                       font=('Consolas', 8))
        cb_anom.pack(side='left', padx=2)
        self._add_tooltip(cb_anom,
            "ANOMALY GUARD\n"
            "Detecta ticks anomalos (saltos absurdos de preco) e os filtra.\n"
            "Util se o CSV tem dados ruins ou ticks de rollover de contrato.\n"
            "Em dados MT5 Puxar normalmente nao e necessario.")

        tk.Frame(settings, bg='#333', width=1).pack(side='left', fill='y', padx=10)

        # Botao RUN
        btn_run = tk.Button(settings, text="\u25B6 RODAR BACKTEST", command=self._run_backtest,
                  bg='#4a1a4a', fg='#ff88ff', relief='flat', padx=14,
                  font=('Consolas', 10, 'bold'))
        btn_run.pack(side='left', padx=6)
        self._add_tooltip(btn_run,
            "Executa o backtest com as configuracoes acima.\n"
            "Processa ticks -> gera clusters -> avalia estrategias.\n"
            "Resultados aparecem nas abas (Resumo, Por Dia, Ordens).\n"
            "Roda em thread separada (UI fica responsiva).")

        # Status
        self._status_var = tk.StringVar(value="Carregue um CSV e selecione estrategia(s)")
        tk.Label(settings, textvariable=self._status_var, font=('Consolas', 8),
                 bg='#16213e', fg='#666').pack(side='right', padx=15)

        # Resultado area
        result_frame = tk.Frame(self.root, bg=bg)
        result_frame.pack(fill='both', expand=True, padx=10, pady=5)

        # Style global: fundo preto pra todas as Treeviews
        style = ttk.Style()
        style.theme_use('default')
        style.configure('BT.Treeview',
                        background='#000000',
                        foreground='#cccccc',
                        fieldbackground='#000000',
                        borderwidth=0,
                        rowheight=22,
                        font=('Consolas', 9))
        style.map('BT.Treeview',
                  background=[('selected', '#1a3a5a')],
                  foreground=[('selected', '#88ccff')])
        style.configure('BT.Treeview.Heading',
                        background='#1a1a1a',
                        foreground='#ffcc66',
                        relief='flat',
                        borderwidth=0,
                        font=('Consolas', 9, 'bold'))
        style.map('BT.Treeview.Heading',
                  background=[('active', '#2a2a2a')])
        style.configure('TNotebook', background='#0a0a1a', borderwidth=0)
        style.configure('TNotebook.Tab', background='#1a1a2e',
                        foreground='#888', padding=[10, 4],
                        font=('Consolas', 9))
        style.map('TNotebook.Tab',
                  background=[('selected', '#2a2a4a')],
                  foreground=[('selected', '#88ccff')])

        # Notebook pra abas
        self._nb = ttk.Notebook(result_frame)
        self._nb.pack(fill='both', expand=True, pady=(5, 0))

        # Aba: Resumo
        summary_tab = tk.Frame(self._nb, bg=bg)
        self._nb.add(summary_tab, text='Resumo')
        cols = ('strategy', 'trades', 'wins', 'losses', 'wr', 'pf',
                'avg_dur', 'total_p', 'total_l', 'net')
        self._tree = ttk.Treeview(summary_tab, columns=cols, show='headings',
                                   height=8, style='BT.Treeview')
        headers = {
            'strategy': 'Estrategia', 'trades': 'Trades', 'wins': 'Wins',
            'losses': 'Losses', 'wr': 'WinRate%', 'pf': 'Profit Factor',
            'avg_dur': 'Dur.Media', 'total_p': 'Total Profit',
            'total_l': 'Total Loss', 'net': 'Net',
        }
        widths = {
            'strategy': 200, 'trades': 60, 'wins': 60, 'losses': 60,
            'wr': 70, 'pf': 80, 'avg_dur': 70, 'total_p': 90,
            'total_l': 90, 'net': 90,
        }
        for c in cols:
            self._tree.heading(c, text=headers[c])
            self._tree.column(c, width=widths[c], anchor='center')
        self._tree.column('strategy', anchor='w')
        self._tree.pack(fill='both', expand=True, pady=4)

        # Aba: Por Dia
        day_tab = tk.Frame(self._nb, bg=bg)
        self._nb.add(day_tab, text='Por Dia')
        day_cols = ('day', 'trades', 'wins', 'losses', 'wr', 'net')
        self._day_tree = ttk.Treeview(day_tab, columns=day_cols,
                                       show='headings', height=12,
                                       style='BT.Treeview')
        for c, h, w in [('day', 'Dia', 100), ('trades', 'Trades', 60),
                          ('wins', 'Wins', 60), ('losses', 'Losses', 60),
                          ('wr', 'WR%', 60), ('net', 'Net', 90)]:
            self._day_tree.heading(c, text=h)
            self._day_tree.column(c, width=w, anchor='center')
        self._day_tree.column('day', anchor='w')
        self._day_tree.pack(fill='both', expand=True)
        # Clique no dia filtra aba Ordens
        def _on_day_click(event):
            sel = self._day_tree.selection()
            if sel:
                vals = self._day_tree.item(sel[0], 'values')
                if vals:
                    self._filter_day = vals[0]  # dia selecionado
                    self._apply_order_filters()
        self._day_tree.bind('<<TreeviewSelect>>', _on_day_click)
        self._filter_day = None
        btn_day_clear = tk.Button(day_tab, text="Mostrar Todos os Dias",
                                  font=('Consolas', 9), bg='#1a3a5a',
                                  fg='#88ccff', relief='flat',
                                  command=lambda: [
                                      setattr(self, '_filter_day', None),
                                      self._apply_order_filters()])
        btn_day_clear.pack(anchor='w', padx=6, pady=4)

        # Aba: Log de ordens
        log_tab = tk.Frame(self._nb, bg=bg)
        self._nb.add(log_tab, text='Ordens')

        # Filtros
        filter_frame = tk.Frame(log_tab, bg=bg)
        filter_frame.pack(fill='x', padx=6, pady=4)
        tk.Label(filter_frame, text="Filtros:", font=('Consolas', 9, 'bold'),
                 bg=bg, fg='#888').pack(side='left')
        tk.Label(filter_frame, text="Dir:", font=('Consolas', 8),
                 bg=bg, fg='#aaa').pack(side='left', padx=(8, 2))
        self._flt_dir_var = tk.StringVar(value='Todas')
        ttk.Combobox(filter_frame, textvariable=self._flt_dir_var,
                     values=['Todas', 'BUY', 'SELL'], width=6,
                     state='readonly').pack(side='left', padx=2)
        self._flt_dir_var.trace_add('write', lambda *a: self._apply_order_filters())
        tk.Label(filter_frame, text="Result:", font=('Consolas', 8),
                 bg=bg, fg='#aaa').pack(side='left', padx=(8, 2))
        self._flt_result_var = tk.StringVar(value='Todas')
        ttk.Combobox(filter_frame, textvariable=self._flt_result_var,
                     values=['Todas', 'WIN', 'LOSS', 'OPEN', 'EMERGENCY'],
                     width=10, state='readonly').pack(side='left', padx=2)
        self._flt_result_var.trace_add('write', lambda *a: self._apply_order_filters())
        tk.Label(filter_frame, text="Estrategia:", font=('Consolas', 8),
                 bg=bg, fg='#aaa').pack(side='left', padx=(8, 2))
        self._flt_strat_var = tk.StringVar(value='Todas')
        self._flt_strat_cb = ttk.Combobox(filter_frame,
                     textvariable=self._flt_strat_var,
                     values=['Todas'], width=20,
                     state='readonly')
        self._flt_strat_cb.pack(side='left', padx=2)
        self._flt_strat_var.trace_add('write', lambda *a: self._apply_order_filters())
        tk.Label(filter_frame, text="Data:", font=('Consolas', 8),
                 bg=bg, fg='#aaa').pack(side='left', padx=(8, 2))
        self._flt_date_var = tk.StringVar(value='Todas')
        self._flt_date_cb = ttk.Combobox(filter_frame,
                     textvariable=self._flt_date_var,
                     values=['Todas'], width=12,
                     state='readonly')
        self._flt_date_cb.pack(side='left', padx=2)
        self._flt_date_var.trace_add('write', lambda *a: self._apply_order_filters())
        tk.Button(filter_frame, text="Limpar", font=('Consolas', 8),
                  bg='#333', fg='#aaa', bd=0, padx=6,
                  command=self._clear_order_filters).pack(side='left', padx=8)
        self._cached_orders_for_filter = []  # cache para filtro

        log_frame = tk.Frame(log_tab, bg=bg)
        log_frame.pack(fill='both', expand=True)

        log_cols = ('idx', 'day_id', 'datetime', 'strategy', 'dir', 'entry', 'tp', 'sl',
                    'result', 'closed_at', 'profit')
        self._log_tree = ttk.Treeview(log_frame, columns=log_cols,
                                       show='headings', height=15,
                                       style='BT.Treeview')
        log_headers = {
            'idx': 'Cluster', 'day_id': 'DayID', 'datetime': 'Data/Hora',
            'strategy': 'Estrategia',
            'dir': 'Dir', 'entry': 'Entry', 'tp': 'TP', 'sl': 'SL',
            'result': 'Result', 'closed_at': 'Fechou em', 'profit': 'P/L',
        }
        log_widths = {
            'idx': 50, 'day_id': 45, 'datetime': 130, 'strategy': 160, 'dir': 40,
            'entry': 80, 'tp': 80, 'sl': 80, 'result': 55,
            'closed_at': 55, 'profit': 80,
        }
        for c in log_cols:
            self._log_tree.heading(c, text=log_headers[c])
            self._log_tree.column(c, width=log_widths[c], anchor='center')
        self._log_tree.column('strategy', anchor='w')

        sb = ttk.Scrollbar(log_frame, orient='vertical',
                            command=self._log_tree.yview)
        self._log_tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self._log_tree.pack(side='left', fill='both', expand=True)

        # Tags de cor
        self._log_tree.tag_configure('win', foreground='#44ff44')
        self._log_tree.tag_configure('loss', foreground='#ff4444')
        self._log_tree.tag_configure('open', foreground='#888888')
        self._log_tree.tag_configure('emergency', foreground='#ff8800')

        # Clique na ordem preenche campo "Ver cluster" e guarda a ordem
        self._selected_order = None
        def _on_log_click(event):
            sel = self._log_tree.selection()
            if sel:
                vals = self._log_tree.item(sel[0], 'values')
                if vals:
                    self._view_idx_var.set(str(vals[0]))  # cluster idx
                    # Encontra a ordem correspondente pelo opened_idx + strategy
                    try:
                        oidx = int(vals[0])
                        strat_name = vals[3] if len(vals) > 3 else ''
                        if self._evaluator:
                            for o in self._evaluator.orders:
                                if o.get('opened_idx') == oidx and o.get('strategy') == strat_name:
                                    self._selected_order = o
                                    break
                    except (ValueError, IndexError):
                        pass
        self._log_tree.bind('<<TreeviewSelect>>', _on_log_click)

        # Bottom bar
        bot = tk.Frame(self.root, bg='#1a1a2e', pady=4)
        bot.pack(fill='x')

        tk.Button(bot, text="EXPORTAR CSV", command=self._export_csv,
                  bg='#1a3a5a', fg='#88ccff', relief='flat', padx=10,
                  font=('Consolas', 9, 'bold')).pack(side='left', padx=10)
        tk.Button(bot, text="EXPORTAR JSON", command=self._export_json,
                  bg='#1a3a5a', fg='#88ccff', relief='flat', padx=10,
                  font=('Consolas', 9, 'bold')).pack(side='left', padx=2)

        tk.Frame(bot, bg='#333', width=1).pack(side='left', fill='y', padx=8)

        tk.Label(bot, text="Ver cluster:", font=('Consolas', 8),
                 bg='#1a1a2e', fg='#888').pack(side='left', padx=(0, 2))
        self._view_idx_var = tk.StringVar(value="0")
        tk.Entry(bot, textvariable=self._view_idx_var, width=6,
                 font=('Consolas', 9), bg='#1a1a3e', fg='#fff',
                 insertbackground='#fff', relief='flat', justify='center'
                 ).pack(side='left', padx=2)
        tk.Label(bot, text="+/-", font=('Consolas', 8),
                 bg='#1a1a2e', fg='#888').pack(side='left')
        self._view_range_var = tk.StringVar(value="20")
        tk.Entry(bot, textvariable=self._view_range_var, width=4,
                 font=('Consolas', 9), bg='#1a1a3e', fg='#fff',
                 insertbackground='#fff', relief='flat', justify='center'
                 ).pack(side='left', padx=2)
        tk.Button(bot, text="\U0001F50D VER NO GRAFICO",
                  command=self._view_in_chart,
                  bg='#4a4a1a', fg='#ffff66', relief='flat', padx=8,
                  font=('Consolas', 9, 'bold')).pack(side='left', padx=4)
        tk.Button(bot, text="\u25B6 REPRODUZIR",
                  command=self._replay_order,
                  bg='#1a4a4a', fg='#44ffff', relief='flat', padx=8,
                  font=('Consolas', 9, 'bold')).pack(side='left', padx=4)

        # Barra de progresso
        self._progress = ttk.Progressbar(bot, length=200, mode='determinate',
                                          maximum=100)
        self._progress.pack(side='left', padx=(10, 4))
        self._progress_label = tk.Label(bot, text="", font=('Consolas', 8),
                                         bg='#1a1a2e', fg='#88ccff')
        self._progress_label.pack(side='left', padx=4)

        self._info_label = tk.Label(bot, text="", font=('Consolas', 8),
                                     bg='#1a1a2e', fg='#888')
        self._info_label.pack(side='right', padx=15)

    def _view_in_chart(self):
        """Abre trecho do backtest no super_terminal_visual pra conferir."""
        if not self._backtest_engine or not self._backtest_engine.clusters:
            messagebox.showwarning("Backtest", "Rode o backtest primeiro.")
            return
        if not hasattr(self, '_ticks') or self._ticks is None:
            messagebox.showwarning("Dados", "Sem ticks carregados.")
            return

        try:
            center = int(self._view_idx_var.get())
            rng = int(self._view_range_var.get())
        except ValueError:
            messagebox.showerror("Erro", "Valores invalidos.")
            return

        clusters = self._backtest_engine.clusters
        n = len(clusters)
        if center < 0 or center >= n:
            messagebox.showerror("Erro", f"Cluster {center} fora do range (0-{n-1}).")
            return

        # Encontra range de tempo dos clusters
        idx_from = max(0, center - rng)
        idx_to = min(n - 1, center + rng)
        cl_from = clusters[idx_from]
        cl_to = clusters[idx_to]
        t_from = cl_from.get('t_open')
        t_to = cl_to.get('t_close') or cl_to.get('t_open')

        if not t_from or not t_to:
            messagebox.showerror("Erro", "Clusters sem timestamp.")
            return

        # Filtra ticks no range de tempo (com margem de 5 min)
        margin = 300  # 5 min em segundos
        ts_from = int(t_from.timestamp()) - margin
        ts_to = int(t_to.timestamp()) + margin
        mask = (self._ticks['time'] >= ts_from) & (self._ticks['time'] <= ts_to)
        subset = self._ticks[mask]

        # Salva CLUSTERS direto (nao ticks) pra evitar divergencia
        import tempfile
        tmp = os.path.join(tempfile.gettempdir(), 'backtest_view_clusters.json')
        clusters_to_save = []
        for i in range(idx_from, min(idx_to + 1, len(clusters))):
            cl = clusters[i]
            cl_dict = dict(cl)
            # Converte datetime pra string pra JSON
            if 't_open' in cl_dict and cl_dict['t_open']:
                cl_dict['t_open'] = cl_dict['t_open'].isoformat()
            if 't_close' in cl_dict and cl_dict['t_close']:
                cl_dict['t_close'] = cl_dict['t_close'].isoformat()
            clusters_to_save.append(cl_dict)
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(clusters_to_save, f, default=str)

        # Usa SOMENTE a ordem selecionada (nao todas do range)
        orders_in_range = []
        if self._selected_order:
            orders_in_range = [self._selected_order]
        elif self._evaluator:
            # Fallback: se nenhuma ordem selecionada, pega a do cluster center
            for o in self._evaluator.orders:
                if o.get('opened_idx') == center:
                    orders_in_range.append(o)
                    break

        info = (f"Trecho salvo: clusters {idx_from}-{idx_to} "
                f"({len(subset):,} ticks)\n"
                f"Arquivo: {tmp}\n\n"
                f"Ordens nesse trecho: {len(orders_in_range)}")
        for o in orders_in_range[:5]:
            info += (f"\n  {o['strategy']} {o['direction']} "
                     f"@{o['opened_idx']} -> {o.get('result', 'OPEN')}")

        step = self._backtest_engine.price_step
        delta = self._backtest_engine.criterion

        # Salva ordens do trecho num JSON temporario
        orders_file = os.path.join(tempfile.gettempdir(), 'backtest_view_orders.json')
        # Inclui timestamp de abertura/fechamento pra match no offline
        # Ajusta indices relativo ao trecho (agora sao os MESMOS clusters)
        orders_adjusted = []
        for o in orders_in_range:
            oa = dict(o)
            oa['opened_idx'] = oa['opened_idx'] - idx_from
            if oa.get('closed_idx') is not None:
                oa['closed_idx'] = oa['closed_idx'] - idx_from
            orders_adjusted.append(oa)
        with open(orders_file, 'w', encoding='utf-8') as f:
            json.dump(orders_adjusted, f, indent=2, default=str)

        info += (f"\n\nO grafico abrira em modo OFFLINE com:\n"
                 f"  Passo={step:.3f}  Delta={delta}\n"
                 f"  Clusters {idx_from} a {idx_to}\n\n"
                 f"Deseja abrir agora?")

        if messagebox.askyesno("Ver no Grafico", info):
            import subprocess
            import sys
            script = os.path.join(os.path.dirname(__file__),
                                   'Oraculo.py')
            sym = getattr(self, '_mt5_sym_var', None)
            sym_name = sym.get() if sym else 'XAUUSDm'
            # Abre em modo OFFLINE com clusters diretos + ordens
            subprocess.Popen([
                sys.executable, script,
                '--clusters', tmp,
                '--step', f"{step:.3f}",
                '--delta', str(delta),
                '--symbol', sym_name,
                '--orders', orders_file,
            ], cwd=os.path.dirname(__file__))

    def _update_progress(self, pct, text=''):
        """Atualiza barra de progresso e label."""
        self._progress['value'] = min(100, max(0, pct))
        self._progress_label.config(text=text)
        if pct >= 100:
            self.root.after(3000, lambda: (
                self._progress.configure(value=0),
                self._progress_label.config(text='')))

    def _load_strategies(self):
        """Carrega estrategias do strategies.json."""
        path = os.path.join(os.path.dirname(__file__), "strategies.json")
        if os.path.exists(path):
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    self._strategies = json.load(f)
            except Exception:
                self._strategies = []
        names = ['(todas)'] + [s['name'] for s in self._strategies if s.get('enabled')]
        self._strat_combo['values'] = names
        self._strat_combo.set('(todas)')

    def _open_csv(self):
        """Abre dialogo para selecionar CSV de ticks."""
        path = filedialog.askopenfilename(
            filetypes=[("CSV", "*.csv"), ("All", "*.*")],
            title="Selecionar CSV de ticks do MT5")
        if not path:
            return
        self._csv_path = path
        self._csv_var.set(os.path.basename(path))
        # Pre-carrega pra contar ticks e dias
        self._status_var.set("Carregando CSV...")
        self.root.update()
        ticks = load_csv_ticks(path)
        if ticks is None or len(ticks) == 0:
            messagebox.showerror("Erro", "CSV vazio ou formato invalido.")
            return
        self._ticks = ticks
        n = len(ticks)
        # Detecta simbolo do nome do arquivo para gamma cache
        csv_basename = os.path.basename(path).upper()
        asset_type = delta_ideal.detect_asset_type(csv_basename)
        if asset_type != 'UNKNOWN':
            self._symbol = csv_basename.split('_')[0] if '_' in csv_basename else csv_basename.replace('.CSV', '')
        # Conta dias
        times = [datetime.fromtimestamp(int(t['time']), tz=timezone.utc)
                 for t in ticks[[0, -1]]]
        self._status_var.set(
            f"{n:,} ticks | {times[0].strftime('%d/%m/%Y')} a "
            f"{times[1].strftime('%d/%m/%Y')}")
        self._info_label.config(text=f"CSV carregado: {n:,} ticks")
        # Gamma: carrega do cache pela data dos ticks
        if asset_type != 'UNKNOWN':
            tick_date = times[-1]
            ext_time, levels, cache_date = delta_ideal.load_gamma_cache_nearest(
                asset_type, tick_date)
            self._gamma_levels = levels if levels else []
            self._show_gamma_coverage_popup(asset_type, times[0], times[-1])

    def _fetch_mt5(self):
        """Puxa ticks direto do MT5 via copy_ticks_range."""
        sym = self._mt5_sym_var.get().strip()
        if not sym:
            messagebox.showwarning("Ativo", "Digite o simbolo do ativo.")
            return

        # Parse datas
        try:
            from_str = self._mt5_from_var.get().strip()
            to_str = self._mt5_to_var.get().strip()
            dt_from = datetime.strptime(from_str, '%d/%m/%Y').replace(tzinfo=timezone.utc)
            dt_to = datetime.strptime(to_str, '%d/%m/%Y').replace(
                hour=23, minute=59, second=59, tzinfo=timezone.utc)
        except ValueError:
            messagebox.showerror("Data", "Formato invalido. Use DD/MM/AAAA.")
            return

        if dt_to <= dt_from:
            messagebox.showerror("Data", "Data 'Ate' deve ser depois de 'De'.")
            return

        self._status_var.set(f"Conectando ao MT5 e puxando {sym}...")
        self.root.update()

        def _do_fetch():
            try:
                import MetaTrader5 as mt5
                mt5_path = None
                selected = self._mt5_server_var.get()
                for name, path in self._mt5_installations:
                    if name == selected:
                        mt5_path = path
                        break
                info = mt5.terminal_info()
                need_reinit = True
                if info is not None:
                    if mt5_path is None:
                        need_reinit = False
                    else:
                        try:
                            cur_dir = os.path.normcase(os.path.normpath(info.path))
                            tgt_dir = os.path.normcase(os.path.normpath(
                                os.path.dirname(mt5_path)))
                            if cur_dir == tgt_dir:
                                need_reinit = False
                        except Exception:
                            pass
                if need_reinit:
                    mt5.shutdown()
                    ok = mt5.initialize(path=mt5_path) if mt5_path else mt5.initialize()
                    if not ok:
                        self.root.after(0, lambda: messagebox.showerror(
                            "MT5", f"Nao foi possivel inicializar o MT5.\n{mt5.last_error()}"))
                        return

                if not mt5.symbol_select(sym, True):
                    self.root.after(0, lambda: messagebox.showerror(
                        "Ativo", f"Ativo '{sym}' nao encontrado no MT5."))
                    return

                self.root.after(0, lambda: self._status_var.set(
                    f"Puxando ticks de {from_str} a {to_str}..."))

                # Puxa dia a dia pra nao estourar memoria
                all_ticks = []
                cur = dt_from
                day_count = 0
                while cur < dt_to:
                    next_day = cur + timedelta(days=1)
                    ticks = mt5.copy_ticks_range(
                        sym, cur, min(next_day, dt_to),
                        mt5.COPY_TICKS_ALL)
                    if ticks is not None and len(ticks) > 0:
                        all_ticks.append(ticks)
                        day_count += 1
                        n_so_far = sum(len(t) for t in all_ticks)
                        total_days = (dt_to - dt_from).days or 1
                        pct = min(99, int(day_count / total_days * 100))
                        self.root.after(0, lambda d=day_count, n=n_so_far, p=pct:
                            (self._status_var.set(f"Dia {d}: {n:,} ticks..."),
                             self._update_progress(p, f"Puxando dia {d}...")))
                    cur = next_day

                if not all_ticks:
                    self.root.after(0, lambda: messagebox.showwarning(
                        "Sem dados",
                        f"Nenhum tick encontrado para {sym}\n"
                        f"de {from_str} a {to_str}."))
                    return

                # Concatena todos os dias
                combined = np.concatenate(all_ticks)
                total = len(combined)

                self.root.after(0, lambda: self._on_mt5_fetched(
                    combined, sym, total, day_count, from_str, to_str))

            except Exception as e:
                self.root.after(0, lambda err=str(e): messagebox.showerror(
                    "Erro", f"Erro ao puxar ticks:\n{err}"))

        threading.Thread(target=_do_fetch, daemon=True).start()

    def _on_mt5_fetched(self, ticks_array, sym, total, days, from_str, to_str):
        """Callback quando ticks do MT5 foram carregados."""
        self._ticks = ticks_array
        self._symbol = sym
        self._csv_var.set(f"MT5: {sym} ({total:,} ticks, {days} dias)")
        self._status_var.set(
            f"{total:,} ticks | {from_str} a {to_str} | {days} dias")
        self._info_label.config(text=f"Fonte: MT5 direto | {sym}")
        self._update_progress(100, "Ticks carregados!")
        threading.Thread(target=self._fetch_gamma, daemon=True).start()
        asset_type = delta_ideal.detect_asset_type(sym)
        if asset_type != 'UNKNOWN' and len(ticks_array) > 0:
            t_first = datetime.fromtimestamp(
                int(ticks_array[0]['time']), tz=timezone.utc)
            t_last = datetime.fromtimestamp(
                int(ticks_array[-1]['time']), tz=timezone.utc)
            self._show_gamma_coverage_popup(asset_type, t_first, t_last)

    def _get_strategies_path(self):
        """Retorna path do strategies.json selecionado (com suporte a slots)."""
        base = os.path.dirname(__file__)
        slot = getattr(self, '_active_slot', None)
        if slot is not None:
            return os.path.join(base, f"strategies_slot{slot}.json")
        return os.path.join(base, "strategies.json")

    def _open_strategies(self):
        """Abre o StrategyBuilder com TODOS os monkey-patches.
        Se existem arquivos de slot (graficos extras), pergunta qual usar."""
        if self._strat_builder:
            try:
                self._strat_builder.win.lift()
                return
            except Exception:
                pass
        # Detecta slots disponiveis + nomes dos ativos
        base = os.path.dirname(__file__)
        # Le chart_slots do visual_settings.json pra saber o ativo de cada slot
        chart_slots = [None, None, None]
        try:
            vs_path = os.path.join(base, "visual_settings.json")
            if os.path.exists(vs_path):
                with open(vs_path, 'r', encoding='utf-8') as _f:
                    vs = json.load(_f)
                    chart_slots = vs.get('chart_slots', [None, None, None])
        except Exception:
            pass
        slots = [('Principal (XAUUSDm)', None)]
        for i in range(3):
            sp = os.path.join(base, f"strategies_slot{i}.json")
            vsp = os.path.join(base, f"visual_settings_slot{i}.json")
            if os.path.exists(sp) or os.path.exists(vsp):
                sym = '?'
                if i < len(chart_slots) and chart_slots[i]:
                    sym = chart_slots[i].get('symbol', '?')
                slots.append((f"Janela {i+1} - {sym}", i))
        if len(slots) > 1:
            # Pergunta qual slot usar
            popup = tk.Toplevel(self.root)
            popup.title("Escolher Grafico")
            popup.configure(bg='#0a0a1a')
            popup.geometry("320x200")
            popup.transient(self.root)
            popup.grab_set()
            tk.Label(popup, text="Qual grafico editar?",
                     font=('Consolas', 11, 'bold'),
                     bg='#0a0a1a', fg='#ffcc00').pack(pady=10)
            chosen = tk.IntVar(value=0)
            for idx, (label, _) in enumerate(slots):
                tk.Radiobutton(popup, text=label, variable=chosen, value=idx,
                               font=('Consolas', 10), bg='#0a0a1a', fg='#ccc',
                               selectcolor='#1a1a3a', activebackground='#0a0a1a',
                               activeforeground='#fff').pack(anchor='w', padx=20)
            def _confirm():
                sel = chosen.get()
                self._active_slot = slots[sel][1]
                popup.destroy()
                self._do_open_strategies()
            tk.Button(popup, text="Abrir", command=_confirm,
                      bg='#1a4a1a', fg='#88ffaa', font=('Consolas', 10),
                      relief='flat', padx=20).pack(pady=10)
        else:
            self._active_slot = None
            self._do_open_strategies()

    def _do_open_strategies(self):
        """Abre o StrategyBuilder no slot selecionado."""
        strat_path = self._get_strategies_path()
        self._strat_builder = StrategyBuilder(
            self.root, on_save_callback=self._on_strat_saved,
            strategies_path=strat_path)
        sb = self._strat_builder
        win = sb.win

        def on_close():
            self._on_strat_saved()
            sb.win.destroy()
            self._strat_builder = None
        win.protocol("WM_DELETE_WINDOW", on_close)

        # ===== BE + Trailing =====
        sb.breakeven_var = tk.StringVar(value="0")
        sb.trailing_var = tk.StringVar(value="0")
        be_bar = tk.Frame(win, bg='#0a1a0a', pady=4)
        be_bar.pack(side='top', fill='x', before=win.winfo_children()[1])
        tk.Label(be_bar, text="\u26A1 GERENCIAMENTO (MODO REAL)",
                 font=('Consolas', 9, 'bold'),
                 bg='#0a1a0a', fg='#88ff88').pack(side='left', padx=(10, 14))
        tk.Label(be_bar, text="Breakeven (pips):", font=('Consolas', 8),
                 bg='#0a1a0a', fg='#aaa').pack(side='left')
        tk.Entry(be_bar, textvariable=sb.breakeven_var, width=6,
                 font=('Consolas', 9, 'bold'), bg='#1a3a1a', fg='#fff',
                 insertbackground='#fff', relief='flat',
                 justify='center').pack(side='left', padx=(4, 14))
        tk.Label(be_bar, text="Trailing Step (pips):", font=('Consolas', 8),
                 bg='#0a1a0a', fg='#aaa').pack(side='left')
        tk.Entry(be_bar, textvariable=sb.trailing_var, width=6,
                 font=('Consolas', 9, 'bold'), bg='#1a3a1a', fg='#fff',
                 insertbackground='#fff', relief='flat',
                 justify='center').pack(side='left', padx=4)
        tk.Label(be_bar, text="(0 = desativado)  Mesma escala do TP em Pips fixos",
                 font=('Consolas', 7), bg='#0a1a0a', fg='#666').pack(side='left', padx=10)

        # ===== SONS =====
        from tkinter import ttk as _ttk
        sounds_folder = os.path.join(os.path.dirname(__file__), 'SONS')
        try:
            sounds_list = ['(nenhum)'] + sorted(
                f for f in os.listdir(sounds_folder) if f.lower().endswith('.wav'))
        except Exception:
            sounds_list = ['(nenhum)']
        sb.sound_open_enabled_var = tk.BooleanVar(value=False)
        sb.sound_open_file_var = tk.StringVar(value='(nenhum)')
        sb.sound_win_enabled_var = tk.BooleanVar(value=False)
        sb.sound_win_file_var = tk.StringVar(value='(nenhum)')
        sb.sound_loss_enabled_var = tk.BooleanVar(value=False)
        sb.sound_loss_file_var = tk.StringVar(value='(nenhum)')

        snd_bar = tk.Frame(win, bg='#1a0a1a', pady=4)
        snd_bar.pack(side='top', fill='x', before=win.winfo_children()[2])
        tk.Label(snd_bar, text="\U0001F50A SONS",
                 font=('Consolas', 9, 'bold'),
                 bg='#1a0a1a', fg='#ff88ff').pack(side='left', padx=(10, 14))
        for lbl, en_var, file_var in [
                ("Abrir", sb.sound_open_enabled_var, sb.sound_open_file_var),
                ("WIN", sb.sound_win_enabled_var, sb.sound_win_file_var),
                ("LOSS", sb.sound_loss_enabled_var, sb.sound_loss_file_var)]:
            tk.Checkbutton(snd_bar, text=lbl, variable=en_var,
                           bg='#1a0a1a', fg='#ddd', selectcolor='#222',
                           activebackground='#1a0a1a',
                           font=('Consolas', 8)).pack(side='left')
            _ttk.Combobox(snd_bar, textvariable=file_var,
                          values=sounds_list, width=12, state='readonly',
                          font=('Consolas', 8)).pack(side='left', padx=(2, 10))

        # ===== CONDICOES PARA O FORMING CLUSTER =====
        sb._forming_conditions = []
        ef = sb.editor_frame
        ef_children = ef.winfo_children()
        save_sep = None
        for i in range(len(ef_children) - 1, -1, -1):
            try:
                if ef_children[i].winfo_class() == 'Frame' and ef_children[i].winfo_reqheight() <= 2:
                    save_sep = ef_children[i]
                    break
            except Exception:
                continue

        bg_fc = '#0a0a1a'
        sep_forming = tk.Frame(ef, bg='#224488', height=1)
        if save_sep:
            sep_forming.pack(fill='x', padx=10, pady=8, before=save_sep)
        else:
            sep_forming.pack(fill='x', padx=10, pady=8)

        forming_header = tk.Frame(ef, bg=bg_fc)
        if save_sep:
            forming_header.pack(fill='x', padx=10, before=save_sep)
        else:
            forming_header.pack(fill='x', padx=10)

        _help_forming = (
            "CONDIÇÕES PARA O FORMING CLUSTER\n\n"
            "Abre ordem quando o forming cluster atinge a zona de\n"
            "fechamento estimada mas com delta insuficiente.\n\n"
            "No backtester, cada cluster fechado é tratado como proxy\n"
            "do forming (aproximação - não tem dados tick-a-tick).\n\n"
            "Campos:\n"
            "• Corpo: |close-open| ou high-low (Range)\n"
            "• Ref: cluster de referência (C#0, Media 5...)\n"
            "• Delta<: % máximo do delta para disparar\n"
            "• Toler: tolerância em passos de preço\n"
            "• OvShoot<: overshoot maximo em % do corpo ref.\n"
            "  Se o cluster JA PASSOU da zona por mais que X%,\n"
            "  aborta (momento forte demais). 50 = tolera metade\n"
            "  do corpo ref alem da zona. 0 = desativa.\n"
            "• Trend<: filtro de continuacao de tendencia.\n"
            "  Se cluster anterior fechou na MESMA direcao com\n"
            "  delta >= X% do criterion, aborta (trend, nao retrace).\n"
            "  80 = bloqueia continuacao forte. 0 = desativa.\n"
            "• Dir: Auto = contrária ao forming\n"
            "• TP/SL: em Passos, Pips fixos ou Níveis"
        )
        _fc_title = tk.Frame(forming_header, bg=bg_fc)
        _fc_title.pack(anchor='w')
        tk.Label(_fc_title, text="\U0001F4CA CONDICOES PARA O FORMING CLUSTER",
                 font=('Consolas', 11, 'bold'),
                 bg=bg_fc, fg='#4488ff').pack(side='left')
        tk.Button(_fc_title, text=" ? ", font=('Consolas', 9, 'bold'),
                  fg='#ffcc00', bg='#1a1a3a', bd=0, padx=4, pady=0,
                  command=lambda: sb._show_section_help(
                      "CONDICOES PARA O FORMING CLUSTER", _help_forming)
                  ).pack(side='left', padx=6)
        tk.Label(forming_header,
                 text="Abre ordem quando forming atinge zona estimada com delta insuficiente",
                 font=('Consolas', 7), bg=bg_fc, fg='#666').pack(anchor='w')

        sb._forming_cond_frame = tk.Frame(ef, bg=bg_fc)
        if save_sep:
            sb._forming_cond_frame.pack(fill='x', padx=10, before=save_sep)
        else:
            sb._forming_cond_frame.pack(fill='x', padx=10)

        def _add_forming_cond():
            sb._forming_conditions.append({
                'body_type': 'Corpo', 'body_source': 'C#0',
                'delta_threshold_pct': 80, 'price_tolerance_steps': 1,
                'overshoot_pct': 50, 'trend_filter_pct': 80,
                'direction': 'Auto', 'tp_value': 3, 'tp_type': 'Passos',
                'sl_value': 5, 'sl_type': 'Passos',
            })
            _rebuild_forming_ui()

        def _update_fc(idx, key, val):
            if idx < len(sb._forming_conditions):
                if key in ('delta_threshold_pct', 'price_tolerance_steps',
                           'overshoot_pct', 'trend_filter_pct',
                           'tp_value', 'sl_value'):
                    try:
                        val = float(val) if '.' in str(val) else int(val)
                    except (ValueError, TypeError):
                        val = 0
                sb._forming_conditions[idx][key] = val

        def _remove_fc(idx):
            if idx < len(sb._forming_conditions):
                sb._forming_conditions.pop(idx)
                _rebuild_forming_ui()

        def _rebuild_forming_ui():
            for w in sb._forming_cond_frame.winfo_children():
                w.destroy()
            body_types = ['Corpo', 'Range']
            body_sources = ['C#0', 'C#1', 'C#2', 'C#3', 'Media 3', 'Media 5', 'Media 10']
            dir_opts = ['Auto', 'BUY', 'SELL']
            unit_opts = ['Passos', 'Pips fixos', 'Niveis']
            for i, fc in enumerate(sb._forming_conditions):
                row_bg = '#111122'
                row = tk.Frame(sb._forming_cond_frame, bg=row_bg)
                row.pack(fill='x', pady=2)
                r1 = tk.Frame(row, bg=row_bg)
                r1.pack(fill='x', padx=4, pady=1)
                tk.Label(r1, text=f"#{i+1}", font=('Consolas', 9, 'bold'),
                         bg=row_bg, fg='#4488ff', width=3).pack(side='left')
                tk.Label(r1, text="Corpo:", font=('Consolas', 8),
                         bg=row_bg, fg='#aaa').pack(side='left', padx=(4, 0))
                bt_var = tk.StringVar(value=fc.get('body_type', 'Corpo'))
                ttk.Combobox(r1, textvariable=bt_var, values=body_types,
                             width=6, state='readonly').pack(side='left', padx=2)
                bt_var.trace_add('write', lambda *a, idx=i, v=bt_var: _update_fc(idx, 'body_type', v.get()))
                tk.Label(r1, text="Ref:", font=('Consolas', 8),
                         bg=row_bg, fg='#aaa').pack(side='left', padx=(6, 0))
                bs_var = tk.StringVar(value=fc.get('body_source', 'C#0'))
                ttk.Combobox(r1, textvariable=bs_var, values=body_sources,
                             width=8, state='readonly').pack(side='left', padx=2)
                bs_var.trace_add('write', lambda *a, idx=i, v=bs_var: _update_fc(idx, 'body_source', v.get()))
                tk.Label(r1, text="Delta<:", font=('Consolas', 8),
                         bg=row_bg, fg='#aaa').pack(side='left', padx=(6, 0))
                dt_var = tk.StringVar(value=str(fc.get('delta_threshold_pct', 80)))
                tk.Spinbox(r1, from_=10, to=99, width=4, textvariable=dt_var,
                           bg='#1a1a2e', fg='#fff', insertbackground='#fff',
                           ).pack(side='left', padx=2)
                dt_var.trace_add('write', lambda *a, idx=i, v=dt_var: _update_fc(idx, 'delta_threshold_pct', v.get()))
                tk.Label(r1, text="%", font=('Consolas', 8),
                         bg=row_bg, fg='#aaa').pack(side='left')
                tk.Label(r1, text="Toler:", font=('Consolas', 8),
                         bg=row_bg, fg='#aaa').pack(side='left', padx=(6, 0))
                pt_var = tk.StringVar(value=str(fc.get('price_tolerance_steps', 1)))
                tk.Spinbox(r1, from_=0, to=20, width=3, textvariable=pt_var,
                           bg='#1a1a2e', fg='#fff', insertbackground='#fff',
                           ).pack(side='left', padx=2)
                pt_var.trace_add('write', lambda *a, idx=i, v=pt_var: _update_fc(idx, 'price_tolerance_steps', v.get()))
                tk.Label(r1, text="passos", font=('Consolas', 8),
                         bg=row_bg, fg='#666').pack(side='left')
                tk.Label(r1, text="OvShoot<:", font=('Consolas', 8),
                         bg=row_bg, fg='#aaa').pack(side='left', padx=(6, 0))
                os_var = tk.StringVar(value=str(fc.get('overshoot_pct', 50)))
                tk.Spinbox(r1, from_=0, to=500, width=4, textvariable=os_var,
                           bg='#1a1a2e', fg='#fff', insertbackground='#fff',
                           ).pack(side='left', padx=2)
                os_var.trace_add('write', lambda *a, idx=i, v=os_var: _update_fc(idx, 'overshoot_pct', v.get()))
                tk.Label(r1, text="% (0=off)", font=('Consolas', 8),
                         bg=row_bg, fg='#666').pack(side='left')
                tk.Label(r1, text="Trend<:", font=('Consolas', 8),
                         bg=row_bg, fg='#aaa').pack(side='left', padx=(6, 0))
                tf_var = tk.StringVar(value=str(fc.get('trend_filter_pct', 80)))
                tk.Spinbox(r1, from_=0, to=150, width=4, textvariable=tf_var,
                           bg='#1a1a2e', fg='#fff', insertbackground='#fff',
                           ).pack(side='left', padx=2)
                tf_var.trace_add('write', lambda *a, idx=i, v=tf_var: _update_fc(idx, 'trend_filter_pct', v.get()))
                tk.Label(r1, text="% (0=off)", font=('Consolas', 8),
                         bg=row_bg, fg='#666').pack(side='left')
                r2 = tk.Frame(row, bg=row_bg)
                r2.pack(fill='x', padx=4, pady=1)
                tk.Label(r2, text="   ", bg=row_bg, width=3).pack(side='left')
                tk.Label(r2, text="Dir:", font=('Consolas', 8),
                         bg=row_bg, fg='#aaa').pack(side='left', padx=(4, 0))
                dir_var = tk.StringVar(value=fc.get('direction', 'Auto'))
                ttk.Combobox(r2, textvariable=dir_var, values=dir_opts,
                             width=5, state='readonly').pack(side='left', padx=2)
                dir_var.trace_add('write', lambda *a, idx=i, v=dir_var: _update_fc(idx, 'direction', v.get()))
                tk.Label(r2, text="TP:", font=('Consolas', 8),
                         bg=row_bg, fg='#44ff44').pack(side='left', padx=(6, 0))
                tp_var = tk.StringVar(value=str(fc.get('tp_value', 3)))
                tk.Spinbox(r2, from_=1, to=99999, width=7, textvariable=tp_var,
                           bg='#1a1a2e', fg='#fff', insertbackground='#fff',
                           ).pack(side='left', padx=2)
                tp_var.trace_add('write', lambda *a, idx=i, v=tp_var: _update_fc(idx, 'tp_value', v.get()))
                tpt_var = tk.StringVar(value=fc.get('tp_type', 'Passos'))
                ttk.Combobox(r2, textvariable=tpt_var, values=unit_opts,
                             width=9, state='readonly').pack(side='left', padx=2)
                tpt_var.trace_add('write', lambda *a, idx=i, v=tpt_var: _update_fc(idx, 'tp_type', v.get()))
                tk.Label(r2, text="SL:", font=('Consolas', 8),
                         bg=row_bg, fg='#ff4444').pack(side='left', padx=(6, 0))
                sl_var = tk.StringVar(value=str(fc.get('sl_value', 5)))
                tk.Spinbox(r2, from_=1, to=99999, width=7, textvariable=sl_var,
                           bg='#1a1a2e', fg='#fff', insertbackground='#fff',
                           ).pack(side='left', padx=2)
                sl_var.trace_add('write', lambda *a, idx=i, v=sl_var: _update_fc(idx, 'sl_value', v.get()))
                slt_var = tk.StringVar(value=fc.get('sl_type', 'Passos'))
                ttk.Combobox(r2, textvariable=slt_var, values=unit_opts,
                             width=9, state='readonly').pack(side='left', padx=2)
                slt_var.trace_add('write', lambda *a, idx=i, v=slt_var: _update_fc(idx, 'sl_type', v.get()))
                tk.Button(r2, text="X", font=('Consolas', 8, 'bold'),
                          fg='#ff4444', bg='#1a1a1a', width=2, bd=0,
                          command=lambda idx=i: _remove_fc(idx)).pack(side='right', padx=4)

        _rebuild_forming_ui()
        sb._rebuild_forming_ui = _rebuild_forming_ui

        btn_add_fc = tk.Button(ef, text="+ Adicionar Condicao Forming",
                               font=('Consolas', 9), fg='#4488ff', bg='#111122',
                               bd=0, command=_add_forming_cond)
        if save_sep:
            btn_add_fc.pack(fill='x', padx=10, pady=4, before=save_sep)
        else:
            btn_add_fc.pack(fill='x', padx=10, pady=4)

        # ===== CLOSE CONDITIONS =====
        sb._close_conditions = []

        sep_close = tk.Frame(ef, bg='#884422', height=1)
        if save_sep:
            sep_close.pack(fill='x', padx=10, pady=8, before=save_sep)
        else:
            sep_close.pack(fill='x', padx=10, pady=8)

        close_header = tk.Frame(ef, bg='#0a0a1a')
        if save_sep:
            close_header.pack(fill='x', padx=10, before=save_sep)
        else:
            close_header.pack(fill='x', padx=10)
        tk.Label(close_header, text="\U0001F6D1 QUANDO FECHAR A ORDEM (emergencia)",
                 font=('Consolas', 11, 'bold'),
                 bg='#0a0a1a', fg='#ff8844').pack(anchor='w')

        sb._close_cond_frame = tk.Frame(ef, bg='#0a0a1a')
        if save_sep:
            sb._close_cond_frame.pack(fill='x', padx=10, pady=4, before=save_sep)
        else:
            sb._close_cond_frame.pack(fill='x', padx=10, pady=4)

        CLOSE_LEVEL_DIRS = ['qualquer', 'compra', 'venda']
        CLOSE_POSITIONS = ['acima', 'abaixo', 'acima N passos', 'abaixo N passos']
        CLOSE_REF_TYPES = ['POC', 'Abertura', 'Fechamento', 'High', 'Low']

        def _add_close_cond():
            sb._close_conditions.append({
                'vol_pct': 0, 'vol_cluster': 0,
                'min_pct': 50, 'level_dir': 'qualquer', 'position': 'acima',
                'ref_type': 'POC', 'ref_cluster': 0, 'ref_steps': 0,
                'extra_levels': [],
            })
            _rebuild_close_ui()

        def _remove_close_cond(idx):
            if 0 <= idx < len(sb._close_conditions):
                sb._close_conditions.pop(idx)
                _rebuild_close_ui()

        def _add_extra(ci):
            if 0 <= ci < len(sb._close_conditions):
                sb._close_conditions[ci].setdefault('extra_levels', []).append(
                    {'min_pct': 50, 'rel': 'acima'})
                _rebuild_close_ui()

        def _remove_extra(ci, ei):
            if 0 <= ci < len(sb._close_conditions):
                extras = sb._close_conditions[ci].get('extra_levels', [])
                if 0 <= ei < len(extras):
                    extras.pop(ei)
                    _rebuild_close_ui()

        def _update_extra(ci, ei, key, val):
            if 0 <= ci < len(sb._close_conditions):
                extras = sb._close_conditions[ci].get('extra_levels', [])
                if 0 <= ei < len(extras):
                    try:
                        extras[ei][key] = int(val) if key == 'min_pct' and val else val
                    except (ValueError, TypeError):
                        pass

        def _update_cc(idx, key, val):
            if 0 <= idx < len(sb._close_conditions):
                try:
                    if key in ('min_pct', 'ref_steps', 'position_steps',
                              'vol_pct', 'vol_cluster'):
                        sb._close_conditions[idx][key] = int(val) if val else 0
                    elif key == 'ref_cluster':
                        sb._close_conditions[idx][key] = int(val) if val else 0
                    else:
                        sb._close_conditions[idx][key] = val
                except (ValueError, TypeError):
                    pass

        def _rebuild_close_ui():
            for w in sb._close_cond_frame.winfo_children():
                w.destroy()
            row_bg = '#332211'
            for idx, cc in enumerate(sb._close_conditions):
                row = tk.Frame(sb._close_cond_frame, bg=row_bg, pady=4, padx=6)
                row.pack(fill='x', pady=2)
                tk.Label(row, text=f"#{idx+1}", font=('Consolas', 9, 'bold'),
                         bg=row_bg, fg='#ff8844').pack(side='left', padx=(0, 4))
                # Volume do forming vs cluster ref
                tk.Label(row, text="Vol>=", font=('Consolas', 8),
                         bg=row_bg, fg='#888').pack(side='left')
                vpv = tk.StringVar(value=str(cc.get('vol_pct', 0)))
                tk.Entry(row, textvariable=vpv, width=3,
                         font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                         insertbackground='#fff', relief='flat', justify='center'
                         ).pack(side='left', padx=1)
                vpv.trace_add('write', lambda *a, i=idx, v=vpv: _update_cc(i, 'vol_pct', v.get()))
                tk.Label(row, text="%C#", font=('Consolas', 8),
                         bg=row_bg, fg='#888').pack(side='left')
                vcv = tk.StringVar(value=str(cc.get('vol_cluster', 0)))
                tk.Entry(row, textvariable=vcv, width=2,
                         font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                         insertbackground='#fff', relief='flat', justify='center'
                         ).pack(side='left', padx=(1, 6))
                vcv.trace_add('write', lambda *a, i=idx, v=vcv: _update_cc(i, 'vol_cluster', v.get()))
                tk.Label(row, text="Min %:", font=('Consolas', 8),
                         bg=row_bg, fg='#888').pack(side='left')
                pv = tk.StringVar(value=str(cc.get('min_pct', 50)))
                tk.Entry(row, textvariable=pv, width=4,
                         font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                         insertbackground='#fff', relief='flat', justify='center'
                         ).pack(side='left', padx=(2, 6))
                pv.trace_add('write', lambda *a, i=idx, v=pv: _update_cc(i, 'min_pct', v.get()))
                dv = tk.StringVar(value=cc.get('level_dir', 'qualquer'))
                _ttk.Combobox(row, textvariable=dv, values=CLOSE_LEVEL_DIRS,
                              width=9, state='readonly', font=('Consolas', 9)
                              ).pack(side='left', padx=2)
                dv.trace_add('write', lambda *a, i=idx, v=dv: _update_cc(i, 'level_dir', v.get()))
                posv = tk.StringVar(value=cc.get('position', 'acima'))
                _ttk.Combobox(row, textvariable=posv, values=CLOSE_POSITIONS,
                              width=14, state='readonly', font=('Consolas', 9)
                              ).pack(side='left', padx=2)
                posv.trace_add('write', lambda *a, i=idx, v=posv: (
                    _update_cc(i, 'position', v.get()), _rebuild_close_ui()))
                tk.Label(row, text="da", font=('Consolas', 8),
                         bg=row_bg, fg='#888').pack(side='left', padx=2)
                rv = tk.StringVar(value=cc.get('ref_type', 'POC'))
                _ttk.Combobox(row, textvariable=rv, values=CLOSE_REF_TYPES,
                              width=12, state='readonly', font=('Consolas', 9)
                              ).pack(side='left', padx=2)
                rv.trace_add('write', lambda *a, i=idx, v=rv: (
                    _update_cc(i, 'ref_type', v.get()), _rebuild_close_ui()))
                tk.Label(row, text="C#:", font=('Consolas', 8),
                         bg=row_bg, fg='#888').pack(side='left', padx=(6, 2))
                cnv = tk.StringVar(value=str(cc.get('ref_cluster', 0)))
                tk.Entry(row, textvariable=cnv, width=3,
                         font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                         insertbackground='#fff', relief='flat', justify='center'
                         ).pack(side='left', padx=2)
                cnv.trace_add('write', lambda *a, i=idx, v=cnv: _update_cc(i, 'ref_cluster', v.get()))
                # +/- Passos (offset sobre qualquer referencia)
                tk.Label(row, text="+/- passos:", font=('Consolas', 8),
                         bg=row_bg, fg='#888').pack(side='left', padx=(6, 2))
                stv = tk.StringVar(value=str(cc.get('ref_steps', 0)))
                tk.Entry(row, textvariable=stv, width=3,
                         font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                         insertbackground='#fff', relief='flat', justify='center'
                         ).pack(side='left', padx=2)
                stv.trace_add('write', lambda *a, i=idx, v=stv: _update_cc(i, 'ref_steps', v.get()))
                # Campo N passos (se posicao = "acima/abaixo N passos")
                if 'N passos' in cc.get('position', ''):
                    tk.Label(row, text="N:", font=('Consolas', 8),
                             bg=row_bg, fg='#888').pack(side='left', padx=(4, 1))
                    psv = tk.StringVar(value=str(cc.get('position_steps', 1)))
                    tk.Entry(row, textvariable=psv, width=3,
                             font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                             insertbackground='#fff', relief='flat', justify='center'
                             ).pack(side='left', padx=1)
                    psv.trace_add('write', lambda *a, i=idx, v=psv: _update_cc(i, 'position_steps', v.get()))
                tk.Button(row, text="X", command=lambda i=idx: _remove_close_cond(i),
                          bg='#4a1a1a', fg='#ff6666', relief='flat',
                          font=('Consolas', 9, 'bold'), padx=6).pack(side='right')
                # Extra levels
                extras = cc.get('extra_levels', [])
                for ei, ext in enumerate(extras):
                    lnum = ei + 2
                    rr = tk.Frame(sb._close_cond_frame, bg=row_bg, padx=6, pady=2)
                    rr.pack(fill='x', padx=20)
                    tk.Label(rr, text=f"{lnum}o nivel:", font=('Consolas', 9, 'bold'),
                             bg=row_bg, fg='#aaccff').pack(side='left')
                    tk.Label(rr, text="Min %:", font=('Consolas', 8),
                             bg=row_bg, fg='#888').pack(side='left', padx=(8, 2))
                    epv = tk.StringVar(value=str(ext.get('min_pct', 50)))
                    tk.Entry(rr, textvariable=epv, width=4,
                             font=('Consolas', 9, 'bold'), bg='#1a1a3e', fg='#fff',
                             insertbackground='#fff', relief='flat', justify='center'
                             ).pack(side='left', padx=2)
                    epv.trace_add('write', lambda *a, ci=idx, eii=ei, v=epv:
                        _update_extra(ci, eii, 'min_pct', v.get()))
                    erv = tk.StringVar(value=ext.get('rel', 'acima'))
                    _ttk.Combobox(rr, textvariable=erv, values=['acima', 'abaixo'],
                                  width=7, state='readonly', font=('Consolas', 9)
                                  ).pack(side='left', padx=4)
                    erv.trace_add('write', lambda *a, ci=idx, eii=ei, v=erv:
                        _update_extra(ci, eii, 'rel', v.get()))
                    tk.Label(rr, text="do nivel anterior", font=('Consolas', 8),
                             bg=row_bg, fg='#666').pack(side='left', padx=2)
                    tk.Button(rr, text="X", command=lambda ci=idx, eii=ei: _remove_extra(ci, eii),
                              bg='#4a1a1a', fg='#ff6666', relief='flat',
                              font=('Consolas', 8), padx=3).pack(side='right')
                ra = tk.Frame(sb._close_cond_frame, bg=row_bg, padx=6, pady=1)
                ra.pack(fill='x', padx=20)
                tk.Button(ra, text=f"+ Adicionar {len(extras)+2}o nivel",
                          command=lambda ci=idx: _add_extra(ci),
                          bg='#2a2a1a', fg='#aaccff', relief='flat',
                          font=('Consolas', 8), padx=6).pack(side='left')
            tk.Button(sb._close_cond_frame, text="+ Adicionar Condicao de Fechamento",
                      command=_add_close_cond, bg='#4a3a1a', fg='#ffaa66',
                      relief='flat', padx=10, font=('Consolas', 10)
                      ).pack(anchor='w', padx=10, pady=4)

        _rebuild_close_ui()
        sb._rebuild_close_ui = _rebuild_close_ui

        # ===== Monkey-patch save_to_file =====
        orig_save_to_file = sb._save_to_file
        def patched_save_to_file():
            if sb.editing_idx is not None and 0 <= sb.editing_idx < len(sb.strategies):
                s = sb.strategies[sb.editing_idx]
                try:
                    s['breakeven_pts'] = int(sb.breakeven_var.get() or 0)
                except ValueError:
                    s['breakeven_pts'] = 0
                try:
                    s['trailing_step_pts'] = int(sb.trailing_var.get() or 0)
                except ValueError:
                    s['trailing_step_pts'] = 0
                s['sound_open_enabled'] = sb.sound_open_enabled_var.get()
                s['sound_open_file'] = sb.sound_open_file_var.get()
                if s['sound_open_file'] == '(nenhum)': s['sound_open_file'] = ''
                s['sound_win_enabled'] = sb.sound_win_enabled_var.get()
                s['sound_win_file'] = sb.sound_win_file_var.get()
                if s['sound_win_file'] == '(nenhum)': s['sound_win_file'] = ''
                s['sound_loss_enabled'] = sb.sound_loss_enabled_var.get()
                s['sound_loss_file'] = sb.sound_loss_file_var.get()
                if s['sound_loss_file'] == '(nenhum)': s['sound_loss_file'] = ''
                s['close_conditions'] = list(sb._close_conditions)
                s['forming_conditions'] = list(sb._forming_conditions)
            orig_save_to_file()
        sb._save_to_file = patched_save_to_file

        # ===== Monkey-patch select_strategy =====
        orig_select = sb._select_strategy
        def patched_select(idx):
            orig_select(idx)
            if 0 <= idx < len(sb.strategies):
                strat = sb.strategies[idx]
                sb.breakeven_var.set(str(int(strat.get('breakeven_pts', 0))))
                sb.trailing_var.set(str(int(strat.get('trailing_step_pts', 0))))
                sb.sound_open_enabled_var.set(bool(strat.get('sound_open_enabled', False)))
                sb.sound_open_file_var.set(strat.get('sound_open_file') or '(nenhum)')
                sb.sound_win_enabled_var.set(bool(strat.get('sound_win_enabled', False)))
                sb.sound_win_file_var.set(strat.get('sound_win_file') or '(nenhum)')
                sb.sound_loss_enabled_var.set(bool(strat.get('sound_loss_enabled', False)))
                sb.sound_loss_file_var.set(strat.get('sound_loss_file') or '(nenhum)')
                sb._close_conditions = [dict(c) for c in strat.get('close_conditions', [])]
                if hasattr(sb, '_rebuild_close_ui'):
                    sb._rebuild_close_ui()
                sb._forming_conditions = [dict(c) for c in strat.get('forming_conditions', [])]
                if hasattr(sb, '_rebuild_forming_ui'):
                    sb._rebuild_forming_ui()
        sb._select_strategy = patched_select

        # ===== Monkey-patch new_strategy =====
        orig_new = sb._new_strategy
        def patched_new():
            orig_new()
            sb.breakeven_var.set("0")
            sb.trailing_var.set("0")
            sb.sound_open_enabled_var.set(False)
            sb.sound_open_file_var.set('(nenhum)')
            sb.sound_win_enabled_var.set(False)
            sb.sound_win_file_var.set('(nenhum)')
            sb.sound_loss_enabled_var.set(False)
            sb.sound_loss_file_var.set('(nenhum)')
            sb._close_conditions = []
            if hasattr(sb, '_rebuild_close_ui'):
                sb._rebuild_close_ui()
            sb._forming_conditions = []
            if hasattr(sb, '_rebuild_forming_ui'):
                sb._rebuild_forming_ui()
        sb._new_strategy = patched_new
        # Reconfigura botao Nova
        def _find_patch(widget):
            try:
                if isinstance(widget, tk.Button) and '+ Nova' in str(widget.cget('text')):
                    widget.config(command=patched_new)
                    return True
                for child in widget.winfo_children():
                    if _find_patch(child):
                        return True
            except Exception:
                pass
            return False
        _find_patch(win)

        # ===== EXPORTAR / IMPORTAR estrategias individuais =====
        exp_imp_bar = tk.Frame(win, bg='#0a0a2a', pady=4)
        exp_imp_bar.pack(side='top', fill='x',
                         before=win.winfo_children()[1] if len(win.winfo_children()) > 1 else None)
        tk.Button(exp_imp_bar, text="EXPORTAR",
                  command=lambda: self._morpheus_export_strategy(sb),
                  bg='#1a3a5a', fg='#88ccff', relief='flat', padx=10,
                  font=('Consolas', 9, 'bold')).pack(side='left', padx=(10, 4))
        tk.Button(exp_imp_bar, text="IMPORTAR",
                  command=lambda: self._morpheus_import_strategy(sb),
                  bg='#1a3a5a', fg='#88ccff', relief='flat', padx=10,
                  font=('Consolas', 9, 'bold')).pack(side='left', padx=4)
        tk.Label(exp_imp_bar,
                 text="Exportar/importar estrategia individual ou todas",
                 font=('Consolas', 7), bg='#0a0a2a', fg='#666'
                 ).pack(side='left', padx=10)

    def _morpheus_export_strategy(self, sb):
        """Exporta estrategia selecionada ou todas do Morpheus."""
        from tkinter import filedialog, messagebox
        strats = sb.strategies
        if not strats:
            messagebox.showwarning("Exportar", "Nenhuma estrategia.")
            return
        # Pega selecionada da listbox
        sel_name = None
        try:
            sel = sb.strategy_list.curselection()
            if sel:
                sel_name = sb.strategies[sel[0]].get('name')
        except Exception:
            pass
        if sel_name:
            mode = messagebox.askyesnocancel(
                "Exportar",
                f"SIM = Exportar apenas '{sel_name}'\n"
                f"NAO = Exportar TODAS ({len(strats)})\n"
                f"CANCELAR = cancelar")
            if mode is None:
                return
            if mode:
                to_export = [s for s in strats if s.get('name') == sel_name]
                default_name = f"{sel_name}.json"
            else:
                to_export = strats
                default_name = "strategies_export.json"
        else:
            to_export = strats
            default_name = "strategies_export.json"
        path = filedialog.asksaveasfilename(
            defaultextension='.json', filetypes=[('JSON', '*.json')],
            initialfile=default_name)
        if not path:
            return
        try:
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(to_export, f, indent=2, ensure_ascii=False)
            messagebox.showinfo("Exportado",
                f"{len(to_export)} estrategia(s) exportada(s).")
        except Exception as e:
            messagebox.showerror("Erro", str(e))

    def _morpheus_import_strategy(self, sb):
        """Importa estrategia individual ou varias no Morpheus."""
        from tkinter import filedialog, messagebox
        path = filedialog.askopenfilename(filetypes=[('JSON', '*.json')])
        if not path:
            return
        try:
            with open(path, 'r', encoding='utf-8') as f:
                imported = json.load(f)
            if isinstance(imported, dict):
                imported = [imported]
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        names = [s.get('name', '?') for s in imported]
        existing = sb.strategies
        if len(imported) == 1:
            name = names[0]
            exists = any(s.get('name') == name for s in existing)
            if exists:
                resp = messagebox.askyesnocancel(
                    "Importar",
                    f"'{name}' ja existe.\n\n"
                    f"SIM = Atualizar\nNAO = Criar copia\nCANCELAR = cancelar")
                if resp is None:
                    return
                if resp:
                    sb.strategies = [s for s in existing if s.get('name') != name]
                    sb.strategies.append(imported[0])
                else:
                    imported[0]['name'] = f"{name} (imp)"
                    sb.strategies.append(imported[0])
            else:
                sb.strategies.append(imported[0])
            messagebox.showinfo("Importado",
                f"'{imported[0]['name']}' adicionada.")
        else:
            mode = messagebox.askyesnocancel(
                "Importar",
                f"{len(imported)} estrategias.\n\n"
                f"SIM = Mesclar\nNAO = Substituir\nCANCELAR = cancelar")
            if mode is None:
                return
            if mode:
                by_name = {s.get('name'): s for s in existing}
                for s in imported:
                    by_name[s.get('name')] = s
                sb.strategies = list(by_name.values())
            else:
                sb.strategies = imported
        sb._save_to_file()
        sb._refresh_list()
        self._load_strategies()

    def _on_strat_saved(self):
        self._load_strategies()

    def _refresh_mt5_symbols(self):
        """Conecta ao MT5 selecionado e carrega lista de simbolos visiveis."""
        self._status_var.set("Conectando ao MT5...")
        def _do():
            import MetaTrader5 as mt5
            mt5_path = None
            selected = self._mt5_server_var.get()
            for name, path in self._mt5_installations:
                if name == selected:
                    mt5_path = path
                    break
            mt5.shutdown()
            ok = mt5.initialize(path=mt5_path) if mt5_path else mt5.initialize()
            if not ok:
                self.root.after(0, lambda: self._status_var.set(
                    f"Falha ao conectar MT5: {mt5.last_error()}"))
                return
            from super_terminal import get_mt5_visible_symbols
            syms = get_mt5_visible_symbols()
            mt5.shutdown()
            def _apply():
                if not syms:
                    self._status_var.set(f"MT5 conectado mas sem simbolos visiveis em {selected}")
                    return
                self._mt5_sym_combo.configure(values=syms)
                cur = self._mt5_sym_var.get().strip()
                if not cur or cur not in syms:
                    for candidate in ('XAUUSDm', 'XAUUSD', 'GOLD'):
                        if candidate in syms:
                            self._mt5_sym_var.set(candidate)
                            break
                    else:
                        self._mt5_sym_var.set(syms[0])
                self._status_var.set(
                    f"{len(syms)} simbolos carregados de {selected}")
            self.root.after(0, _apply)
        threading.Thread(target=_do, daemon=True).start()

    def _check_gamma_coverage(self, asset_type, dt_from, dt_to):
        """Percorre dia-a-dia em [dt_from, dt_to] e checa quem tem gamma cache.
        Retorna (days_with, days_without) como listas de date."""
        if asset_type == 'UNKNOWN':
            return ([], [])
        d_from = dt_from.date() if isinstance(dt_from, datetime) else dt_from
        d_to = dt_to.date() if isinstance(dt_to, datetime) else dt_to
        days_with = []
        days_without = []
        cur = d_from
        while cur <= d_to:
            _, levels = delta_ideal.load_gamma_cache(asset_type, cur)
            (days_with if levels else days_without).append(cur)
            cur = cur + timedelta(days=1)
        return (days_with, days_without)

    def _show_gamma_coverage_popup(self, asset_type, dt_from, dt_to):
        """Popup avisando quais datas do range tem (ou nao) Gamma Lines."""
        if asset_type == 'UNKNOWN':
            return
        days_with, days_without = self._check_gamma_coverage(
            asset_type, dt_from, dt_to)
        total = len(days_with) + len(days_without)
        if total == 0:
            return
        fmt = lambda d: d.strftime('%d/%m/%Y')

        def _group(days, limit=20):
            if len(days) <= limit:
                return ', '.join(fmt(d) for d in days)
            return (', '.join(fmt(d) for d in days[:limit])
                    + f', ... (+{len(days) - limit})')

        if not days_without:
            messagebox.showinfo(
                "Gamma Lines",
                f"Ativo: {asset_type}\n"
                f"Gamma Lines disponiveis para TODOS os {total} dia(s).\n\n"
                f"Datas: {_group(days_with)}")
        elif not days_with:
            messagebox.showwarning(
                "Gamma Lines",
                f"Ativo: {asset_type}\n"
                f"NENHUM dos {total} dia(s) tem Gamma Lines no cache.\n\n"
                f"Datas sem gamma: {_group(days_without)}")
        else:
            messagebox.showwarning(
                "Gamma Lines",
                f"Ativo: {asset_type}\n"
                f"Cobertura: {len(days_with)}/{total} dia(s) com Gamma Lines.\n\n"
                f"COM gamma: {_group(days_with)}\n\n"
                f"SEM gamma: {_group(days_without)}")

    def _fetch_gamma(self):
        """Carrega niveis Gamma: tenta servidor (e salva cache), senao usa cache."""
        sym = getattr(self, '_symbol', '') or ''
        if not sym:
            return
        asset_type = delta_ideal.detect_asset_type(sym)
        if asset_type not in ('NASDAQ', 'XAUUSD'):
            return
        ext_time, levels = delta_ideal.fetch_gamma_levels(sym)
        if levels:
            self._gamma_levels = levels
            return
        ticks = getattr(self, '_ticks', None)
        if ticks is not None and len(ticks) > 0:
            tick_date = datetime.fromtimestamp(
                int(ticks[-1]['time']), tz=timezone.utc)
            ext_time, levels, cache_date = delta_ideal.load_gamma_cache_nearest(
                asset_type, tick_date)
            if levels:
                self._gamma_levels = levels

    def _on_atz_click(self):
        """Calcula Delta Ideal a partir dos ticks carregados (ATR local)."""
        ticks = getattr(self, '_ticks', None)
        if ticks is None or len(ticks) < 100:
            messagebox.showwarning("ATZ", "Carregue ticks primeiro (CSV ou MT5).")
            return
        candles_m1 = delta_ideal.build_candles_from_ticks(ticks, 60)
        candles_m30 = delta_ideal.build_candles_from_ticks(ticks, 1800)
        if len(candles_m1) < 2 or len(candles_m30) < 2:
            messagebox.showwarning("ATZ", "Ticks insuficientes para calcular ATR.")
            return
        atr_m1 = delta_ideal.calc_atr(candles_m1['high'], candles_m1['low'], candles_m1['close'])
        atr_m30 = delta_ideal.calc_atr(candles_m30['high'], candles_m30['low'], candles_m30['close'])
        symbol = getattr(self, '_symbol', '') or ''
        sym_info = delta_ideal.get_symbol_info(symbol) if symbol else {
            'point': 0.001, 'digits': 3, 'pSize': 0.01, 'mult': 10.0}
        mode_name = self._di_mode_var.get()
        new_delta, new_step = delta_ideal.calc_delta_ideal(
            atr_m1, atr_m30, sym_info, mode_name, symbol=symbol)
        if new_delta <= 0:
            messagebox.showwarning("ATZ", "Delta calculado invalido.")
            return
        self._delta_var.set(str(new_delta))
        self._step_var.set(f"{new_step:.3f}")
        # Baseline para threshold 15% do modo Delta Ideal Auto (paridade Oraculo)
        self._di_stable_delta = new_delta
        self._status_var.set(
            f"ATZ: {mode_name} -> Delta={new_delta} Step={new_step:.3f}")

    def _run_backtest(self):
        """Executa o backtest em background thread."""
        if not hasattr(self, '_ticks') or self._ticks is None:
            messagebox.showwarning("CSV", "Carregue um CSV primeiro.")
            return

        try:
            step = float(self._step_var.get())
            delta = int(self._delta_var.get())
        except ValueError:
            messagebox.showerror("Erro", "Passo ou Delta invalidos.")
            return

        # Spread: dinamico (real por cluster) ou fixo
        spread_enabled = self._spread_enabled_var.get()
        spread_dynamic = self._spread_dynamic_var.get() and spread_enabled
        spread_sim = 0.0
        if spread_enabled and not spread_dynamic:
            try:
                spread_sim = max(0.0, float(self._spread_value_var.get()))
            except ValueError:
                spread_sim = 0.0

        # Slippage simulado em pontos (opcional)
        slippage_pts = 0.0
        slippage_std = 0.0
        if self._slip_enabled_var.get():
            try:
                slippage_pts = max(0.0, float(self._slip_pts_var.get()))
                # std = 50% do valor medio (variabilidade razoavel)
                slippage_std = slippage_pts * 0.5
            except ValueError:
                slippage_pts = 0.0

        # Anomaly guard
        anomaly_on = bool(self._anomaly_guard_var.get())

        # Estrategias selecionadas
        sel = self._strat_combo.get()
        if sel == '(todas)':
            strats = [s for s in self._strategies if s.get('enabled')]
        else:
            strats = [s for s in self._strategies if s['name'] == sel]
        if not strats:
            messagebox.showwarning("Estrategia", "Nenhuma estrategia selecionada.")
            return

        self._status_var.set("Processando ticks...")
        self.root.update()

        mode = self._mode_var.get()

        def _run():
            t0 = time.time()

            if mode == 'multi':
                # Modo multi: testa N combinacoes step/delta
                ratio = delta / step if step > 0 else 10000
                combos = [
                    (step * 0.5, int(step * 0.5 * ratio)),
                    (step * 0.75, int(step * 0.75 * ratio)),
                    (step, delta),
                    (step * 1.5, int(step * 1.5 * ratio)),
                    (step * 2.0, int(step * 2.0 * ratio)),
                ]
                all_results = []
                for ci, (cs, cd) in enumerate(combos):
                    cs = round(cs, 3)
                    cd = max(500, cd)
                    self.root.after(0, lambda s=cs, d=cd, i=ci:
                        self._status_var.set(
                            f"[Multi {i+1}/5] Step={s} Delta={d}..."))
                    eng = BacktestEngine(tick_size=0.001, price_step=cs,
                                          criterion=cd, point=0.001)
                    eng.process_ticks(self._ticks)
                    eng.gamma_levels = list(getattr(self, '_gamma_levels', []))
                    eng.symbol = getattr(self, '_symbol', '') or ''
                    ev = StrategyEvaluator(eng)
                    ev._strategies = strats
                    ev.run(strats, spread=spread_sim,
                           dynamic_spread=spread_dynamic,
                           slippage_pts=slippage_pts,
                           slippage_std_pts=slippage_std,
                           anomaly_guard=anomaly_on)
                    all_results.append((cs, cd, eng, ev))

                elapsed = time.time() - t0
                self.root.after(0, lambda: self._show_multi_results(
                    all_results, elapsed))

            elif mode == 'auto':
                # Modo Auto S/D: simula auto-ajuste REAL
                self.root.after(0, lambda: self._status_var.set(
                    "Processando com Auto S/D..."))
                self.root.after(0, lambda: self._update_progress(10,
                    "Auto S/D: processando ticks..."))
                eng = BacktestEngine(tick_size=0.001, price_step=step,
                                      criterion=delta, point=0.001)
                eng.process_ticks_auto_sd(self._ticks,
                    target_speed=25.0,
                    default_step=step, default_delta=delta,
                    on_progress=lambda msg: self.root.after(
                        0, lambda m=msg: (self._status_var.set(m),
                                          self._update_progress(30, m))))
                self.root.after(0, lambda: self._update_progress(50,
                    "Avaliando estrategias..."))
                eng.gamma_levels = list(getattr(self, '_gamma_levels', []))
                eng.symbol = getattr(self, '_symbol', '') or ''
                ev = StrategyEvaluator(eng)
                ev._strategies = strats

                def _auto_eval_progress(msg):
                    import re
                    m = re.search(r'\((\d+)%\)', msg)
                    if m:
                        pct = 50 + int(m.group(1)) * 0.5
                    else:
                        pct = 50
                    self.root.after(0, lambda p=pct, mm=msg: (
                        self._status_var.set(mm),
                        self._update_progress(p, mm.split('(')[0].strip())))

                ev.run(strats, on_progress=_auto_eval_progress, spread=spread_sim,
                       dynamic_spread=spread_dynamic,
                       slippage_pts=slippage_pts, slippage_std_pts=slippage_std,
                       anomaly_guard=anomaly_on)
                # Por enquanto roda fixo como baseline
                elapsed = time.time() - t0
                self._backtest_engine = eng
                self._evaluator = ev
                self.root.after(0, lambda: self._show_results(elapsed))

            elif mode == 'auto_di':
                # Modo Delta Ideal (ATR): auto-ajuste por volatilidade
                di_mode_name = self._di_mode_var.get()
                sym = getattr(self, '_symbol', '') or 'XAUUSD'
                self.root.after(0, lambda: self._status_var.set(
                    f"Processando com Delta Ideal ({di_mode_name})..."))
                self.root.after(0, lambda: self._update_progress(10,
                    "Delta Ideal: processando ticks..."))
                eng = BacktestEngine(tick_size=0.001, price_step=step,
                                      criterion=delta, point=0.001)
                eng.process_ticks_auto_di(self._ticks,
                    mode_name=di_mode_name,
                    symbol=sym,
                    stable_delta=getattr(self, '_di_stable_delta', 0),
                    on_progress=lambda msg: self.root.after(
                        0, lambda m=msg: (self._status_var.set(m),
                                          self._update_progress(30, m))))
                self.root.after(0, lambda: self._update_progress(50,
                    "Avaliando estrategias..."))
                eng.gamma_levels = list(getattr(self, '_gamma_levels', []))
                eng.symbol = getattr(self, '_symbol', '') or ''
                ev = StrategyEvaluator(eng)
                ev._strategies = strats

                def _di_eval_progress(msg):
                    import re
                    m = re.search(r'\((\d+)%\)', msg)
                    if m:
                        pct = 50 + int(m.group(1)) * 0.5
                    else:
                        pct = 50
                    self.root.after(0, lambda p=pct, mm=msg: (
                        self._status_var.set(mm),
                        self._update_progress(p, mm.split('(')[0].strip())))

                ev.run(strats, on_progress=_di_eval_progress, spread=spread_sim,
                       dynamic_spread=spread_dynamic,
                       slippage_pts=slippage_pts, slippage_std_pts=slippage_std,
                       anomaly_guard=anomaly_on)
                elapsed = time.time() - t0
                self._backtest_engine = eng
                self._evaluator = ev
                self.root.after(0, lambda: self._show_results(elapsed))

            else:
                # Modo fixo (padrao)
                self.root.after(0, lambda: self._update_progress(10, "Processando ticks..."))
                eng = BacktestEngine(tick_size=0.001, price_step=step,
                                      criterion=delta, point=0.001)
                eng.process_ticks(self._ticks,
                    on_progress=lambda msg: self.root.after(
                        0, lambda m=msg: (self._status_var.set(m),
                                          self._update_progress(40, "Clusters prontos"))))
                self.root.after(0, lambda: self._update_progress(50, "Avaliando estrategias..."))
                eng.gamma_levels = list(getattr(self, '_gamma_levels', []))
                eng.symbol = getattr(self, '_symbol', '') or ''
                ev = StrategyEvaluator(eng)
                ev._strategies = strats

                def _eval_progress(msg):
                    # Extrai % da mensagem "Avaliando X/Y clusters (Z%)"
                    import re
                    m = re.search(r'\((\d+)%\)', msg)
                    if m:
                        pct = 50 + int(m.group(1)) * 0.5  # 50-100%
                    else:
                        pct = 50
                    self.root.after(0, lambda p=pct, mm=msg: (
                        self._status_var.set(mm),
                        self._update_progress(p, mm.split('(')[0].strip())))

                ev.run(strats, on_progress=_eval_progress, spread=spread_sim,
                       dynamic_spread=spread_dynamic,
                       slippage_pts=slippage_pts, slippage_std_pts=slippage_std,
                       anomaly_guard=anomaly_on)
                elapsed = time.time() - t0
                self._backtest_engine = eng
                self._evaluator = ev
                self.root.after(0, lambda: (
                    self._update_progress(100, "Concluido!"),
                    self._show_results(elapsed)))

        threading.Thread(target=_run, daemon=True).start()

    def _show_results(self, elapsed):
        """Mostra resultados do backtest nas treeviews."""
        ev = self._evaluator
        if not ev:
            return

        # Limpa
        for item in self._tree.get_children():
            self._tree.delete(item)
        for item in self._log_tree.get_children():
            self._log_tree.delete(item)

        # Conversao de preco -> dolares
        # Gold (XAU): 1 lote = 100 oz, $1 movimento = $100/lote
        try:
            lot = float(self._lot_var.get())
        except ValueError:
            lot = 0.01
        dollar_mult = lot * 100  # pra Gold; outros ativos podem ser diferente

        # Stats por estrategia
        for name, st in ev.stats.items():
            trades = st['trades']
            wins = st['wins']
            losses = st['losses']
            wr = (wins / (wins + losses) * 100) if (wins + losses) > 0 else 0
            tp = st['total_profit'] * dollar_mult
            tl = st['total_loss'] * dollar_mult
            pf = (tp / tl) if tl > 0 else (999 if tp > 0 else 0)
            avg_dur = (sum(st['durations']) / len(st['durations'])
                      ) if st['durations'] else 0
            net = tp - tl
            spread_cost = st.get('total_spread_cost', 0) * dollar_mult
            self._tree.insert('', 'end', values=(
                name, trades, wins, losses,
                f"{wr:.1f}", f"{pf:.2f}", f"{avg_dur:.1f}",
                f"${tp:.2f}", f"${tl:.2f}", f"${net:+.2f}",
            ))

        # Cache ordens para filtros + popula combo de estrategias
        self._cached_orders_for_filter = list(ev.orders)
        strat_names = sorted(set(o['strategy'] for o in ev.orders))
        self._flt_strat_cb['values'] = ['Todas'] + strat_names
        # Popula combo de datas
        clusters = self._backtest_engine.clusters if self._backtest_engine else []
        dates = set()
        for o in ev.orders:
            idx = o.get('opened_idx', 0)
            if idx < len(clusters):
                t = clusters[idx].get('t_open')
                if t:
                    dates.add(t.strftime('%d/%m/%Y'))
        self._flt_date_cb['values'] = ['Todas'] + sorted(dates)
        self._flt_dir_var.set('Todas')
        self._flt_result_var.set('Todas')
        self._flt_strat_var.set('Todas')
        self._flt_date_var.set('Todas')
        self._filter_day = None

        # Log de ordens
        for o in ev.orders:
            result = o.get('result', 'OPEN')
            tag = result.lower()
            profit = ''
            if result == 'WIN':
                net = o.get('net_pnl')
                if net is not None:
                    p = net * dollar_mult
                    profit = f"+${p:.2f}"
                else:
                    p = abs(o['entry'] - o['closed_price']) * dollar_mult
                    profit = f"+${p:.2f}"
            elif result in ('LOSS', 'EMERGENCY'):
                net = o.get('net_pnl')
                if net is not None:
                    p = abs(net) * dollar_mult
                    profit = f"-${p:.2f}"
                else:
                    p = abs(o['entry'] - o['closed_price']) * dollar_mult
                    profit = f"-${p:.2f}"
            # Data/hora do cluster de abertura
            dt_str = ''
            oidx = o['opened_idx']
            if oidx < len(clusters):
                t = clusters[oidx].get('t_open')
                if t:
                    dt_str = t.strftime('%d/%m/%Y %H:%M:%S')
            self._log_tree.insert('', 'end', values=(
                oidx,
                o.get('day_id', '-'),
                dt_str,
                o['strategy'],
                o['direction'],
                f"{o['entry']:.3f}",
                f"{o['tp']:.3f}" if o['tp'] else '',
                f"{o['sl']:.3f}" if o['sl'] else '',
                result,
                o.get('closed_idx', ''),
                profit,
            ), tags=(tag,))

        n_clusters = len(self._backtest_engine.clusters)
        n_days = len(self._backtest_engine.get_unique_days())
        total_orders = len(ev.orders)
        adj_list = getattr(self._backtest_engine, '_adjustments', [])
        n_adjustments = len(adj_list)
        adj_src = adj_list[0].get('source', 'auto_sd') if adj_list else 'auto_sd'
        adj_label = 'DI' if adj_src == 'delta_ideal' else 'S/D'
        cl_sp = self._backtest_engine.cluster_spreads
        if cl_sp:
            avg_sp = sum(cl_sp) / len(cl_sp)
            sp_info = f" | Spread din: avg={avg_sp:.3f}"
        else:
            sp_info = ""
        status = (f"Concluido em {elapsed:.1f}s | {n_clusters} clusters | "
                  f"{n_days} dias | {total_orders} ordens{sp_info}")
        if n_adjustments > 0:
            status += f" | {n_adjustments} ajustes {adj_label}"
        self._status_var.set(status)
        info = (f"Step: {self._backtest_engine.price_step:.3f} | "
                f"Delta: {self._backtest_engine.criterion}")
        if n_adjustments > 0:
            info += f" | {n_adjustments} ajustes {adj_label}"
            # Mostra ultimo ajuste
            last = adj_list[-1]
            info += f" (ultimo: {last['old_step']:.3f}->{last['new_step']:.3f})"
        self._info_label.config(text=info)

        # Preenche aba por dia
        self._fill_day_stats(ev.orders)

    def _fill_day_stats(self, orders):
        """Preenche aba 'Por Dia' com stats diarios."""
        for item in self._day_tree.get_children():
            self._day_tree.delete(item)
        # Agrupa por dia
        day_stats = {}
        clusters = self._backtest_engine.clusters
        for o in orders:
            idx = o.get('opened_idx', 0)
            if idx < len(clusters):
                t = clusters[idx].get('t_open')
                day = t.strftime('%d/%m/%Y') if t else 'N/A'
            else:
                day = 'N/A'
            if day not in day_stats:
                day_stats[day] = {'trades': 0, 'wins': 0, 'losses': 0, 'net': 0.0}
            ds = day_stats[day]
            ds['trades'] += 1
            result = o.get('result', 'OPEN')
            if result == 'WIN':
                ds['wins'] += 1
                net = o.get('net_pnl')
                if net is not None:
                    ds['net'] += net
                else:
                    ds['net'] += abs(o['entry'] - o.get('closed_price', o['entry']))
            elif result in ('LOSS', 'EMERGENCY'):
                ds['losses'] += 1
                net = o.get('net_pnl')
                if net is not None:
                    ds['net'] += net
                else:
                    ds['net'] -= abs(o['entry'] - o.get('closed_price', o['entry']))

        for day in sorted(day_stats.keys()):
            ds = day_stats[day]
            wr = (ds['wins'] / (ds['wins'] + ds['losses']) * 100
                  ) if (ds['wins'] + ds['losses']) > 0 else 0
            self._day_tree.insert('', 'end', values=(
                day, ds['trades'], ds['wins'], ds['losses'],
                f"{wr:.1f}", f"{ds['net']:+.3f}"))

    def _apply_order_filters(self):
        """Aplica filtros de direcao, resultado, estrategia e dia na aba Ordens."""
        if not self._cached_orders_for_filter:
            return
        flt_dir = self._flt_dir_var.get()
        flt_res = self._flt_result_var.get()
        flt_strat = self._flt_strat_var.get()
        flt_day = getattr(self, '_filter_day', None)
        flt_date = self._flt_date_var.get() if hasattr(self, '_flt_date_var') else 'Todas'
        if flt_date != 'Todas':
            flt_day = flt_date  # combo de data tem prioridade
        for item in self._log_tree.get_children():
            self._log_tree.delete(item)
        try:
            lot = float(self._lot_var.get())
        except ValueError:
            lot = 0.01
        dollar_mult = lot * 100
        clusters = self._backtest_engine.clusters if self._backtest_engine else []
        for o in self._cached_orders_for_filter:
            # Filtro direcao
            if flt_dir != 'Todas' and o['direction'] != flt_dir:
                continue
            # Filtro resultado
            result = o.get('result', 'OPEN')
            if flt_res != 'Todas' and result != flt_res:
                continue
            # Filtro estrategia
            if flt_strat != 'Todas' and o['strategy'] != flt_strat:
                continue
            # Filtro dia
            if flt_day:
                idx = o.get('opened_idx', 0)
                if idx < len(clusters):
                    t = clusters[idx].get('t_open')
                    day = t.strftime('%d/%m/%Y') if t else 'N/A'
                else:
                    day = 'N/A'
                if day != flt_day:
                    continue
            # Insere
            profit = ''
            if result == 'WIN':
                net = o.get('net_pnl')
                if net is not None:
                    p = net * dollar_mult
                    profit = f"+${p:.2f}"
                else:
                    p = abs(o['entry'] - o['closed_price']) * dollar_mult
                    profit = f"+${p:.2f}"
            elif result in ('LOSS', 'EMERGENCY'):
                net = o.get('net_pnl')
                if net is not None:
                    p = abs(net) * dollar_mult
                    profit = f"-${p:.2f}"
                else:
                    p = abs(o['entry'] - o.get('closed_price', o['entry'])) * dollar_mult
                    profit = f"-${p:.2f}"
            # Data/hora
            dt_str = ''
            oidx = o.get('opened_idx', 0)
            if oidx < len(clusters):
                t = clusters[oidx].get('t_open')
                if t:
                    dt_str = t.strftime('%d/%m/%Y %H:%M:%S')
            self._log_tree.insert('', 'end', values=(
                oidx, o.get('day_id', '-'), dt_str,
                o['strategy'], o['direction'],
                f"{o['entry']:.3f}",
                f"{o['tp']:.3f}" if o['tp'] else '',
                f"{o['sl']:.3f}" if o['sl'] else '',
                result, o.get('closed_idx', ''), profit,
            ), tags=(result.lower(),))

    def _clear_order_filters(self):
        """Limpa todos os filtros."""
        self._flt_dir_var.set('Todas')
        self._flt_result_var.set('Todas')
        self._flt_strat_var.set('Todas')
        self._flt_date_var.set('Todas')
        self._filter_day = None
        self._apply_order_filters()

    def _show_multi_results(self, all_results, elapsed):
        """Mostra resultados de multiplos step/delta lado a lado."""
        for item in self._tree.get_children():
            self._tree.delete(item)
        for item in self._log_tree.get_children():
            self._log_tree.delete(item)
        for item in self._day_tree.get_children():
            self._day_tree.delete(item)

        for cs, cd, eng, ev in all_results:
            for name, st in ev.stats.items():
                trades = st['trades']
                wins = st['wins']
                losses = st['losses']
                wr = (wins / (wins + losses) * 100) if (wins + losses) > 0 else 0
                tp = st['total_profit']
                tl = st['total_loss']
                pf = (tp / tl) if tl > 0 else (999 if tp > 0 else 0)
                avg_dur = (sum(st['durations']) / len(st['durations'])
                          ) if st['durations'] else 0
                net = tp - tl
                label = f"[S:{cs} D:{cd}] {name}"
                self._tree.insert('', 'end', values=(
                    label, trades, wins, losses,
                    f"{wr:.1f}", f"{pf:.2f}", f"{avg_dur:.1f}",
                    f"{tp:.3f}", f"{tl:.3f}", f"{net:+.3f}"))

        # Usa o ultimo resultado pro log
        if all_results:
            _, _, last_eng, last_ev = all_results[-1]
            self._backtest_engine = last_eng
            self._evaluator = last_ev
            try:
                lot = float(self._lot_var.get())
            except ValueError:
                lot = 0.01
            dollar_mult = lot * 100
            for o in last_ev.orders:
                result = o.get('result', 'OPEN')
                tag = result.lower()
                profit = ''
                if result == 'WIN':
                    net = o.get('net_pnl')
                    if net is not None:
                        p = net * dollar_mult
                        profit = f"+${p:.2f}"
                    else:
                        profit = f"+{abs(o['entry'] - o['closed_price']):.3f}"
                elif result in ('LOSS', 'EMERGENCY'):
                    net = o.get('net_pnl')
                    if net is not None:
                        p = abs(net) * dollar_mult
                        profit = f"-${p:.2f}"
                    else:
                        profit = f"-{abs(o['entry'] - o['closed_price']):.3f}"
                dt_str = ''
                oidx = o['opened_idx']
                cl_list = last_eng.clusters if last_eng else []
                if oidx < len(cl_list):
                    t = cl_list[oidx].get('t_open')
                    if t:
                        dt_str = t.strftime('%d/%m/%Y %H:%M:%S')
                self._log_tree.insert('', 'end', values=(
                    oidx, o.get('day_id', '-'), dt_str,
                    o['strategy'], o['direction'],
                    f"{o['entry']:.3f}",
                    f"{o['tp']:.3f}" if o['tp'] else '',
                    f"{o['sl']:.3f}" if o['sl'] else '',
                    result, o.get('closed_idx', ''), profit,
                ), tags=(tag,))

        total_combos = len(all_results)
        self._status_var.set(
            f"Multi concluido em {elapsed:.1f}s | {total_combos} combos")

    def _export_csv(self):
        """Exporta resultados pra CSV."""
        if not self._evaluator or not self._evaluator.orders:
            return
        path = filedialog.asksaveasfilename(
            defaultextension='.csv',
            filetypes=[('CSV', '*.csv')],
            initialfile='backtest_results.csv')
        if not path:
            return
        with open(path, 'w', encoding='utf-8') as f:
            f.write("cluster_idx,day_id,strategy,direction,entry,tp,sl,"
                    "result,closed_idx,profit\n")
            for o in self._evaluator.orders:
                result = o.get('result', 'OPEN')
                profit = 0
                net = o.get('net_pnl')
                if net is not None:
                    profit = net
                elif result == 'WIN':
                    profit = abs(o['entry'] - o.get('closed_price', o['entry']))
                elif result in ('LOSS', 'EMERGENCY'):
                    profit = -abs(o['entry'] - o.get('closed_price', o['entry']))
                f.write(f"{o['opened_idx']},{o.get('day_id','')},{o['strategy']},"
                        f"{o['direction']},{o['entry']:.3f},"
                        f"{o['tp']:.3f},{o['sl'] if o['sl'] else ''},"
                        f"{result},{o.get('closed_idx','')},{profit:.3f}\n")
        messagebox.showinfo("Exportado", f"Resultados salvos em:\n{path}")

    def _export_json(self):
        """Exporta resultados completos pra JSON com auto-naming e metadados."""
        if not self._evaluator:
            return
        import datetime as _dt
        # Auto-naming: backtest_[data_inicio]_a_[data_fim]_[timestamp].json
        eng = self._backtest_engine
        days = eng.get_unique_days() if hasattr(eng, 'get_unique_days') else []
        if days:
            d_start = min(days).strftime('%Y-%m-%d')
            d_end = max(days).strftime('%Y-%m-%d')
        else:
            d_start = 'sem-data'
            d_end = 'sem-data'
        now = _dt.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')
        auto_name = f"backtest_{d_start}_a_{d_end}_{now}.json"

        path = filedialog.asksaveasfilename(
            defaultextension='.json',
            filetypes=[('JSON', '*.json')],
            initialfile=auto_name)
        if not path:
            return

        # Coleta configs de simulacao dos checkboxes
        spread_val = 0.0
        if hasattr(self, '_spread_enabled_var') and self._spread_enabled_var.get():
            try:
                spread_val = float(self._spread_value_var.get())
            except Exception:
                pass
        slip_val = 0.0
        if hasattr(self, '_slip_enabled_var') and self._slip_enabled_var.get():
            try:
                slip_val = float(self._slip_pts_var.get())
            except Exception:
                pass
        anomaly_on = bool(getattr(self, '_anomaly_guard_var', None)
                          and self._anomaly_guard_var.get())

        # Nome(s) da(s) estrategia(s) testadas
        strat_names = list(self._evaluator.stats.keys()) if self._evaluator.stats else []
        strat_name = strat_names[0] if len(strat_names) == 1 else ', '.join(strat_names)

        data = {
            'strategy': strat_name,
            'strategies_tested': strat_names,
            'settings': {
                'price_step': eng.price_step,
                'criterion': eng.criterion,
                'n_clusters': len(eng.clusters),
                'n_days': len(days),
                'date_start': d_start,
                'date_end': d_end,
                'exported_at': now,
            },
            'simulation': {
                'spread': spread_val,
                'spread_enabled': spread_val > 0,
                'slippage_pts': slip_val,
                'slippage_enabled': slip_val > 0,
                'anomaly_guard': anomaly_on,
                'mode': getattr(self, '_mode_var', None) and self._mode_var.get() or 'fixo',
            },
            'stats': self._evaluator.stats,
            'orders': self._evaluator.orders,
        }
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, default=str, ensure_ascii=False)
        messagebox.showinfo("Exportado", f"Resultados salvos em:\n{path}")


    def _open_entry_log(self):
        """Abre janela com o log de entradas (entry_log.jsonl).
        Pergunta qual janela se existem slots configurados."""
        if hasattr(self, '_log_viewer_win') and self._log_viewer_win:
            try:
                self._log_viewer_win.lift()
                return
            except Exception:
                self._log_viewer_win = None

        # Detecta janelas/ativos disponiveis
        base = os.path.dirname(__file__)
        chart_slots = [None, None, None]
        try:
            vs_path = os.path.join(base, "visual_settings.json")
            if os.path.exists(vs_path):
                with open(vs_path, 'r', encoding='utf-8') as _f:
                    vs = json.load(_f)
                    chart_slots = vs.get('chart_slots', [None, None, None])
        except Exception:
            pass

        # Monta lista de janelas
        windows = [('Todas as janelas', None)]
        windows.append(('Principal (XAUUSDm)', 'XAUUSDm'))
        for i in range(3):
            if i < len(chart_slots) and chart_slots[i]:
                sym = chart_slots[i].get('symbol', '?')
                windows.append((f"Janela {i+1} - {sym}", sym))

        # Se tem mais de 2 opcoes (principal + pelo menos 1 slot), pergunta
        self._log_filter_symbol = None
        if len(windows) > 2:
            popup = tk.Toplevel(self.root)
            popup.title("Escolher Log")
            popup.configure(bg='#0a0a1a')
            popup.geometry("320x220")
            popup.transient(self.root)
            popup.grab_set()
            tk.Label(popup, text="Log de qual janela?",
                     font=('Consolas', 11, 'bold'),
                     bg='#0a0a1a', fg='#ffcc00').pack(pady=10)
            chosen = tk.IntVar(value=0)
            for idx, (label, _) in enumerate(windows):
                tk.Radiobutton(popup, text=label, variable=chosen, value=idx,
                               font=('Consolas', 10), bg='#0a0a1a', fg='#ccc',
                               selectcolor='#1a1a3a', activebackground='#0a0a1a',
                               activeforeground='#fff').pack(anchor='w', padx=20)
            def _confirm():
                sel = chosen.get()
                self._log_filter_symbol = windows[sel][1]
                popup.destroy()
                self._do_open_entry_log()
            tk.Button(popup, text="Abrir", command=_confirm,
                      bg='#1a3a4a', fg='#88ccff', font=('Consolas', 10),
                      relief='flat', padx=20).pack(pady=10)
        else:
            self._do_open_entry_log()

    def _do_open_entry_log(self):
        """Abre a janela do log (apos escolher janela)."""
        # Carrega log
        log_path = os.path.join(os.path.dirname(__file__), 'entry_log.jsonl')
        entries = []
        sym_filter = getattr(self, '_log_filter_symbol', None)
        if os.path.exists(log_path):
            try:
                with open(log_path, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            e = json.loads(line)
                            if sym_filter and e.get('symbol', '') != sym_filter:
                                continue
                            entries.append(e)
            except Exception:
                pass

        title = "Log de Entradas"
        if sym_filter:
            title += f" - {sym_filter}"
        else:
            title += " (todas as janelas)"
        win = tk.Toplevel(self.root)
        win.title(title)
        win.configure(bg='#0a0a1a')
        win.geometry("1000x500")
        win.transient(self.root)
        self._log_viewer_win = win
        win.protocol("WM_DELETE_WINDOW",
                     lambda: [setattr(self, '_log_viewer_win', None), win.destroy()])

        # Filtros
        flt = tk.Frame(win, bg='#0a0a1a')
        flt.pack(fill='x', padx=6, pady=4)
        tk.Label(flt, text="Filtros:", font=('Consolas', 9, 'bold'),
                 bg='#0a0a1a', fg='#888').pack(side='left')
        tk.Label(flt, text="Ativo:", font=('Consolas', 8),
                 bg='#0a0a1a', fg='#aaa').pack(side='left', padx=(8, 2))
        symbols = sorted(set(e.get('symbol', '?') for e in entries))
        sym_var = tk.StringVar(value='Todos')
        ttk.Combobox(flt, textvariable=sym_var, values=['Todos'] + symbols,
                     width=12, state='readonly').pack(side='left', padx=2)
        tk.Label(flt, text="Result:", font=('Consolas', 8),
                 bg='#0a0a1a', fg='#aaa').pack(side='left', padx=(8, 2))
        res_var = tk.StringVar(value='Todos')
        ttk.Combobox(flt, textvariable=res_var,
                     values=['Todos', 'WIN', 'LOSS', 'OPEN', 'BLOCKED'],
                     width=10, state='readonly').pack(side='left', padx=2)

        # Treeview
        cols = ('ts', 'symbol', 'strategy', 'dir', 'entry', 'tp', 'sl',
                'result', 'mode', 'step')
        tree = ttk.Treeview(win, columns=cols, show='headings', height=18)
        hdrs = {'ts': 'Data/Hora', 'symbol': 'Ativo', 'strategy': 'Estrategia',
                'dir': 'Dir', 'entry': 'Entry', 'tp': 'TP', 'sl': 'SL',
                'result': 'Result', 'mode': 'Modo', 'step': 'Step/Delta'}
        widths = {'ts': 130, 'symbol': 80, 'strategy': 150, 'dir': 40,
                  'entry': 80, 'tp': 80, 'sl': 80, 'result': 65,
                  'mode': 55, 'step': 90}
        for c in cols:
            tree.heading(c, text=hdrs[c])
            tree.column(c, width=widths[c], anchor='center')
        tree.column('strategy', anchor='w')

        tree.tag_configure('win', foreground='#44ff44')
        tree.tag_configure('loss', foreground='#ff4444')
        tree.tag_configure('open', foreground='#888888')
        tree.tag_configure('blocked', foreground='#ff8800')
        tree.tag_configure('real', foreground='#ffaa66', background='#1a0a0a')
        tree.tag_configure('real_win', foreground='#44ff44', background='#1a0a0a')
        tree.tag_configure('real_loss', foreground='#ff4444', background='#1a0a0a')

        sb = ttk.Scrollbar(win, orient='vertical', command=tree.yview)
        tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y', padx=(0, 6), pady=6)
        tree.pack(fill='both', expand=True, padx=6, pady=6)

        self._log_entries = entries
        self._log_tree_ref = tree
        self._log_selected_entry = None

        def _populate(flt_sym='Todos', flt_res='Todos'):
            for item in tree.get_children():
                tree.delete(item)
            for e in reversed(entries):
                if flt_sym != 'Todos' and e.get('symbol', '') != flt_sym:
                    continue
                result = e.get('result', 'OPEN')
                if flt_res != 'Todos' and result != flt_res:
                    continue
                tag = result.lower()
                if e.get('mode') == 'REAL' and result != 'BLOCKED':
                    if result == 'WIN':
                        tag = 'real_win'
                    elif result == 'LOSS':
                        tag = 'real_loss'
                    else:
                        tag = 'real'
                ps = e.get('price_step', '')
                dc = e.get('delta_crit', '')
                step_txt = f"{ps}/{dc}" if ps else ''
                sl_val = e.get('sl', '')
                sl_txt = f"{sl_val:.3f}" if isinstance(sl_val, (int, float)) and sl_val else str(sl_val)
                tp_val = e.get('tp', '')
                tp_txt = f"{tp_val:.3f}" if isinstance(tp_val, (int, float)) and tp_val else str(tp_val)
                entry_val = e.get('entry', 0)
                tree.insert('', 'end', values=(
                    e.get('ts', ''),
                    e.get('symbol', ''),
                    e.get('strategy', ''),
                    e.get('direction', ''),
                    f"{entry_val:.3f}" if isinstance(entry_val, (int, float)) else str(entry_val),
                    tp_txt, sl_txt,
                    result,
                    e.get('mode', 'VIRTUAL'),
                    step_txt,
                ), tags=(tag,))

        _populate()
        sym_var.trace_add('write', lambda *a: _populate(sym_var.get(), res_var.get()))
        res_var.trace_add('write', lambda *a: _populate(sym_var.get(), res_var.get()))

        def _on_select(event):
            sel = tree.selection()
            if sel:
                # Pega valores da linha selecionada e encontra a entrada pelo ts+strategy
                vals = tree.item(sel[0], 'values')
                if vals and len(vals) > 2:
                    sel_ts = vals[0]
                    sel_strat = vals[2]
                    for e in entries:
                        if e.get('ts') == sel_ts and e.get('strategy') == sel_strat:
                            self._log_selected_entry = e
                            break

        tree.bind('<<TreeviewSelect>>', _on_select)

        # Botoes
        bot = tk.Frame(win, bg='#0a0a1a')
        bot.pack(fill='x', padx=6, pady=6)
        tk.Button(bot, text="\u25B6 REPRODUZIR", command=self._replay_from_log,
                  bg='#1a4a4a', fg='#44ffff', relief='flat', padx=12,
                  font=('Consolas', 10, 'bold')).pack(side='left', padx=4)
        tk.Label(bot, text="Selecione uma entrada e clique REPRODUZIR (puxa ticks do MT5)",
                 font=('Consolas', 8), bg='#0a0a1a', fg='#555').pack(side='left', padx=8)
        n_total = len(entries)
        n_wins = sum(1 for e in entries if e.get('result') == 'WIN')
        n_losses = sum(1 for e in entries if e.get('result') == 'LOSS')
        n_blocked = sum(1 for e in entries if e.get('result') == 'BLOCKED')
        tk.Label(bot, text=f"Total:{n_total} W:{n_wins} L:{n_losses} B:{n_blocked}",
                 font=('Consolas', 9, 'bold'), bg='#0a0a1a', fg='#ffcc00').pack(side='right')

    def _replay_from_log(self):
        """Reproduz entrada do log puxando ticks do MT5 e processando clusters."""
        entry = getattr(self, '_log_selected_entry', None)
        if not entry:
            # Tenta pegar da selecao atual da tree
            tree = getattr(self, '_log_tree_ref', None)
            entries = getattr(self, '_log_entries', [])
            if tree:
                sel = tree.selection()
                if sel:
                    eid = sel[0]
                    for e in entries:
                        if e.get('id') == eid:
                            entry = e
                            break
            if not entry:
                messagebox.showwarning("Replay", "Selecione uma entrada no log.")
                return
        if entry.get('result') == 'BLOCKED':
            messagebox.showinfo("Replay", "Entradas bloqueadas nao podem ser reproduzidas.")
            return

        symbol = entry.get('symbol', 'XAUUSDm')
        # ts = hora LOCAL (para copy_ticks_range)
        # c0_time = hora SERVIDOR MT5 (para encontrar o cluster correto)
        ts_str = entry.get('ts', '')
        c0_str = entry.get('c0_time', '')
        ps = float(entry.get('price_step', 0.150) or 0.150)
        dc = int(entry.get('delta_crit', 1500) or 1500)

        if not ts_str:
            messagebox.showwarning("Replay", "Entrada sem timestamp.")
            return

        from datetime import datetime, timedelta
        try:
            t_local = datetime.strptime(ts_str, '%Y-%m-%d %H:%M:%S')
        except Exception:
            messagebox.showwarning("Replay", f"Timestamp invalido: {ts_str}")
            return
        # Parseia c0_time (servidor) para encontrar o cluster
        t_server = None
        if c0_str:
            try:
                t_server = datetime.strptime(c0_str, '%Y-%m-%d %H:%M:%S')
            except Exception:
                pass

        # Puxa ticks do DIA INTEIRO (inicio do dia ate a entrada + 5 min)
        # Necessario para clusters identicos ao Oraculo (prev_price acumula)
        # NOTA: nao chamamos mt5.shutdown() pra nao desconectar Oraculo
        # se estiver rodando simultaneamente na mesma maquina.
        try:
            import MetaTrader5 as mt5
            mt5.initialize()
            mt5.symbol_select(symbol, True)
            si = mt5.symbol_info(symbol)
            if not si:
                messagebox.showerror("Replay", f"Simbolo {symbol} nao encontrado no MT5.")
                return
            tick_size = si.trade_tick_size
            # Inicio do dia (hora local)
            day_start = t_local.replace(hour=0, minute=0, second=0, microsecond=0)
            t_to = t_local + timedelta(minutes=5)
            ticks = mt5.copy_ticks_range(symbol, day_start, t_to, mt5.COPY_TICKS_ALL)
        except Exception as e:
            messagebox.showerror("Replay", f"Erro ao puxar ticks: {e}")
            return

        if ticks is None or len(ticks) < 10:
            messagebox.showwarning("Replay",
                f"Sem ticks suficientes para {symbol} em {ts_str}.\n"
                f"O MT5 pode nao ter historico para essa data.")
            return

        # Processa clusters
        import super_terminal as st
        from super_terminal import ClusterEngine
        from Oraculo import adapt_clusters

        st.CLUSTER_CRITERION = dc
        eng = ClusterEngine(tick_size, si.point, ps)
        closed = eng.feed(ticks)

        if not closed or len(closed) < 3:
            messagebox.showwarning("Replay",
                f"Poucos clusters ({len(closed) if closed else 0}) gerados.\n"
                f"Tente aumentar o range de ticks.")
            return

        # Encontra o cluster mais proximo do c0_time
        # Encontra o cluster da ordem pelo PRECO DE ENTRADA
        # (mais preciso que timestamp, que pode deslocar por rebuild)
        entry_price = float(entry.get('entry', 0) or 0)
        best_idx = 0
        best_diff = float('inf')
        for i, cl in enumerate(closed):
            # O cluster da entrada contem o preco de entry dentro do OHLC
            if cl['low'] <= entry_price <= cl['high']:
                # Match por tempo tambem (desempate)
                t = cl.get('t_open')
                if t and t_server:
                    if hasattr(t, 'tzinfo') and t.tzinfo is not None:
                        t = t.replace(tzinfo=None)
                    diff = abs((t - t_server).total_seconds())
                else:
                    diff = abs(i - len(closed) // 2)  # prefere o meio
                if diff < best_diff:
                    best_diff = diff
                    best_idx = i

        # Monta a ordem
        def _safe_float(v):
            try:
                f = float(v)
                return f if f > 0 else None
            except (TypeError, ValueError):
                return None

        order = {
            'strategy': entry.get('strategy', ''),
            'direction': entry.get('direction', 'BUY'),
            'entry': float(entry.get('entry', 0) or 0),
            'tp': _safe_float(entry.get('tp')),
            'sl': _safe_float(entry.get('sl')),
            'result': entry.get('result', 'OPEN'),
            'closed_price': _safe_float(entry.get('closed_price')),
            'step': ps,
            'delta': dc,
            'datetime': entry.get('ts', ''),
        }

        # Range: 5 antes, 5 depois do cluster da ordem
        idx_from = max(0, best_idx - 5)
        idx_to = min(len(closed) - 1, best_idx + 8)
        trecho = closed[idx_from:idx_to + 1]
        adapted = adapt_clusters(trecho)

        opened_rel = best_idx - idx_from
        order['opened_idx'] = opened_rel
        # Tenta achar closed_idx pelo resultado (so clusters APOS a entrada)
        if order['result'] in ('WIN', 'LOSS') and order.get('closed_price'):
            cp = order['closed_price']
            for ci in range(opened_rel + 1, len(adapted)):
                cl = adapted[ci]
                if order['direction'] == 'BUY':
                    if cl['high'] >= cp:
                        order['closed_idx'] = ci
                        break
                else:
                    if cl['low'] <= cp:
                        order['closed_idx'] = ci
                        break
            else:
                order['closed_idx'] = len(adapted) - 1
        else:
            order['closed_idx'] = None

        ReplayPlayer(self.root, adapted, order, ps)

    def _replay_order(self):
        """Abre o ReplayPlayer para a ordem selecionada."""
        if not self._selected_order:
            messagebox.showwarning("Replay", "Selecione uma ordem na aba Ordens.")
            return
        if not self._backtest_engine or not self._backtest_engine.clusters:
            messagebox.showwarning("Replay", "Rode o backtest primeiro.")
            return
        order = self._selected_order
        clusters = self._backtest_engine.clusters
        opened = order.get('opened_idx', 0)
        closed = order.get('closed_idx', opened + 5)
        if closed is None:
            closed = min(opened + 10, len(clusters) - 1)
        # Margem: 5 antes, 3 depois
        idx_from = max(0, opened - 5)
        idx_to = min(len(clusters) - 1, closed + 3)
        # Adapta clusters do trecho
        from Oraculo import adapt_clusters
        trecho = clusters[idx_from:idx_to + 1]
        adapted = adapt_clusters(trecho)
        # Ajusta indices da ordem relativo ao trecho
        order_adj = dict(order)
        order_adj['opened_idx'] = opened - idx_from
        order_adj['closed_idx'] = (closed - idx_from) if order.get('closed_idx') is not None else None
        # Data/hora do cluster de abertura
        if opened < len(clusters):
            t = clusters[opened].get('t_open')
            order_adj['datetime'] = t.strftime('%d/%m/%Y %H:%M:%S') if t else ''
        else:
            order_adj['datetime'] = ''
        ps = order.get('step') or self._backtest_engine.price_step
        print(f"[REPLAY] clusters={len(adapted)} order_frame={order_adj['opened_idx']} "
              f"close_frame={order_adj.get('closed_idx')} ps={ps} "
              f"entry={order_adj.get('entry')} dir={order_adj.get('direction')}")
        if adapted:
            print(f"[REPLAY] cl[0] keys={list(adapted[0].keys())}")
            print(f"[REPLAY] cl[0] high={adapted[0].get('high')} low={adapted[0].get('low')} "
                  f"delta={adapted[0].get('delta')} levels={len(adapted[0].get('level_data', []))}")
        ReplayPlayer(self.root, adapted, order_adj, float(ps))


# ============================================================
# REPLAY PLAYER
# ============================================================

class ReplayPlayer:
    """Player interativo que reproduz formacao de clusters nivel por nivel."""

    # Cores identicas ao Oraculo
    CC = {
        'bg': '#0f0f23', 'grid': '#1a1a3e', 'grid_text': '#555555',
        'level_buy': '#2255aa', 'level_sell': '#aa3366',
        'poc_outline_buy': '#4488ff', 'poc_outline_sell': '#ff4466',
        'border_buy': '#44aa66', 'border_sell': '#aa4444',
        'bg_buy': '#0d1a0d', 'bg_sell': '#1a0d0d',
        'wick_buy': '#338844', 'wick_sell': '#883333',
        'text_numbers': '#dddddd', 'text_bid': '#ff88aa', 'text_ask': '#88ccff',
        'bar_delta_buy': '#2255aa', 'bar_delta_sell': '#aa3355',
        'bar_vol_ask': '#2255aa', 'bar_vol_bid': '#aa3355',
        'bar_text': '#ffffff', 'bar_delta_bg': '#0a0a1a',
        'bar_vol_bg': '#0a0a1a', 'bar_gap_bg': '#0a0a1a',
        'time_bar_bg': '#111122', 'time_bar_text': '#888888',
    }

    def __init__(self, parent, clusters, order, price_step):
        self.clusters = clusters
        self.order = order
        self.ps = price_step
        self.playing = False
        self._play_id = None
        self._speed = 1.0

        # Zoom, pan e display mode
        self._zoom_x = 1.0
        self._zoom_y = 1.0
        self._pan_x = 0
        self._pan_y = 0.0
        self._drag_start = None
        self._display_mode = 'B+A'  # 'B+A' ou 'B,A'

        # Constroi sub-frames: cada sub-frame = 1 nivel de 1 cluster
        # Formato: [(cluster_idx, n_levels_to_show), ...]
        self._subframes = []
        for ci, cl in enumerate(clusters):
            n_levels = len(cl.get('level_data', []))
            if n_levels == 0:
                self._subframes.append((ci, 0))
            else:
                for li in range(1, n_levels + 1):
                    self._subframes.append((ci, li))
        self.total_frames = len(self._subframes)
        self.frame = 0

        # Indice da ordem (em sub-frames)
        order_ci = order.get('opened_idx', 0)
        close_ci = order.get('closed_idx')
        if close_ci is None:
            close_ci = len(clusters) - 1
        # Acha o sub-frame onde o cluster da ordem comeca
        self.order_subframe = 0
        self.close_subframe = self.total_frames - 1
        for sf_i, (ci, _) in enumerate(self._subframes):
            if ci == order_ci and self.order_subframe == 0:
                self.order_subframe = sf_i
            if ci == close_ci:
                self.close_subframe = sf_i  # ultimo sub-frame desse cluster

        # Janela
        self.win = tk.Toplevel(parent)
        strat = order.get('strategy', '')
        direc = order.get('direction', '')
        result = order.get('result', 'OPEN')
        self.win.title(f"Replay: {strat} {direc} \u2192 {result}")
        self.win.configure(bg=self.CC['bg'])
        self.win.geometry("1100x700")
        self.win.minsize(800, 500)

        # Header
        hdr = tk.Frame(self.win, bg='#0a0a1a')
        hdr.pack(fill='x', padx=6, pady=4)
        rc = '#44ff44' if result == 'WIN' else '#ff4444' if result == 'LOSS' else '#ffaa00'
        tk.Label(hdr, text=f"REPLAY: {strat} - {direc} \u2192 {result}",
                 font=('Consolas', 12, 'bold'), bg='#0a0a1a', fg=rc).pack(side='left')
        entry = order.get('entry', 0)
        tp = order.get('tp', 0)
        sl = order.get('sl', 0)
        sl_txt = f"{sl:.3f}" if sl else 'N/A'
        dt_str = order.get('datetime', '')
        tk.Label(hdr, text=f"  {dt_str}  Entry:{entry:.3f}  TP:{tp:.3f}  SL:{sl_txt}",
                 font=('Consolas', 9), bg='#0a0a1a', fg='#888').pack(side='left', padx=10)

        # Canvas
        self.canvas = tk.Canvas(self.win, bg=self.CC['bg'], highlightthickness=0)
        self.canvas.pack(fill='both', expand=True, padx=4, pady=2)
        # Binds de zoom/pan
        self.canvas.bind('<MouseWheel>', self._on_wheel)
        self.canvas.bind('<ButtonPress-1>', self._on_press)
        self.canvas.bind('<B1-Motion>', self._on_drag)
        self.canvas.bind('<ButtonRelease-1>', self._on_release)
        self.canvas.bind('<Double-Button-1>', self._on_double_click)

        # Controles
        ctrl = tk.Frame(self.win, bg='#0a0a1a')
        ctrl.pack(fill='x', padx=6, pady=4)
        btn_kw = dict(font=('Consolas', 10, 'bold'), bg='#1a1a3a', fg='#ccc',
                      relief='flat', padx=8, pady=2)
        tk.Button(ctrl, text="|<", command=self._first, **btn_kw).pack(side='left', padx=2)
        tk.Button(ctrl, text="<", command=self._prev, **btn_kw).pack(side='left', padx=2)
        tk.Button(ctrl, text=">", command=self._next, **btn_kw).pack(side='left', padx=2)
        tk.Button(ctrl, text=">|", command=self._last, **btn_kw).pack(side='left', padx=2)
        self._play_btn = tk.Button(ctrl, text="\u25B6 Play", command=self._toggle_play,
                                   font=('Consolas', 10, 'bold'), bg='#1a4a1a',
                                   fg='#44ff44', relief='flat', padx=10, pady=2)
        self._play_btn.pack(side='left', padx=8)
        tk.Label(ctrl, text="Vel:", font=('Consolas', 9), bg='#0a0a1a',
                 fg='#888').pack(side='left', padx=(8, 2))
        self._speed_var = tk.StringVar(value='1x')
        ttk.Combobox(ctrl, textvariable=self._speed_var,
                     values=['0.25x', '0.5x', '1x', '2x', '4x', '8x'], width=5,
                     state='readonly').pack(side='left', padx=2)
        self._speed_var.trace_add('write', self._on_speed_change)
        self._mode_btn = tk.Button(ctrl, text="B+A", command=self._toggle_display,
                                   font=('Consolas', 9, 'bold'), bg='#1a1a3a',
                                   fg='#88ccff', relief='flat', padx=6, pady=2)
        self._mode_btn.pack(side='left', padx=4)
        tk.Button(ctrl, text="\u26F6", command=self._toggle_fullscreen,
                  font=('Consolas', 10), bg='#1a1a3a', fg='#ccc',
                  relief='flat', padx=6, pady=2).pack(side='left', padx=2)
        self.win.bind('<F11>', lambda e: self._toggle_fullscreen())
        self.win.bind('<Escape>', lambda e: self._exit_fullscreen())
        self._frame_label = tk.Label(ctrl, text="",
                                     font=('Consolas', 9, 'bold'),
                                     bg='#0a0a1a', fg='#ffcc00')
        self._frame_label.pack(side='left', padx=12)
        self._slider = tk.Scale(ctrl, from_=0, to=max(0, self.total_frames - 1),
                                orient='horizontal', bg='#0a0a1a', fg='#ccc',
                                troughcolor='#1a1a3a', highlightthickness=0,
                                showvalue=False, command=self._on_slider)
        self._slider.pack(side='left', fill='x', expand=True, padx=8)

        self.win.update_idletasks()
        self.win.after(200, self._draw)
        self.win.bind('<Configure>', self._on_resize)
        self.win.protocol("WM_DELETE_WINDOW", self._on_close)

    def _on_resize(self, event):
        if event.widget == self.win:
            # Debounce: so redesenha 100ms apos ultimo resize
            if hasattr(self, '_resize_after_id'):
                self.win.after_cancel(self._resize_after_id)
            self._resize_after_id = self.win.after(100, self._draw)

    def _on_close(self):
        self.playing = False
        if self._play_id:
            self.win.after_cancel(self._play_id)
        self.win.destroy()

    def _on_speed_change(self, *a):
        s = self._speed_var.get().replace('x', '')
        try:
            self._speed = float(s)
        except ValueError:
            self._speed = 1.0

    def _on_slider(self, val):
        self.frame = int(float(val))
        self._draw()

    def _first(self):
        self.frame = 0
        self._slider.set(0)
        self._draw()

    def _prev(self):
        if self.frame > 0:
            self.frame -= 1
            self._slider.set(self.frame)
            self._draw()

    def _next(self):
        if self.frame < self.total_frames - 1:
            self.frame += 1
            self._slider.set(self.frame)
            self._draw()

    def _last(self):
        self.frame = self.total_frames - 1
        self._slider.set(self.frame)
        self._draw()

    def _toggle_play(self):
        self.playing = not self.playing
        if self.playing:
            self._play_btn.config(text="\u23F8 Pause", bg='#4a4a1a', fg='#ffff44')
            self._play_step()
        else:
            self._play_btn.config(text="\u25B6 Play", bg='#1a4a1a', fg='#44ff44')
            if self._play_id:
                self.win.after_cancel(self._play_id)

    def _play_step(self):
        if not self.playing or self.frame >= self.total_frames - 1:
            self.playing = False
            self._play_btn.config(text="\u25B6 Play", bg='#1a4a1a', fg='#44ff44')
            return
        self.frame += 1
        self._slider.set(self.frame)
        self._draw()
        delay = max(30, int(300 / self._speed))
        self._play_id = self.win.after(delay, self._play_step)

    def _toggle_fullscreen(self):
        is_full = self.win.attributes('-fullscreen')
        self.win.attributes('-fullscreen', not is_full)
        self.win.after(50, self._draw)

    def _exit_fullscreen(self):
        self.win.attributes('-fullscreen', False)
        self.win.after(50, self._draw)

    def _toggle_display(self):
        if self._display_mode == 'B+A':
            self._display_mode = 'B,A'
            self._mode_btn.config(text='B,A', fg='#ffaa44')
        else:
            self._display_mode = 'B+A'
            self._mode_btn.config(text='B+A', fg='#88ccff')
        self._draw()

    # --- Zoom / Pan ---
    # Arrastar no grafico = pan
    # Arrastar na barra de precos (direita) = zoom vertical
    # Arrastar na time bar (inferior) = zoom horizontal
    # Mouse wheel = scroll horizontal (pan)
    # Double-click = reset

    def _on_wheel(self, event):
        d = event.delta
        if abs(d) > 10:
            d = 1 if d > 0 else -1
        # Scroll horizontal (pan)
        self._pan_x += d * 30
        self._draw()

    def _on_press(self, event):
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        mr = 75
        mb = 160
        if event.x > w - mr:
            self._drag_zone = 'price'  # zoom vertical
        elif event.y > h - mb:
            self._drag_zone = 'time'   # zoom horizontal
        else:
            self._drag_zone = 'chart'  # pan
        self._drag_start = (event.x, event.y)

    def _on_drag(self, event):
        if not self._drag_start:
            return
        dx = event.x - self._drag_start[0]
        dy = event.y - self._drag_start[1]
        zone = getattr(self, '_drag_zone', 'chart')
        if zone == 'price':
            # Arrastar pra baixo = zoom in (clusters maiores)
            self._zoom_y = max(0.2, min(10.0, self._zoom_y * (1.0 - dy * 0.005)))
        elif zone == 'time':
            # Arrastar pra direita = zoom in (clusters mais largos)
            self._zoom_x = max(0.2, min(10.0, self._zoom_x * (1.0 - dx * 0.005)))
        else:
            # Pan no grafico
            self._pan_x += dx
            self._pan_y += dy * 0.3 * self.ps
        self._drag_start = (event.x, event.y)
        self._draw()

    def _on_release(self, event):
        self._drag_start = None
        self._drag_zone = 'chart'

    def _on_double_click(self, event):
        self._zoom_x = 1.0
        self._zoom_y = 1.0
        self._pan_x = 0
        self._pan_y = 0.0
        self._draw()

    def _draw(self):
        """Draw estilo Oraculo com sub-frames nivel por nivel."""
        c = self.canvas
        c.delete('all')
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 50 or h < 50:
            self.win.after(100, self._draw)
            return

        cc = self.CC
        sf = self._subframes
        if not sf:
            return
        cur_ci, cur_li = sf[self.frame]
        self._frame_label.config(
            text=f"Frame: {self.frame + 1}/{self.total_frames}  "
                 f"Cluster: {cur_ci + 1}/{len(self.clusters)}  Nivel: {cur_li}")
        n = len(self.clusters)
        if n == 0:
            c.create_text(w // 2, h // 2, text="Sem clusters",
                         font=('Consolas', 14), fill='#ff4444')
            return

        # Margens
        mt = 25
        mb = 160
        ml_base = 10
        mr = 75
        ml = ml_base + int(self._pan_x)
        cw = w - ml_base - mr
        ch = h - mt - mb

        # Areas inferiores
        delta_h = 38
        vol_h = 38
        gap_h = 12
        delta_top = h - mb
        delta_bot = delta_top + delta_h
        vol_top = delta_bot + 2
        vol_bot = vol_top + vol_h
        gap_top = vol_bot
        gap_bot = gap_top + gap_h
        time_top = gap_bot

        # Price range com zoom
        all_p = []
        for cl in self.clusters:
            all_p.extend([cl['high'], cl['low']])
        if self.order.get('tp'):
            all_p.append(self.order['tp'])
        if self.order.get('sl'):
            all_p.append(self.order['sl'])
        pmin_raw = min(all_p)
        pmax_raw = max(all_p)
        pmid = (pmin_raw + pmax_raw) / 2.0 + self._pan_y
        half_range = (pmax_raw - pmin_raw) * 0.60 / self._zoom_y
        pmin = pmid - half_range
        pmax = pmid + half_range
        pr = pmax - pmin
        if pr <= 0:
            pr = 1.0

        def p2y(price):
            return mt + ch * (1.0 - (price - pmin) / pr)

        n_clusters = len(self.clusters)
        total_slots = max(n_clusters, 1)
        slot_w = cw * self._zoom_x / total_slots
        bar_w = max(8, slot_w * 0.85)
        half = bar_w / 2

        def i2x(i):
            return ml + (i + 0.5) * slot_w

        font_sz = max(6, min(10, int(bar_w / 5)))
        show_numbers = bar_w > 20

        # Quais clusters completos / forming
        completed_ci = cur_ci

        # === FUNDO ===
        c.create_rectangle(0, 0, w, h, fill=cc['bg'], outline='')
        c.create_rectangle(0, delta_top, w, delta_bot, fill=cc['bar_delta_bg'], outline='')
        c.create_rectangle(0, vol_top, w, vol_bot, fill=cc['bar_vol_bg'], outline='')
        c.create_rectangle(0, gap_top, w, gap_bot, fill=cc['bar_gap_bg'], outline='')
        c.create_rectangle(0, time_top, w, h, fill=cc['time_bar_bg'], outline='')

        # === GRID ===
        grid_step = self.ps
        if grid_step > 0 and pr / grid_step > 60:
            grid_step *= 2
        if grid_step > 0 and pr / grid_step > 60:
            grid_step *= 2.5
        if grid_step > 0:
            p = pmin - (pmin % grid_step) + grid_step
            while p < pmax:
                gy = p2y(p)
                if mt < gy < h - mb:
                    c.create_line(0, gy, w - mr, gy, fill=cc['grid'], width=1)
                    c.create_text(w - mr + 4, gy, text=f"{p:.3f}",
                                 font=('Consolas', 7), fill=cc['grid_text'], anchor='w')
                p += grid_step

        # Gamma Lines
        _gamma = list(getattr(self, '_gamma_levels', []))
        if _gamma:
            for glv in _gamma:
                gy = p2y(glv['price'])
                if mt < gy < h - mb:
                    c.create_line(0, gy, w - mr, gy,
                                 fill=glv['color'], width=1)
                    c.create_text(w - mr - 5, gy - 10,
                                 text=glv['name'], font=('Consolas', 7),
                                 fill=glv['color'], anchor='e')

        # Escalas
        max_delta = 1
        max_vol = 1
        for ci in range(min(completed_ci + 1, n_clusters)):
            cl = self.clusters[ci]
            max_delta = max(max_delta, abs(cl['delta']))
            max_vol = max(max_vol, cl.get('ask_vol', 0), cl.get('bid_vol', 0))

        lv_px = max(3, min(14, ch / max(1, pr / self.ps) * 0.85)) if pr > 0 else 5

        # === CLUSTERS ===
        for ci in range(min(completed_ci + 1, n_clusters)):
            cl = self.clusters[ci]
            dx = i2x(ci)
            if dx + half < 0 or dx - half > w:
                continue
            i = ci  # alias para compatibilidade
            is_buy = cl['delta'] > 0
            is_forming = (ci == cur_ci)
            levels = cl.get('level_data', [])
            n_show = cur_li if is_forming else len(levels)

            border_c = cc['border_buy'] if is_buy else cc['border_sell']
            bg_c = cc['bg_buy'] if is_buy else cc['bg_sell']
            wick_c = cc['wick_buy'] if is_buy else cc['wick_sell']

            # OHLC parcial se forming
            if is_forming and levels and n_show > 0:
                shown = levels[:n_show]
                f_high = max(lv['price'] for lv in shown) + self.ps / 2
                f_low = min(lv['price'] for lv in shown) - self.ps / 2
                f_open = cl['open']
                f_close = shown[-1]['price']
            else:
                f_high, f_low = cl['high'], cl['low']
                f_open, f_close = cl['open'], cl['close']

            y_high = p2y(f_high)
            y_low = p2y(f_low)
            y_open = p2y(f_open)
            y_close = p2y(f_close)
            body_top = min(y_open, y_close)
            body_bot = max(y_open, y_close)
            if body_bot - body_top < 3:
                body_bot = body_top + 3

            # Pavio
            c.create_line(dx, y_high, dx, y_low, fill=wick_c, width=2)
            # Fundo
            c.create_rectangle(dx - half, y_high, dx + half, y_low,
                             fill=bg_c, outline='')

            # Niveis (footprint) - mostra somente n_show
            show_levels = levels[:n_show] if levels else []
            if show_levels:
                lv_max = max((lv['ask'] + lv['bid']) for lv in levels) or 1
                for lv in show_levels:
                    ly = p2y(lv['price'])
                    if not (mt - 5 < ly < h - mb + 5):
                        continue
                    total = lv['ask'] + lv['bid']
                    frac = total / lv_max
                    lw = half * frac
                    lv_buy = lv['ask'] > lv['bid']
                    bar_color = cc['level_buy'] if lv_buy else cc['level_sell']
                    is_poc = abs(lv['price'] - cl.get('poc', -999)) < self.ps * 0.5

                    # Barra cresce da esquerda pra direita (igual Oraculo)
                    bar_left = dx - half + 1
                    bar_right = bar_left + (bar_w - 2) * frac
                    c.create_rectangle(bar_left, ly - lv_px / 2,
                                     bar_right, ly + lv_px / 2,
                                     fill=bar_color, outline='')
                    if is_poc:
                        poc_c = cc['poc_outline_buy'] if lv_buy else cc['poc_outline_sell']
                        c.create_rectangle(dx - half + 1, ly - lv_px / 2,
                                         dx + half - 1, ly + lv_px / 2,
                                         fill='', outline=poc_c, width=2)
                    if show_numbers and total > 0:
                        # Texto na metade inferior do nivel (igual Oraculo)
                        txt_y = ly + lv_px * 0.15
                        if self._display_mode == 'B,A':
                            bid_t = str(lv['bid']) if lv['bid'] < 1000 else f"{lv['bid']/1000:.1f}K"
                            ask_t = str(lv['ask']) if lv['ask'] < 1000 else f"{lv['ask']/1000:.1f}K"
                            c.create_text(dx - half * 0.45, txt_y, text=bid_t,
                                         font=('Consolas', max(5, font_sz - 1)),
                                         fill=cc['text_bid'])
                            c.create_text(dx + half * 0.45, txt_y, text=ask_t,
                                         font=('Consolas', max(5, font_sz - 1)),
                                         fill=cc['text_ask'])
                        else:
                            vol_t = str(total) if total < 1000 else f"{total/1000:.1f}K"
                            txt_c = '#ffffff' if is_poc else cc['text_numbers']
                            c.create_text(dx, txt_y, text=vol_t,
                                         font=('Consolas', font_sz), fill=txt_c)

            # Contorno body
            dash = (4, 2) if is_forming else ()
            c.create_rectangle(dx - half, body_top, dx + half, body_bot,
                             fill='', outline=border_c, width=2, dash=dash)

            # Label FORMING + linha de preco roxa
            if is_forming:
                c.create_text(dx, y_high - 10, text="FORMING",
                             font=('Consolas', 7, 'bold'), fill='#ffcc00')
                # Linha do preco atual (ultimo nivel mostrado)
                if show_levels:
                    cur_price = show_levels[-1]['price']
                    yp = p2y(cur_price)
                    if mt < yp < h - mb:
                        c.create_line(dx, yp, w - mr, yp,
                                     fill='#aa55ff', width=1, dash=(3, 2))
                        # Label do preco na escala direita
                        c.create_rectangle(w - mr, yp - 7, w, yp + 7,
                                         fill='#7733bb', outline='')
                        c.create_text(w - mr + 4, yp, text=f"{cur_price:.3f}",
                                     font=('Consolas', 7, 'bold'),
                                     fill='#ffffff', anchor='w')

            # Delta bar
            dv = cl['delta']
            d_bh = max(4, delta_h * abs(dv) / max_delta)
            d_color = cc['bar_delta_buy'] if dv > 0 else cc['bar_delta_sell']
            c.create_rectangle(dx - bar_w * 0.35, delta_bot - d_bh,
                             dx + bar_w * 0.35, delta_bot,
                             fill=d_color, outline='')
            dt = f"{dv/1000:+.1f}K" if abs(dv) >= 1000 else f"{dv:+d}"
            c.create_text(dx, delta_top + delta_h / 2, text=dt,
                         font=('Consolas', max(6, font_sz - 1)), fill=cc['bar_text'])

            # Volume bars
            av = cl.get('ask_vol', 0)
            bv = cl.get('bid_vol', 0)
            bw_v = bar_w * 0.35
            ask_bh = max(3, vol_h * av / max_vol) if max_vol > 0 else 3
            bid_bh = max(3, vol_h * bv / max_vol) if max_vol > 0 else 3
            c.create_rectangle(dx - bw_v - 1, vol_bot - ask_bh, dx - 1, vol_bot,
                             fill=cc['bar_vol_ask'], outline='')
            c.create_rectangle(dx + 1, vol_bot - bid_bh, dx + bw_v + 1, vol_bot,
                             fill=cc['bar_vol_bid'], outline='')
            side_v = av if dv > 0 else bv
            vt = f"{side_v/1000:.1f}K" if side_v >= 1000 else str(side_v)
            c.create_text(dx, vol_top + 6, text=vt,
                         font=('Consolas', max(6, font_sz - 1)), fill='#999')

            # Hora
            t_str = cl.get('time', '')
            if t_str:
                c.create_text(dx, time_top + 10, text=t_str,
                             font=('Consolas', 7, 'bold'), fill=cc['time_bar_text'])
            # ID do cluster (day_id ou idx) - azul se cluster da ordem
            day_id = cl.get('day_id')
            if day_id is None:
                day_id = ci
            order_ci_local = self.order.get('opened_idx', -1)
            id_color = '#44aaff' if ci == order_ci_local else '#888'
            id_font = ('Consolas', 8, 'bold') if ci == order_ci_local \
                else ('Consolas', 7)
            c.create_text(dx, time_top + 24, text=f"#{day_id}",
                         font=id_font, fill=id_color)

        # === ORDEM ===
        if self.frame >= self.order_subframe:
            order_ci = self.order.get('opened_idx', 0)
            close_ci = self.order.get('closed_idx')
            ox = i2x(order_ci)
            if self.frame >= self.close_subframe and close_ci is not None:
                end_x = i2x(close_ci)
            else:
                end_x = w - mr
            entry = self.order['entry']
            tp = self.order.get('tp')
            sl = self.order.get('sl')
            y_e = p2y(entry)

            # Entry line (branca solida)
            if mt < y_e < h - mb:
                c.create_line(ox, y_e, end_x, y_e, fill='#ffffff', width=2)
                # Bolinha de abertura (azul, similar a bolinha de fechamento)
                dir_color = '#44aaff' if self.order['direction'] == 'BUY' else '#ff8844'
                c.create_oval(ox - 7, y_e - 7, ox + 7, y_e + 7,
                             fill=dir_color, outline='#ffffff', width=2)
                # Letra B/S dentro da bolinha
                c.create_text(ox, y_e, text=self.order['direction'][0],
                             font=('Consolas', 8, 'bold'), fill='#ffffff')
                strat = self.order.get('strategy', '')
                if strat:
                    c.create_text(ox + 2, y_e - 10, text=strat,
                                 font=('Consolas', 8, 'bold'), fill='#ffffff', anchor='sw')
                # Step/delta
                bs = self.order.get('step') or self.order.get('bt_step')
                bd = self.order.get('delta') or self.order.get('bt_delta')
                if bs and bd:
                    c.create_text(ox + 2, y_e + 10, text=f"S{float(bs):.3f}/D{int(bd)}",
                                 font=('Consolas', 7), fill='#aaaaff', anchor='nw')

            # TP line (verde tracejada)
            if tp:
                y_t = p2y(tp)
                if mt < y_t < h - mb:
                    c.create_line(ox, y_t, end_x, y_t, fill='#44ff44', width=1, dash=(5, 3))
                    c.create_text(end_x + 2, y_t, text=f"TP {tp:.3f}",
                                 font=('Consolas', 8, 'bold'), fill='#44ff44', anchor='w')
            # SL line (vermelha tracejada)
            if sl:
                y_s = p2y(sl)
                if mt < y_s < h - mb:
                    c.create_line(ox, y_s, end_x, y_s, fill='#ff4444', width=1, dash=(5, 3))
                    c.create_text(end_x + 2, y_s, text=f"SL {sl:.3f}",
                                 font=('Consolas', 8, 'bold'), fill='#ff4444', anchor='w')
            # Close marker (bolinha)
            if self.frame >= self.close_subframe and self.order.get('closed_price') is not None:
                yc = p2y(self.order['closed_price'])
                mc = '#44ff44' if self.order.get('result') == 'WIN' else '#ff4444'
                c.create_oval(end_x - 7, yc - 7, end_x + 7, yc + 7,
                             fill=mc, outline='#ffffff', width=2)
                # Label resultado
                c.create_text(end_x, yc - 14,
                             text=self.order.get('result', ''),
                             font=('Consolas', 8, 'bold'), fill=mc)

        # === MARCADORES ===
        order_ci = self.order.get('opened_idx', 0)
        close_ci = self.order.get('closed_idx')
        c.create_text(i2x(order_ci), gap_top + gap_h / 2, text="\u25B2 ENTRY",
                     font=('Consolas', 7, 'bold'), fill='#ffcc00')
        if close_ci is not None:
            rc = '#44ff44' if self.order.get('result') == 'WIN' else '#ff4444'
            c.create_text(i2x(close_ci), gap_top + gap_h / 2,
                         text=f"\u25B2 {self.order.get('result', '')}",
                         font=('Consolas', 7, 'bold'), fill=rc)


# ============================================================
# MAIN
# ============================================================

if __name__ == '__main__':
    root = tk.Tk()
    app = BacktesterVisual(root)
    root.mainloop()
