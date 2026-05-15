"""
SL/TP Optimizer (Pips fixos) para estrategias do strategies.json.

Fluxo:
1. Carrega ticks do CSV (ou MT5 - parametrizavel) UMA vez.
2. Processa clusters UMA vez via BacktestEngine.
3. Para cada estrategia, roda a grade TP x SL isoladamente:
     - Clona a estrategia
     - Substitui tp_conditions / sl_conditions por ["Pips fixos", val]
     - Chama StrategyEvaluator.run(strategies=[clone])
     - Coleta PnL = total_profit - total_loss (price units)
4. Salva sltp_opt_<strategy>.csv e imprime heatmap + top-5.

Uso:
    python sltp_optimizer.py
    python sltp_optimizer.py --csv outro.csv
    python sltp_optimizer.py --tp 500,1000,2000 --sl 1000,2000,4000

Nao modifica strategies.json. Para aplicar o melhor par manualmente,
veja o CSV de resultados.
"""
import os
import sys
import csv
import json
import copy
import argparse
from datetime import datetime

from Morpheus import load_csv_ticks, BacktestEngine, StrategyEvaluator


DEFAULT_CSV = "XAUUSDm.csv"
DEFAULT_STRATEGIES = "strategies.json"
DEFAULT_TP_GRID = [300, 500, 800, 1200, 1800, 2500, 3500, 5000]
DEFAULT_SL_GRID = [500, 1000, 2000, 3500, 5000, 8000]

PRICE_STEP = 0.150
CRITERION = 1500
TICK_SIZE = 0.001
POINT = 0.001


def build_pips_condition(value):
    return {
        "type": "Pips fixos",
        "value": int(value),
        "cluster_num": 0,
        "reference": "POC",
        "steps": 0,
    }


def classify_strategy(strat):
    """Retorna 'regular', 'forming', ou 'both' baseado em quais caminhos
    a estrategia usa para abrir ordens.

    - regular: usa conditions + tp_conditions/sl_conditions
    - forming: usa forming_conditions (TP/SL proprios em tp_value/sl_value)
    """
    has_regular_tp = bool(strat.get("tp_conditions"))
    has_forming = bool(strat.get("forming_conditions"))
    has_conds = bool(strat.get("conditions"))
    if has_forming and not has_regular_tp and not has_conds:
        return "forming"
    if has_forming and has_conds:
        return "both"
    return "regular"


def clone_strategy_with_pips(strat, tp_pips, sl_pips):
    s = copy.deepcopy(strat)
    kind = classify_strategy(s)
    # Caminho regular: substitui tp_conditions / sl_conditions
    if kind in ("regular", "both"):
        s["tp_conditions"] = [build_pips_condition(tp_pips)]
        s["sl_conditions"] = [build_pips_condition(sl_pips)]
        s["sl_enabled"] = True
    # Caminho forming: atualiza tp_value/sl_value em cada forming_condition,
    # forcando tp_type/sl_type = 'Pips fixos'
    if kind in ("forming", "both"):
        fcs = s.get("forming_conditions", []) or []
        for fc in fcs:
            fc["tp_type"] = "Pips fixos"
            fc["tp_value"] = int(tp_pips)
            fc["sl_type"] = "Pips fixos"
            fc["sl_value"] = int(sl_pips)
    return s


def evaluate(engine, strategy, tp_pips, sl_pips):
    """Roda o evaluator e devolve dict com metricas."""
    ev = StrategyEvaluator(engine)
    s = clone_strategy_with_pips(strategy, tp_pips, sl_pips)
    ev.run([s], auto_sd=False)
    st = ev.stats.get(s["name"], {})
    trades = st.get("trades", 0)
    wins = st.get("wins", 0)
    losses = st.get("losses", 0)
    total_profit = st.get("total_profit", 0.0)
    total_loss = st.get("total_loss", 0.0)
    pnl = total_profit - total_loss
    closed = wins + losses
    wr = (wins / closed * 100.0) if closed > 0 else 0.0
    pf = (total_profit / total_loss) if total_loss > 0 else float("inf") if total_profit > 0 else 0.0
    return {
        "tp_pips": tp_pips,
        "sl_pips": sl_pips,
        "trades": trades,
        "wins": wins,
        "losses": losses,
        "pnl": pnl,
        "total_profit": total_profit,
        "total_loss": total_loss,
        "win_rate": wr,
        "profit_factor": pf,
    }


def print_heatmap(results, strategy_name, tp_grid, sl_grid):
    grid = {(r["tp_pips"], r["sl_pips"]): r["pnl"] for r in results}
    print(f"\n=== HEATMAP PnL (price units) - {strategy_name} ===")
    header = "SL \\ TP |" + "".join(f"{tp:>10}" for tp in tp_grid)
    print(header)
    print("-" * len(header))
    for sl in sl_grid:
        row = f"{sl:>7} |"
        for tp in tp_grid:
            v = grid.get((tp, sl), 0.0)
            row += f"{v:>10.3f}"
        print(row)


def save_csv(results, strategy_name, out_dir):
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in strategy_name)
    path = os.path.join(out_dir, f"sltp_opt_{safe}.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[
            "tp_pips", "sl_pips", "trades", "wins", "losses",
            "win_rate", "pnl", "total_profit", "total_loss", "profit_factor",
        ])
        w.writeheader()
        for r in sorted(results, key=lambda x: -x["pnl"]):
            w.writerow(r)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=DEFAULT_CSV)
    ap.add_argument("--strategies", default=DEFAULT_STRATEGIES)
    ap.add_argument("--tp", default=",".join(str(x) for x in DEFAULT_TP_GRID),
                    help="CSV de valores de TP em pips")
    ap.add_argument("--sl", default=",".join(str(x) for x in DEFAULT_SL_GRID),
                    help="CSV de valores de SL em pips")
    ap.add_argument("--step", type=float, default=PRICE_STEP)
    ap.add_argument("--criterion", type=int, default=CRITERION)
    args = ap.parse_args()

    tp_grid = sorted(int(x) for x in args.tp.split(","))
    sl_grid = sorted(int(x) for x in args.sl.split(","))

    here = os.path.dirname(os.path.abspath(__file__))
    csv_path = args.csv if os.path.isabs(args.csv) else os.path.join(here, args.csv)
    strats_path = args.strategies if os.path.isabs(args.strategies) \
        else os.path.join(here, args.strategies)

    if not os.path.exists(csv_path):
        print(f"[ERRO] CSV nao encontrado: {csv_path}")
        sys.exit(1)
    if not os.path.exists(strats_path):
        print(f"[ERRO] strategies.json nao encontrado: {strats_path}")
        sys.exit(1)

    print(f"[1/3] Carregando ticks: {csv_path}")
    t0 = datetime.now()
    ticks = load_csv_ticks(csv_path)
    if ticks is None:
        print("[ERRO] Falha ao carregar ticks.")
        sys.exit(1)
    print(f"      {len(ticks):,} ticks em {(datetime.now()-t0).total_seconds():.1f}s")

    print(f"[2/3] Gerando clusters (step={args.step}, delta={args.criterion})")
    t0 = datetime.now()
    engine = BacktestEngine(
        tick_size=TICK_SIZE, price_step=args.step,
        criterion=args.criterion, point=POINT,
    )
    engine.process_ticks(ticks)
    print(f"      {len(engine.clusters)} clusters em "
          f"{(datetime.now()-t0).total_seconds():.1f}s")

    with open(strats_path, "r", encoding="utf-8") as f:
        strategies = json.load(f)

    print(f"[3/3] Otimizando {len(strategies)} estrategias "
          f"x {len(tp_grid)}x{len(sl_grid)} = {len(tp_grid)*len(sl_grid)} combos\n")

    overall_best = []
    for strat in strategies:
        name = strat.get("name", "?")
        print(f"--- {name} (dir={strat.get('direction')}) ---")
        results = []
        total = len(tp_grid) * len(sl_grid)
        k = 0
        t0 = datetime.now()
        for tp in tp_grid:
            for sl in sl_grid:
                k += 1
                r = evaluate(engine, strat, tp, sl)
                results.append(r)
                print(f"  [{k:>3}/{total}] TP={tp:>5} SL={sl:>5}  "
                      f"trades={r['trades']:>3} W={r['wins']:>3} L={r['losses']:>3} "
                      f"PnL={r['pnl']:>9.3f}  WR={r['win_rate']:5.1f}%")
        dt = (datetime.now() - t0).total_seconds()
        print(f"  (tempo: {dt:.1f}s)")

        print_heatmap(results, name, tp_grid, sl_grid)

        print(f"\n  TOP 5 por PnL ({name}):")
        top = sorted(results, key=lambda x: -x["pnl"])[:5]
        for i, r in enumerate(top, 1):
            print(f"   {i}. TP={r['tp_pips']:>5}  SL={r['sl_pips']:>5}  "
                  f"PnL={r['pnl']:>9.3f}  "
                  f"trades={r['trades']}  WR={r['win_rate']:5.1f}%  "
                  f"PF={r['profit_factor']:.2f}")
        path = save_csv(results, name, here)
        print(f"  -> CSV: {path}\n")

        if top:
            overall_best.append((name, top[0]))

    print("\n=== RESUMO FINAL (melhor par por estrategia) ===")
    for name, r in overall_best:
        print(f"  {name:30}  TP={r['tp_pips']:>5} SL={r['sl_pips']:>5}  "
              f"PnL={r['pnl']:>9.3f}  trades={r['trades']}  WR={r['win_rate']:5.1f}%")


if __name__ == "__main__":
    main()
