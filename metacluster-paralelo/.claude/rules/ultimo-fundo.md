# Agente: Ultimo Fundo

> Toda alteracao no codigo de ultimo fundo DEVE respeitar estas regras.
> Arquivo: cluster_strategy.py -> ClusterAnalyzer.get_bottom_segments()

## Definicao

O ULTIMO FUNDO e o cluster com o CLOSE mais baixo que nao foi superado
por nenhum cluster posterior. Usa CLOSE (igual aos swings) para consistencia.

## Logica

1. Percorrer clusters da esquerda para a direita
2. Manter o close mais baixo encontrado ate agora (fundo atual)
3. Quando um cluster tem close ABAIXO do fundo atual:
   - O fundo anterior e INVALIDADO (segmento termina)
   - Novo segmento comeca neste cluster
4. A linha do fundo vai do CLOSE do cluster para a DIREITA
5. Apenas o ULTIMO segmento ativo e mostrado (sem historico)

## Visualizacao

- Linha tracejada VERDE (#44ff44) do cluster de origem ate a borda direita
- Texto "ULT.FUNDO" + preco na cor verde, abaixo da linha
- Controlado pelo checkbox "Ult. Fundo" separado do topo
- Linha comeca no close do cluster, NAO na borda esquerda do grafico

## Invalidacao

Um fundo e invalidado quando qualquer cluster posterior tem close < fundo.
Nesse momento a linha some e uma nova comeca no cluster que rompeu.

## REGRA CRITICA: usa CLOSE, nao LOW

Mesma regra aplicada em todos os indicadores de suporte/resistencia:
- Swings: deteccao e rompimento por CLOSE
- Ultimo Topo: deteccao e rompimento por CLOSE
- Ultimo Fundo: deteccao e rompimento por CLOSE

## Exemplo

```
Cluster 10: close = 4355.000  <- FUNDO (linha comeca aqui ->)
Cluster 11: close = 4356.000  <- acima, linha continua
Cluster 12: close = 4357.000  <- acima, linha continua
Cluster 13: close = 4354.000  <- ROMPEU! Fundo antigo some, novo fundo aqui ->
```
