# Custo por ciclo de _draw()

Chamado a cada ~100ms quando algo muda.

## Elementos base do grafico

| Indicador | Custo por draw | O que faz | Elementos canvas |
|-----------|---------------|-----------|-----------------|
| **Clusters (base)** | ~5-15ms | Contorno, fundo, wick de cada cluster visivel | ~3 por cluster x 60 = ~180 |
| **Niveis (footprint)** | ~10-30ms | Barras + numeros por nivel | ~10-15 por cluster x 60 = ~600-900 |
| **Delta bars** | ~1ms | 1 retangulo + 1 texto por cluster | ~120 |
| **Volume bars** | ~1ms | 2 retangulos + 1 texto por cluster | ~180 |
| **Time bar** | ~0.5ms | Texto hora a cada N clusters | ~20 |
| **Grid de preco** | ~0.5ms | Linhas horizontais + labels | ~15-30 |
| **Crosshair** | ~0.01ms | 2 linhas + 1 label | 3 |
| **Ordens virtuais** | ~0.5ms | 3 linhas + textos por ordem | ~10 |
| **Posicoes reais** | ~0.5ms | 3 linhas + textos por posicao | ~10 |
| **Linha de preco** | ~0.1ms | 1 linha roxa + label | 2 |
| **Day IDs** | ~0.5ms | Numeros abaixo do volume | ~60 |

## Indicadores (menu Ind)

| Indicador | Toggle | Custo |
|-----------|--------|-------|
| Exc/Aus Compra (EC/AC) | checkbox | ~1ms |
| Exc/Aus Venda (EV/AV) | checkbox | ~1ms |
| Prog/Reg (PC/PV/RC/RV) | checkbox | ~0.5ms |
| EX.SAI Topo | checkbox | ~0.5ms |
| EX.SAI Fundo | checkbox | ~0.5ms |
| Swings (setinhas) | checkbox | ~1-2ms |
| Swings (linhas) | checkbox | ~2ms |
| Ult. Topo | checkbox | ~0.1ms |
| Ult. Fundo | checkbox | ~0.1ms |
| POC Cross | checkbox | ~0.5ms |
| Imbalance | checkbox | ~2-5ms |
| Ratio | checkbox | ~0.5ms |

## Resumo

- **O mais pesado**: os niveis (footprint) dominam — sao ~900 `create_text` + `create_rectangle` por draw. Cada `create_text` no Tkinter Canvas custa ~0.02ms, entao 900 = ~18ms.
- **Total tipico**: ~25-40ms por draw com tudo ligado. Com poll de 100ms, sobram ~60ms livres — sem problema.
- **Se ficar lento**: desligar numeros nos niveis (zoom out onde nao cabem) e o que mais alivia. O codigo ja faz isso automaticamente quando `bar_w < threshold`.
- **Todos indicadores ligados**: ~10ms extra por draw. Nenhum e pesado individualmente. O Imbalance e o mais caro porque faz comparacao diagonal nivel-a-nivel, mas ainda assim sao ~5ms no pior caso.
- Pode deixar tudo ligado sem preocupacao — o total com todos os indicadores fica em ~35-50ms por draw, dentro do orcamento de 100ms do poll.
