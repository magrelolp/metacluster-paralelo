# Agente: Plotagem Delta (tecla 1)

> Arquivo: ORACULO SETUP/Engine_master.py -> bloco `if levels:` em `_draw`
> Atalho global: tecla **1** (Key-1 com guard de focus)
> Variavel: `self._cluster_display_mode = 'Delta'`
> Implementado em maio/2026 substituindo o antigo modo `BID,ASK` (colunas)

## Visao geral

Modo alternativo de visualizacao do footprint. Cada nivel exibe o
**delta absoluto** do nivel (`|ASK - BID|`) em uma barra horizontal
centralizada. Util pra ver onde houve maior desbalanceamento entre
agressao compradora e vendedora em cada nivel.

Plotagem reproduz o "BID+ASK" do indicador profissional **YuClusters
externo** (nomenclatura confusa do indicador — eles chamam `|ASK-BID|`
de "BID+ASK").

## Formula de exibicao

```python
abs_delta_lv = abs(lv['ask'] - lv['bid'])
max_delta_cluster = self._max_abs_delta_lv_current_cluster
delta_ratio = abs_delta_lv / max_delta_cluster
# Barra: bw*2 * delta_ratio, centralizada em x
```

- **Numero exibido:** `|ASK - BID|`
- **Largura da barra:** proporcional ao maior `|ASK-BID|` do cluster
  (pre-calculado uma vez antes do loop em `_max_abs_delta_lv_current_cluster`)
- **Cor da barra:** azul (level_buy) se ASK>BID; rosa (level_sell) se BID>ASK
- **Cor do numero:** cinza claro (text_numbers)

## POC (override no modo Delta)

**CRITICO:** no modo Delta a POC NAO eh o `cluster['poc']` original (do
engine). Eh recalculada localmente no `_draw` como o **nivel com maior
`|ASK - BID|`** do cluster:

```python
mode_for_poc = getattr(self, '_cluster_display_mode', 'BID+ASK')
if mode_for_poc == 'Delta' and levels:
    poc_lv = max(levels,
                 key=lambda lv: abs(lv.get('ask', 0) - lv.get('bid', 0)))
    poc = poc_lv.get('price', poc)
```

**Motivo:** alinhamento visual. No modo Delta o nivel "mais grosso" do
chart eh o com maior `|ASK-BID|`. Se a POC continuasse marcando o nivel
de maior `ASK+BID` (do engine), o destaque ficaria em um nivel diferente
do mais alto exibido — visualmente parece bug.

Destaque visual: outline retangular grosso (`width=2`) na cor:
- `poc_outline_buy` (azul forte) se ASK>BID no nivel
- `poc_outline_sell` (rosa forte) se BID>ASK no nivel

## Pre-calculo de `max_abs_delta_cluster`

Antes do loop de niveis, calcular **uma vez por cluster**:

```python
max_abs_delta_cluster = max(
    (abs(lv['ask'] - lv['bid']) for lv in levels),
    default=1)
if max_abs_delta_cluster < 1:
    max_abs_delta_cluster = 1
self._max_abs_delta_lv_current_cluster = max_abs_delta_cluster
```

Necessario pra a normalizacao da largura da barra. Sem isso, cada nivel
teria que recalcular o max do cluster — O(n²).

## Imbalance (independente do modo)

Igual ao modo BID+ASK: circulos ovals em volta de niveis com
desbalanceamento ASK/BID consecutivo. Funciona em ambos os modos sem
mudanca.

## Atalho de teclado

`<Key-1>` global, via `_safe_mode_shortcut(event, 'Delta')`. Guard de
focus verifica `focus_get().__class__.__name__` — bloqueia se o foco
esta em `Entry`/`Text`/`Combobox`/`Spinbox` (e variantes ttk).

## REGRAS PROTEGIDAS — NAO MEXER

1. **Formula `|ASK - BID|`** pro numero exibido. NAO trocar pra `ASK+BID`
   (isso eh o modo BID+ASK). User confirmou que esse modo bate com o
   indicador profissional externo apos comparacao numerica.
2. **POC override** no modo Delta: NAO remover. Se voltar a usar o POC
   original do engine, a POC visualmente vai parecer "fora do lugar"
   em clusters com niveis mixed ASK+BID.
3. **`max_abs_delta_cluster` clamp em 1**: evita div-by-zero em clusters
   onde todos niveis tem ASK=BID (caso degenerado).
4. **Atalho tecla 1**: NAO trocar pra outra tecla. User escolheu
   especificamente.
5. **Migration `BID,ASK` -> `Delta`**: settings antigos com
   `cluster_display_mode='BID,ASK'` (modo de colunas separadas, removido)
   sao convertidos pra `'Delta'` automaticamente no `_pre_load_settings`.

## Niveis que ficam iguais entre BID+ASK e Delta

Quando um nivel tem **apenas ASK** ou **apenas BID** (um lado eh zero):
- `ASK + BID = max(ASK, BID)`
- `|ASK - BID| = max(ASK, BID)`
- Os dois sao iguais!

Logo, a maioria dos niveis fica visualmente identica nos 2 modos. So
niveis **mixed** (ASK>0 e BID>0 simultaneamente) divergem.

## Caso real verificado

Cluster com niveis mixed reportado pelo user (XAUUSDm):
```
Nivel 10: ASK=555, BID=205 -> ASK+BID=760, |ASK-BID|=350
Nivel 11: ASK=870, BID=230 -> ASK+BID=1100, |ASK-BID|=641
```

Modo Delta exibe: 350 e 641 nesses niveis. Matches com o que o
indicador externo "BID+ASK" mostra.

## Historico

- **Maio/2026**: implementado em substituicao ao antigo `BID,ASK`
  (colunas separadas, pouco usado).
- **Primeira versao**: POC seguia o engine (`max ASK+BID`). User
  reportou POC visualmente fora de lugar.
- **Versao atual**: POC override pra `max |ASK-BID|` no modo Delta.
  User confirmou "ficou perfeito".

## Arquivos relacionados

- `Engine_master.py` -> `_draw` (~linha 30150 setup POC; ~linha 30200
  loop niveis com branch Delta)
- `Engine_master.py` -> `_safe_mode_shortcut`, `_apply_shortcut_mode`
- `Engine_master.py` -> `_pre_load_settings` (migration BID,ASK -> Delta)
- `.claude/rules/agentes-super-visual/plotagem-bid-mais-ask.md` — modo irmao (vol total)
- `.claude/rules/agentes-super-visual/plotagem-ask-bid.md` — modo irmao (2 POCs)
