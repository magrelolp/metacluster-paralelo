# Agente: Invalidacao do Excesso de Compra (EC)

> Toda alteracao nesta logica DEVE respeitar estas regras.

## O que e

EC = dois clusters de compra consecutivos onde o atual tem volume MAIOR que o anterior.
Ele NAO dura para sempre nas regras de CONDICAO PARA ABRIR A ORDEM.

## Zona do EC

- LOW = low do cluster EC
- HIGH = high do cluster EC

## Quando e invalidado

Quando um cluster de VENDA (delta < 0) POSTERIOR fecha com sua regiao
sobrepondo a zona do EC:
- cluster_venda.high >= EC.low E cluster_venda.low <= EC.high

## Apos invalidado

- NAO bloqueia mais o TP nas regras de CONDICAO PARA ABRIR SELL
- No grafico, a sigla "EC" continua aparecendo normalmente

## Exemplo

```
Cluster 10: EC (excesso de compra), high=4365, low=4362

Cluster 15: VENDA, high=4366, low=4363
→ 4366 >= 4362 E 4363 <= 4365 → SOBREPOE
→ EC do cluster 10 INVALIDADO para regras de abertura
```
