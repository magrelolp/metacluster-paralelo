# Agente: Swings Ativos + Proximo Swing Bloqueador

> Arquivo: Oraculo.py -> _draw (swing rendering) + _get_danger_zone

## Visao geral

Sistema de detecao e visualizacao de "swings" (pivots de 3 clusters) com
filtro automatico para mostrar apenas os swings AINDA ATIVOS (nao rompidos).
Serve como suportes/resistencias dinamicos e como bloqueador de TP em
estrategias.

## O que e um swing

Pivot de 3 clusters consecutivos baseado no **CLOSE** (fechamento):

**Swing High**:
```python
if cluster[i].close > cluster[i-1].close and cluster[i].close > cluster[i+1].close:
    swing_high  # pico local
```

**Swing Low**:
```python
if cluster[i].close < cluster[i-1].close and cluster[i].close < cluster[i+1].close:
    swing_low   # vale local
```

Detectado pelo `ClusterAnalyzer._find_swings()` em `analyzer.swing_highs` e
`analyzer.swing_lows`, cada um como lista de `(idx, price)` onde price = close.

**REGRA CRITICA**: usa CLOSE, nao high/low. Mesma regra aplicada em:
- Swings (deteccao e rompimento)
- Ultimo Topo (deteccao e rompimento)
- Ultimo Fundo (deteccao e rompimento)

## Regra de "ativo"

Um swing so aparece visualmente se NENHUM cluster posterior o rompeu:

**Swing High ativo** = nenhum cluster[j > idx] tem `close > price_do_swing`
**Swing Low ativo** = nenhum cluster[j > idx] tem `close < price_do_swing`

Implementacao no draw:
```python
for idx, price in az.swing_highs:
    rompido = False
    for j in range(idx + 1, n_cl):
        if clusters_all[j]['close'] > price:
            rompido = True
            break
    if rompido:
        continue
    # desenha
```

**Performance**: O(n_swings * n_clusters) por draw. Para 30 swings x 500
clusters = 15k comparacoes. Early exit quando acha rompimento faz a maioria
terminar em 5-10 iteracoes. Custo real ~1ms por draw.

## Dois modos de visualizacao (toggle)

### Modo setinhas (default)
- Triangulos pequenos Unicode ▼ (swing high) e ▲ (swing low)
- Desenhados 12px acima/abaixo do preco do swing
- Fonte Arial 9, cor vermelha/verde

### Modo linhas
- Linha tracejada do cluster do swing ate a borda direita do chart
- `dash=(6, 3)`, width 1px
- Vermelha para swing high, verde para swing low
- Estilo identico ao Ultimo Topo/Fundo

### Toggle
Controlado pelo atributo `self._swings_as_lines`:
- Checkbox "Swings c/Linhas" na barra de analise (ao lado de "Swings")
- Persistido em `visual_settings.json -> analysis -> swings_as_lines`
- Default: False (setinhas)

**Importante**: o checkbox "Swings" controla se os swings sao mostrados.
O "Swings c/Linhas" so muda o estilo quando "Swings" esta ligado.

## Proximo Swing como bloqueador de TP (order_conditions)

Dois tipos novos de `order_conditions` (bloqueio de TP) disponiveis para
ambos BUY e SELL:

- `Proximo Swing pra Cima` - procura o swing high ativo MAIS ALTO (<=cluster_idx)
- `Proximo Swing pra Baixo` - procura o swing low ativo MAIS BAIXO

### Logica em `_get_danger_zone`

Para `Proximo Swing pra Cima`:
1. Itera `analyzer.swing_highs`
2. Ignora swings com `s_idx > cluster_idx` (futuros)
3. Verifica se esta ativo (nenhum cluster[j <= cluster_idx] tem close > price)
4. Se ativo, mantem o mais ALTO dos ativos
5. Zona retornada = OHLC do cluster onde o swing esta (`cl.low, cl.high`)

Para `Proximo Swing pra Baixo`: simetrico, busca o mais BAIXO ativo.

### Uso em estrategia

Ao criar estrategia com:
- `order_conditions: [{"type": "Proximo Swing pra Cima"}]`

A avaliacao bloqueia a ordem se o TP cair dentro do OHLC do cluster do
swing high ativo. Impede estrategia de BUY com TP "encostando" na proxima
resistencia ainda valida.

## Disponibilidade no StrategyBuilder

Via monkey-patch de `ORDER_OPEN_COND_BUY` e `ORDER_OPEN_COND_SELL`:
```python
_EXTRA_ORDER_COND_BUY = [
    "Proximo Swing pra Cima",
    "Proximo Swing pra Baixo",
]
_EXTRA_ORDER_COND_SELL = [
    "Proximo Swing pra Cima",
    "Proximo Swing pra Baixo",
]
```

Ambas aparecem nas duas direcoes (BUY e SELL) porque o bloqueio depende
do TP price, nao da direcao da ordem.

## Relacao com Ultimo Topo/Fundo

Ambos mostram "niveis ainda ativos" mas com diferencas:

| Aspecto | Swings ativos | Ultimo Topo/Fundo |
|---------|---------------|-------------------|
| Detecao | Pivot de 3 clusters por CLOSE | Cluster com CLOSE mais alto/baixo ate agora |
| Numero | Multiplos ativos ao mesmo tempo | Apenas 1 ativo |
| Requisito | Vizinhos `i-1` e `i+1` menores/maiores | So precisa ser o extremo |
| Granularidade | Pivots menores tambem aparecem | So o extremo absoluto |
| Rompimento | close posterior > price (high) ou < price (low) | close posterior rompeu |

Uso conjunto: **Ultimo Topo** mostra a resistencia MAIOR; **Swings** mostram
tambem pivots menores que o preco ainda nao ultrapassou.

Se ambos ligados, o Ultimo Topo geralmente coincide com o swing high mais
alto. A diferenca fica nos swings intermediarios que o Ultimo Topo nao mostra.

## Configuracao na UI

Barra de analise no topo do chart tem os checkboxes:
- `Swings` - liga/desliga (master)
- `Swings c/Linhas` - estilo quando ligado
- `Ult.Topo` - linha do ultimo topo
- `Ult.Fundo` - linha do ultimo fundo

## Persistencia

Em `visual_settings.json -> analysis`:
```json
{
  "swings": true,
  "swings_as_lines": false,
  ...
}
```

## Arquivos relacionados

- `Oraculo.py` -> `_draw` (bloco `if self._show_swings`)
- `Oraculo.py` -> `_get_danger_zone` (blocos Proximo Swing)
- `Oraculo.py` -> `_EXTRA_ORDER_COND_BUY/SELL` (monkey-patch)
- `cluster_strategy.py` -> `ClusterAnalyzer._find_swings` (usa close)
- `cluster_strategy.py` -> `ClusterAnalyzer.get_top_segments` (usa close)
- `cluster_strategy.py` -> `ClusterAnalyzer.get_bottom_segments` (usa close)
