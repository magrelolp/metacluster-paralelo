# Regras: Cruzamento de POC (Point of Control)

> Toda alteracao no codigo de POC crossing DEVE respeitar estas regras.
> Arquivo: cluster_strategy.py → ClusterAnalyzer._find_poc_crossings()

## Definicao

**POC (Point of Control)** = nivel de preco com maior volume total (ASK+BID) dentro de um cluster.
Cada cluster tem exatamente 1 POC.

## Logica de Cruzamento

O cruzamento de POC compara o cluster ATUAL com o POC do cluster ANTERIOR.

### Regras:

1. **Referencia**: Sempre usar o POC do cluster `i-1` (anterior)
2. **Cruzamento UP**: `open[i] <= POC[i-1]` E `close[i] > POC[i-1]`
   - Preco abriu no ou abaixo do POC anterior e FECHOU acima dele
3. **Cruzamento DOWN**: `open[i] >= POC[i-1]` E `close[i] < POC[i-1]`
   - Preco abriu no ou acima do POC anterior e FECHOU abaixo dele
4. **Sem cruzamento**: Se abriu e fechou do mesmo lado do POC anterior
5. **Primeiro cluster (i=0)**: NAO tem cruzamento (nao existe cluster anterior)

### Dados de saida por cruzamento:
- `cluster_idx`: indice do cluster que cruzou
- `direction`: 'UP' ou 'DOWN'
- `poc_price`: valor do POC que foi cruzado (do cluster anterior)

## Restricoes

- NAO usar high/low para detectar cruzamento - apenas open/close
- NAO comparar com POC do proprio cluster (sempre do anterior)
- NAO comparar com POCs de clusters distantes (apenas i-1)
- O cruzamento e BINARIO: cruzou ou nao. Nao existe "quase cruzou"

## Visualizacao na UI

- Cruzamento UP: circulo azul cyan (#00ccff) na posicao Y do POC
- Cruzamento DOWN: circulo rosa (#ff66cc) na posicao Y do POC
- Controlado pelo checkbox "POC Cross" na barra de filtros

## Exemplo concreto

```
Cluster #5: POC = 4360.630
Cluster #6: Open = 4359.985, Close = 4361.490
→ Open (4359.985) <= POC (4360.630) E Close (4361.490) > POC
→ CRUZAMENTO UP no cluster #6, poc_price = 4360.630
```

## Futuro (NAO implementado ainda)

- Cruzamento de POC com high/low (toque sem fechar do outro lado)
- Cruzamento com POC de N clusters atras (nao apenas i-1)
- Peso/importancia do cruzamento baseado no volume do POC cruzado
- Sequencia de cruzamentos como sinal de operacao
