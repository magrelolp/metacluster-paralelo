"""
Backtest headless: roda cada estrategia tick-a-tick sobre 30 dias de dados,
considerando spread real por momento de operacao.

Usa os mesmos componentes do Morpheus.py (BacktestEngine, StrategyEvaluator)
sem interface grafica.
"""
import os
import sys
import json
import time
import bisect
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from Morpheus import load_csv_ticks, BacktestEngine, StrategyEvaluator


def build_spread_lookup(ticks_array):
    """Constroi arrays para lookup de spread por timestamp."""
    times = ticks_array['time_msc']
    bids = ticks_array['bid']
    asks = ticks_array['ask']
    spreads = asks - bids
    return times, spreads


def get_spread_at_time(times, spreads, time_msc):
    """Retorna spread no tick mais proximo de time_msc."""
    idx = bisect.bisect_left(times, time_msc)
    if idx >= len(times):
        idx = len(times) - 1
    if idx < 0:
        idx = 0
    return float(spreads[idx])


def get_cluster_spread(cluster, times, spreads):
    """Retorna spread no momento de fechamento do cluster."""
    t = cluster.get('t_close') or cluster.get('t_open')
    if t is None:
        return 0.280
    ts_msc = int(t.timestamp() * 1000)
    return get_spread_at_time(times, spreads, ts_msc)


def run_backtest_single_strategy(engine, strategy, cluster_spreads):
    """Roda backtest de UMA estrategia com spread real por cluster.

    Retorna dict com resultados.
    """
    ev = StrategyEvaluator(engine)
    ev.run([strategy], spread=0.0)

    wins = 0
    losses = 0
    opens = 0
    pnl_total = 0.0
    pnl_per_trade = []
    max_consec_loss = 0
    consec_loss = 0
    max_dd = 0.0
    running_pnl = 0.0
    peak_pnl = 0.0

    for order in ev.orders:
        result = order['result']
        if result == 'OPEN':
            opens += 1
            continue

        entry = order['entry']
        closed_price = order['closed_price']
        direction = order['direction']
        opened_idx = order['opened_idx']
        closed_idx = order['closed_idx']

        spread_entry = cluster_spreads[opened_idx] if opened_idx < len(cluster_spreads) else 0.280
        spread_exit = cluster_spreads[closed_idx] if closed_idx is not None and closed_idx < len(cluster_spreads) else 0.280
        avg_spread = (spread_entry + spread_exit) / 2.0

        if direction == 'BUY':
            raw_pnl = closed_price - entry
        else:
            raw_pnl = entry - closed_price

        net_pnl = raw_pnl - avg_spread

        if result == 'WIN':
            wins += 1
            consec_loss = 0
        else:
            losses += 1
            consec_loss += 1
            max_consec_loss = max(max_consec_loss, consec_loss)

        pnl_per_trade.append(net_pnl)
        pnl_total += net_pnl
        running_pnl += net_pnl
        peak_pnl = max(peak_pnl, running_pnl)
        dd = peak_pnl - running_pnl
        max_dd = max(max_dd, dd)

    total_trades = wins + losses
    win_rate = (wins / total_trades * 100) if total_trades > 0 else 0
    avg_win = sum(p for p in pnl_per_trade if p > 0) / max(1, wins) if wins else 0
    avg_loss = sum(p for p in pnl_per_trade if p <= 0) / max(1, losses) if losses else 0
    profit_factor = abs(sum(p for p in pnl_per_trade if p > 0) / min(-0.001, sum(p for p in pnl_per_trade if p <= 0)))

    return {
        'name': strategy['name'],
        'direction': strategy.get('direction', '?'),
        'total_trades': total_trades,
        'wins': wins,
        'losses': losses,
        'opens': opens,
        'win_rate': win_rate,
        'pnl_total': pnl_total,
        'avg_win': avg_win,
        'avg_loss': avg_loss,
        'profit_factor': profit_factor,
        'max_dd': max_dd,
        'max_consec_loss': max_consec_loss,
        'orders': ev.orders,
    }


def main():
    csv_path = os.path.join(os.path.dirname(__file__), 'XAUUSDm_30d.csv')
    strat_path = os.path.join(os.path.dirname(__file__), 'strategies.json')

    if not os.path.exists(csv_path):
        print(f"ERRO: CSV nao encontrado: {csv_path}")
        return
    if not os.path.exists(strat_path):
        print(f"ERRO: strategies.json nao encontrado: {strat_path}")
        return

    with open(strat_path, 'r', encoding='utf-8') as f:
        strategies = json.load(f)

    print("=" * 80)
    print("BACKTEST HEADLESS - TODAS AS ESTRATEGIAS - 30 DIAS")
    print("=" * 80)
    print(f"Estrategias cadastradas: {len(strategies)}")
    for s in strategies:
        en = "ON " if s.get('enabled', False) else "OFF"
        fc = len(s.get('forming_conditions', []))
        rc = len(s.get('conditions', []))
        print(f"  [{en}] {s['name']} ({s.get('direction','?')}) "
              f"| {rc} conds + {fc} forming")
    print()

    print("Carregando ticks do CSV...")
    t0 = time.time()
    ticks = load_csv_ticks(csv_path)
    if ticks is None or len(ticks) == 0:
        print("ERRO: nenhum tick carregado")
        return
    elapsed_load = time.time() - t0
    print(f"  {len(ticks):,} ticks carregados em {elapsed_load:.1f}s")

    first_dt = datetime.fromtimestamp(ticks[0]['time'], tz=timezone.utc)
    last_dt = datetime.fromtimestamp(ticks[-1]['time'], tz=timezone.utc)
    print(f"  Periodo: {first_dt.strftime('%d/%m/%Y')} a {last_dt.strftime('%d/%m/%Y')}")
    print()

    print("Calculando spread por tick...")
    tick_times, tick_spreads = build_spread_lookup(ticks)
    spread_min = float(tick_spreads.min())
    spread_max = float(tick_spreads.max())
    spread_avg = float(tick_spreads.mean())
    print(f"  Spread: min={spread_min:.3f}  avg={spread_avg:.3f}  max={spread_max:.3f}")
    print()

    print("Processando ticks -> clusters (step=0.150, delta=1500)...")
    t0 = time.time()
    engine = BacktestEngine(tick_size=0.001, price_step=0.150,
                            criterion=1500, point=0.001)
    engine.process_ticks(ticks, on_progress=lambda m: print(f"  {m}"))
    elapsed_proc = time.time() - t0
    n_clusters = len(engine.analysis_clusters)
    print(f"  {n_clusters:,} clusters gerados em {elapsed_proc:.1f}s")
    print()

    print("Calculando spread por cluster (no momento de fechamento)...")
    cluster_spreads = []
    for cl in engine.analysis_clusters:
        sp = get_cluster_spread(cl, tick_times, tick_spreads)
        cluster_spreads.append(sp)
    avg_cl_spread = sum(cluster_spreads) / max(1, len(cluster_spreads))
    print(f"  Spread medio por cluster: {avg_cl_spread:.3f}")
    print()

    print("=" * 80)
    print("RODANDO BACKTEST POR ESTRATEGIA (1 de cada vez)")
    print("=" * 80)
    print()

    results = []
    for i, strat in enumerate(strategies):
        sname = strat['name']
        print(f"[{i+1}/{len(strategies)}] {sname} ({strat.get('direction','?')})")
        t0 = time.time()
        r = run_backtest_single_strategy(engine, strat, cluster_spreads)
        elapsed = time.time() - t0
        results.append(r)

        if r['total_trades'] == 0:
            print(f"  -> Nenhum trade encontrado ({elapsed:.1f}s)")
        else:
            print(f"  -> {r['total_trades']} trades | "
                  f"W:{r['wins']} L:{r['losses']} | "
                  f"WR: {r['win_rate']:.1f}% | "
                  f"PNL: {r['pnl_total']:+.3f} | "
                  f"PF: {r['profit_factor']:.2f} | "
                  f"MaxDD: {r['max_dd']:.3f} ({elapsed:.1f}s)")
        print()

    print()
    print("=" * 80)
    print("RESUMO FINAL")
    print("=" * 80)
    print()
    print(f"{'ESTRATEGIA':<32} {'DIR':>4} {'TRADES':>6} {'WINS':>5} {'LOSS':>5} "
          f"{'WR%':>6} {'PNL':>10} {'PF':>6} {'AvgW':>8} {'AvgL':>8} "
          f"{'MaxDD':>8} {'MaxCL':>5}")
    print("-" * 120)

    total_pnl = 0.0
    total_trades = 0
    total_wins = 0
    total_losses = 0

    for r in results:
        total_pnl += r['pnl_total']
        total_trades += r['total_trades']
        total_wins += r['wins']
        total_losses += r['losses']

        print(f"{r['name']:<32} {r['direction']:>4} {r['total_trades']:>6} "
              f"{r['wins']:>5} {r['losses']:>5} {r['win_rate']:>5.1f}% "
              f"{r['pnl_total']:>+10.3f} {r['profit_factor']:>6.2f} "
              f"{r['avg_win']:>+8.3f} {r['avg_loss']:>+8.3f} "
              f"{r['max_dd']:>8.3f} {r['max_consec_loss']:>5}")

    print("-" * 120)
    overall_wr = (total_wins / max(1, total_trades)) * 100
    print(f"{'TOTAL':<32} {'':>4} {total_trades:>6} {total_wins:>5} "
          f"{total_losses:>5} {overall_wr:>5.1f}% {total_pnl:>+10.3f}")
    print()

    pnl_per_pip = 10.0
    print(f"PNL total em pips (preco): {total_pnl:+.3f}")
    print(f"PNL total em USD (lote 0.01 = $0.01/pip): ${total_pnl * 10 * 0.01:+.2f}")
    print(f"PNL total em USD (lote 0.10 = $0.10/pip): ${total_pnl * 10 * 0.10:+.2f}")
    print(f"PNL total em USD (lote 1.00 = $1.00/pip): ${total_pnl * 10 * 1.00:+.2f}")
    print()
    print(f"Spread medio aplicado: {avg_cl_spread:.3f} ({avg_cl_spread/0.001:.0f} pips)")
    print(f"Nota: PNL ja desconta spread de entrada e saida (media por trade).")
    print()

    output_path = os.path.join(os.path.dirname(__file__), 'backtest_results.json')
    out = []
    for r in results:
        ro = {k: v for k, v in r.items() if k != 'orders'}
        ro['trades_detail'] = []
        for o in r['orders']:
            ro['trades_detail'].append({
                'strategy': o['strategy'],
                'direction': o['direction'],
                'entry': o['entry'],
                'tp': o['tp'],
                'sl': o['sl'],
                'result': o['result'],
                'opened_idx': o['opened_idx'],
                'closed_idx': o['closed_idx'],
                'closed_price': o['closed_price'],
                'spread_entry': cluster_spreads[o['opened_idx']]
                    if o['opened_idx'] < len(cluster_spreads) else 0.280,
                'spread_exit': cluster_spreads[o['closed_idx']]
                    if o.get('closed_idx') is not None and o['closed_idx'] < len(cluster_spreads)
                    else None,
            })
        out.append(ro)

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    print(f"Resultados detalhados salvos em: {output_path}")


if __name__ == '__main__':
    main()
