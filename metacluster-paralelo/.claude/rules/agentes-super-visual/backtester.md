# Agente: Backtester Visual

> Arquivo: Morpheus.py
> Depende de: super_terminal.py (ClusterEngine), cluster_strategy.py (ClusterAnalyzer),
> Oraculo.py (adapt_clusters, modo offline)

## Visao geral

Sistema de backtesting que processa ticks historicos (CSV ou MT5 direto),
gera clusters, avalia estrategias e mostra resultados. 100% identico ao
Oraculo em termos de logica de clusters e avaliacao.

## Componentes

### BacktestEngine
- process_ticks: processamento fixo (step/delta constantes)
- process_ticks_auto_sd: processamento com auto-ajuste PROGRESSIVO
- Reutiliza ClusterEngine, ClusterAnalyzer, adapt_clusters

### StrategyEvaluator
- Avalia estrategias contra clusters processados
- _eval_condition: TODOS os tipos (EC/AC, EV/AV, PC/PV, OR, Nivel Grande, etc)
- _calc_entry_price, _calc_tp_sl: identicos ao visual
- _check_order_conditions: danger zones completas
- Walk-forward: TP/SL verificados em clusters subsequentes
- 1 ordem por vez + bloqueio de reentrada no mesmo C0

### BacktesterVisual (UI)
- Seletor CSV ou PUXAR DO MT5 (dia a dia)
- 3 modos: Fixo, Auto S/D, Multi
- 3 abas: Resumo, Por Dia, Ordens
- Barra de progresso real
- VER NO GRAFICO: abre visual offline com clusters pre-processados

## Auto S/D no backtester

### REGRA CRITICA: deve ser IDENTICO ao visual

Regras implementadas (mesmas do _maybe_auto_adjust):
1. Processamento PROGRESSIVO (batches de 5000 ticks)
2. Velocidade calculada dos clusters REAIS (nao dos originais)
3. Cooldown total 71s (60s regra + 8s rebuild simulado + 3s pos)
4. Fator limitado 0.5x-3.0x
5. Threshold 20% (0.8 < factor < 1.2)
6. Proporcao fixa step:delta (ratio dos defaults)
7. Step max 10.0, step min > 0
8. Bloqueio pos-ajuste: max(5, 11s/cluster_speed) clusters
9. Cada cluster registra _step e _delta ativos

### Por que progressivo

Se calcular ajustes sobre clusters ORIGINAIS e reprocessar depois,
o fator se multiplica em cascata (0.15 -> 0.45 -> 1.3 -> 3.9 -> 35.7).
Processamento progressivo: cada batch usa os params do batch anterior.
A velocidade reflete o step/delta ATUAL.

### Historico de bugs

- OverflowError float infinity: vel=0 -> factor=inf -> new_step=inf
  Fix: guard vel<=0 ou vel>10000
- Escalada infinita: ajustes sobre clusters originais multiplicavam
  Fix: processamento progressivo por batches
- Barra de progresso travada: ev.run sem callback no modo auto
  Fix: adicionado _auto_eval_progress

## VER NO GRAFICO

### REGRA: usar clusters PRE-PROCESSADOS, nao ticks

Se salvar ticks e regenerar clusters no visual offline, os clusters
ficam DIFERENTES (margem de ticks, primeiro tick diferente, etc).
Ordens aparecem no cluster errado.

Solucao: backtester salva clusters como JSON. Visual carrega DIRETO
sem reprocessar. Indices das ordens sao relativos ao trecho.

### Fluxo
1. Backtester: salva clusters[idx_from:idx_to] como JSON
2. Backtester: salva ordens com opened_idx ajustado (- idx_from)
3. Visual: recebe --clusters arquivo.json --orders arquivo.json
4. Visual: _run_engine_from_clusters carrega direto
5. Visual: ordens desenhadas nos clusters corretos

## StrategyBuilder

O backtester usa o MESMO StrategyBuilder do visual com TODOS os
monkey-patches: BE/Trailing, Sons, Close Conditions, N niveis.
strategies.json compartilhado (ou por slot se --slot).

## Arquivos relacionados

- Morpheus.py (principal)
- super_terminal.py -> ClusterEngine
- cluster_strategy.py -> ClusterAnalyzer, StrategyBuilder
- Oraculo.py -> adapt_clusters, modo offline
