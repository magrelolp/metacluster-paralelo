"""
Teste diagnostico: puxa ticks de 2025-12-22 do MT5 e compara
com os primeiros 5 clusters do XAUUSD_DeltaClusters.csv.
Testa diferentes formulas de arredondamento.
"""
import MetaTrader5 as mt5
from datetime import datetime, timezone
import csv, math, os

MT5_PATH = r"C:\Program Files\MetaTrader 5 EXNESS\terminal64.exe"
SYMBOL = "XAUUSDm"
PRICE_STEP = 0.150
CRITERION = 1500

# Referencia: primeiros 5 clusters do YuCluster XAUUSDm Standard 2026-03-31
REF = [
    {'id':1, 'delta':-1796, 'ask':396,   'bid':2192,  'open':4513.500, 'close':4511.700, 'high':4513.500, 'low':4511.700, 'count':21},
    {'id':2, 'delta':1504,  'ask':10060,  'bid':8556,  'open':4511.850, 'close':4513.200, 'high':4513.200, 'low':4510.650, 'count':186},
    {'id':3, 'delta':1527,  'ask':8142,   'bid':6615,  'open':4513.350, 'close':4514.700, 'high':4514.700, 'low':4512.300, 'count':153},
    {'id':4, 'delta':1527,  'ask':5514,   'bid':3987,  'open':4514.700, 'close':4516.350, 'high':4516.350, 'low':4514.700, 'count':71},
    {'id':5, 'delta':-1771, 'ask':7013,   'bid':8784,  'open':4516.350, 'close':4514.550, 'high':4517.100, 'low':4514.550, 'count':118},
]

# NPS - normalizar preco
def nps(price, step=PRICE_STEP, ts=0.001):
    if step <= 0:
        return price
    pts = round(price / ts)
    stp = round(step / ts)
    if stp <= 0:
        return price
    idx = (pts + stp // 2) // stp
    return round(idx * step, 10)

# DIFF functions
def diff_round(price, prev, ts):
    return round((price - prev) / ts)

def diff_trunc(price, prev, ts):
    return math.trunc((price - prev) / ts)

# Simular clusters
def simulate(ticks, diff_fn, ts, criterion, price_step, label):
    clusters = []
    prev = 0.0
    delta = 0
    ask_vol = 0
    bid_vol = 0
    count = 0
    cl_open = 0.0
    cl_close = 0.0
    cl_high = -1e9
    cl_low = 1e9
    started = False
    first_tick = True

    for t in ticks:
        price = float(t['bid'])
        if price <= 0:
            continue

        if first_tick:
            prev = price
            last = nps(price, price_step, ts)
            cl_open = last
            cl_high = last
            cl_low = last
            cl_close = last
            count = 1
            started = True
            first_tick = False
            continue

        diff = diff_fn(price, prev, ts)
        prev = price

        if diff == 0:
            continue

        vol = abs(diff)
        deal = 1 if diff > 0 else 0
        last = nps(price, price_step, ts)

        # Checar criterio ANTES de adicionar
        if started and count > 0 and abs(delta) >= criterion:
            clusters.append({
                'delta': delta, 'ask': ask_vol, 'bid': bid_vol,
                'open': cl_open, 'close': cl_close,
                'high': cl_high, 'low': cl_low, 'count': count,
            })
            if len(clusters) >= 5:
                break
            delta = 0
            ask_vol = 0
            bid_vol = 0
            count = 0
            cl_open = last
            cl_high = last
            cl_low = last

        cl_close = last
        count += 1
        if last < cl_low:
            cl_low = last
        if last > cl_high:
            cl_high = last

        if deal > 0:
            ask_vol += vol
        else:
            bid_vol += vol

        delta = ask_vol - bid_vol
        started = True

    # Imprimir resultado
    print(f"\n{'='*80}")
    print(f"  {label}")
    print(f"{'='*80}")
    print(f"  {'#':>3s}  {'Delta':>7s} {'ASK':>7s} {'BID':>7s}  {'Open':>10s} {'Close':>10s} "
          f"{'High':>10s} {'Low':>10s}  {'Cnt':>5s}  Match")

    for i, cl in enumerate(clusters):
        r = REF[i] if i < len(REF) else None
        match = ""
        if r:
            checks = []
            checks.append("D" if cl['delta'] == r['delta'] else "d")
            checks.append("A" if cl['ask'] == r['ask'] else "a")
            checks.append("B" if cl['bid'] == r['bid'] else "b")
            checks.append("O" if abs(cl['open'] - r['open']) < 0.001 else "o")
            checks.append("C" if abs(cl['close'] - r['close']) < 0.001 else "c")
            checks.append("H" if abs(cl['high'] - r['high']) < 0.001 else "h")
            checks.append("L" if abs(cl['low'] - r['low']) < 0.001 else "l")
            checks.append("N" if cl['count'] == r['count'] else "n")
            match = "".join(checks)
            perfect = all(c.isupper() for c in match)
            match = f"{'*** PERFEITO ***' if perfect else match}"

        print(f"  {i+1:3d}  {cl['delta']:+7d} {cl['ask']:7d} {cl['bid']:7d}"
              f"  {cl['open']:10.3f} {cl['close']:10.3f} {cl['high']:10.3f} {cl['low']:10.3f}"
              f"  {cl['count']:5d}  {match}")

    # Mostrar referencia
    print(f"\n  REF:")
    for i, r in enumerate(REF[:5]):
        print(f"  {i+1:3d}  {r['delta']:+7d} {r['ask']:7d} {r['bid']:7d}"
              f"  {r['open']:10.3f} {r['close']:10.3f} {r['high']:10.3f} {r['low']:10.3f}"
              f"  {r['count']:5d}")

    if clusters and REF:
        print(f"\n  CLUSTER #1 diffs:")
        c, r = clusters[0], REF[0]
        print(f"    Delta: {c['delta']:+d} vs {r['delta']:+d} = {c['delta']-r['delta']:+d}")
        print(f"    ASK:   {c['ask']} vs {r['ask']} = {c['ask']-r['ask']:+d}")
        print(f"    BID:   {c['bid']} vs {r['bid']} = {c['bid']-r['bid']:+d}")
        print(f"    Count: {c['count']} vs {r['count']} = {c['count']-r['count']:+d}")

    return clusters


def main():
    mt5.shutdown()
    if not mt5.initialize(path=MT5_PATH):
        print(f"Falha MT5: {mt5.last_error()}")
        return

    si = mt5.symbol_info(SYMBOL)
    ts = si.trade_tick_size if si else 0.001
    print(f"{SYMBOL} | ts={ts} | price_step={PRICE_STEP} | criterion={CRITERION}")

    start = datetime(2026, 3, 31, 0, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 3, 31, 23, 59, 59, tzinfo=timezone.utc)

    ticks = mt5.copy_ticks_range(SYMBOL, start, end, mt5.COPY_TICKS_ALL)
    if ticks is None or len(ticks) == 0:
        print(f"Sem ticks para 2026-03-31! Erro: {mt5.last_error()}")
        mt5.shutdown()
        return

    print(f"Ticks carregados: {len(ticks)}")
    print(f"Primeiro: bid={ticks[0]['bid']:.3f} ask={ticks[0]['ask']:.3f}")

    tick_list = []
    for t in ticks:
        tick_list.append({
            'bid': float(t['bid']),
            'ask': float(t['ask']),
            'last': float(t['last']),
            'time': int(t['time']),
            'time_msc': int(t['time_msc']),
            'flags': int(t['flags']),
            'volume': int(t['volume']),
        })

    simulate(tick_list, diff_round, ts, CRITERION, PRICE_STEP, "MathRound + incl1st")
    simulate(tick_list, diff_trunc, ts, CRITERION, PRICE_STEP, "Trunc + incl1st")

    def diff_nps_round(price, prev, ts_val):
        p1 = nps(price, PRICE_STEP, ts_val)
        p2 = nps(prev, PRICE_STEP, ts_val)
        return round((p1 - p2) / ts_val)

    def diff_nps_trunc(price, prev, ts_val):
        p1 = nps(price, PRICE_STEP, ts_val)
        p2 = nps(prev, PRICE_STEP, ts_val)
        return math.trunc((p1 - p2) / ts_val)

    simulate(tick_list, diff_nps_round, ts, CRITERION, PRICE_STEP, "NPS->Round + incl1st")
    simulate(tick_list, diff_nps_trunc, ts, CRITERION, PRICE_STEP, "NPS->Trunc + incl1st")

    simulate(tick_list[1:], diff_round, ts, CRITERION, PRICE_STEP, "MathRound + skip1st")
    simulate(tick_list[1:], diff_trunc, ts, CRITERION, PRICE_STEP, "Trunc + skip1st")

    # Testar SEM NPS (precos raw)
    simulate(tick_list, diff_round, ts, CRITERION, 0, "MathRound + RAW (no NPS)")
    simulate(tick_list, diff_trunc, ts, CRITERION, 0, "Trunc + RAW (no NPS)")

    # Testar com NPS step = 0.005 (resolucao dos precos OHLC do indicador?)
    for nps_step in [0.005, 0.010, 0.025, 0.050]:
        simulate(tick_list, diff_round, ts, CRITERION, nps_step,
                 f"MathRound + NPS={nps_step}")
        simulate(tick_list, diff_trunc, ts, CRITERION, nps_step,
                 f"Trunc + NPS={nps_step}")

    mt5.shutdown()
    print("\nDone.")


if __name__ == "__main__":
    main()
