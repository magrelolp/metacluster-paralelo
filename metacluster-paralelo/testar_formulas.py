"""
Teste de formulas de volume - 2 primeiros clusters do dia 2026-03-20.
Testa TODAS as combinacoes possiveis para encontrar a formula do YuCluster.
"""
import MetaTrader5 as mt5
from datetime import datetime, timezone
import math

MT5_PATH = r"C:\Program Files\MetaTrader 5 EXNESS\terminal64.exe"
PRICE_STEP = 0.150
CRITERION = 1500

# Referencia YuCluster - 2 primeiros clusters 2026-03-20
REF = [
    {'ask': 9246, 'bid': 7740, 'delta': 1506, 'count': 169,
     'open': 4643.700, 'close': 4645.200, 'high': 4645.200, 'low': 4642.650},
    {'ask': 3879, 'bid': 2348, 'delta': 1531, 'count': 47,
     'open': 4644.900, 'close': 4646.700, 'high': 4646.700, 'low': 4644.450},
]

def NPS(price, ts, ps):
    if ps <= 0: return price
    pts = round(price / ts)
    stp = round(ps / ts)
    if stp <= 0: return price
    return round(((pts + stp // 2) // stp) * ps, 10)


def run_formula(ticks, tick_size, name, calc_vol_deal, num_clusters=2):
    """
    Processa ticks e retorna os N primeiros clusters.
    calc_vol_deal(tick_idx, price, prev_price, tick_size, ticks) -> (vol, deal) ou None para skip.
    """
    bids = ticks['bid']
    asks = ticks['ask']
    times = ticks['time']

    results = []
    prev = 0.0
    # cluster state
    cl_ask = 0; cl_bid = 0; cl_count = 0
    cl_open = 0.0; cl_close = 0.0; cl_high = 0.0; cl_low = 0.0

    for i in range(len(ticks)):
        price = float(bids[i])
        if price <= 0:
            continue

        if prev == 0:
            prev = price
            nps = NPS(price, tick_size, PRICE_STEP)
            cl_open = nps; cl_high = nps; cl_low = nps; cl_close = nps
            cl_count = 1  # primeiro tick com vol=0
            continue

        ret = calc_vol_deal(i, price, prev, tick_size, ticks)
        prev = price
        if ret is None:
            continue
        vol, deal = ret
        if vol == 0:
            continue

        nps = NPS(price, tick_size, PRICE_STEP)

        # Check criterio ANTES de adicionar
        if cl_count > 0 and abs(cl_ask - cl_bid) >= CRITERION:
            # Salvar cluster fechado
            results.append({
                'ask': cl_ask, 'bid': cl_bid, 'delta': cl_ask - cl_bid,
                'count': cl_count, 'open': cl_open, 'close': cl_close,
                'high': cl_high, 'low': cl_low,
            })
            if len(results) >= num_clusters:
                return results
            # Novo cluster
            cl_open = nps; cl_high = nps; cl_low = nps; cl_close = nps
            cl_ask = 0; cl_bid = 0; cl_count = 1
            if deal > 0: cl_ask += vol
            else: cl_bid += vol
            continue

        cl_close = nps
        cl_count += 1
        if nps < cl_low - 1e-8: cl_low = nps
        if nps > cl_high + 1e-8: cl_high = nps
        if deal > 0: cl_ask += vol
        else: cl_bid += vol

    return results


# ============================================================
# FORMULAS DE VOLUME
# ============================================================

def f_round(i, p, prev, ts, ticks):
    d = round((p - prev) / ts)
    return (abs(d), 1 if d > 0 else 0) if d != 0 else None

def f_trunc(i, p, prev, ts, ticks):
    d = math.trunc((p - prev) / ts)
    return (abs(d), 1 if d > 0 else 0) if d != 0 else None

def f_round_abs_trunc(i, p, prev, ts, ticks):
    """Round para direcao, trunc para volume."""
    d = round((p - prev) / ts)
    if d == 0: return None
    vol = math.trunc(abs((p - prev) / ts))
    if vol == 0: vol = abs(d)
    return (vol, 1 if d > 0 else 0)

def f_trunc_sign_round_vol(i, p, prev, ts, ticks):
    """Trunc para direcao, round para volume."""
    raw = (p - prev) / ts
    d = math.trunc(raw)
    if d == 0: return None
    vol = round(abs(raw))
    return (vol, 1 if d > 0 else 0)

def f_ask_diff(i, p, prev, ts, ticks):
    """Volume do ask, direcao do bid."""
    d = round((p - prev) / ts)
    if d == 0: return None
    ask = float(ticks['ask'][i])
    prev_ask = float(ticks['ask'][i-1]) if i > 0 else ask
    avol = abs(round((ask - prev_ask) / ts))
    return (avol if avol > 0 else abs(d), 1 if d > 0 else 0)

def f_max_bid_ask(i, p, prev, ts, ticks):
    """Volume = max(|bid_diff|, |ask_diff|)."""
    bd = round((p - prev) / ts)
    if bd == 0: return None
    ask = float(ticks['ask'][i])
    prev_ask = float(ticks['ask'][i-1]) if i > 0 else ask
    ad = round((ask - prev_ask) / ts)
    vol = max(abs(bd), abs(ad))
    return (vol, 1 if bd > 0 else 0)

def f_min_bid_ask(i, p, prev, ts, ticks):
    """Volume = min(|bid_diff|, |ask_diff|), se ambos != 0."""
    bd = round((p - prev) / ts)
    if bd == 0: return None
    ask = float(ticks['ask'][i])
    prev_ask = float(ticks['ask'][i-1]) if i > 0 else ask
    ad = round((ask - prev_ask) / ts)
    if ad == 0: return (abs(bd), 1 if bd > 0 else 0)
    vol = min(abs(bd), abs(ad))
    return (vol if vol > 0 else abs(bd), 1 if bd > 0 else 0)

def f_avg_bid_ask(i, p, prev, ts, ticks):
    """Volume = media de |bid_diff| e |ask_diff|, arredondada."""
    bd = round((p - prev) / ts)
    if bd == 0: return None
    ask = float(ticks['ask'][i])
    prev_ask = float(ticks['ask'][i-1]) if i > 0 else ask
    ad = round((ask - prev_ask) / ts)
    vol = round((abs(bd) + abs(ad)) / 2)
    return (vol if vol > 0 else abs(bd), 1 if bd > 0 else 0)

def f_avg_bid_ask_trunc(i, p, prev, ts, ticks):
    """Volume = media de |bid_diff| e |ask_diff|, truncada."""
    bd = round((p - prev) / ts)
    if bd == 0: return None
    ask = float(ticks['ask'][i])
    prev_ask = float(ticks['ask'][i-1]) if i > 0 else ask
    ad = round((ask - prev_ask) / ts)
    vol = int((abs(bd) + abs(ad)) / 2)
    return (vol if vol > 0 else abs(bd), 1 if bd > 0 else 0)

def f_tick_volume(i, p, prev, ts, ticks):
    """Volume = tick.volume do broker."""
    bd = round((p - prev) / ts)
    if bd == 0: return None
    tv = int(ticks['volume'][i]) if 'volume' in ticks.dtype.names else 1
    return (tv if tv > 0 else abs(bd), 1 if bd > 0 else 0)

def f_tick_vol_real(i, p, prev, ts, ticks):
    """Volume = tick.volume_real do broker."""
    bd = round((p - prev) / ts)
    if bd == 0: return None
    vr = 1
    if 'volume_real' in ticks.dtype.names:
        vr = int(ticks['volume_real'][i])
    if vr <= 0: vr = abs(bd)
    return (vr, 1 if bd > 0 else 0)

def f_round_minus1(i, p, prev, ts, ticks):
    """Volume = |diff| - 1 (minimo 1)."""
    d = round((p - prev) / ts)
    if d == 0: return None
    vol = max(1, abs(d) - 1)
    return (vol, 1 if d > 0 else 0)

def f_spread_weighted(i, p, prev, ts, ticks):
    """Volume = |bid_diff| * (1 - spread_change/spread)."""
    bd = round((p - prev) / ts)
    if bd == 0: return None
    ask = float(ticks['ask'][i])
    prev_ask = float(ticks['ask'][i-1]) if i > 0 else ask
    spread = ask - p
    prev_spread = prev_ask - prev
    if spread > 0 and prev_spread > 0:
        ratio = spread / prev_spread
        vol = round(abs(bd) * min(ratio, 1.0 / ratio))
    else:
        vol = abs(bd)
    return (vol if vol > 0 else abs(bd), 1 if bd > 0 else 0)

def f_mid_price(i, p, prev, ts, ticks):
    """Volume do mid price (bid+ask)/2."""
    ask = float(ticks['ask'][i])
    prev_ask = float(ticks['ask'][i-1]) if i > 0 else ask
    mid = (p + ask) / 2
    prev_mid = (prev + prev_ask) / 2
    d = round((mid - prev_mid) / ts)
    if d == 0: return None
    return (abs(d), 1 if d > 0 else 0)


# ============================================================
# MAIN
# ============================================================
def main():
    try: mt5.shutdown()
    except: pass
    if not mt5.initialize(path=MT5_PATH):
        print(f"ERRO MT5: {mt5.last_error()}")
        return

    sym = None
    for s in ["XAUUSDm", "XAUUSD", "GOLD", "GOLDm"]:
        if mt5.symbol_info(s):
            sym = s; break
    if not sym:
        print("Simbolo nao encontrado"); return

    si = mt5.symbol_info(sym)
    if not si.visible: mt5.symbol_select(sym, True)
    ts = si.trade_tick_size if si.trade_tick_size > 0 else si.point

    start = datetime(2026, 3, 20, 0, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 3, 20, 1, 0, 0, tzinfo=timezone.utc)
    ticks = mt5.copy_ticks_range(sym, start, end, mt5.COPY_TICKS_ALL)
    if ticks is None or len(ticks) == 0:
        end = datetime(2026, 3, 20, 6, 0, 0, tzinfo=timezone.utc)
        ticks = mt5.copy_ticks_range(sym, start, end, mt5.COPY_TICKS_ALL)
    if ticks is None or len(ticks) == 0:
        print("Sem ticks!"); return

    print(f"{sym} | ts={ts} | {len(ticks)} ticks | campos: {ticks.dtype.names}")

    # VERIFICAR PRECISAO SUB-TICK dos precos bid
    print(f"\n=== VERIFICACAO DE PRECISAO SUB-TICK ===")
    import numpy as np
    bids = ticks['bid'][:300].astype(np.float64)
    sub_tick_count = 0
    for j in range(len(bids)):
        b = float(bids[j])
        # Verificar se bid e exatamente multiplo de 0.001
        remainder = abs(b * 1000 - round(b * 1000))
        if remainder > 1e-9:
            sub_tick_count += 1
            if sub_tick_count <= 10:
                print(f"  tick[{j}] bid={b:.15f}  remainder={remainder:.15e}")
    print(f"  Resultado: {sub_tick_count}/{len(bids)} ticks com precisao sub-tick")
    if sub_tick_count == 0:
        print(f"  TODOS os precos sao multiplos exatos de 0.001")

    # Verificar se diffs entre ticks consecutivos sao sempre inteiros em ticks
    diffs_raw = np.diff(bids)
    diffs_ticks = diffs_raw / ts
    non_integer = 0
    for j in range(len(diffs_ticks)):
        frac = abs(diffs_ticks[j] - round(diffs_ticks[j]))
        if frac > 1e-6:
            non_integer += 1
            if non_integer <= 10:
                print(f"  diff[{j}] = {diffs_ticks[j]:.10f} (frac={frac:.10e}) "
                      f"bid={float(bids[j]):.10f} -> {float(bids[j+1]):.10f}")
    print(f"  Diffs nao-inteiros: {non_integer}/{len(diffs_ticks)}")
    print()

    # Diagnostico: ticks duplicados por time_msc
    import numpy as np
    tmsc = ticks['time_msc']
    unique, counts = np.unique(tmsc[:2000], return_counts=True)  # primeiros 2000
    dups = counts[counts > 1]
    dup_times = unique[counts > 1]
    print(f"\nDIAGNOSTICO: {len(dups)} time_msc duplicados nos primeiros 2000 ticks")
    if len(dups) > 0:
        print(f"  Max duplicatas: {dups.max()}")
        print(f"  Total ticks em duplicatas: {dups.sum()}")
        # Mostrar primeiros 5 duplicados
        for j in range(min(5, len(dup_times))):
            t = dup_times[j]
            mask = tmsc == t
            idxs = np.where(mask)[0]
            print(f"  time_msc={t}: {len(idxs)} ticks")
            for idx in idxs:
                print(f"    [{idx}] bid={ticks['bid'][idx]:.3f} ask={ticks['ask'][idx]:.3f} flags={ticks['flags'][idx]} vol={ticks['volume'][idx]}")

    # Checar tick.volume values
    vols = ticks['volume'][:500]
    vr = ticks['volume_real'][:500]
    print(f"\n  tick.volume  - min={vols.min()} max={vols.max()} unique={np.unique(vols)[:10]}")
    print(f"  tick.vol_real - min={vr.min():.1f} max={vr.max():.1f} unique={np.unique(vr)[:10]}")

    # Todas as formulas
    formulas = [
        ("round",            f_round),
        ("trunc",            f_trunc),
        ("round+trunc_vol",  f_round_abs_trunc),
        ("trunc+round_vol",  f_trunc_sign_round_vol),
        ("ask_diff_vol",     f_ask_diff),
        ("max(bid,ask)",     f_max_bid_ask),
        ("min(bid,ask)",     f_min_bid_ask),
        ("avg(bid,ask)",     f_avg_bid_ask),
        ("avg_trunc",        f_avg_bid_ask_trunc),
        ("tick.volume",      f_tick_volume),
        ("tick.vol_real",    f_tick_vol_real),
        ("round-1",          f_round_minus1),
        ("spread_weight",    f_spread_weighted),
        ("mid_price",        f_mid_price),
    ]

    # Rodar todos
    all_results = []
    for name, func in formulas:
        clusters = run_formula(ticks, ts, name, func, 2)
        all_results.append((name, clusters))

    # Imprimir por cluster
    for ci in range(2):
        ref = REF[ci]
        print(f"\n{'='*75}")
        print(f"  CLUSTER #{ci+1}  |  Ref: A={ref['ask']} B={ref['bid']} D={ref['delta']} C={ref['count']}")
        print(f"  Ref OHLC: O={ref['open']:.3f} C={ref['close']:.3f} H={ref['high']:.3f} L={ref['low']:.3f}")
        print(f"{'='*75}")
        print(f"  {'Formula':<20s} {'Cnt':>5s} {'ASK':>7s} {'BID':>7s} {'Delta':>7s}  {'dA':>5s} {'dB':>5s} {'dD':>5s}  {'O':>9s} {'C':>9s}")

        scored = []
        for name, clusters in all_results:
            if ci < len(clusters):
                c = clusters[ci]
                da = c['ask'] - ref['ask']
                db = c['bid'] - ref['bid']
                dd = c['delta'] - ref['delta']
                dc = c['count'] - ref['count']
                perfect = (da == 0 and db == 0 and dd == 0 and dc == 0)
                tag = " ***" if perfect else ""
                score = abs(da) + abs(db) + abs(dd) + abs(dc) * 100
                scored.append((score, name, c, da, db, dd, dc, tag))
            else:
                scored.append((999999, name, None, 0, 0, 0, 0, " [N/A]"))

        scored.sort()
        for score, name, c, da, db, dd, dc, tag in scored:
            if c:
                print(f"  {name:<20s} {c['count']:5d} {c['ask']:7d} {c['bid']:7d} {c['delta']:+7d}"
                      f"  {da:+5d} {db:+5d} {dd:+5d}"
                      f"  {c['open']:9.3f} {c['close']:9.3f}{tag}")
            else:
                print(f"  {name:<20s}   N/A{tag}")

    # ============================================================
    # TESTE DEDUPLICACAO POR time_msc
    # ============================================================
    import numpy as np
    print(f"\n{'='*75}")
    print(f"  TESTE DEDUPLICACAO - ticks com mesmo time_msc")
    print(f"{'='*75}")

    # Contar duplicatas no range do cluster 1+2 (primeiros ~500 ticks)
    tmsc = ticks['time_msc']

    # Dedup: manter ULTIMO tick por time_msc
    mask_last = np.ones(len(ticks), dtype=bool)
    for j in range(len(ticks)-1):
        if tmsc[j] == tmsc[j+1]:
            mask_last[j] = False
    dedup_last = ticks[mask_last]

    # Dedup: manter PRIMEIRO tick por time_msc
    mask_first = np.ones(len(ticks), dtype=bool)
    for j in range(1, len(ticks)):
        if tmsc[j] == tmsc[j-1]:
            mask_first[j] = False
    dedup_first = ticks[mask_first]

    print(f"  Original: {len(ticks)} ticks")
    print(f"  Dedup last:  {len(dedup_last)} ticks (removidos {len(ticks)-len(dedup_last)})")
    print(f"  Dedup first: {len(dedup_first)} ticks (removidos {len(ticks)-len(dedup_first)})")

    # Testar COPY_TICKS_INFO tambem
    ticks_info = mt5.copy_ticks_range(sym, start, end, mt5.COPY_TICKS_INFO)
    n_info = len(ticks_info) if ticks_info is not None else 0
    print(f"  COPY_TICKS_INFO: {n_info} ticks")

    dedup_tests = [
        ("round (original)",     ticks),
        ("round (dedup_last)",   dedup_last),
        ("round (dedup_first)",  dedup_first),
    ]
    if ticks_info is not None and len(ticks_info) > 0:
        dedup_tests.append(("round (TICKS_INFO)", ticks_info))

    for ci in range(2):
        ref = REF[ci]
        print(f"\n  CLUSTER #{ci+1}: Ref A={ref['ask']} B={ref['bid']} D={ref['delta']} C={ref['count']}")
        print(f"  {'Formula':<25s} {'Cnt':>5s} {'ASK':>7s} {'BID':>7s} {'Delta':>7s}  {'dA':>5s} {'dB':>5s} {'dD':>5s}")

        for dname, dticks in dedup_tests:
            clusters = run_formula(dticks, ts, dname, f_round, 2)
            if ci < len(clusters):
                c = clusters[ci]
                da = c['ask'] - ref['ask']
                db = c['bid'] - ref['bid']
                dd = c['delta'] - ref['delta']
                tag = " ***" if da == 0 and db == 0 and dd == 0 else ""
                print(f"  {dname:<25s} {c['count']:5d} {c['ask']:7d} {c['bid']:7d} {c['delta']:+7d}"
                      f"  {da:+5d} {db:+5d} {dd:+5d}{tag}")
            else:
                print(f"  {dname:<25s}   N/A")

    mt5.shutdown()
    print("\nDone.")

if __name__ == "__main__":
    main()
