# Agente: Invalidacao do Excesso de Venda (EV)

> Toda alteracao nesta logica DEVE respeitar estas regras.

## O que e

EV = dois clusters de venda consecutivos onde o atual tem volume MAIOR que o anterior.
Ele NAO dura para sempre nas regras de CONDICAO PARA ABRIR A ORDEM.

## Zona do EV

- LOW = low do cluster EV
- HIGH = high do cluster EV

## Quando e invalidado

Quando um cluster de COMPRA (delta > 0) POSTERIOR fecha com sua regiao
sobrepondo a zona do EV:
- cluster_compra.high >= EV.low E cluster_compra.low <= EV.high

## Apos invalidado

- NAO bloqueia mais o TP nas regras de CONDICAO PARA ABRIR BUY
- No grafico, a sigla "EV" continua aparecendo normalmente

## Exemplo

```
Cluster 10: EV (excesso de venda), high=4355, low=4352

Cluster 15: COMPRA, high=4354, low=4351
→ 4354 >= 4352 E 4351 <= 4355 → SOBREPOE
→ EV do cluster 10 INVALIDADO para regras de abertura
```
