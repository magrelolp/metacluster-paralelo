# Agente: Invalidacao do Excesso que Sai no Fundo

> Toda alteracao nesta logica DEVE respeitar estas regras.

## O que e

O EX.SAI Fundo e formado por 2 clusters: pico de venda + reversao de compra.
Ele NAO dura para sempre nas regras de CONDICAO PARA ABRIR A ORDEM.
Um cluster de COMPRA nao surte efeito nesta logica - apenas VENDA invalida.

## Zona do EX.SAI Fundo

- LOW = min(low do cluster pico, low do cluster reversao)
- HIGH = max(high do cluster pico, high do cluster reversao)

## Quando e invalidado

Invalidado quando um cluster de VENDA (delta < 0) POSTERIOR atende UMA das condicoes:

### Condicao A (sobreposicao + POC):
1. Cluster de VENDA sobrepoe a zona dos 2 clusters do EX.SAI:
   - cluster_venda.high >= zona.low E cluster_venda.low <= zona.high
2. E sua POC cruza ABAIXO da POC do cluster pico venda:
   - cluster_venda.poc < cluster_pico.poc

### Condicao B (fechamento abaixo + POC):
1. Cluster de VENDA fecha ABAIXO do fechamento do cluster pico venda:
   - cluster_venda.close < cluster_pico.close
2. E sua POC esta ABAIXO da POC do cluster pico venda:
   - cluster_venda.poc < cluster_pico.poc

## Apos invalidado

- NAO bloqueia mais o TP nas regras de CONDICAO PARA ABRIR SELL
- No grafico, a sigla "EX.SAI" continua aparecendo normalmente

## Exemplo

```
Cluster 20: VENDA (pico), high=4358, low=4354, close=4355, POC=4355  ← parte do EX.SAI
Cluster 21: COMPRA (reversao), high=4357, low=4353  ← parte do EX.SAI
Zona: low=4353, high=4358

Condicao A:
Cluster 30: VENDA, high=4356, low=4352, POC=4353
→ 4356 >= 4353 E 4352 <= 4358 → SOBREPOE
→ POC 4353 < POC pico 4355 → CRUZOU ABAIXO
→ EX.SAI Fundo INVALIDADO

Condicao B:
Cluster 35: VENDA, close=4353, POC=4354
→ close 4353 < close pico 4355 → FECHOU ABAIXO
→ POC 4354 < POC pico 4355 → POC ABAIXO
→ EX.SAI Fundo INVALIDADO
```
