# Agente: Excesso que sai no FUNDO

> Toda alteracao no codigo de excesso de fundo DEVE respeitar estas regras.
> Arquivo (regra atual): Oraculo.py → _rebuild_exsai()
> Sobrescreve o resultado do cluster_strategy.py → ClusterAnalyzer._find_excess()

## Numeracao de clusters (relativa ao cluster i = ultimo do padrao)

- i     = cluster 0 (segunda compra, confirmacao)
- i-1   = cluster 1 (primeira compra)
- i-2   = cluster 2 (vale de venda, volume maior que i-3)
- i-3   = cluster 3 (venda anterior ao vale)

## O que e EX.SAI Fundo

Padrao de 4 clusters consecutivos fechados que confirma exaustao vendedora:
venda -> venda com volume crescente (vale) -> compra -> compra.

A segunda compra confirma a reversao. Ate ela fechar, nao e EX.SAI.

## Condicoes (TODAS obrigatorias, todos fechados)

1. **Cluster i-3**: delta < 0 (VENDA)
2. **Cluster i-2**: delta < 0 (VENDA) E volume > volume do cluster i-3
3. **Cluster i-1**: delta > 0 (COMPRA)
4. **Cluster i**: delta > 0 (COMPRA)
5. **Forming NUNCA entra na conta** - so clusters fechados (self.clusters)

## Volume total

Volume total = ask_vol + bid_vol (soma dos dois lados)

## Index armazenado

O index guardado em `analyzer.excess_bottom` e o do cluster i (ultimo/confirmacao).
O vale esta em ex_idx - 2. Primeira compra em ex_idx - 1. Venda anterior em ex_idx - 3.

## Marcacao visual

- Texto "EX.FUNDO" cor #00cc66 (verde) abaixo do cluster do VALE (ex_idx - 2)
- Linha tracejada horizontal do vale ate o cluster de confirmacao (ex_idx)
- Altura Y: low do vale

## Zona de perigo (order_conditions)

Para bloqueio de TP em estrategias de BUY:
- z_low = min(low do vale, low da compra1, low da compra2)
- z_high = max(high do vale, high da compra1, high da compra2)
- Invalidada por cluster de VENDA posterior que sobrepoe a zona e
  (poc < vale.poc OU close < vale.close)

## Matching em condicoes de estrategia

Cluster_num em condicao "EX.SAI Fundo" faz match ESTRITO apenas no VALE (ex_idx - 2),
que e onde o visual "EX.FUNDO" aparece no chart.

target == ex_idx - 2

Os outros clusters do padrao (i-3, i-1, i) NAO sao matchaveis pela condicao.
Isso evita falsos positivos quando o cluster de confirmacao esta 2-4 clusters
antes do ponto avaliado e coincide por acaso com uma estrategia de fundo.

## O que NAO e EX.SAI Fundo

- Qualquer um dos 4 clusters ter direcao errada
- Volume do vale (i-2) MENOR ou IGUAL ao cluster i-3
- Apenas 1 compra apos o vale (i-1 compra mas i ainda nao fechou)
- Sequencia interrompida (ex: venda, compra, venda, compra)

## Exemplo

```
Cluster i-3: VENDA  (delta -1500, vol=8000)   <- tendencia
Cluster i-2: VENDA  (delta -1800, vol=12000)  <- VALE (vol > 8000)
Cluster i-1: COMPRA (delta +1200)              <- primeira reversao
Cluster i:   COMPRA (delta +900)               <- confirmacao
-> EXCESSO QUE SAI NO FUNDO confirmado em cluster i
```
