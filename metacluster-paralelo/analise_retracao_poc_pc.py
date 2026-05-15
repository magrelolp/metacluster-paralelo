"""
Analisador profundo de entradas RETRACAO POC PC BUY.

Pipeline:
1. Le entry_log.jsonl, filtra ordens com result WIN/LOSS dessa estrategia.
2. Agrupa por (symbol, dia).
3. Pra cada dia: carrega ticks via MT5, reprocessa via ClusterEngine,
   roda ClusterAnalyzer.
4. Pra cada ordem: identifica o cluster C0 por t_open, extrai 50+ features
   (OHLC, deltas, niveis, pavios, swings, ATR, momento, contexto, etc).
5. Agrega: WR por bin de cada feature, ranking de importancia (spread WR
   entre quartis), combinacoes de features mais discriminativas.
6. Output: CSV (1 linha por ordem) + relatorio texto.

Uso:
    python analise_retracao_poc_pc.py
    python analise_retracao_poc_pc.py --strategy "OUTRA STRAT"
    python analise_retracao_poc_pc.py --csv minha.csv --report minha.txt

REGRA: roda standalone (com MT5 ja inicializado pelo terminal). Nao toca
no codigo do Oraculo. Le dados — nao escreve nada alem dos arquivos de
saida.
"""

import argparse
import csv
import json
import math
import os
import statistics
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Imports do projeto
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import MetaTrader5 as mt5  # noqa: E402
from super_terminal import ClusterEngine, PRICE_STEP, CLUSTER_CRITERION  # noqa: E402
from cluster_strategy import ClusterAnalyzer  # noqa: E402
from Oraculo import adapt_clusters  # noqa: E402


# ============================================================
# Config (override via CLI)
# ============================================================
DEFAULT_LOG = "entry_log.jsonl"
DEFAULT_CSV = "analise_retracao_poc_pc.csv"
DEFAULT_REPORT = "analise_retracao_poc_pc_report.txt"
DEFAULT_HTML = "analise_retracao_poc_pc_report.html"
DEFAULT_STRATEGY = "RETRACAO POC PC"  # match parcial (qualquer "RETRACAO POC PC ...")
DEFAULT_SYMBOL_FALLBACK = "XAUUSD"


# ============================================================
# Step 1: Load log entries
# ============================================================
def _derive_c0_time_from_ts(ts_str):
    """Converte ts (LOCAL time, jeito que time.strftime grava no log) pra
    string UTC compativel com c0_time. Retorna None se nao conseguir.

    Motivo: ordens antigas (pre-fix do c0_time) tem c0_time='' mas tem ts
    valido. Pra recuperar essas ordens na analise, derivamos um c0_time
    aproximado a partir do ts. find_cluster_by_time(approx_mode=True) pega
    o cluster cujo t_open <= ts_utc e e o mais recente — funciona pra
    close-eval (cluster fechou ~no ts) e forming-eval (cluster estava
    formando no ts).

    Usa o offset local atual da maquina (datetime.now().astimezone()) —
    assume que o log foi escrito na MESMA timezone que estamos rodando o
    script. Se o usuario mudou de tz entre logging e analise, da mismatch.
    """
    if not ts_str:
        return None
    try:
        ts_local = datetime.strptime(ts_str, '%Y-%m-%d %H:%M:%S')
    except Exception:
        return None
    local_offset = datetime.now().astimezone().utcoffset()
    if local_offset is None:
        local_offset = timedelta(0)
    ts_utc = (ts_local - local_offset).replace(tzinfo=timezone.utc)
    return ts_utc.strftime('%Y-%m-%d %H:%M:%S')


def load_log_entries(path, strategy_filter, symbol=None,
                     from_date=None, to_date=None):
    """Carrega entradas do log filtradas por strategy + result WIN/LOSS.

    Filtros opcionais:
      symbol: substring match no campo 'symbol' (ex: 'XAUUSD' bate com
              'XAUUSDm' tambem). None = nao filtra.
      from_date: 'YYYY-MM-DD' inclusive. Filtra c0_time[:10] >= from_date.
      to_date:   'YYYY-MM-DD' inclusive. Filtra c0_time[:10] <= to_date.

    Fallback: se entry nao tem c0_time (bug antigo de ordens forming-eval),
    deriva do ts (local -> UTC) e marca com '_c0_time_from_ts': True. O
    cluster lookup usa approx_mode pra esses casos.
    """
    entries = []
    if not os.path.isfile(path):
        print(f"[ERRO] arquivo {path} nao existe")
        return entries
    with open(path, encoding='utf-8') as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except Exception as exc:
                print(f"[WARN] linha {line_num} invalida: {exc}")
                continue
            strat = e.get('strategy', '')
            if strategy_filter not in strat:
                continue
            if e.get('result') not in ('WIN', 'LOSS'):
                continue  # ignora OPEN/REJECTED/CANCELLED/etc — sem outcome
            c0_time = e.get('c0_time')
            if not c0_time:
                # Fallback: deriva do ts
                derived = _derive_c0_time_from_ts(e.get('ts'))
                if not derived:
                    continue  # nem ts valido — pula
                e['c0_time'] = derived
                e['_c0_time_from_ts'] = True
            # Filtro de simbolo (substring match)
            if symbol:
                e_sym = (e.get('symbol') or '').upper()
                if symbol.upper() not in e_sym:
                    continue
            # Filtro de data (compara YYYY-MM-DD)
            day_str = e['c0_time'][:10]
            if from_date and day_str < from_date:
                continue
            if to_date and day_str > to_date:
                continue
            entries.append(e)
    return entries


# ============================================================
# Step 2: Replay ticks -> clusters
# ============================================================
def load_ticks_for_day(symbol, day_dt):
    """Carrega TODOS os ticks de um dia (UTC) via MT5 copy_ticks_range."""
    start = day_dt.replace(hour=0, minute=0, second=0, microsecond=0,
                            tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    ticks = mt5.copy_ticks_range(symbol, start, end, mt5.COPY_TICKS_INFO)
    return ticks


def replay_day(symbol, day_dt, price_step, criterion):
    """Carrega ticks + reprocessa via ClusterEngine. Retorna lista de
    clusters dicts (formato bruto da engine). Retorna [] em erro."""
    ticks = load_ticks_for_day(symbol, day_dt)
    if ticks is None or len(ticks) == 0:
        return []
    si = mt5.symbol_info(symbol)
    if si is None:
        return []
    eng = ClusterEngine(si.trade_tick_size, si.point, price_step)
    # NOTA: criterion default e CLUSTER_CRITERION global. A engine usa esse.
    # Se a entrada do log foi feita com outro criterion, idealmente
    # respeitar. Mas a engine atual nao parametriza isso facilmente —
    # usamos o criterion global. Resultados podem diferir um pouco se
    # o criterion mudou entre a entrada e a analise.
    closed = eng.feed(ticks)
    return closed


def find_cluster_by_time(clusters, c0_time_str, tol_sec=2.0,
                          approx_mode=False, max_seconds_back=300):
    """Acha cluster pelo c0_time.

    Modo EXATO (approx_mode=False, default): match com tolerancia tol_sec
    do t_open. Pra entradas com c0_time = exato t_open do cluster.

    Modo APROXIMADO (approx_mode=True): c0_time_str e um timestamp UTC
    derivado do ts (local convertido). Pega o cluster com largest t_open
    <= target_dt, dentro de max_seconds_back. Funciona pra:
      - close-eval: cluster fechou ~no ts. t_open do c0 < ts < t_close.
      - forming-eval: cluster estava formando no ts. t_open <= ts <= t_close.

    NOTA: precisa receber clusters_RAW (formato bruto da engine) porque
    adapt_clusters() descarta t_open. Indices raw/adapted sao 1:1.
    """
    try:
        target_dt = datetime.strptime(
            c0_time_str, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
    except Exception:
        return None
    if not approx_mode:
        # Match exato com tolerancia
        for i, cl in enumerate(clusters):
            t = cl.get('t_open')
            if t is None:
                continue
            try:
                diff = abs((t - target_dt).total_seconds())
            except Exception:
                continue
            if diff <= tol_sec:
                return i
        return None
    # Modo aproximado: pega cluster com largest t_open <= target_dt
    best_idx = None
    best_dt = None
    for i, cl in enumerate(clusters):
        t = cl.get('t_open')
        if t is None:
            continue
        try:
            if t > target_dt:
                continue
            if best_dt is None or t > best_dt:
                best_dt = t
                best_idx = i
        except Exception:
            continue
    if best_idx is not None and best_dt is not None:
        diff = (target_dt - best_dt).total_seconds()
        if diff > max_seconds_back:
            return None  # cluster muito antigo — provavelmente mismatch
    return best_idx


# ============================================================
# Step 3: Feature extraction
# ============================================================
def _safe_get(d, *keys, default=0):
    """d.get(keys[0]) ou d.get(keys[1]) ou ... default."""
    for k in keys:
        v = d.get(k) if d is not None else None
        if v is not None:
            return v
    return default


def _level_price(lv):
    return lv.get('price', lv.get('p', 0))


def _level_total(lv):
    return int(lv.get('ask', 0) or 0) + int(lv.get('bid', 0) or 0)


def _is_buy_level(lv):
    return int(lv.get('ask', 0) or 0) > int(lv.get('bid', 0) or 0)


def _is_sell_level(lv):
    return int(lv.get('bid', 0) or 0) > int(lv.get('ask', 0) or 0)


def _active_swing_lows_at(analyzer, target_idx, clusters):
    """Retorna [(idx, price)] de swing_lows ativos at target (close-rule)."""
    out = []
    for s_idx, s_price in getattr(analyzer, 'swing_lows', []):
        if s_idx >= target_idx:
            continue
        active = True
        for j in range(s_idx + 1, target_idx):
            if j >= len(clusters):
                break
            cj_close = clusters[j].get('close', 0)
            if cj_close > 0 and cj_close < s_price:
                active = False
                break
        if active:
            out.append((s_idx, s_price))
    return out


def _active_swing_highs_at(analyzer, target_idx, clusters):
    out = []
    for s_idx, s_price in getattr(analyzer, 'swing_highs', []):
        if s_idx >= target_idx:
            continue
        active = True
        for j in range(s_idx + 1, target_idx):
            if j >= len(clusters):
                break
            cj_close = clusters[j].get('close', 0)
            if cj_close > 0 and cj_close > s_price:
                active = False
                break
        if active:
            out.append((s_idx, s_price))
    return out


def extract_features(entry, clusters_adapted, clusters_raw, target_idx,
                     analyzer, price_step):
    """Extrai TODOS os features de uma ordem.

    clusters_adapted: lista no formato adaptado (ask_vol/bid_vol,
                       level_data com price/ask/bid). NAO tem t_open.
    clusters_raw: lista bruta da engine (com t_open datetime).
                  Indices 1:1 com clusters_adapted.
    target_idx: indice do cluster C0 (a ordem) — em ambas as listas.
    analyzer: ClusterAnalyzer ja rodado sobre clusters_adapted
    price_step: passo de preco (do log entry)
    """
    feats = {}
    n = len(clusters_adapted)
    if target_idx < 0 or target_idx >= n:
        return None
    c0 = clusters_adapted[target_idx]
    ps = price_step or 0.150

    # ===== Identificacao =====
    feats['log_id'] = entry.get('id', '')
    feats['c0_time'] = entry.get('c0_time', '')
    feats['symbol'] = entry.get('symbol', '')
    feats['result'] = entry.get('result', '')
    feats['mode'] = entry.get('mode', 'VIRTUAL')

    # ===== Tempo / Contexto =====
    ts = entry.get('ts', '')
    try:
        dt = datetime.strptime(ts, '%Y-%m-%d %H:%M:%S')
        feats['hour'] = dt.hour
        feats['minute_of_hour'] = dt.minute
        feats['day_of_week'] = dt.weekday()
        # Sessao (UTC-3 BRT — Exness): asia <09, london 09-13, ny 13-17, off 17+
        h = dt.hour
        if h < 5:
            feats['session'] = 'noite'
        elif h < 9:
            feats['session'] = 'asia'
        elif h < 13:
            feats['session'] = 'londres'
        elif h < 17:
            feats['session'] = 'ny'
        else:
            feats['session'] = 'tarde_us'
    except Exception:
        feats['hour'] = -1
        feats['minute_of_hour'] = -1
        feats['day_of_week'] = -1
        feats['session'] = 'unknown'
    feats['day_id'] = entry.get('day_id', -1)
    feats['cluster_idx'] = target_idx

    # ===== Ordem =====
    entry_price = entry.get('entry') or 0
    tp = entry.get('tp') or 0
    sl = entry.get('sl') or 0
    feats['entry_price'] = entry_price
    feats['tp_price'] = tp
    feats['sl_price'] = sl
    feats['tp_dist_pts'] = abs(tp - entry_price) if tp else 0
    feats['sl_dist_pts'] = abs(entry_price - sl) if sl else 0
    if feats['sl_dist_pts'] > 0:
        feats['rr_ratio'] = feats['tp_dist_pts'] / feats['sl_dist_pts']
    else:
        feats['rr_ratio'] = 0
    feats['tp_dist_levels'] = (feats['tp_dist_pts'] / ps) if ps else 0
    feats['sl_dist_levels'] = (feats['sl_dist_pts'] / ps) if ps else 0
    feats['spread_at_open'] = entry.get('spread_at_open') or 0
    feats['bid_at_open'] = entry.get('bid_at_open') or 0
    feats['ask_at_open'] = entry.get('ask_at_open') or 0
    if ps > 0 and feats['spread_at_open']:
        feats['spread_to_step_ratio'] = feats['spread_at_open'] / ps
    else:
        feats['spread_to_step_ratio'] = 0

    # ===== C0: OHLC + volumes =====
    cl_open = c0.get('open', 0)
    cl_close = c0.get('close', 0)
    cl_high = c0.get('high', 0)
    cl_low = c0.get('low', 0)
    feats['c0_open'] = cl_open
    feats['c0_close'] = cl_close
    feats['c0_high'] = cl_high
    feats['c0_low'] = cl_low
    feats['c0_delta'] = c0.get('delta', 0)
    feats['c0_ask'] = _safe_get(c0, 'ask_vol', 'ask_total', 'ask')
    feats['c0_bid'] = _safe_get(c0, 'bid_vol', 'bid_total', 'bid')
    feats['c0_count'] = c0.get('count', 0)
    feats['c0_poc'] = c0.get('poc', 0)
    feats['c0_range'] = cl_high - cl_low if cl_high > cl_low else 0
    feats['c0_body'] = abs(cl_close - cl_open)
    feats['c0_body_to_range'] = (
        feats['c0_body'] / feats['c0_range'] if feats['c0_range'] > 0 else 0)
    feats['c0_upper_wick'] = max(0, cl_high - max(cl_open, cl_close))
    feats['c0_lower_wick'] = max(0, min(cl_open, cl_close) - cl_low)
    feats['c0_upper_wick_to_range'] = (
        feats['c0_upper_wick'] / feats['c0_range'] if feats['c0_range'] > 0 else 0)
    feats['c0_lower_wick_to_range'] = (
        feats['c0_lower_wick'] / feats['c0_range'] if feats['c0_range'] > 0 else 0)
    feats['c0_vol_total'] = feats['c0_ask'] + feats['c0_bid']
    feats['c0_imbalance'] = (
        (feats['c0_ask'] - feats['c0_bid']) / feats['c0_vol_total']
        if feats['c0_vol_total'] > 0 else 0)
    feats['c0_direction'] = 'compra' if feats['c0_delta'] > 0 else 'venda'

    # ===== C0: levels =====
    levels = c0.get('level_data', []) or []
    feats['c0_num_levels'] = len(levels)
    body_top = max(cl_open, cl_close)
    body_bot = min(cl_open, cl_close)
    half = ps * 0.5
    upper_wick_levels = [lv for lv in levels
                          if _level_price(lv) > body_top + half]
    lower_wick_levels = [lv for lv in levels
                          if _level_price(lv) < body_bot - half]
    feats['c0_upper_wick_lv_count'] = len(upper_wick_levels)
    feats['c0_lower_wick_lv_count'] = len(lower_wick_levels)
    feats['c0_has_upper_wick'] = 1 if upper_wick_levels else 0
    feats['c0_has_lower_wick'] = 1 if lower_wick_levels else 0
    feats['c0_upper_wick_buy'] = sum(1 for lv in upper_wick_levels
                                       if _is_buy_level(lv))
    feats['c0_upper_wick_sell'] = sum(1 for lv in upper_wick_levels
                                        if _is_sell_level(lv))
    feats['c0_lower_wick_buy'] = sum(1 for lv in lower_wick_levels
                                       if _is_buy_level(lv))
    feats['c0_lower_wick_sell'] = sum(1 for lv in lower_wick_levels
                                        if _is_sell_level(lv))
    if upper_wick_levels:
        upper_vol = sum(_level_total(lv) for lv in upper_wick_levels)
        feats['c0_upper_wick_vol'] = upper_vol
        feats['c0_upper_wick_vol_pct'] = (
            upper_vol / feats['c0_vol_total'] * 100
            if feats['c0_vol_total'] > 0 else 0)
    else:
        feats['c0_upper_wick_vol'] = 0
        feats['c0_upper_wick_vol_pct'] = 0
    if lower_wick_levels:
        lower_vol = sum(_level_total(lv) for lv in lower_wick_levels)
        feats['c0_lower_wick_vol'] = lower_vol
        feats['c0_lower_wick_vol_pct'] = (
            lower_vol / feats['c0_vol_total'] * 100
            if feats['c0_vol_total'] > 0 else 0)
    else:
        feats['c0_lower_wick_vol'] = 0
        feats['c0_lower_wick_vol_pct'] = 0

    # POC: posicao no range, lado dominante, % do volume
    poc_p = feats['c0_poc']
    if feats['c0_range'] > 0:
        poc_pos = (poc_p - cl_low) / feats['c0_range']
    else:
        poc_pos = 0.5
    feats['c0_poc_position'] = poc_pos  # 0.0 = bottom, 1.0 = top
    if poc_pos < 0.33:
        feats['c0_poc_terco'] = 'baixo'
    elif poc_pos < 0.67:
        feats['c0_poc_terco'] = 'medio'
    else:
        feats['c0_poc_terco'] = 'alto'
    poc_lv = None
    for lv in levels:
        if abs(_level_price(lv) - poc_p) <= half:
            poc_lv = lv
            break
    if poc_lv is not None:
        poc_ask = int(poc_lv.get('ask', 0) or 0)
        poc_bid = int(poc_lv.get('bid', 0) or 0)
        feats['c0_poc_ask'] = poc_ask
        feats['c0_poc_bid'] = poc_bid
        poc_total = poc_ask + poc_bid
        feats['c0_poc_total'] = poc_total
        feats['c0_poc_dominant'] = (
            'compra' if poc_ask > poc_bid else
            ('venda' if poc_bid > poc_ask else 'neutro'))
        feats['c0_poc_pct_of_vol'] = (
            poc_total / feats['c0_vol_total'] * 100
            if feats['c0_vol_total'] > 0 else 0)
    else:
        feats['c0_poc_ask'] = 0
        feats['c0_poc_bid'] = 0
        feats['c0_poc_total'] = 0
        feats['c0_poc_dominant'] = 'unknown'
        feats['c0_poc_pct_of_vol'] = 0

    if levels:
        max_lv_vol = max(_level_total(lv) for lv in levels)
        feats['c0_max_level_vol'] = max_lv_vol
        feats['c0_avg_level_vol'] = (
            sum(_level_total(lv) for lv in levels) / len(levels))
        # Maioria dos niveis: compra ou venda?
        buy_lvs = sum(1 for lv in levels if _is_buy_level(lv))
        sell_lvs = sum(1 for lv in levels if _is_sell_level(lv))
        feats['c0_buy_levels_count'] = buy_lvs
        feats['c0_sell_levels_count'] = sell_lvs
        feats['c0_buy_levels_pct'] = (
            buy_lvs / len(levels) * 100 if levels else 0)
    else:
        feats['c0_max_level_vol'] = 0
        feats['c0_avg_level_vol'] = 0
        feats['c0_buy_levels_count'] = 0
        feats['c0_sell_levels_count'] = 0
        feats['c0_buy_levels_pct'] = 0

    # ===== C0 e classificado como AC/EC/AV/EV? =====
    feats['c0_exc_aus_type'] = ''
    feats['c0_exc_aus_pct'] = 0
    for e_idx, e_tp, pct in getattr(analyzer, 'exc_aus', []):
        if e_idx == target_idx:
            feats['c0_exc_aus_type'] = e_tp
            feats['c0_exc_aus_pct'] = pct
            break
    # Progressao/regressao?
    feats['c0_prog_type'] = ''
    for p_idx, p_tp in getattr(analyzer, 'progressions', []):
        if p_idx == target_idx:
            feats['c0_prog_type'] = p_tp
            break

    # ===== PC referenciado (dado pelo log) =====
    # IMPORTANTE: pc_idx_log e o indice no ESPACO ORIGINAL (multi-day) do
    # Oraculo, nao no espaco do dia replayado. Usar a DISTANCIA relativa
    # (cluster_idx do C0 no log - pc_idx no log) e mapear pra o dia atual.
    pc_idx_log = None
    pc_snapshot = None
    for cs in entry.get('clusters', []) or []:
        if cs.get('cn') == -1 and cs.get('ref_type') == 'PC':
            pc_idx_log = cs.get('idx')
            pc_snapshot = cs
            break
    feats['pc_idx'] = pc_idx_log if pc_idx_log is not None else -1
    # Calcula distancia relativa (PC sempre antes do C0)
    c0_idx_log = entry.get('cluster_idx')
    pc_dist = None
    if pc_idx_log is not None and c0_idx_log is not None:
        try:
            pc_dist = int(c0_idx_log) - int(pc_idx_log)
        except (ValueError, TypeError):
            pc_dist = None
    pc_idx_in_day = (target_idx - pc_dist) if pc_dist is not None else None
    pc_in_range = (pc_idx_in_day is not None and 0 <= pc_idx_in_day < n)

    if pc_in_range:
        pc_cl = clusters_adapted[pc_idx_in_day]
        feats['pc_dist_clusters'] = pc_dist
        feats['pc_open'] = pc_cl.get('open', 0)
        feats['pc_close'] = pc_cl.get('close', 0)
        feats['pc_high'] = pc_cl.get('high', 0)
        feats['pc_low'] = pc_cl.get('low', 0)
        feats['pc_poc'] = pc_cl.get('poc', 0)
        feats['pc_delta'] = pc_cl.get('delta', 0)
        feats['pc_ask'] = _safe_get(pc_cl, 'ask_vol', 'ask_total', 'ask')
        feats['pc_bid'] = _safe_get(pc_cl, 'bid_vol', 'bid_total', 'bid')
        # Tempo entre PC e C0 — usa clusters_RAW pra t_open
        try:
            pc_t_raw = clusters_raw[pc_idx_in_day].get('t_open') \
                if pc_idx_in_day < len(clusters_raw) else None
            c0_t_raw = clusters_raw[target_idx].get('t_open') \
                if target_idx < len(clusters_raw) else None
            if pc_t_raw and c0_t_raw:
                feats['pc_age_seconds'] = (c0_t_raw - pc_t_raw).total_seconds()
            else:
                feats['pc_age_seconds'] = -1
        except Exception:
            feats['pc_age_seconds'] = -1
    elif pc_snapshot is not None:
        # Fallback: usa o snapshot do log direto (nao tem level_data nem
        # t_open mas tem OHLC, POC, ask, bid). Cobre cross-day onde o PC
        # esta fora do dia replayado.
        feats['pc_dist_clusters'] = pc_dist if pc_dist is not None else -1
        feats['pc_open'] = pc_snapshot.get('open', 0)
        feats['pc_close'] = pc_snapshot.get('close', 0)
        feats['pc_high'] = pc_snapshot.get('high', 0)
        feats['pc_low'] = pc_snapshot.get('low', 0)
        feats['pc_poc'] = pc_snapshot.get('poc', 0)
        feats['pc_delta'] = pc_snapshot.get('delta', 0)
        feats['pc_ask'] = _safe_get(pc_snapshot, 'ask_vol', 'ask_total', 'ask')
        feats['pc_bid'] = _safe_get(pc_snapshot, 'bid_vol', 'bid_total', 'bid')
        feats['pc_age_seconds'] = -1  # sem t_open no snapshot
    else:
        feats['pc_dist_clusters'] = -1
        feats['pc_open'] = 0
        feats['pc_close'] = 0
        feats['pc_high'] = 0
        feats['pc_low'] = 0
        feats['pc_poc'] = 0
        feats['pc_delta'] = 0
        feats['pc_ask'] = 0
        feats['pc_bid'] = 0
        feats['pc_age_seconds'] = -1

    # Derivados (validos para ambos paths que tem PC)
    if pc_in_range or pc_snapshot is not None:
        feats['pc_vol_total'] = feats['pc_ask'] + feats['pc_bid']
        feats['pc_range'] = max(0, feats['pc_high'] - feats['pc_low'])
        feats['pc_body'] = abs(feats['pc_close'] - feats['pc_open'])
        # Distancias C0 vs PC POC
        feats['c0_close_to_pc_poc'] = abs(cl_close - feats['pc_poc'])
        feats['c0_close_to_pc_poc_levels'] = (
            feats['c0_close_to_pc_poc'] / ps if ps > 0 else 0)
        feats['c0_low_to_pc_poc'] = cl_low - feats['pc_poc']  # signed
        feats['c0_high_to_pc_poc'] = cl_high - feats['pc_poc']  # signed
        # PC ainda valida no momento da entrada? (close < poc da PC invalida)
        # So checavel se PC esta no dia (precisamos dos clusters intermediarios)
        invalidated = False
        if pc_in_range:
            for j in range(pc_idx_in_day + 1, target_idx):
                if j >= n:
                    break
                cj_close = clusters_adapted[j].get('close', 0)
                if cj_close > 0 and cj_close < feats['pc_poc']:
                    invalidated = True
                    break
        feats['pc_was_invalidated'] = 1 if invalidated else 0
    else:
        feats['pc_vol_total'] = 0
        feats['pc_range'] = 0
        feats['pc_body'] = 0
        feats['c0_close_to_pc_poc'] = 0
        feats['c0_close_to_pc_poc_levels'] = 0
        feats['c0_low_to_pc_poc'] = 0
        feats['c0_high_to_pc_poc'] = 0
        feats['pc_was_invalidated'] = 0

    # ===== Cluster anterior (C-1) =====
    if target_idx > 0:
        prev = clusters_adapted[target_idx - 1]
        feats['prev_delta'] = prev.get('delta', 0)
        feats['prev_ask'] = _safe_get(prev, 'ask_vol', 'ask_total', 'ask')
        feats['prev_bid'] = _safe_get(prev, 'bid_vol', 'bid_total', 'bid')
        feats['prev_vol_total'] = feats['prev_ask'] + feats['prev_bid']
        feats['prev_range'] = max(
            0, prev.get('high', 0) - prev.get('low', 0))
        feats['prev_direction'] = (
            'compra' if feats['prev_delta'] > 0 else 'venda')
        if feats['prev_vol_total'] > 0:
            feats['c0_vol_pct_vs_prev'] = (
                (feats['c0_vol_total'] / feats['prev_vol_total']) - 1) * 100
        else:
            feats['c0_vol_pct_vs_prev'] = 0
    else:
        feats['prev_delta'] = 0
        feats['prev_ask'] = 0
        feats['prev_bid'] = 0
        feats['prev_vol_total'] = 0
        feats['prev_range'] = 0
        feats['prev_direction'] = 'unknown'
        feats['c0_vol_pct_vs_prev'] = 0

    # ===== Estrutura: swings e segmentos =====
    active_lows = _active_swing_lows_at(analyzer, target_idx, clusters_adapted)
    active_highs = _active_swing_highs_at(
        analyzer, target_idx, clusters_adapted)
    feats['num_active_swing_lows'] = len(active_lows)
    feats['num_active_swing_highs'] = len(active_highs)
    if active_lows:
        nearest = max(active_lows, key=lambda x: x[0])
        feats['nearest_swing_low_dist_clusters'] = target_idx - nearest[0]
        feats['nearest_swing_low_dist_pts'] = abs(cl_close - nearest[1])
        feats['nearest_swing_low_dist_levels'] = (
            abs(cl_close - nearest[1]) / ps if ps > 0 else 0)
        feats['nearest_swing_low_below_close'] = (
            1 if nearest[1] < cl_close else 0)
    else:
        feats['nearest_swing_low_dist_clusters'] = -1
        feats['nearest_swing_low_dist_pts'] = -1
        feats['nearest_swing_low_dist_levels'] = -1
        feats['nearest_swing_low_below_close'] = 0
    if active_highs:
        nearest = max(active_highs, key=lambda x: x[0])
        feats['nearest_swing_high_dist_clusters'] = target_idx - nearest[0]
        feats['nearest_swing_high_dist_pts'] = abs(cl_close - nearest[1])
        feats['nearest_swing_high_dist_levels'] = (
            abs(cl_close - nearest[1]) / ps if ps > 0 else 0)
        feats['nearest_swing_high_above_close'] = (
            1 if nearest[1] > cl_close else 0)
    else:
        feats['nearest_swing_high_dist_clusters'] = -1
        feats['nearest_swing_high_dist_pts'] = -1
        feats['nearest_swing_high_dist_levels'] = -1
        feats['nearest_swing_high_above_close'] = 0

    # Ultimo topo / fundo (analyzer.get_top/bottom_segments)
    try:
        top_segs = analyzer.get_top_segments() or []
    except Exception:
        top_segs = []
    try:
        bot_segs = analyzer.get_bottom_segments() or []
    except Exception:
        bot_segs = []
    # Segmento ativo no momento target (start_idx <= target-1, end_idx >= target-1)
    active_top = None
    for seg in top_segs:
        if seg[0] < target_idx and seg[1] >= target_idx - 1:
            active_top = seg
            break
    active_bot = None
    for seg in bot_segs:
        if seg[0] < target_idx and seg[1] >= target_idx - 1:
            active_bot = seg
            break
    if active_top:
        feats['last_topo_dist_pts'] = abs(cl_close - active_top[2])
        feats['last_topo_dist_clusters'] = target_idx - active_top[0]
        feats['last_topo_above_close'] = (
            1 if active_top[2] > cl_close else 0)
    else:
        feats['last_topo_dist_pts'] = -1
        feats['last_topo_dist_clusters'] = -1
        feats['last_topo_above_close'] = 0
    if active_bot:
        feats['last_fundo_dist_pts'] = abs(cl_close - active_bot[2])
        feats['last_fundo_dist_clusters'] = target_idx - active_bot[0]
        feats['last_fundo_below_close'] = (
            1 if active_bot[2] < cl_close else 0)
    else:
        feats['last_fundo_dist_pts'] = -1
        feats['last_fundo_dist_clusters'] = -1
        feats['last_fundo_below_close'] = 0

    # Snap-flag: ha swing-low/fundo cuja LINHA cruza o range vertical de
    # pc-1 (mesmo helper usado pela estrategia — replicado aqui).
    # Usa pc_idx_in_day (mapeado pra o dia replayado), nao o pc_idx do log.
    feats['snap_block_present'] = 0
    if pc_in_range:
        ant_idx = pc_idx_in_day - 1
        if 0 <= ant_idx < n:
            ant_cl = clusters_adapted[ant_idx]
            ant_low = ant_cl.get('low', 0)
            ant_high = ant_cl.get('high', 0)
            if ant_low > 0 and ant_high > 0 and ant_low <= ant_high:
                # Swing-lows ativos com price em [ant_low, ant_high]
                snap_found = False
                for s_idx, s_price in active_lows:
                    if s_idx > ant_idx:
                        continue
                    if ant_low <= s_price <= ant_high:
                        snap_found = True
                        break
                if not snap_found:
                    for seg in bot_segs:
                        if seg[0] > ant_idx:
                            continue
                        if seg[1] < target_idx - 1:
                            continue
                        if ant_low <= seg[2] <= ant_high:
                            snap_found = True
                            break
                feats['snap_block_present'] = 1 if snap_found else 0

    # ===== Volatilidade (ATR-style) =====
    for n_back in (5, 15, 30):
        n_avail = min(n_back, target_idx)
        if n_avail > 0:
            ranges = [
                max(0, clusters_adapted[target_idx - i].get('high', 0) -
                    clusters_adapted[target_idx - i].get('low', 0))
                for i in range(1, n_avail + 1)
            ]
            feats[f'atr_{n_back}'] = sum(ranges) / len(ranges)
        else:
            feats[f'atr_{n_back}'] = 0

    # ===== Tendencia / momento =====
    for n_back in (5, 15, 30):
        n_avail = min(n_back, target_idx)
        if n_avail > 0:
            deltas = [clusters_adapted[target_idx - i].get('delta', 0)
                      for i in range(1, n_avail + 1)]
            feats[f'delta_sum_last_{n_back}'] = sum(deltas)
            feats[f'delta_mean_last_{n_back}'] = sum(deltas) / len(deltas)
            buys = sum(1 for d in deltas if d > 0)
            feats[f'buy_clusters_last_{n_back}'] = buys
            feats[f'sell_clusters_last_{n_back}'] = n_avail - buys
            feats[f'buy_pct_last_{n_back}'] = buys / n_avail * 100
        else:
            feats[f'delta_sum_last_{n_back}'] = 0
            feats[f'delta_mean_last_{n_back}'] = 0
            feats[f'buy_clusters_last_{n_back}'] = 0
            feats[f'sell_clusters_last_{n_back}'] = 0
            feats[f'buy_pct_last_{n_back}'] = 0

    # Mudanca de preco recente (movimento)
    for n_back in (5, 15):
        n_avail = min(n_back, target_idx)
        if n_avail > 0:
            ref = clusters_adapted[target_idx - n_avail].get('close', cl_close)
            feats[f'price_change_last_{n_back}'] = cl_close - ref
            feats[f'price_change_levels_last_{n_back}'] = (
                (cl_close - ref) / ps if ps > 0 else 0)
        else:
            feats[f'price_change_last_{n_back}'] = 0
            feats[f'price_change_levels_last_{n_back}'] = 0

    # Velocidade aproximada (clusters/seg) — usa clusters_RAW (com t_open)
    if target_idx >= 5 and target_idx < len(clusters_raw):
        try:
            t_now = clusters_raw[target_idx].get('t_open')
            t_5_ago = clusters_raw[target_idx - 5].get('t_open') \
                if (target_idx - 5) < len(clusters_raw) else None
            if t_now and t_5_ago:
                dt_sec = (t_now - t_5_ago).total_seconds()
                if dt_sec > 0:
                    feats['cluster_speed_sec'] = dt_sec / 5
                else:
                    feats['cluster_speed_sec'] = -1
            else:
                feats['cluster_speed_sec'] = -1
        except Exception:
            feats['cluster_speed_sec'] = -1
    else:
        feats['cluster_speed_sec'] = -1

    # ===== WALK-FORWARD (pra TP/SL simulator) =====
    # Captura ate WALK_FORWARD_MAX clusters depois de C0 a sequencia de
    # max_high_so_far e max_low_so_far (relativos ao entry). Permite
    # simular "se TP fosse X e SL fosse Y, hit teria sido WIN/LOSS" em
    # qualquer R:R sem reprocessar ticks.
    # Pra BUY: hit_tp se max_high >= entry+TP. hit_sl se max_low <= entry-SL.
    # Pra SELL: hit_tp se max_low <= entry-TP. hit_sl se max_high >= entry+SL.
    # Conservador: se ambos no mesmo cluster, prioriza SL.
    WALK_FORWARD_MAX = 30  # clusters
    wf_data = []  # [(max_high_above_entry, max_low_below_entry), ...]
    running_high = entry_price
    running_low = entry_price
    for j in range(target_idx + 1,
                    min(target_idx + 1 + WALK_FORWARD_MAX,
                        len(clusters_adapted))):
        cl_j = clusters_adapted[j]
        h = cl_j.get('high', entry_price)
        lo = cl_j.get('low', entry_price)
        if h > running_high:
            running_high = h
        if lo < running_low:
            running_low = lo
        # Salva relativo ao entry (em pontos)
        wf_data.append((round(running_high - entry_price, 5),
                         round(entry_price - running_low, 5)))
    feats['_walk_forward'] = wf_data

    return feats


# ============================================================
# Step 4: Aggregate stats
# ============================================================
def _is_numeric(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and (
        not isinstance(v, float) or not math.isnan(v))


def _trade_pnl(f):
    """PNL teorico de UMA ordem (em pontos de preco): TP_dist se WIN,
    -SL_dist se LOSS. Aplicavel pra ambos BUY e SELL pq ja sao distancias."""
    if f.get('result') == 'WIN':
        return float(f.get('tp_dist_pts', 0) or 0)
    if f.get('result') == 'LOSS':
        return -float(f.get('sl_dist_pts', 0) or 0)
    return 0.0


def _wilson_ci_low(wins, n, z=1.96):
    """Wilson lower bound da WR. Aproximacao normal — sem scipy.
    Usado pra penalizar bins com poucas amostras (high WR + n=3 nao e
    real). Default z=1.96 (CI 95%)."""
    if n <= 0:
        return 0.0
    p = wins / n
    denom = 1 + z * z / n
    center = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (center - margin) / denom)


def aggregate_stats(features_list):
    """Computa estatisticas agregadas. Retorna dict com analises.

    Inclui:
      - feature_importance: WR + expectancy por quartil de cada feature
      - cat_stats: WR + expectancy por valor de cada categorica
      - combos: 2-feature low/high quadrants
      - filter_recommendations: top filtros que melhoram expectancy
    """
    if not features_list:
        return {}
    n_total = len(features_list)
    n_wins = sum(1 for f in features_list if f['result'] == 'WIN')
    n_losses = n_total - n_wins
    overall_wr = n_wins / n_total if n_total > 0 else 0

    # PNL teorico per-trade (em pontos de preco — ja depende de tp/sl_dist)
    pnls_all = [_trade_pnl(f) for f in features_list]
    overall_expectancy = sum(pnls_all) / n_total if n_total > 0 else 0

    # Identifica colunas numericas vs categoricas
    num_keys = []
    cat_keys = []
    sample = features_list[0]
    for k, v in sample.items():
        if k in ('result', 'log_id', 'c0_time', 'symbol', 'mode'):
            continue
        if k.startswith('_'):
            continue  # dados internos (ex: _walk_forward = list)
        if _is_numeric(v):
            num_keys.append(k)
        elif isinstance(v, str):
            cat_keys.append(k)

    # === Feature importance (numericos) ===
    feature_importance = []
    for k in num_keys:
        # Coleta (valor, result, pnl) validos
        valid = [(f[k], f['result'], _trade_pnl(f))
                 for f in features_list if _is_numeric(f.get(k))]
        if len(valid) < 8:
            continue
        # SKIP features com variancia ~zero (valor constante).
        # Quartis sobre constante geram falsos achados — sl_dist_pts era
        # exemplo classico (sempre 1.050, mas script reportava WR_spread
        # 66.7% por estar splitando quartil em ordem de chegada).
        vs_only = [v for v, _, _ in valid]
        v_min = min(vs_only)
        v_max = max(vs_only)
        if v_max - v_min < 1e-9:
            continue  # constante
        # Tambem skipa se mais de 80% dos valores sao identicos
        # (variancia praticamente zero pra fins estatisticos)
        from collections import Counter
        most_common_count = Counter(vs_only).most_common(1)[0][1]
        if most_common_count / len(vs_only) > 0.80:
            continue
        valid.sort(key=lambda x: x[0])
        n = len(valid)
        q1 = n // 4
        q2 = n // 2
        q3 = 3 * n // 4
        bins = [
            ('Q1', valid[:q1]),
            ('Q2', valid[q1:q2]),
            ('Q3', valid[q2:q3]),
            ('Q4', valid[q3:]),
        ]
        wrs = []
        for bn, items in bins:
            if items:
                wins = sum(1 for _, r, _ in items if r == 'WIN')
                w = wins / len(items)
                vs = [v for v, _, _ in items]
                pnls = [p for _, _, p in items]
                exp_pnl = sum(pnls) / len(pnls) if pnls else 0
                ci_low = _wilson_ci_low(wins, len(items))
                wrs.append({
                    'name': bn,
                    'wr': w,
                    'wr_ci_low': ci_low,
                    'expectancy': exp_pnl,
                    'count': len(items),
                    'min': min(vs),
                    'max': max(vs),
                    'mean': statistics.mean(vs),
                })
            else:
                wrs.append({'name': bn, 'wr': 0, 'wr_ci_low': 0,
                             'expectancy': 0, 'count': 0,
                             'min': 0, 'max': 0, 'mean': 0})
        wr_values = [b['wr'] for b in wrs if b['count'] > 0]
        exp_values = [b['expectancy'] for b in wrs if b['count'] > 0]
        if not wr_values:
            continue
        wr_spread = max(wr_values) - min(wr_values)
        exp_spread = (max(exp_values) - min(exp_values)) if exp_values else 0
        feature_importance.append({
            'feature': k,
            'spread': wr_spread,           # legado (ordena por aqui)
            'wr_spread': wr_spread,
            'exp_spread': exp_spread,
            'bins': wrs,
            'overall_wr': sum(1 for v, r, _ in valid if r == 'WIN')
                          / len(valid),
            'overall_exp': sum(p for _, _, p in valid) / len(valid),
            'n_valid': len(valid),
        })
    feature_importance.sort(key=lambda x: x['spread'], reverse=True)

    # === Dedup de features redundantes ===
    # Quando 2+ features tem o MESMO padrao de WR por bin (ex: pc_ask,
    # pc_bid e pc_vol_total sao a mesma informacao em escalas diferentes),
    # elas inflam o ranking. Agrupa por fingerprint (tupla de WRs) e
    # mantem so 1 representante (a primeira = maior spread, ja sorted).
    seen_fingerprints = {}  # fingerprint -> [features agrupadas]
    deduped_fi = []
    for fi in feature_importance:
        # Fingerprint: tupla de WRs arredondadas (1 casa) por bin com count > 0
        fp = tuple(round(b['wr'], 2) if b['count'] > 0 else None
                   for b in fi['bins'])
        # So agrupa se TODAS as 4 bins tem dados (caso contrario fp invalido)
        if None in fp:
            deduped_fi.append(fi)
            continue
        if fp in seen_fingerprints:
            seen_fingerprints[fp].append(fi['feature'])
        else:
            seen_fingerprints[fp] = [fi['feature']]
            fi_copy = dict(fi)
            fi_copy['_redundant_with'] = []
            deduped_fi.append(fi_copy)
    # Anota quais features sao redundantes da representante
    for fi in deduped_fi:
        if '_redundant_with' not in fi:
            continue
        fp = tuple(round(b['wr'], 2) if b['count'] > 0 else None
                   for b in fi['bins'])
        all_with_fp = seen_fingerprints.get(fp, [])
        # Remove a propria representante da lista
        fi['_redundant_with'] = [
            n for n in all_with_fp if n != fi['feature']]
    feature_importance = deduped_fi

    # === Categoricos ===
    cat_stats = []
    for k in cat_keys:
        groups = {}
        for f in features_list:
            v = f.get(k, 'unknown')
            groups.setdefault(v, []).append((f['result'], _trade_pnl(f)))
        stats_per_value = []
        for val, items in groups.items():
            n_g = len(items)
            n_w = sum(1 for r, _ in items if r == 'WIN')
            wr = n_w / n_g if n_g > 0 else 0
            exp_pnl = sum(p for _, p in items) / n_g if n_g > 0 else 0
            ci_low = _wilson_ci_low(n_w, n_g)
            stats_per_value.append({
                'value': val,
                'count': n_g,
                'wr': wr,
                'wr_ci_low': ci_low,
                'expectancy': exp_pnl,
            })
        stats_per_value.sort(key=lambda x: x['wr'], reverse=True)
        wr_vals = [s['wr'] for s in stats_per_value if s['count'] >= 3]
        spread = max(wr_vals) - min(wr_vals) if wr_vals else 0
        cat_stats.append({
            'feature': k,
            'spread': spread,
            'values': stats_per_value,
        })
    cat_stats.sort(key=lambda x: x['spread'], reverse=True)

    # === Combinacoes 2-feature (top 5) ===
    combos = []
    top5_num = [fi['feature'] for fi in feature_importance[:5]]
    for i, k1 in enumerate(top5_num):
        for k2 in top5_num[i + 1:]:
            v1s = [f.get(k1) for f in features_list
                   if _is_numeric(f.get(k1))]
            v2s = [f.get(k2) for f in features_list
                   if _is_numeric(f.get(k2))]
            if not v1s or not v2s:
                continue
            med1 = statistics.median(v1s)
            med2 = statistics.median(v2s)
            quadrants = {
                ('low', 'low'): [],
                ('low', 'high'): [],
                ('high', 'low'): [],
                ('high', 'high'): [],
            }
            for f in features_list:
                v1 = f.get(k1)
                v2 = f.get(k2)
                if not (_is_numeric(v1) and _is_numeric(v2)):
                    continue
                q1 = 'low' if v1 < med1 else 'high'
                q2 = 'low' if v2 < med2 else 'high'
                quadrants[(q1, q2)].append(
                    (f['result'], _trade_pnl(f)))
            quad_stats = []
            for (q1, q2), items in quadrants.items():
                if len(items) < 5:
                    continue
                wins = sum(1 for r, _ in items if r == 'WIN')
                wr = wins / len(items)
                exp_pnl = sum(p for _, p in items) / len(items)
                quad_stats.append({
                    'k1_q': q1, 'k2_q': q2,
                    'count': len(items),
                    'wr': wr,
                    'expectancy': exp_pnl,
                })
            if not quad_stats:
                continue
            wrs = [q['wr'] for q in quad_stats]
            spread = max(wrs) - min(wrs)
            combos.append({
                'k1': k1, 'k2': k2,
                'spread': spread,
                'med1': med1, 'med2': med2,
                'quadrants': quad_stats,
            })
    combos.sort(key=lambda x: x['spread'], reverse=True)

    # === Filter recommendations ===
    # Pra cada feature numerica top, testa cortes em multiplos thresholds
    # e direcoes (>, <). Score = ganho de expectancy ponderado pela
    # raiz quadrada do n_kept (penaliza filtros muito agressivos).
    filter_recommendations = []
    for fi in feature_importance[:30]:  # limita pra performance
        k = fi['feature']
        valid = [(f[k], f['result'], _trade_pnl(f))
                 for f in features_list if _is_numeric(f.get(k))]
        if len(valid) < 20:
            continue
        valid.sort(key=lambda x: x[0])
        # Thresholds em percentis 10..90
        n = len(valid)
        for pct in (10, 20, 25, 30, 40, 50, 60, 70, 75, 80, 90):
            idx = int(n * pct / 100)
            if idx <= 0 or idx >= n:
                continue
            thr = valid[idx][0]
            # Tenta as duas direcoes: filtra "X >= thr" ou "X <= thr"
            for direction in ('>=', '<='):
                if direction == '>=':
                    kept = [v for v in valid if v[0] >= thr]
                else:
                    kept = [v for v in valid if v[0] <= thr]
                if len(kept) < max(10, n_total * 0.1):
                    continue  # filtro muito agressivo (perde >90%)
                kept_n = len(kept)
                kept_wins = sum(1 for _, r, _ in kept if r == 'WIN')
                kept_wr = kept_wins / kept_n
                kept_exp = sum(p for _, _, p in kept) / kept_n
                kept_pct = kept_n / n_total
                exp_delta = kept_exp - overall_expectancy
                wr_delta = kept_wr - overall_wr
                # Score: expectancy gain ponderada por raiz do n
                score = exp_delta * math.sqrt(kept_n)
                # CI low pra filtrar achados nao significativos
                ci_low = _wilson_ci_low(kept_wins, kept_n)
                filter_recommendations.append({
                    'feature': k,
                    'direction': direction,
                    'threshold': thr,
                    'kept_n': kept_n,
                    'kept_pct': kept_pct,
                    'kept_wr': kept_wr,
                    'kept_exp': kept_exp,
                    'kept_wr_ci_low': ci_low,
                    'wr_delta': wr_delta,
                    'exp_delta': exp_delta,
                    'score': score,
                })
    filter_recommendations.sort(key=lambda x: x['score'], reverse=True)
    # Dedup: pra cada feature, mantem so o melhor filtro
    seen_features = set()
    deduped = []
    for fr in filter_recommendations:
        key = (fr['feature'], fr['direction'])
        if key in seen_features:
            continue
        seen_features.add(key)
        deduped.append(fr)
    filter_recommendations = deduped[:20]

    # === Simulador de cenarios TP/SL ===
    # Pra cada (tp_pts, sl_pts), reclassifica WIN/LOSS via walk-forward
    # captado em extract_features. Permite descobrir o R:R otimo.
    # Conservador: se TP e SL forem hit no mesmo cluster (mesma posicao
    # no walk_forward array), prioriza SL.
    def _simulate_pnl(tp_pts, sl_pts, direction='BUY'):
        """Retorna (n_wins, n_losses, n_open, expectancy_pts).
        n_open = ordens que nao bateram nem TP nem SL no walk-forward
        (consideradas 'descarta' no PNL, nao contam em n_total).
        """
        wins = 0
        losses = 0
        opens = 0
        total_pnl = 0.0
        for f in features_list:
            wf = f.get('_walk_forward')
            if not wf:
                opens += 1
                continue
            outcome = None  # 'WIN', 'LOSS', or None (nao bateu)
            for h_above, l_below in wf:
                if direction == 'BUY':
                    tp_now = h_above >= tp_pts
                    sl_now = l_below >= sl_pts
                else:  # SELL — espelha
                    tp_now = l_below >= tp_pts
                    sl_now = h_above >= sl_pts
                if tp_now or sl_now:
                    # Conservador: ambos no mesmo cluster -> SL ganha
                    outcome = 'WIN' if (tp_now and not sl_now) else 'LOSS'
                    break
            if outcome is None:
                opens += 1
            elif outcome == 'WIN':
                wins += 1
                total_pnl += tp_pts
            else:
                losses += 1
                total_pnl -= sl_pts
        n_closed = wins + losses
        exp = total_pnl / n_closed if n_closed > 0 else 0
        return wins, losses, opens, exp

    # Roda matriz de cenarios — TP de 0.3 a 1.5, SL de 0.3 a 1.5
    # (em pontos de preco — XAU pequeno; ajustar se outro simbolo)
    tp_grid = [0.3, 0.45, 0.6, 0.75, 0.9, 1.05, 1.2, 1.5]
    sl_grid = [0.3, 0.45, 0.6, 0.75, 0.9, 1.05, 1.2, 1.5]
    tp_sl_matrix = []
    for tp_pts in tp_grid:
        for sl_pts in sl_grid:
            w, l, o, exp = _simulate_pnl(tp_pts, sl_pts)
            n_closed = w + l
            wr = w / n_closed if n_closed > 0 else 0
            tp_sl_matrix.append({
                'tp_pts': tp_pts,
                'sl_pts': sl_pts,
                'rr': tp_pts / sl_pts if sl_pts > 0 else 0,
                'wins': w,
                'losses': l,
                'opens': o,
                'wr': wr,
                'expectancy': exp,
                'total_pnl': exp * n_closed,
            })
    # Ordena por expectancia (decrescente)
    tp_sl_matrix.sort(key=lambda x: x['expectancy'], reverse=True)

    return {
        'n_total': n_total,
        'n_wins': n_wins,
        'n_losses': n_losses,
        'overall_wr': overall_wr,
        'overall_expectancy': overall_expectancy,
        'feature_importance': feature_importance,
        'cat_stats': cat_stats,
        'combos': combos,
        'filter_recommendations': filter_recommendations,
        'tp_sl_matrix': tp_sl_matrix,
        'tp_grid': tp_grid,
        'sl_grid': sl_grid,
    }


# ============================================================
# Step 5: Output (CSV + report)
# ============================================================
def write_csv(features_list, path):
    if not features_list:
        return
    # Coleta TODAS as keys (algumas podem variar). Skipa keys '_*' que sao
    # dados internos (ex: _walk_forward = lista, nao serializa bem em CSV).
    all_keys = set()
    for f in features_list:
        all_keys.update(k for k in f.keys() if not k.startswith('_'))
    head = ['log_id', 'c0_time', 'symbol', 'result', 'mode']
    rest = sorted(all_keys - set(head))
    cols = [k for k in head if k in all_keys] + rest
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols, restval='', extrasaction='ignore')
        w.writeheader()
        for row in features_list:
            w.writerow(row)


def write_report(features_list, stats, path):
    lines = []
    lines.append("=" * 78)
    lines.append("ANALISE PROFUNDA: RETRACAO POC PC BUY")
    lines.append("=" * 78)
    lines.append("")
    lines.append(f"Total de ordens (WIN+LOSS): {stats['n_total']}")
    lines.append(f"  WINs:   {stats['n_wins']:5d}  "
                 f"({stats['overall_wr']:.1%})")
    lines.append(f"  LOSSes: {stats['n_losses']:5d}  "
                 f"({(1 - stats['overall_wr']):.1%})")
    lines.append(f"  Expectancia (PNL teorico medio em pts/trade): "
                 f"{stats['overall_expectancy']:+.3f}")
    lines.append("")
    if stats['n_total'] < 30:
        lines.append("ATENCAO: amostra pequena (<30). Continue rodando ate "
                     "ter pelo menos 50-100 ordens pra confianca estatistica.")
        lines.append("")
    lines.append("Legenda:")
    lines.append("  WR        = Win Rate")
    lines.append("  CIlow     = Wilson lower bound 95% (penaliza N pequeno)")
    lines.append("  Exp       = Expectancia em pts/trade "
                 "(WR*TPdist - (1-WR)*SLdist)")
    lines.append("  Q1..Q4    = Quartis ordenados pelo valor da feature")
    lines.append("")

    # ===== FILTROS RECOMENDADOS (mais util — vem primeiro) =====
    lines.append("=" * 78)
    lines.append("FILTROS RECOMENDADOS — top 15 por ganho de expectancia")
    lines.append("=" * 78)
    lines.append("")
    lines.append("Cada linha sugere ADICIONAR esse filtro na estrategia.")
    lines.append("Ranqueado por: ganho_exp * sqrt(n_kept) — favorece ganhos")
    lines.append("reais com amostra grande.")
    lines.append("")
    lines.append(f"{'#':<3s} {'FILTRO':<55s} "
                 f"{'WR':>10s} {'Exp':>9s} {'kept':>10s}")
    lines.append("-" * 78)
    base_wr = stats['overall_wr']
    base_exp = stats['overall_expectancy']
    for i, fr in enumerate(stats.get('filter_recommendations', [])[:15], 1):
        filt = (f"{fr['feature']} {fr['direction']} "
                f"{fr['threshold']:.3f}")
        wr_str = f"{base_wr:.0%}->{fr['kept_wr']:.0%}"
        exp_str = (f"{base_exp:+.2f}->{fr['kept_exp']:+.2f}")
        kept_str = f"{fr['kept_n']}/{stats['n_total']} "
        kept_str += f"({fr['kept_pct']:.0%})"
        lines.append(f"{i:<3d} {filt:<55s} "
                     f"{wr_str:>10s} {exp_str:>9s} {kept_str:>10s}")
        sig = "*" if fr['kept_wr_ci_low'] > base_wr else " "
        lines.append(f"      delta_WR={fr['wr_delta']:+.1%}  "
                     f"delta_exp={fr['exp_delta']:+.3f}  "
                     f"WR_CIlow={fr['kept_wr_ci_low']:.1%} {sig}")
    lines.append("")
    lines.append("(*) indica WR significativa: limite inferior do CI 95% "
                 "ainda > WR base.")
    lines.append("")

    # ===== Feature importance (numericos) =====
    lines.append("=" * 78)
    lines.append("TOP 25 FEATURES NUMERICOS — quartis (WR + Exp + CI)")
    lines.append("=" * 78)
    lines.append("")
    for fi in stats['feature_importance'][:25]:
        redundant = fi.get('_redundant_with') or []
        lines.append(f"{fi['feature']:42s}  "
                     f"WR_spread={fi['wr_spread']:.1%}  "
                     f"Exp_spread={fi['exp_spread']:+.3f}  "
                     f"n={fi['n_valid']}")
        if redundant:
            redt = ', '.join(redundant[:6])
            if len(redundant) > 6:
                redt += f" (+{len(redundant)-6})"
            lines.append(f"  (mesma info que: {redt})")
        for b in fi['bins']:
            sig = ""
            if b['count'] > 0 and b['wr_ci_low'] > stats['overall_wr']:
                sig = " *"
            lines.append(f"  {b['name']}  "
                         f"WR={b['wr']:>5.1%}  "
                         f"CIlow={b['wr_ci_low']:>5.1%}  "
                         f"Exp={b['expectancy']:+6.3f}  "
                         f"n={b['count']:>3d}  "
                         f"valor=[{b['min']:.3f}, {b['max']:.3f}]"
                         f"{sig}")
        lines.append("")

    # ===== Categoricos =====
    lines.append("=" * 78)
    lines.append("FEATURES CATEGORICOS — WR + Exp por valor")
    lines.append("=" * 78)
    lines.append("")
    for cs in stats['cat_stats']:
        if cs['spread'] < 0.05:
            continue
        lines.append(f"{cs['feature']:30s}  WR_spread={cs['spread']:.1%}")
        for sv in cs['values']:
            if sv['count'] >= 3:
                sig = ""
                if sv['wr_ci_low'] > stats['overall_wr']:
                    sig = " *"
                lines.append(f"  {str(sv['value']):20s}  "
                             f"WR={sv['wr']:>5.1%}  "
                             f"CIlow={sv['wr_ci_low']:>5.1%}  "
                             f"Exp={sv['expectancy']:+6.3f}  "
                             f"n={sv['count']:>3d}{sig}")
        lines.append("")

    # ===== Combinacoes =====
    lines.append("=" * 78)
    lines.append("TOP 10 COMBINACOES 2-FEATURE — quadrantes low/high")
    lines.append("=" * 78)
    lines.append("")
    for combo in stats['combos'][:10]:
        lines.append(f"{combo['k1']} (med={combo['med1']:.3f}) "
                     f"x {combo['k2']} (med={combo['med2']:.3f})  "
                     f"WR_spread={combo['spread']:.1%}")
        for q in combo['quadrants']:
            lines.append(f"  {combo['k1']}={q['k1_q']:5s} "
                         f"{combo['k2']}={q['k2_q']:5s}  "
                         f"WR={q['wr']:>5.1%}  "
                         f"Exp={q['expectancy']:+6.3f}  "
                         f"n={q['count']:>3d}")
        lines.append("")

    # ===== Cenarios TP/SL =====
    if stats.get('tp_sl_matrix'):
        lines.append("=" * 78)
        lines.append("CENARIOS TP/SL — top 15 por expectancia")
        lines.append("=" * 78)
        lines.append("")
        lines.append("Walk-forward de 30 clusters apos C0. Pra cada (TP, SL),")
        lines.append("simula: o preco bateu TP antes ou SL antes? "
                     "Conservador: empate = SL.")
        lines.append("'Open' = walk-forward terminou sem hit (n consideradas).")
        lines.append("")
        lines.append(f"{'#':<3s} {'TP':>6s} {'SL':>6s} {'R:R':>6s} "
                     f"{'WR':>7s} {'Wins':>5s} {'Loss':>5s} "
                     f"{'Open':>5s} {'Exp':>9s}")
        lines.append("-" * 78)
        # Mostra top 15 por expectancy + linha do TP/SL atual baseline
        for i, sc in enumerate(stats['tp_sl_matrix'][:15], 1):
            lines.append(f"{i:<3d} {sc['tp_pts']:>6.2f} {sc['sl_pts']:>6.2f} "
                         f"{sc['rr']:>6.2f} {sc['wr']:>6.1%}  "
                         f"{sc['wins']:>5d} {sc['losses']:>5d} "
                         f"{sc['opens']:>5d} {sc['expectancy']:>+8.3f}")
        lines.append("")

    # ===== Insights =====
    lines.append("=" * 78)
    lines.append("INSIGHTS")
    lines.append("=" * 78)
    lines.append("")
    if stats.get('filter_recommendations'):
        best_filt = stats['filter_recommendations'][0]
        lines.append(f"Melhor filtro recomendado:")
        lines.append(f"  {best_filt['feature']} {best_filt['direction']} "
                     f"{best_filt['threshold']:.3f}")
        lines.append(f"  WR: {base_wr:.1%} -> {best_filt['kept_wr']:.1%} "
                     f"({best_filt['wr_delta']:+.1%})")
        lines.append(f"  Expectancia: {base_exp:+.3f} -> "
                     f"{best_filt['kept_exp']:+.3f} "
                     f"({best_filt['exp_delta']:+.3f})")
        lines.append(f"  Mantem {best_filt['kept_n']}/{stats['n_total']} "
                     f"ordens ({best_filt['kept_pct']:.0%})")
    if stats['feature_importance']:
        top = stats['feature_importance'][0]
        lines.append("")
        lines.append(f"Feature mais discriminativa: {top['feature']} "
                     f"(WR_spread {top['wr_spread']:.1%}, "
                     f"Exp_spread {top['exp_spread']:+.3f})")
        best = max(top['bins'], key=lambda b: b['wr'])
        worst = min((b for b in top['bins'] if b['count'] > 0),
                    key=lambda b: b['wr'])
        lines.append(f"  Melhor Q: {best['name']} WR={best['wr']:.1%} "
                     f"Exp={best['expectancy']:+.3f} "
                     f"valor=[{best['min']:.3f}, {best['max']:.3f}]")
        lines.append(f"  Pior Q:   {worst['name']} WR={worst['wr']:.1%} "
                     f"Exp={worst['expectancy']:+.3f} "
                     f"valor=[{worst['min']:.3f}, {worst['max']:.3f}]")
    lines.append("")

    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))


def _wr_color(wr, base_wr):
    """Retorna classe CSS pra WR vs baseline."""
    if wr >= base_wr + 0.10:
        return 'wr-best'
    if wr >= base_wr + 0.03:
        return 'wr-good'
    if wr <= base_wr - 0.10:
        return 'wr-worst'
    if wr <= base_wr - 0.03:
        return 'wr-bad'
    return 'wr-neutral'


def _exp_color(exp):
    """Retorna classe CSS pra expectancy."""
    if exp >= 0.5:
        return 'exp-best'
    if exp >= 0.1:
        return 'exp-good'
    if exp <= -0.5:
        return 'exp-worst'
    if exp <= -0.1:
        return 'exp-bad'
    return 'exp-neutral'


def _heat_color(wr):
    """Cor de fundo pra heatmap (WR -> RGB). 0=red, 0.5=yellow, 1=green."""
    # Clamp
    wr = max(0.0, min(1.0, wr))
    if wr < 0.5:
        # red -> yellow
        r = 200
        g = int(200 * (wr * 2))
        b = 60
    else:
        # yellow -> green
        r = int(200 * (1 - (wr - 0.5) * 2))
        g = 200
        b = 60
    return f'rgb({r},{g},{b})'


def _html_escape(s):
    return (str(s).replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


def write_html_report(stats, path):
    """HTML com tabelas e heatmap. Single-file (CSS inline).

    Recebe so stats (write_report tambem precisa do features_list pra
    iterar — aqui agregamos tudo via stats antes)."""
    base_wr = stats['overall_wr']
    base_exp = stats['overall_expectancy']
    parts = []
    parts.append("""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<title>Analise Profunda — Retracao POC PC</title>
<style>
body {
  font-family: 'Consolas', 'Courier New', monospace;
  background: #1a1a2e;
  color: #ccd6f6;
  margin: 0;
  padding: 20px;
  font-size: 13px;
}
h1, h2, h3 {
  color: #88ccff;
  border-bottom: 1px solid #2a3a5e;
  padding-bottom: 6px;
  margin-top: 28px;
}
h1 { font-size: 20px; }
h2 { font-size: 16px; }
h3 { font-size: 14px; color: #aaccff; border-bottom: none; }
.summary {
  background: #0e0e2a;
  padding: 14px 18px;
  border-left: 3px solid #44aaff;
  margin-bottom: 18px;
  font-size: 14px;
}
.summary .stat { display: inline-block; margin-right: 24px; }
.summary .label { color: #888; font-size: 11px; }
.summary .value { color: #ffcc66; font-weight: bold; font-size: 16px; }
table {
  border-collapse: collapse;
  width: 100%;
  margin-bottom: 14px;
  background: #15152a;
}
th, td {
  border: 1px solid #2a3a5e;
  padding: 4px 8px;
  text-align: right;
  font-size: 12px;
}
th {
  background: #1f2a48;
  color: #88aacc;
  font-weight: bold;
  position: sticky;
  top: 0;
}
td.text { text-align: left; }
td.feat { text-align: left; color: #aaccff; font-weight: bold; }
tr.spacer td { border: none; padding: 2px; background: transparent; }
.wr-best   { background: #1a5a1a; color: #aaffaa; font-weight: bold; }
.wr-good   { background: #1a4a1a; color: #88dd88; }
.wr-neutral{ background: #2a2a3a; }
.wr-bad    { background: #4a1a1a; color: #dd8888; }
.wr-worst  { background: #5a1a1a; color: #ffaaaa; font-weight: bold; }
.exp-best  { background: #1a4a3a; color: #aaffcc; font-weight: bold; }
.exp-good  { background: #1a3a2a; color: #88ccaa; }
.exp-neutral{ background: #2a2a3a; }
.exp-bad   { background: #3a1a1a; color: #dd9988; }
.exp-worst { background: #4a1a1a; color: #ffaa88; font-weight: bold; }
.signif    { color: #ffcc44; font-weight: bold; }
.warn      { background: #4a3a1a; color: #ffcc66; padding: 8px 14px;
             border-left: 3px solid #ffaa44; margin: 10px 0; }
.note { color: #888; font-size: 11px; margin: 6px 0 12px; }
.heatmap td {
  text-align: center;
  width: 20%;
  padding: 12px 4px;
  font-weight: bold;
  color: #000;
}
.heatmap th { width: 20%; }
.toc {
  background: #0e0e2a;
  padding: 10px 16px;
  margin-bottom: 18px;
  border-left: 3px solid #44aaff;
}
.toc a { color: #88ccff; margin-right: 14px; text-decoration: none; }
.toc a:hover { color: #ffcc66; }
</style>
</head>
<body>
""")
    parts.append("<h1>Analise Profunda — Retracao POC PC BUY</h1>")

    # ===== Summary =====
    parts.append('<div class="summary">')
    parts.append(f'<span class="stat"><span class="label">Total: </span>'
                  f'<span class="value">{stats["n_total"]}</span></span>')
    parts.append(f'<span class="stat"><span class="label">WINs: </span>'
                  f'<span class="value">{stats["n_wins"]} '
                  f'({base_wr:.1%})</span></span>')
    parts.append(f'<span class="stat"><span class="label">LOSSes: </span>'
                  f'<span class="value">{stats["n_losses"]} '
                  f'({(1 - base_wr):.1%})</span></span>')
    parts.append(f'<span class="stat"><span class="label">'
                  f'Expectancia (pts/trade): </span>'
                  f'<span class="value">{base_exp:+.3f}</span></span>')
    parts.append('</div>')
    if stats['n_total'] < 30:
        parts.append('<div class="warn">'
                      'Amostra pequena (&lt;30). Continue rodando ate ter '
                      '50-100 ordens pra confianca estatistica.'
                      '</div>')

    # ===== TOC =====
    parts.append('<div class="toc">')
    parts.append('<strong>Indice:</strong> ')
    parts.append('<a href="#filtros">Filtros Recomendados</a> ')
    parts.append('<a href="#features">Features Numericos</a> ')
    parts.append('<a href="#cats">Features Categoricos</a> ')
    parts.append('<a href="#combos">Combinacoes 2-Feature</a> ')
    parts.append('<a href="#tpsl">Matriz TP/SL</a>')
    parts.append('</div>')

    parts.append('<p class="note">Legenda: '
                  'WR = Win Rate | '
                  'CIlow = Wilson lower bound 95% (penaliza N pequeno) | '
                  'Exp = Expectancia em pts/trade '
                  '(WR&times;TP - (1-WR)&times;SL) | '
                  '<span class="signif">*</span> = significativo '
                  '(CIlow &gt; WR base)'
                  '</p>')

    # ===== Filtros Recomendados =====
    parts.append('<h2 id="filtros">Filtros Recomendados — '
                  'top 15 por ganho de expectancia</h2>')
    parts.append('<p class="note">Cada linha sugere ADICIONAR esse filtro '
                  'na estrategia. Ranqueado por ganho_exp &times; sqrt(n_kept) '
                  '— favorece ganhos reais com amostra grande.</p>')
    parts.append('<table>')
    parts.append('<tr>'
                  '<th>#</th><th class="text">Filtro</th>'
                  '<th>WR base</th><th>WR filt</th>'
                  '<th>&Delta;WR</th>'
                  '<th>Exp base</th><th>Exp filt</th>'
                  '<th>&Delta;Exp</th>'
                  '<th>Ordens kept</th>'
                  '<th>WR CIlow</th>'
                  '</tr>')
    for i, fr in enumerate(stats.get('filter_recommendations', [])[:15], 1):
        sig = '<span class="signif">*</span>' \
            if fr['kept_wr_ci_low'] > base_wr else ''
        wr_cls = _wr_color(fr['kept_wr'], base_wr)
        exp_cls = _exp_color(fr['kept_exp'])
        filt = (f"{_html_escape(fr['feature'])} "
                f"{_html_escape(fr['direction'])} "
                f"{fr['threshold']:.3f}")
        parts.append(f'<tr>'
                      f'<td>{i}</td>'
                      f'<td class="text">{filt}</td>'
                      f'<td>{base_wr:.1%}</td>'
                      f'<td class="{wr_cls}">{fr["kept_wr"]:.1%}</td>'
                      f'<td>{fr["wr_delta"]:+.1%}</td>'
                      f'<td>{base_exp:+.3f}</td>'
                      f'<td class="{exp_cls}">{fr["kept_exp"]:+.3f}</td>'
                      f'<td>{fr["exp_delta"]:+.3f}</td>'
                      f'<td>{fr["kept_n"]}/{stats["n_total"]} '
                      f'({fr["kept_pct"]:.0%})</td>'
                      f'<td>{fr["kept_wr_ci_low"]:.1%} {sig}</td>'
                      f'</tr>')
    parts.append('</table>')

    # ===== Features numericos =====
    parts.append('<h2 id="features">Top 25 Features Numericos — '
                  'por quartil</h2>')
    for fi in stats['feature_importance'][:25]:
        redundant = fi.get('_redundant_with') or []
        parts.append(f'<h3>{_html_escape(fi["feature"])} &mdash; '
                      f'WR_spread {fi["wr_spread"]:.1%}, '
                      f'Exp_spread {fi["exp_spread"]:+.3f}, '
                      f'n={fi["n_valid"]}</h3>')
        if redundant:
            redt = ', '.join(_html_escape(r) for r in redundant[:6])
            if len(redundant) > 6:
                redt += f" (+{len(redundant)-6} outros)"
            parts.append(f'<p class="note">Mesma info que: {redt}</p>')
        parts.append('<table>')
        parts.append('<tr>'
                      '<th>Quartil</th><th>WR</th><th>CIlow</th>'
                      '<th>Exp</th><th>n</th>'
                      '<th>Min</th><th>Mean</th><th>Max</th>'
                      '</tr>')
        for b in fi['bins']:
            if b['count'] == 0:
                parts.append(f'<tr><td>{b["name"]}</td>'
                              f'<td colspan="7">(vazio)</td></tr>')
                continue
            sig = '<span class="signif">*</span>' \
                if b['wr_ci_low'] > base_wr else ''
            wr_cls = _wr_color(b['wr'], base_wr)
            exp_cls = _exp_color(b['expectancy'])
            parts.append(f'<tr>'
                          f'<td>{b["name"]}</td>'
                          f'<td class="{wr_cls}">{b["wr"]:.1%} {sig}</td>'
                          f'<td>{b["wr_ci_low"]:.1%}</td>'
                          f'<td class="{exp_cls}">{b["expectancy"]:+.3f}</td>'
                          f'<td>{b["count"]}</td>'
                          f'<td>{b["min"]:.3f}</td>'
                          f'<td>{b["mean"]:.3f}</td>'
                          f'<td>{b["max"]:.3f}</td>'
                          f'</tr>')
        parts.append('</table>')

    # ===== Categoricos =====
    cats_to_show = [c for c in stats['cat_stats'] if c['spread'] >= 0.05]
    if cats_to_show:
        parts.append('<h2 id="cats">Features Categoricos</h2>')
        for cs in cats_to_show:
            parts.append(f'<h3>{_html_escape(cs["feature"])} &mdash; '
                          f'WR_spread {cs["spread"]:.1%}</h3>')
            parts.append('<table>')
            parts.append('<tr><th class="text">Valor</th>'
                          '<th>WR</th><th>CIlow</th>'
                          '<th>Exp</th><th>n</th></tr>')
            for sv in cs['values']:
                if sv['count'] < 3:
                    continue
                sig = '<span class="signif">*</span>' \
                    if sv['wr_ci_low'] > base_wr else ''
                wr_cls = _wr_color(sv['wr'], base_wr)
                exp_cls = _exp_color(sv['expectancy'])
                parts.append(f'<tr>'
                              f'<td class="text">'
                              f'{_html_escape(sv["value"])}</td>'
                              f'<td class="{wr_cls}">{sv["wr"]:.1%} {sig}'
                              f'</td>'
                              f'<td>{sv["wr_ci_low"]:.1%}</td>'
                              f'<td class="{exp_cls}">'
                              f'{sv["expectancy"]:+.3f}</td>'
                              f'<td>{sv["count"]}</td>'
                              f'</tr>')
            parts.append('</table>')

    # ===== Combos como heatmap 2x2 =====
    if stats.get('combos'):
        parts.append('<h2 id="combos">Top 10 Combinacoes 2-Feature — '
                      'heatmap</h2>')
        parts.append('<p class="note">Cada feature dividida pela mediana '
                      'em low/high. Cores quentes (verde) = WR alto.</p>')
        for combo in stats['combos'][:10]:
            parts.append(f'<h3>{_html_escape(combo["k1"])} '
                          f'(med={combo["med1"]:.3f}) &times; '
                          f'{_html_escape(combo["k2"])} '
                          f'(med={combo["med2"]:.3f}) &mdash; '
                          f'WR_spread {combo["spread"]:.1%}</h3>')
            # Mapa quad → stats
            qmap = {(q['k1_q'], q['k2_q']): q
                    for q in combo['quadrants']}
            parts.append('<table class="heatmap">')
            parts.append(f'<tr><th></th>'
                          f'<th>{_html_escape(combo["k2"])} = low</th>'
                          f'<th>{_html_escape(combo["k2"])} = high</th>'
                          f'</tr>')
            for k1_q in ('low', 'high'):
                row = (f'<tr><th>{_html_escape(combo["k1"])} = {k1_q}</th>')
                for k2_q in ('low', 'high'):
                    q = qmap.get((k1_q, k2_q))
                    if q is None:
                        row += '<td style="background:#222;color:#666">'
                        row += '(N pequeno)</td>'
                    else:
                        bg = _heat_color(q['wr'])
                        row += (f'<td style="background:{bg}">'
                                f'WR={q["wr"]:.1%}<br>'
                                f'Exp={q["expectancy"]:+.2f}<br>'
                                f'n={q["count"]}'
                                f'</td>')
                row += '</tr>'
                parts.append(row)
            parts.append('</table>')

    # ===== TP/SL Matrix (heatmap por expectancy) =====
    if stats.get('tp_sl_matrix') and stats.get('tp_grid') \
            and stats.get('sl_grid'):
        parts.append('<h2 id="tpsl">Matriz TP/SL — heatmap por '
                      'expectancia</h2>')
        parts.append('<p class="note">Walk-forward de 30 clusters apos C0. '
                      'Cada celula simula um (TP, SL) e mostra '
                      '<strong>WR / Exp / n_closed</strong>. Cores: verde = '
                      'expectancia alta, vermelho = baixa.</p>')
        # Indexa matrix por (tp, sl) pra lookup
        mat_idx = {(round(sc['tp_pts'], 4), round(sc['sl_pts'], 4)): sc
                    for sc in stats['tp_sl_matrix']}
        # Calcula range de exp pra normalizar cor
        all_exps = [sc['expectancy'] for sc in stats['tp_sl_matrix']]
        exp_min = min(all_exps) if all_exps else -1
        exp_max = max(all_exps) if all_exps else 1
        exp_span = max(0.001, exp_max - exp_min)

        def _exp_heat_color(exp):
            # 0=red, 0.5=yellow, 1=green
            t = (exp - exp_min) / exp_span
            t = max(0.0, min(1.0, t))
            if t < 0.5:
                r = 200
                g = int(200 * (t * 2))
                b = 60
            else:
                r = int(200 * (1 - (t - 0.5) * 2))
                g = 200
                b = 60
            return f'rgb({r},{g},{b})'

        parts.append('<table class="heatmap">')
        # Header: SL no topo
        parts.append('<tr><th>TP &darr; / SL &rarr;</th>')
        for sl in stats['sl_grid']:
            parts.append(f'<th>{sl:.2f}</th>')
        parts.append('</tr>')
        # Linhas: TP
        for tp in stats['tp_grid']:
            parts.append(f'<tr><th>{tp:.2f}</th>')
            for sl in stats['sl_grid']:
                sc = mat_idx.get((round(tp, 4), round(sl, 4)))
                if sc is None:
                    parts.append('<td>-</td>')
                    continue
                bg = _exp_heat_color(sc['expectancy'])
                n_closed = sc['wins'] + sc['losses']
                parts.append(
                    f'<td style="background:{bg}" title="R:R '
                    f'{sc["rr"]:.2f}, opens={sc["opens"]}">'
                    f'{sc["wr"]:.0%}<br>'
                    f'<small>{sc["expectancy"]:+.2f}</small><br>'
                    f'<small>n={n_closed}</small>'
                    f'</td>')
            parts.append('</tr>')
        parts.append('</table>')

        # Top 10 cenarios (lista ordenada)
        parts.append('<h3>Top 10 cenarios por expectancia</h3>')
        parts.append('<table>')
        parts.append('<tr><th>#</th><th>TP</th><th>SL</th><th>R:R</th>'
                      '<th>WR</th><th>Wins</th><th>Loss</th><th>Open</th>'
                      '<th>Exp</th></tr>')
        for i, sc in enumerate(stats['tp_sl_matrix'][:10], 1):
            wr_cls = _wr_color(sc['wr'], base_wr)
            exp_cls = _exp_color(sc['expectancy'])
            parts.append(
                f'<tr><td>{i}</td>'
                f'<td>{sc["tp_pts"]:.2f}</td>'
                f'<td>{sc["sl_pts"]:.2f}</td>'
                f'<td>{sc["rr"]:.2f}</td>'
                f'<td class="{wr_cls}">{sc["wr"]:.1%}</td>'
                f'<td>{sc["wins"]}</td>'
                f'<td>{sc["losses"]}</td>'
                f'<td>{sc["opens"]}</td>'
                f'<td class="{exp_cls}">{sc["expectancy"]:+.3f}</td>'
                f'</tr>')
        parts.append('</table>')

    parts.append('</body></html>')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))


# ============================================================
# Main
# ============================================================
def run_pipeline(log_path, strategy_filter, csv_path, report_path,
                  symbol=None, from_date=None, to_date=None,
                  progress_cb=None, html_path=None):
    """Executa o pipeline inteiro. Retorna (ok, mensagem, n_extraido).

    progress_cb(msg) e chamado a cada step (UI usa pra atualizar label).
    html_path: opcional. Se fornecido, escreve relatorio HTML tambem.
    Funciona em main thread (CLI) ou em worker thread (UI).
    """
    def _log(msg):
        if progress_cb:
            progress_cb(msg)
        else:
            print(msg)

    _log(f"[1/5] Carregando log: {log_path}")
    entries = load_log_entries(log_path, strategy_filter,
                                 symbol=symbol,
                                 from_date=from_date, to_date=to_date)
    n_derived = sum(1 for e in entries if e.get('_c0_time_from_ts'))
    if n_derived > 0:
        _log(f"  [INFO] {n_derived} entradas sem c0_time — derivado de ts "
             f"(modo aproximado). Tolerancia maior pode dar mismatch raro.")
    filtros = []
    if strategy_filter:
        filtros.append(f"estrategia~'{strategy_filter}'")
    if symbol:
        filtros.append(f"simbolo~'{symbol}'")
    if from_date:
        filtros.append(f"de {from_date}")
    if to_date:
        filtros.append(f"ate {to_date}")
    filt_str = " + ".join(filtros) if filtros else "(sem filtro)"
    _log(f"  {len(entries)} entradas {filt_str} + WIN/LOSS")
    if not entries:
        return False, "Sem dados pra analisar com esses filtros.", 0

    # Agrupa por (symbol, dia) pra reduzir loads de ticks
    by_day = {}
    for e in entries:
        sym = e.get('symbol', DEFAULT_SYMBOL_FALLBACK) or DEFAULT_SYMBOL_FALLBACK
        c0_time = e.get('c0_time', '')
        if not c0_time or len(c0_time) < 10:
            continue
        day_str = c0_time[:10]
        by_day.setdefault((sym, day_str), []).append(e)
    _log(f"  {len(by_day)} (symbol, dia) unicos")

    _log(f"[2/5] Inicializando MT5...")
    if not mt5.initialize():
        return False, f"MT5 init falhou: {mt5.last_error()}", 0
    _log("  OK")

    _log(f"[3/5] Reprocessando dias e extraindo features...")
    all_features = []
    failed = 0
    total_days = len(by_day)
    for day_n, ((sym, day_str), day_entries) in enumerate(
            sorted(by_day.items()), 1):
        try:
            day_dt = datetime.strptime(day_str, '%Y-%m-%d')
        except Exception:
            failed += len(day_entries)
            continue
        ps = day_entries[0].get('price_step') or PRICE_STEP
        crit = day_entries[0].get('delta_crit') or CLUSTER_CRITERION
        _log(f"  [{day_n}/{total_days}] {sym} {day_str} "
             f"({len(day_entries)} ordens, step={ps:.3f}, crit={crit})")
        try:
            clusters_raw = replay_day(sym, day_dt, ps, crit)
        except Exception as exc:
            _log(f"    ERRO replay: {exc}")
            failed += len(day_entries)
            continue
        if not clusters_raw:
            _log(f"    Sem clusters reproduzidos")
            failed += len(day_entries)
            continue
        clusters_adapted = adapt_clusters(clusters_raw)
        analyzer = ClusterAnalyzer(clusters_adapted)
        n_done = 0
        for e in day_entries:
            target_idx = find_cluster_by_time(
                clusters_raw, e.get('c0_time', ''),
                approx_mode=bool(e.get('_c0_time_from_ts')))
            if target_idx is None:
                failed += 1
                continue
            try:
                feats = extract_features(
                    e, clusters_adapted, clusters_raw, target_idx,
                    analyzer, ps)
                if feats is not None:
                    all_features.append(feats)
                    n_done += 1
            except Exception as exc:
                _log(f"    ERRO extraindo pra {e.get('id')}: {exc}")
                failed += 1
        _log(f"    {n_done}/{len(day_entries)} ordens extraidas")

    _log(f"  Total extraido: {len(all_features)} ordens. Falhas: {failed}")
    if not all_features:
        return False, "Nada pra agregar.", 0

    _log(f"[4/5] Computando estatisticas agregadas...")
    stats = aggregate_stats(all_features)
    _log(f"  WR global: {stats['overall_wr']:.1%} "
         f"({stats['n_wins']} W / {stats['n_losses']} L)")
    _log(f"  {len(stats['feature_importance'])} features numericos")
    _log(f"  {len(stats['cat_stats'])} features categoricos")

    _log(f"[5/5] Gravando saidas...")
    write_csv(all_features, csv_path)
    _log(f"  CSV: {csv_path}")
    write_report(all_features, stats, report_path)
    _log(f"  Relatorio (texto): {report_path}")
    if html_path:
        try:
            write_html_report(stats, html_path)
            _log(f"  Relatorio (HTML): {html_path}")
        except Exception as exc:
            _log(f"  ERRO gravando HTML: {exc}")
    _log("Done.")
    extras = " + HTML" if html_path else ""
    return True, (f"OK — {len(all_features)} ordens analisadas "
                  f"(WR {stats['overall_wr']:.1%}, "
                  f"Exp {stats['overall_expectancy']:+.3f}). "
                  f"CSV + Relatorio{extras} gravados."), len(all_features)


# ============================================================
# UI Tkinter
# ============================================================
def launch_ui(default_log=DEFAULT_LOG, default_csv=DEFAULT_CSV,
               default_report=DEFAULT_REPORT,
               default_html=DEFAULT_HTML,
               default_strategy=DEFAULT_STRATEGY):
    """Abre janela Tkinter pra configurar e rodar a analise."""
    import threading
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    root = tk.Tk()
    root.title("Analise Profunda — Retracao POC PC")
    root.configure(bg='#1a1a2e')
    root.geometry("760x620")

    # ----- Vars -----
    today_str = datetime.now().strftime('%Y-%m-%d')
    week_ago_str = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')
    var_log = tk.StringVar(value=default_log)
    var_csv = tk.StringVar(value=default_csv)
    var_report = tk.StringVar(value=default_report)
    var_html = tk.StringVar(value=default_html)
    var_strategy = tk.StringVar(value=default_strategy)
    var_symbol = tk.StringVar(value='')
    var_from = tk.StringVar(value=week_ago_str)
    var_to = tk.StringVar(value=today_str)

    # ----- Header -----
    hdr = tk.Frame(root, bg='#16213e', padx=12, pady=10)
    hdr.pack(fill='x')
    tk.Label(hdr, text="Analise Profunda — Retracao POC PC",
             font=('Consolas', 13, 'bold'),
             bg='#16213e', fg='#88ccff').pack(side='left')
    tk.Label(hdr, text="(le entry_log.jsonl, dados REAIS)",
             font=('Consolas', 9),
             bg='#16213e', fg='#888').pack(side='left', padx=(10, 0))

    # ----- Form -----
    form = tk.Frame(root, bg='#1a1a2e', padx=14, pady=10)
    form.pack(fill='both', expand=False)

    def _row(parent, label, var, width=40, browse_cb=None, hint=None):
        rf = tk.Frame(parent, bg='#1a1a2e')
        rf.pack(fill='x', pady=3)
        tk.Label(rf, text=label, font=('Consolas', 9, 'bold'),
                 bg='#1a1a2e', fg='#aaccff', width=18, anchor='w'
                 ).pack(side='left')
        ent = tk.Entry(rf, textvariable=var, width=width,
                        font=('Consolas', 10), bg='#0e0e2a', fg='#ffffff',
                        insertbackground='#ffffff', relief='flat')
        ent.pack(side='left', padx=4)
        if browse_cb:
            tk.Button(rf, text='...', font=('Consolas', 8),
                       bg='#2a2a4a', fg='#ffffff', command=browse_cb,
                       relief='flat', padx=8).pack(side='left', padx=2)
        if hint:
            tk.Label(rf, text=hint, font=('Consolas', 8),
                     bg='#1a1a2e', fg='#666').pack(side='left', padx=8)

    def _browse_log():
        p = filedialog.askopenfilename(
            title="entry_log.jsonl",
            filetypes=[("JSON Lines", "*.jsonl"), ("All", "*.*")])
        if p:
            var_log.set(p)

    def _browse_csv():
        p = filedialog.asksaveasfilename(
            title="Salvar CSV", defaultextension='.csv',
            initialfile=os.path.basename(var_csv.get() or DEFAULT_CSV),
            filetypes=[("CSV", "*.csv")])
        if p:
            var_csv.set(p)

    def _browse_report():
        p = filedialog.asksaveasfilename(
            title="Salvar relatorio", defaultextension='.txt',
            initialfile=os.path.basename(var_report.get() or DEFAULT_REPORT),
            filetypes=[("Texto", "*.txt")])
        if p:
            var_report.set(p)

    def _browse_html():
        p = filedialog.asksaveasfilename(
            title="Salvar HTML", defaultextension='.html',
            initialfile=os.path.basename(var_html.get() or DEFAULT_HTML),
            filetypes=[("HTML", "*.html")])
        if p:
            var_html.set(p)

    # Radio fonte: Real / Replay / Custom (file picker)
    var_source = tk.StringVar(value='real' if 'replay' not in default_log
                               else 'replay')
    src_row = tk.Frame(form, bg='#1a1a2e')
    src_row.pack(fill='x', pady=3)
    tk.Label(src_row, text='Fonte:', font=('Consolas', 9, 'bold'),
             bg='#1a1a2e', fg='#aaccff', width=18, anchor='w'
             ).pack(side='left')

    def _on_source_change():
        v = var_source.get()
        if v == 'real':
            var_log.set('entry_log.jsonl')
        elif v == 'replay':
            var_log.set('replay_log.jsonl')
        # 'custom' = nao mexe, deixa o que tem

    for val, label in (('real', 'Real (entry_log.jsonl)'),
                       ('replay', 'Replay (replay_log.jsonl)'),
                       ('custom', 'Custom (escolho o arquivo)')):
        tk.Radiobutton(src_row, text=label, variable=var_source, value=val,
                        font=('Consolas', 9), bg='#1a1a2e', fg='#cccccc',
                        selectcolor='#0e0e2a',
                        activebackground='#1a1a2e',
                        command=_on_source_change
                        ).pack(side='left', padx=4)

    _row(form, "Log (entrada):", var_log, browse_cb=_browse_log)
    _row(form, "CSV (saida):", var_csv, browse_cb=_browse_csv)
    _row(form, "Relatorio (txt):", var_report, browse_cb=_browse_report)
    _row(form, "HTML (relatorio):", var_html, browse_cb=_browse_html,
         hint="(vazio = nao gera HTML)")

    sep = tk.Frame(form, bg='#2a2a4a', height=1)
    sep.pack(fill='x', pady=8)

    _row(form, "Estrategia:", var_strategy, width=30,
         hint="(substring match — vazio = todas)")
    _row(form, "Simbolo:", var_symbol, width=15,
         hint="(ex: XAUUSD — vazio = todos)")
    _row(form, "Data inicio:", var_from, width=15,
         hint="(YYYY-MM-DD inclusive — vazio = sem limite)")
    _row(form, "Data fim:", var_to, width=15,
         hint="(YYYY-MM-DD inclusive — vazio = sem limite)")

    # ----- Status / progress -----
    sep2 = tk.Frame(form, bg='#2a2a4a', height=1)
    sep2.pack(fill='x', pady=8)
    progress_bar = ttk.Progressbar(form, mode='indeterminate', length=600)
    progress_bar.pack(pady=4)
    status_text = tk.Text(form, height=10, font=('Consolas', 9),
                           bg='#0e0e2a', fg='#aaccff', relief='flat',
                           wrap='word')
    status_text.pack(fill='both', expand=True, pady=4)
    status_text.insert('end', "Pronto. Configure os filtros e clique RUN.\n")
    status_text.config(state='disabled')

    def _ui_log(msg):
        status_text.config(state='normal')
        status_text.insert('end', msg + '\n')
        status_text.see('end')
        status_text.config(state='disabled')

    # ----- Botoes -----
    btn_frame = tk.Frame(root, bg='#1a1a2e', padx=14, pady=10)
    btn_frame.pack(fill='x')

    state = {'running': False, 'last_csv': None,
             'last_report': None, 'last_html': None}

    def _set_running(running):
        state['running'] = running
        if running:
            progress_bar.start(20)
            run_btn.config(state='disabled', text='RODANDO...')
            open_csv_btn.config(state='disabled')
            open_report_btn.config(state='disabled')
            open_html_btn.config(state='disabled')
        else:
            progress_bar.stop()
            run_btn.config(state='normal', text='RUN')
            if state['last_csv']:
                open_csv_btn.config(state='normal')
            if state['last_report']:
                open_report_btn.config(state='normal')
            if state['last_html']:
                open_html_btn.config(state='normal')

    def _validate_date(s, label):
        if not s.strip():
            return None  # vazio = sem limite (OK)
        try:
            datetime.strptime(s.strip(), '%Y-%m-%d')
            return s.strip()
        except ValueError:
            messagebox.showerror("Data invalida",
                                  f"{label} invalida: '{s}'.\n"
                                  f"Use YYYY-MM-DD (ex: 2026-04-29).")
            return 'INVALID'

    def _on_run():
        if state['running']:
            return
        log = var_log.get().strip() or DEFAULT_LOG
        csv = var_csv.get().strip() or DEFAULT_CSV
        rep = var_report.get().strip() or DEFAULT_REPORT
        html = var_html.get().strip() or None  # vazio = nao gera
        strat = var_strategy.get().strip()
        sym = var_symbol.get().strip() or None
        from_d = _validate_date(var_from.get(), "Data inicio")
        to_d = _validate_date(var_to.get(), "Data fim")
        if from_d == 'INVALID' or to_d == 'INVALID':
            return
        if not os.path.isfile(log):
            messagebox.showerror("Log nao encontrado",
                                  f"Arquivo nao existe:\n{log}")
            return

        # Limpa o status
        status_text.config(state='normal')
        status_text.delete('1.0', 'end')
        status_text.config(state='disabled')

        _set_running(True)
        state['last_csv'] = None
        state['last_report'] = None
        state['last_html'] = None

        def _progress(msg):
            # Marshalla pra main thread
            root.after(0, lambda m=msg: _ui_log(m))

        def _worker():
            try:
                ok, message, _ = run_pipeline(
                    log, strat, csv, rep,
                    symbol=sym, from_date=from_d, to_date=to_d,
                    progress_cb=_progress, html_path=html)
                root.after(0,
                            lambda: _on_done(ok, message, csv, rep, html))
            except Exception as exc:
                err = f"EXCECAO: {exc}"
                root.after(0,
                            lambda: _on_done(False, err, csv, rep, html))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_done(ok, message, csv, rep, html):
        if ok:
            state['last_csv'] = csv
            state['last_report'] = rep
            state['last_html'] = html
            _ui_log("")
            _ui_log("=" * 50)
            _ui_log(message)
        else:
            _ui_log("")
            _ui_log(f"FALHOU: {message}")
        _set_running(False)

    def _open_file(path):
        if not path or not os.path.isfile(path):
            messagebox.showwarning("Sem arquivo", f"{path} nao existe ainda.")
            return
        try:
            import subprocess
            if sys.platform.startswith('win'):
                os.startfile(path)
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', path])
            else:
                subprocess.Popen(['xdg-open', path])
        except Exception as exc:
            messagebox.showerror("Erro", f"Nao abriu: {exc}")

    run_btn = tk.Button(btn_frame, text='RUN', font=('Consolas', 11, 'bold'),
                         bg='#44aa44', fg='#ffffff', command=_on_run,
                         relief='flat', padx=20, pady=6)
    run_btn.pack(side='left')
    open_csv_btn = tk.Button(btn_frame, text='Abrir CSV',
                              font=('Consolas', 10),
                              bg='#3a5a8a', fg='#ffffff',
                              command=lambda: _open_file(state['last_csv']),
                              relief='flat', padx=14, pady=6,
                              state='disabled')
    open_csv_btn.pack(side='left', padx=8)
    open_report_btn = tk.Button(btn_frame, text='Abrir Relatorio',
                                 font=('Consolas', 10),
                                 bg='#3a5a8a', fg='#ffffff',
                                 command=lambda: _open_file(state['last_report']),
                                 relief='flat', padx=14, pady=6,
                                 state='disabled')
    open_report_btn.pack(side='left', padx=4)
    open_html_btn = tk.Button(btn_frame, text='Abrir HTML',
                                font=('Consolas', 10),
                                bg='#5a3a8a', fg='#ffffff',
                                command=lambda: _open_file(state['last_html']),
                                relief='flat', padx=14, pady=6,
                                state='disabled')
    open_html_btn.pack(side='left', padx=4)
    tk.Button(btn_frame, text='Fechar',
               font=('Consolas', 10),
               bg='#2a2a4a', fg='#aaaaaa',
               command=root.destroy,
               relief='flat', padx=14, pady=6).pack(side='right')

    root.mainloop()


def main():
    ap = argparse.ArgumentParser(
        description="Analisa entradas RETRACAO POC PC BUY do entry_log.jsonl")
    ap.add_argument('--log', default=DEFAULT_LOG,
                    help=f'arquivo de log (default: {DEFAULT_LOG})')
    ap.add_argument('--csv', default=DEFAULT_CSV,
                    help=f'output CSV (default: {DEFAULT_CSV})')
    ap.add_argument('--report', default=DEFAULT_REPORT,
                    help=f'output relatorio texto (default: {DEFAULT_REPORT})')
    ap.add_argument('--html', default=DEFAULT_HTML,
                    help=f'output relatorio HTML (default: {DEFAULT_HTML}). '
                         f'Use --html "" pra desabilitar.')
    ap.add_argument('--strategy', default=DEFAULT_STRATEGY,
                    help=f'filtro de estrategia (substring match). '
                         f'Default: "{DEFAULT_STRATEGY}"')
    ap.add_argument('--symbol', default=None,
                    help='filtro de simbolo (substring, ex: XAUUSD). '
                         'Default: nao filtra.')
    ap.add_argument('--from-date', dest='from_date', default=None,
                    help='data inicio YYYY-MM-DD inclusive. '
                         'Default: sem limite.')
    ap.add_argument('--to-date', dest='to_date', default=None,
                    help='data fim YYYY-MM-DD inclusive. '
                         'Default: sem limite.')
    ap.add_argument('--no-ui', action='store_true',
                    help='roda em modo CLI (default: abre UI Tkinter)')
    args = ap.parse_args()

    if not args.no_ui:
        launch_ui(default_log=args.log, default_csv=args.csv,
                   default_report=args.report,
                   default_html=args.html or DEFAULT_HTML,
                   default_strategy=args.strategy)
        return 0

    ok, message, _ = run_pipeline(
        args.log, args.strategy, args.csv, args.report,
        symbol=args.symbol,
        from_date=args.from_date, to_date=args.to_date,
        html_path=(args.html or None))
    if ok:
        print("\n" + message)
        return 0
    print(f"\nFALHOU: {message}")
    return 1


if __name__ == '__main__':
    sys.exit(main())
