# Agente: Engine CFD (ClusterEngine)

> Arquivo: super_terminal.py → ClusterEngine

## Fluxo de processamento

1. Ticks carregados via CopyTicks (MT5)
2. Primeiro tick: salva prev_price, inclui com vol=0 (incl1st)
3. Para cada tick: calcula diff usando Hash prev bit 3
4. Se diff != 0: AddTick com volume=|diff|, deal=sign(diff)
5. AddTick: NPS normaliza preco, verifica criterio, acumula volumes

## Tipos de cluster

8 tipos suportados: TIMESLOT, DELTA, VOLUMES, PRICE, COUNT, DEAL, REVERSAL, OPEN.
Padrao: DELTA com criterio 1500.

## NPS (Normalize Price Step)

```python
price_pts = round(price / tick_size)
step_pts = round(price_step / tick_size)
idx = (price_pts + step_pts // 2) // step_pts
nps = idx * price_step
```

Aritmetica inteira para evitar erros de float em 0.5.

## Fechamento do cluster

DELTA: quando |delta| >= criterio (1500).
Delta = sum_ask - sum_bid.
Cluster fecha ANTES de adicionar o tick que triggerou.
O tick que triggerou vai para o NOVO cluster.

## Dados exportados por cluster

t_open, t_close, side, ask_total, bid_total, delta, open, high, low, close,
poc, count, levels, level_data (ask/bid por nivel).
