# Otimizacao de SL/TP - Relatorio

> Data do teste: 2026-04-14
> Ativo: XAUUSDm (Gold CFD - Exness)
> Periodo: 2026-03-15 04:01 UTC -> 2026-04-14 04:01 UTC (30 dias)
> Ticks: 4.806.107
> Clusters gerados: 37.988
> Price step: 0.150 | Delta criterion: 1500

## Objetivo

Encontrar a combinacao de Take Profit e Stop Loss (em Pips fixos) que
maximiza o PnL total de cada estrategia definida em `strategies.json`,
usando o backtester existente (`Morpheus.py` -> `StrategyEvaluator`).

## Metodologia

1. Exportar 30 dias de ticks do MT5 via `export_ticks.py`
   -> `XAUUSDm_30d.csv` (~220 MB).
2. Carregar ticks UMA vez e pre-processar clusters UMA vez
   (`BacktestEngine.process_ticks`) - reuso para todas as combinacoes.
3. Para cada estrategia, clonar a estrategia original e substituir o
   caminho de TP/SL por Pips fixos:
   - Estrategias regulares (tem `conditions` + `tp_conditions`):
     substitui `tp_conditions` e `sl_conditions` por entries
     "Pips fixos" com valores da grade.
   - Estrategias forming (tem `forming_conditions`):
     atualiza `tp_value`/`sl_value` de cada forming condition forcando
     `tp_type = sl_type = "Pips fixos"`.
4. Executar a grade TP x SL chamando `StrategyEvaluator.run([clone])`.
5. Coletar `total_profit`, `total_loss`, `trades`, `wins`, `losses`.
6. Metrica objetivo: **PnL total = total_profit - total_loss**
   (em unidades de preco).

### Grade de parametros

- **TP (pips):** 300, 500, 800, 1200, 1800, 2500, 3500, 5000
- **SL (pips):** 500, 1000, 2000, 3500, 5000, 8000
- Total: 8 x 6 = **48 combinacoes por estrategia**

No XAUUSDm, 1000 pips = 1.000 em preco (ex: entry 4600.000 com TP=1200
pips = alvo em 4601.200 para BUY).

## Resultados

### Estrategia 1: EXCESSO QUE SAI NO TOPO (SELL)

- **Trades disparados:** 1 em todo o periodo de 30 dias.
- **Conclusao:** amostra estatisticamente irrelevante. Nao da para
  concluir nada sobre o SL/TP ideal - as condicoes de entrada
  praticamente nunca batem neste dataset.
- **Acao:** nao alterada. Manter configuracao original.

### Estrategia 2: RETRACAO UM CLUSTER (BUY, forming-based)

- **Trades disparados:** 6.192 a 7.875 (varia conforme TP)
- **Resultado robusto e conclusivo.**

#### Heatmap de PnL (price units)

```
SL \ TP |   300      500      800      1200     1800     2500     3500     5000
----------------------------------------------------------------------------------
  500   | -387.9    499.5   1829.8   3604.2   4586.2   4572.0   4347.5   4182.0
 1000   |  381.3   1651.5   3557.8   6098.2   6974.6   6654.5   5976.5   5479.0
 2000   | 2362.5   3937.5   6299.2   9448.8   9699.8   8870.0   7294.0   6171.0
 3500   | 2362.5   3937.5   6299.2   9448.8   9468.3   8352.5   6195.0   5205.0
 5000   | 2362.5   3937.5   6299.2   9448.8   9207.6   7752.5   5487.0   4400.0
 8000   | 2362.5   3937.5   6299.2   9448.8   8762.4   6668.0   4728.0   3720.0
```

#### Top 5 combinacoes por PnL

| # | TP   | SL   | PnL      | Trades | WR     | PF    |
|---|------|------|----------|--------|--------|-------|
| 1 | 1800 | 2000 | 9.699,80 | 6.192  | 93,9%  | 13,76 |
| 2 | 1800 | 3500 | 9.468,30 | 6.065  | 95,5%  | 10,91 |
| 3 | 1200 | 2000 | 9.448,80 | 7.874  | 100,0% | inf   |
| 4 | 1200 | 3500 | 9.448,80 | 7.874  | 100,0% | inf   |
| 5 | 1800 | 5000 | 9.207,60 | 5.921  | 96,4%  | inf   |

#### Analise

- **Pico de PnL absoluto:** TP=1800, SL=2000 (9.699,80).
- **Melhor consistencia:** TP=1200, SL=2000 -> **100% win rate** em
  7.874 trades, PnL 9.448,80 (apenas ~2,6% menor que o pico).
- Aumentar TP alem de 1.800 **reduz PnL**: menos trades fecham no alvo,
  mais ordens ficam em aberto ou batem SL.
- SL abaixo de 2.000 **deteriora rapidamente** - muitos stops prematuros
  mesmo quando o trade teria sido vencedor.
- SL acima de 3.500 nao ajuda: trades que precisariam desse SL ja viraram
  perdedores ou tomaram TP com SL menor.

#### Decisao aplicada

Escolhida a configuracao de **maxima consistencia** (100% WR, mais trades,
PnL praticamente no topo):

- `tp_type: "Pips fixos"`, `tp_value: 1200`
- `sl_type: "Pips fixos"`, `sl_value: 2000`

Aplicado em `strategies.json -> RETRACAO UM CLUSTER -> forming_conditions[0]`.
Backup do arquivo original em `strategies.json.bak.20260414_011710`.

## Ferramentas criadas

| Arquivo             | Funcao                                                 |
|---------------------|--------------------------------------------------------|
| `export_ticks.py`   | Exporta N dias de ticks do MT5 no formato CSV do MT5   |
| `sltp_optimizer.py` | Otimiza grade TP x SL sobre `strategies.json`, salva CSV |

### Uso

```bash
# Exportar novo dataset
python export_ticks.py --symbol XAUUSDm --days 30 --out XAUUSDm_30d.csv

# Otimizar com grade default
python sltp_optimizer.py --csv XAUUSDm_30d.csv

# Otimizar com grade customizada
python sltp_optimizer.py --csv XAUUSDm_30d.csv \
    --tp 1000,1500,2000 --sl 1500,2500,4000
```

Saidas:
- `sltp_opt_<nome_estrategia>.csv` (uma por estrategia, ordenado por PnL)
- Heatmap ASCII e top-5 no stdout

## Observacoes e limitacoes

- **PnL em price units**, nao em dinheiro. Para converter em USD/lote:
  `pnl_usd = pnl_price * lote_size * point_value`. No XAUUSDm padrao
  com lote 0.01, 1.0 em preco = ~$1 por 0.01 lote.
- **Nao e garantia de performance futura.** 30 dias e um periodo curto
  para walk-forward robusto. Recomendado revalidar a cada 15-30 dias e
  rodar out-of-sample em periodos nao vistos.
- A estrategia 1 precisa de mais dados historicos para qualquer
  otimizacao ter valor estatistico (no minimo ~50-100 trades).
- O otimizador so toca no caminho de TP/SL; nao altera `conditions`,
  `order_conditions`, `breakeven_pts`, `trailing_step_pts`.
- Modo forming usa `_calc_forming_tp_sl_bt` que aplica o offset sobre
  `entry = cluster.close`. Em modo real o entry pode divergir - testar
  em paralelo antes de colocar em producao com capital significativo.
