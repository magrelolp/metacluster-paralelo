# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Delta Clusters Trading System for MetaTrader 5. Replicates the YuClusters indicator (~99.7% volume accuracy) in Python, with real-time cluster visualization (Tkinter), automated strategy evaluation, backtesting, and live MT5 order execution.

**Language:** Python 3 (no build system — run scripts directly)
**Platform:** MetaTrader 5 via `MetaTrader5` Python package
**Symbol:** XAUUSDm (Gold CFD, Exness broker) — CFD has no TICK_FLAG_BUY/SELL, volume is inferred from price movement

## Running

```bash
# Main terminal (UI + real-time clusters + strategy simulator + live trading)
python Oraculo.py

# Backtester (CSV or MT5 data, walk-forward TP/SL, auto-adjust mode)
python Morpheus.py

# Headless backtester (CLI, no UI)
python backtest_headless.py
```

**Dependencies:** `MetaTrader5`, `numpy`, `tkinter` (stdlib). No requirements.txt — install manually.

## Architecture

```
ClusterEngine (super_terminal.py)
    ↓ ticks → clusters
ClusterAnalyzer (cluster_strategy.py)
    ↓ clusters → analysis (EC/AC/EV/AV, swings, POC crossings, progressions)
Oraculo (Oraculo.py)
    ↓ visualization + strategy evaluation + live trading
    ↓ uses StrategyBuilder (cluster_strategy.py) + OrderExecutor (order_executor.py)
Morpheus (Morpheus.py)
    ↓ backtesting with identical logic to Oraculo
```

### Core Files

| File | Lines | Role |
|------|-------|------|
| `super_terminal.py` | ~1,170 | ClusterEngine: tick→cluster conversion, volume formula, NPS, POC |
| `cluster_strategy.py` | ~3,500 | ClusterAnalyzer + StrategyBuilder: analysis types, condition evaluation |
| `Oraculo.py` | ~17,000 | Main app: Tkinter UI, real-time engine loop, strategy simulator, MT5 orders, all monkey-patches |
| `Morpheus.py` | ~4,200 | Backtester: CSV/MT5 processing, auto-adjust simulation, walk-forward |
| `order_executor.py` | ~360 | MT5 order execution: 2-stage send (DEAL then SLTP), BE/trailing thread |

### Data Files

| File | Format | Purpose |
|------|--------|---------|
| `strategies.json` | JSON array | Strategy definitions (conditions, entry, TP/SL, sounds, BE/trailing) |
| `visual_settings.json` | JSON object | UI settings, colors, presets, auto-adjust params, speed protection |
| `entry_log.jsonl` | JSON Lines | Persistent trade log (append-only open, rewrite on close) |

## Agent Rules System

The `.claude/rules/` directory contains 25+ agent documents that define invariants and behavior for specific features. **Always consult the relevant agent before modifying a feature.** Key agents:

- **`agente-master.md`** — Supreme rule: never break working features. Lists all protected features and their agents.
- **`integridade-clusters.md`** — Protects ClusterEngine internals (volume formula, NPS, closing logic, dedup).
- **`protecao-ordens.md`** — 4-barrier order protection system. Never weaken these barriers.
- **`transicao-historico-realtime.md`** — Never reset `_prev_price_cfd`/`_prev_ask_cfd`/`_prev_bid_cfd` at hist→RT transition.

## Critical Invariants

### ClusterEngine (`super_terminal.py`) is PROTECTED
Changes to `feed()`, `add_tick()`, `_finalize_cluster()` require explicit user approval. The volume formula ("faculdade") was validated against YuClusters at ~99.7% accuracy:
```python
# Volume formula (CFD): trunc, not round
d_ask = ask - prev_ask
d_bid = prev_bid - bid
va = int(d_ask / tick_size)
vb = int(d_bid / tick_size)
volume = max(1, max(abs(va), abs(vb)))
```

### POC recalculation
POC is always recalculated by looping ALL levels in `_finalize_cluster`. Never use incremental `imax`.

### Hist→RT transition
Never reset `_prev_price_cfd`, `_prev_ask_cfd`, `_prev_bid_cfd`. Only `_frac_remainder` may be reset.

### Tick dedup
Key is `(time_msc, bid, ask, last, flags)`. Never use `time_msc` alone (103+ ticks can share the same ms).

### Strategy evaluation parity
`_eval_condition`, `_calc_entry_price`, `_calc_tp_sl` must be identical between Oraculo.py and Morpheus.py. Any change to one must be replicated in the other.

### Order protection (4 barriers)
1. `_is_orders_blocked()` — rebuilding / cooldown / loading / open order
2. `_has_any_open_order()` — checks virtual orders + MT5 positions (magic=1100)
3. Pre-send flags — `_sim_real_mode`, `_speed_protect_paused`, `_rebuilding`
4. Fresh `mt5.positions_get()` immediately before `send_order()` — last line of defense

### `_rebuilding` flag must be set synchronously
Never via `root.after()`. Must be in the same call that decides to adjust.

### Widget variable protection
When creating widgets in hidden/dummy frames, never redefine `self.xxx` variables that belong to visible widgets. Use local names (`_h_xxx`). See `agente-master.md` for the full list of variables that have caused bugs.

## Monkey-Patches in Oraculo.py

Oraculo.py extends cluster_strategy.py via monkey-patches (not subclassing):
- `_EXTRA_COND_TYPES`: OR-combined conditions (EC ou PC, AC ou RC, etc.) and "Nivel Grande" conditions (12 types)
- `_EXTRA_ORDER_COND_BUY/SELL`: Swing-based TP blockers
- `_patched_rebuild_conditions_ui`: Injects Min% and POC ref fields
- `_patched_update_cond_min_pct`: Handles X/Y threshold syntax for OR conditions
- `_rebuild_exsai()`: Overrides EX.SAI Topo/Fundo detection from ClusterAnalyzer
- `_filter_ec_ev_to_progression()`: Promotes EC→PC, EV→PV, AC→RC, AV→RV when cluster is a 3-cluster pivot

## Key Patterns

### Analysis types and their detection
- **EC/AC** (Excesso/Ausencia Compra): 2 consecutive BUY clusters, volume comparison
- **EV/AV** (Excesso/Ausencia Venda): 2 consecutive SELL clusters, volume comparison
- **PC/RC/PV/RV** (Progressao/Regressao): 3 consecutive same-direction clusters, middle is peak/valley
- **EX.SAI Topo/Fundo**: 4-cluster exhaustion pattern (e.g., buy→buy↑vol→sell→sell)
- **Swings**: 3-cluster pivots using CLOSE (not high/low). Active = not broken by subsequent close.
- **POC Crossing**: open≤POC[i-1] and close>POC[i-1] (UP), or reverse (DOWN)

### Danger zone invalidation
EC/EV/EX.SAI zones are invalidated by opposing clusters that overlap the zone with specific POC/close conditions. See `invalidacao-*.md` agents.

### Auto-adjust step/delta
Adjusts price_step and cluster_criterion based on cluster closing speed. Maintains fixed ratio (default_delta/default_step). Cooldown 60s, factor 0.5x–3.0x, never adjusts with open order. Backtester uses progressive processing (batches of 5000 ticks) to avoid cascading factor multiplication.

### Two-stage order execution
Stage 1: TRADE_ACTION_DEAL without SL/TP (~1ms). Stage 2: TRADE_ACTION_SLTP on real open price. Prevents error 10016 and calculates SL/TP on actual fill price.

## MT5 API Thread-Safety (BUG RECORRENTE)

A API Python do MetaTrader5 (`mt5.*`) **NÃO é thread-safe**. Chamar funções MT5 de múltiplas threads simultaneamente corrompe respostas, causando ticks errados/vazios que quebram o forming cluster (volumes incorretos, desenho bugado, flickering).

### Regra absoluta
**NUNCA chamar `mt5.*` no main thread (Tkinter) enquanto a engine thread estiver rodando.** A engine thread já faz `mt5.copy_ticks_from()` e `mt5.symbol_info_tick()` a cada ciclo (~100-250ms).

### O que já causou este bug (histórico):
1. `_auto_update_delta_ideal()` chamava `mt5.copy_rates_from()` dentro de `_update_ui` (main thread) — conflitava com `mt5.copy_ticks_from()` na engine thread
2. `_on_atz_click()` chamava `mt5.copy_rates_from()` direto no main thread
3. `_fetch_gamma_for_symbol()` escrevia `self._gamma_levels` de thread daemon enquanto `_draw` iterava sobre ela
4. Combo MT5 (`_mt5_var.set()`) disparava `<<ComboboxSelected>>` programaticamente → `_on_mt5_server_change()` reiniciava a engine inteira, zerando forming e clusters

### Padrão correto para novas features que precisam de dados MT5:
```python
def _minha_feature(self):
    sym = self._symbol  # captura antes
    def _worker():
        dados = mt5.copy_rates_from(sym, ...)  # MT5 em thread separada
        def _apply():
            self._resultado = dados  # escrita no main thread
            # ... atualiza UI ...
        self.root.after(0, _apply)  # agenda no main thread
    threading.Thread(target=_worker, daemon=True).start()
```

### Para dados compartilhados entre threads (listas/dicts usados no `_draw`):
- Sempre fazer snapshot local antes de iterar: `snap = list(self._dados)`
- Ou escrever via `root.after(0, ...)` para garantir escrita no main thread

### Tkinter ComboboxSelected — cuidado com .set() programático
`ttk.Combobox` dispara `<<ComboboxSelected>>` quando `.set()` é chamado programaticamente, mesmo de outra thread via `root.after()`. Isso pode disparar handlers que reiniciam a engine. Usar flag guard:
```python
self._updating_combo = True
self._var.set(value)
self._updating_combo = False
# No handler:
if self._updating_combo: return
```

## Reproduction Status vs YuClusters

- **100% match**: Count, OHLC, trade counts per level, number of levels
- **~99.7% match**: ASK/BID volumes, delta (trunc vs round ambiguity in CopyTicks data)
- **~0.3% drift accumulates**: after ~30-50 clusters causes 1-cluster offset
- 14+ volume formulas tested; reference value falls between round and trunc results — mathematically impossible to reproduce exactly with CopyTicks data

## MQL5 Files

- `Boleta_Faculdade_Trader.mq5`: Manual trading EA with cluster engine, BK/TF/OP automations, async orders
- `ClusterTerminal.mq5` / `.ex5`: EA that runs same cluster logic inside MT5
- `EXPERIMENTAL.mq5`: R&D version
