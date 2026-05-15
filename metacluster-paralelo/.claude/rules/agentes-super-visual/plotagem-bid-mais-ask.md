# Agente: Plotagem BID+ASK (modo padrao, tecla 3)

> Arquivo: ORACULO SETUP/Engine_master.py -> bloco `if levels:` em `_draw`
> Atalho global: tecla **3** (Key-3 com guard de focus)
> Variavel: `self._cluster_display_mode = 'BID+ASK'`
> Default no boot

## Visao geral

Modo classico de visualizacao do footprint. Cada nivel exibe o **volume total**
do nivel (`ASK + BID`) em uma barra horizontal centralizada. O numero
exibido eh o volume total e a largura da barra eh proporcional ao
maior volume do cluster.

## Formula de exibicao

```python
total = lv['ask'] + lv['bid']  # volume total do nivel
vol_ratio = total / max_lv     # normaliza ao maior volume do cluster
# Barra: bw*2 * vol_ratio, centralizada em x
```

- **Numero exibido:** `ASK + BID`
- **Largura da barra:** proporcional ao maior `ASK+BID` do cluster
- **Cor da barra:** azul (level_buy) se ASK>BID; rosa (level_sell) se BID>ASK
- **Cor do numero:** cinza claro (text_numbers)

## POC

POC eh o nivel com **maior `ASK + BID`** (= numero mais alto exibido).
Vem direto do engine (`cluster['poc']` setado em
`super_terminal.py:_finalize_cluster`).

Destaque visual: outline retangular grosso (`width=2`) na cor:
- `poc_outline_buy` (azul forte) se ASK>BID no nivel da POC
- `poc_outline_sell` (rosa forte) se BID>ASK no nivel da POC

## Imbalance (independente do modo)

Quando checkbox **Imbalance** ativado, alem da POC, niveis com
desbalanceamento `ASK[N] >= k * BID[N-1]` (ou simetrico) ganham
**circulo oval** azul/vermelho ao redor do numero. Eh visual
adicional, **nao** substitui POC. Multiplos niveis por cluster
podem ter imbalance simultaneamente.

## Atalho de teclado

`<Key-3>` global, via `_safe_mode_shortcut(event, 'BID+ASK')`. Guard
de focus verifica `focus_get().__class__.__name__` — bloqueia se o
foco esta em `Entry`/`Text`/`Combobox`/`Spinbox` (e variantes ttk),
pra nao roubar tecla quando user esta digitando.

## REGRAS PROTEGIDAS — NAO MEXER

1. **Formula `total = ask + bid`**: NAO alterar. Volume total eh o que
   o user pediu pra exibir nesse modo.
2. **POC vem do engine**: usa `cluster['poc']` (nivel max `ASK+BID`).
   NAO recalcular localmente — engine ja faz e bate com a definicao
   padrao do footprint profissional.
3. **Atalho tecla 3**: NAO trocar pra outra tecla. User escolheu
   especificamente.
4. **Default no boot**: novo install ou settings sem `cluster_display_mode`
   deve abrir em `BID+ASK`. Migration de `BID,ASK` antigo vira `Delta`.
5. **Largura da barra normalizada por `max_lv`** (maior `ASK+BID` do
   cluster). NAO normalizar por `|ASK-BID|` (isso eh o modo Delta).

## Comparacao com modos irmaos

| Aspecto | BID+ASK (3) | Delta (1) | ASK/BID (4) |
|---------|-------------|-----------|-------------|
| Numero exibido | `ASK + BID` | `|ASK - BID|` | `|ASK - BID|` |
| Largura barra | proporcional a max `ASK+BID` | max `|ASK-BID|` | max `|ASK-BID|` |
| POC | nivel max `ASK+BID` (engine) | max `|ASK-BID|` (override) | 2 POCs: max ASK + max BID |

## Historico

- **Antes**: modo se chamava `BID+ASK` e modo alternativo era `BID,ASK`
  (BID a esquerda, ASK a direita em colunas separadas). Pouco usado.
- **Maio/2026**: `BID,ASK` removido. Substituido pelo novo modo `Delta`
  (atalho tecla 1). Migration automatica: settings antigos com
  `cluster_display_mode='BID,ASK'` viram `'Delta'` na carga.

## Arquivos relacionados

- `Engine_master.py` -> `_draw` (~linha 30200, bloco `if levels:`)
- `Engine_master.py` -> `_apply_shortcut_mode`, `_safe_mode_shortcut`
- `Engine_master.py` -> `_pre_load_settings` (migration BID,ASK -> Delta)
- `super_terminal.py` -> `_finalize_cluster` (calcula `poc_price`)
- `.claude/rules/agentes-super-visual/plotagem-delta.md` — modo irmao (1 POC delta)
- `.claude/rules/agentes-super-visual/plotagem-ask-bid.md` — modo irmao (2 POCs)
