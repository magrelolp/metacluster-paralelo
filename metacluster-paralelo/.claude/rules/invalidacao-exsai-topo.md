# Agente: Invalidacao do Excesso que Sai no Topo

> Toda alteracao nesta logica DEVE respeitar estas regras.

## O que e

O EX.SAI Topo e formado por 2 clusters: pico de compra + reversao de venda.
Ele NAO dura para sempre nas regras de CONDICAO PARA ABRIR A ORDEM.
Um cluster de VENDA nao surte efeito nesta logica - apenas COMPRA invalida.

## Zona do EX.SAI Topo

- LOW = min(low do cluster pico, low do cluster reversao)
- HIGH = max(high do cluster pico, high do cluster reversao)

## Quando e invalidado

Invalidado quando um cluster de COMPRA (delta > 0) POSTERIOR atende UMA das condicoes:

### Condicao A (sobreposicao + POC):
1. Cluster de COMPRA sobrepoe a zona dos 2 clusters do EX.SAI:
   - cluster_compra.high >= zona.low E cluster_compra.low <= zona.high
2. E sua POC cruza ACIMA da POC do cluster pico compra:
   - cluster_compra.poc > cluster_pico.poc

### Condicao B (fechamento acima + POC):
1. Cluster de COMPRA fecha ACIMA do fechamento do cluster pico compra:
   - cluster_compra.close > cluster_pico.close
2. E sua POC esta ACIMA da POC do cluster pico compra:
   - cluster_compra.poc > cluster_pico.poc

## Apos invalidado

- NAO bloqueia mais o TP nas regras de CONDICAO PARA ABRIR BUY
- No grafico, a sigla "EX.SAI" continua aparecendo normalmente

## Exemplo

```
Cluster 20: COMPRA (pico), high=4370, low=4366, close=4369, POC=4367  ← parte do EX.SAI
Cluster 21: VENDA (reversao), high=4368, low=4364  ← parte do EX.SAI
Zona: low=4364, high=4370

Condicao A:
Cluster 30: COMPRA, high=4369, low=4365, POC=4368
→ 4369 >= 4364 E 4365 <= 4370 → SOBREPOE
→ POC 4368 > POC pico 4367 → CRUZOU ACIMA
→ EX.SAI Topo INVALIDADO

Condicao B:
Cluster 35: COMPRA, close=4371, POC=4369
→ close 4371 > close pico 4369 → FECHOU ACIMA
→ POC 4369 > POC pico 4367 → POC ACIMA
→ EX.SAI Topo INVALIDADO
```
