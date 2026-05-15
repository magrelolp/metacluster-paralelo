# Agente: POC (Point of Control)

> Arquivo: super_terminal.py → ClusterEngine._finalize_cluster()

## Definicao

POC = nivel de preco com MAIOR VOLUME TOTAL (ask + bid) dentro de um cluster.
Cada cluster tem exatamente 1 POC.

## Calculo

SEMPRE recalculada por completo (nao incremental) no _finalize_cluster e _make_forming:

```python
poc_idx = 0
max_vol = 0
for i in range(cluster.size):
    total = volumes[i].ask + volumes[i].bid
    if total > max_vol:
        max_vol = total
        poc_idx = i

poc_price = cluster.low + poc_idx * price_step
```

IMPORTANTE: NAO usar o campo imax incremental do AddTick para POC final.
O imax incremental pode falhar em casos onde volumes mudam de lado
(ex: nivel que era max perde posicao para outro). Sempre recalcular
percorrendo TODOS os niveis.

## Cor do nivel da POC

A POC herda a cor do nivel (azul se ask>bid, rosa se bid>ask).
O contorno da POC e mais forte:
- POC compra: contorno azul forte (poc_outline_buy)
- POC venda: contorno vermelho forte (poc_outline_sell)

## IMPORTANTE

- Um nivel ROSA (venda iniciou) pode ser POC se teve o maior volume total
- Dentro de um nivel rosa existem COMPRAS e VENDAS (negociacoes dos dois lados)
- A cor rosa significa apenas que BID > ASK naquele nivel (mais vendas que compras)
- A POC e determinada pelo TOTAL (ask+bid), nao pela direcao

## Visualizacao

- Contorno forte (2px) ao redor do nivel da POC
- Cor do contorno: azul se ask>bid no nivel, vermelho se bid>ask
- Sem linha amarela separada (removida)
