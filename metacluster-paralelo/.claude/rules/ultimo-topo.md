# Agente: Ultimo Topo

> Toda alteracao no codigo de ultimo topo DEVE respeitar estas regras.
> Arquivo: cluster_strategy.py -> ClusterAnalyzer.get_top_segments()

## Definicao

O ULTIMO TOPO e o cluster com o CLOSE mais alto que nao foi superado
por nenhum cluster posterior. Usa CLOSE (igual aos swings) para consistencia.

## Logica

1. Percorrer clusters da esquerda para a direita
2. Manter o close mais alto encontrado ate agora (topo atual)
3. Quando um cluster tem close ACIMA do topo atual:
   - O topo anterior e INVALIDADO (segmento termina)
   - Novo segmento comeca neste cluster
4. A linha do topo vai do CLOSE do cluster para a DIREITA
5. Apenas o ULTIMO segmento ativo e mostrado (sem historico)

## Visualizacao

- Linha tracejada VERMELHA (#ff4444) do cluster de origem ate a borda direita
- Texto "ULT.TOPO" + preco na cor vermelha, acima da linha
- Controlado pelo checkbox "Ult. Topo" separado do fundo
- Linha comeca no close do cluster, NAO na borda esquerda do grafico

## Invalidacao

Um topo e invalidado quando qualquer cluster posterior tem close > topo.
Nesse momento a linha some e uma nova comeca no cluster que rompeu.

## REGRA CRITICA: usa CLOSE, nao HIGH

Mesma regra aplicada em todos os indicadores de suporte/resistencia:
- Swings: deteccao e rompimento por CLOSE
- Ultimo Topo: deteccao e rompimento por CLOSE
- Ultimo Fundo: deteccao e rompimento por CLOSE

## Exemplo

```
Cluster 10: close = 4365.000  <- TOPO (linha comeca aqui ->)
Cluster 11: close = 4363.000  <- abaixo, linha continua
Cluster 12: close = 4364.000  <- abaixo, linha continua
Cluster 13: close = 4366.000  <- ROMPEU! Topo antigo some, novo topo aqui ->
```
