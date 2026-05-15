# Agente: Progressao/Regressao INTRA-cluster (PCI/RCI/PVI/RVI)

> Arquivos:
> - cluster_strategy.py -> ClusterAnalyzer.find_intra_cluster_prog_reg()
> - Oraculo.py -> draw block "Prog/Reg INTRA-cluster"
> - State: `_show_intra_prog_reg`, `_intra_prog_as_lines`
> - Persistencia: `visual_settings.json` -> `analysis.intra_prog_reg`,
>   `analysis.intra_prog_as_lines`

## Visao geral

Espelho intra-cluster do PC/RC/PV/RV. Em vez de detectar progressoes
em sequencias de 3 CLUSTERS, detecta em sequencias de 3 NIVEIS dentro
de UM cluster.

| Tipo | Significado | Cor da linha |
|------|-------------|--------------|
| PCI  | Progressao Compra Intra: 3 niveis BUY consecutivos, meio com volume MAIOR que vizinhos | Cinza `#aaaaaa` |
| RCI  | Regressao Compra Intra: 3 niveis BUY consecutivos, meio com volume MENOR | Azul claro `#88ccff` |
| PVI  | Progressao Venda Intra: 3 niveis SELL consecutivos, meio com volume MAIOR | Rosa `#ff66cc` |
| RVI  | Regressao Venda Intra: 3 niveis SELL consecutivos, meio com volume MENOR | Laranja `#ff8800` |

## Regras de deteccao

Para cada trio de niveis CONSECUTIVOS por preco:

1. **Consecutividade**: `price[i+1] - price[i] == price_step` E
   `price[i] - price[i-1] == price_step` (tolerancia 1% do passo).
   Niveis vazios (volume=0) entre 2 nao-vazios quebram a sequencia
   pq nao aparecem no `level_data`.

2. **Mesma cor**:
   - BUY level: `ASK > BID`
   - SELL level: `BID > ASK`
   - Neutro (`ASK == BID`): nao conta como buy nem sell. Trio com
     algum neutro e ignorado.

3. **Comparacao de volume** (somente se os 3 sao mesma cor):
   - PCI/PVI: `vol_meio > vol_prev AND vol_meio > vol_next`
   - RCI/RVI: `vol_meio < vol_prev AND vol_meio < vol_next`

`vol = ASK + BID` por nivel.

## Disponibilidade dos dados

A deteccao roda **EAGER** dentro de `ClusterAnalyzer.analyze()` via
`_find_intra_prog_reg_all()`. Pra cada cluster, computa e armazena em:
- `analyzer.intra_prog_reg = {cluster_idx: [(lv_idx, type, price), ...]}`
- `cluster['_intra_prog_reg']` (mesmo cache da chamada lazy)

Disponivel sempre — **independente do toggle visual**. Estrategias
podem consultar diretamente:

```python
intra = self._analyzer.intra_prog_reg.get(target, [])
pcis = [(i, p) for i, k, p in intra if k == 'PCI']
```

**Custo:** ~5us por cluster, ~7.5ms por 1500 clusters. Roda no
main thread junto com `_find_swings`, `_find_progression`, etc — uma
vez por `_update_analysis()` (a cada cluster fechado). Nao afeta
abertura/gerenciamento de ordens (que rodam em outras threads).

**Lazy cache ainda funciona** pra forming (que muta a cada tick e
nao tem idx no `intra_prog_reg`):
- `find_intra_cluster_prog_reg(cluster, ps)` chamado direto bypassa
  cache se `cluster.get('_forming')=True` e recomputa O(n_levels).
- Closed cluster: cache hit O(1) ja preenchido pelo eager pass.

## Visualizacao

Tres componentes, com regras diferentes:

### 1. Contorno roxo no nivel — SEMPRE (marker permanente)

Retangulo roxo (`#cc44ff`) 2px ao redor do nivel detectado, igual
contorno da POC. Aparece SEMPRE no cluster origem do PCI/RCI/PVI/RVI,
independente do modo e independente de invalidacao. E o "marcador
historico" do nivel.

### 2. Label do tipo — SEMPRE, a esquerda do cluster

Texto pequeno (`PCI`, `RCI`, `PVI`, `RVI`) na cor do tipo, posicionado
a ESQUERDA do cluster origem (anchor='e' na coordenada `cx - bw - 3`).
Identifica o tipo do contorno. Cor: cinza/azul claro/rosa/laranja.

### 3. Linha horizontal estendida — SOMENTE modo linha + nao invalidada

Linha solida do cluster origem ate a borda direita, na cor do tipo.
SO desenhada quando:
- `_intra_prog_as_lines = True` (modo linha ON)
- E linha nao foi invalidada por cluster posterior

#### Regra de invalidacao

Linha invalidada quando o BODY (open-close) de algum cluster
posterior CONTEM o preco da linha — ou seja, o preco passou ATRAVES
da linha durante esse cluster.

```python
body_lo = min(cluster_post.open, cluster_post.close)
body_hi = max(cluster_post.open, cluster_post.close)
if body_lo <= line_price <= body_hi:
    invalidated = True
```

Tolerancia: `price_step * 0.01` (evita ties por float).

Quando invalidada: a LINHA some, mas contorno + label permanecem
(historico do nivel preservado). Em modo CONTORNO (`_intra_prog_
as_lines = False`), a invalidacao e irrelevante (linha nem e desenhada).

## UI (barra de analise)

Seis checkboxes:
- **`Prog/Reg Niv`** — master toggle, liga/desliga deteccao+desenho
- **`Niv c/Linhas`** — quando ON, desenha linha estendida (alem do
  contorno+label sempre presentes). Quando OFF, so contorno+label.
- **`PCI`**, **`RCI`**, **`PVI`**, **`RVI`** — filtros por tipo.
  Default todos ON. Permite mostrar so um ou alguns tipos. Se todos
  OFF, nada e desenhado mesmo com `Prog/Reg Niv` ON.

Comportamento: se `Prog/Reg Niv` esta OFF, todos os outros nao tem
efeito visual. Estados sao preservados pra ligar/desligar rapidamente.

## Performance

| Cenario | Custo |
|---------|-------|
| OFF | Zero (deteccao nem roda) |
| ON, todos closed (cache hit) | O(n_visible_clusters) lookups, ~5us total |
| ON, primeira deteccao (cache miss) | O(n_visible × n_levels) = ~30k ops, <1ms |
| ON com forming | +O(n_levels) por draw pra forming, microssegundos |

Nenhum cenario causa lag perceptivel. Pode ligar e desligar livremente.

## Diferenca vs PC/RC/PV/RV de cluster

| Aspecto | PC/RC/PV/RV (cluster) | PCI/RCI/PVI/RVI (intra) |
|---------|----------------------|-------------------------|
| Granularidade | Sequencia de 3 CLUSTERS | Sequencia de 3 NIVEIS dentro de 1 cluster |
| Direcao | Pelo `delta` (compra/venda) | Pela cor do nivel (`ASK>BID` / `BID>ASK`) |
| Regra "consecutivo" | i, i+1, i+2 (sequencial) | Niveis com price diff == price_step |
| Marcador | Texto `PC`/`RC` etc no cluster | Linha horizontal OU contorno no nivel |

Ambos coexistem sem conflito — sao analises em escalas diferentes.

## Arquivos relacionados

- cluster_strategy.py -> `ClusterAnalyzer.find_intra_cluster_prog_reg`
- Oraculo.py -> `_draw` bloco "Prog/Reg INTRA-cluster"
- Oraculo.py -> `_show_intra_prog_reg`, `_intra_prog_as_lines`
- Oraculo.py -> `_save_settings_raw` / `_load_settings_raw` (persistencia)
- `.claude/rules/agentes-super-visual/progressao-regressao.md` — agente
  irmao pra clusters (PC/RC/PV/RV)
