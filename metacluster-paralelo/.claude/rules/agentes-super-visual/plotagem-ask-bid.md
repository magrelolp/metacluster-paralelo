# Agente: Plotagem ASK/BID (nivel dividido, tecla 4)

> Arquivo: ORACULO SETUP/Engine_master.py -> bloco `if levels:` em `_draw`
> Atalho global: tecla **4** (Key-4 com guard de focus)
> Variavel: `self._cluster_display_mode = 'ASK/BID'`
> Implementado em maio/2026 replicando o indicador profissional externo

## Visao geral

Variacao visual do modo **BID+ASK** com cada nivel **dividido
horizontalmente em 2 metades**:
- **Metade SUPERIOR (top)**: barra **azul** (level_buy) com largura
  proporcional ao **ASK** do nivel
- **Metade INFERIOR (bottom)**: barra **vermelha** (level_sell) com
  largura proporcional ao **BID** do nivel
- **Numero exibido**: `ASK + BID` (volume total, identico ao BID+ASK)
- **POC**: nivel com maior `ASK + BID` (identico ao BID+ASK do engine)

Visualmente o nivel parece "mais fino" porque cada metade tem altura
~`step_h/2` (em vez de `step_h` inteira).

Util pra ver em UM olhar a separacao ASK/BID por nivel sem precisar
clicar em cada um pra ver tooltip.

**Equivalencia funcional com BID+ASK:** numero e POC sao identicos.
A unica diferenca eh o **rendering** da barra (1 unica vs dividida
em 2 metades coloridas).

## Rendering das 2 metades

Pre-calculado `max_lv = max(ASK + BID)` do cluster (mesma normalizacao
do modo BID+ASK pra escala consistente).

```python
ask_ratio_lv = lv['ask'] / max_lv
bid_ratio_lv = lv['bid'] / max_lv
bar_left = x - bw
ask_right = bar_left + (bw * 2) * ask_ratio_lv
bid_right = bar_left + (bw * 2) * bid_ratio_lv

# Metade SUPERIOR: ASK em azul (sem outline)
if ask_v > 0:
    c.create_rectangle(bar_left, lv_top, ask_right, lv_y,
                       fill=cc['level_buy'], outline='', width=0)

# Metade INFERIOR: BID em vermelho (sem outline)
if bid_v > 0:
    c.create_rectangle(bar_left, lv_y, bid_right, lv_bot,
                       fill=cc['level_sell'], outline='', width=0)
```

`lv_y` eh o centro vertical do nivel — a linha que divide as 2 metades.

**Por que sem outline:** se cada metade tivesse outline_c, as bordas
internas (bottom da metade superior + top da metade inferior) iriam
coincidir em `lv_y` formando uma linha horizontal visivel no meio do
nivel POC (porque outline_c eh azul/vermelho forte na POC). Removendo
o outline das metades, a separacao top/bottom acontece pelo contraste
entre o azul e vermelho — sem linha extra de divisao.

## POC

Nivel com maior `ASK + BID` (vem do engine, **sem override no modo
ASK/BID**). Outline retangular grosso (`width=2`) na cor:
- `poc_outline_buy` (azul forte) se `ASK > BID` no nivel
- `poc_outline_sell` (rosa forte) se `BID > ASK` no nivel

**Retangulo POC cobre largura completa do cluster** (de `bar_left`
ate `bar_left + bw*2`), nao apenas ate `max(ask_right, bid_right)`.
User pediu pra destacar visualmente o nivel POC mesmo quando ASK/BID
nao preenchem toda a barra.

```python
if is_poc_lv:
    c.create_rectangle(bar_left, lv_top,
                       bar_left + bw * 2, lv_bot,
                       fill='', outline=outline_c, width=outline_w)
```

## Numero exibido

`ASK + BID` centralizado verticalmente no nivel (em `lv_y`, na linha
de divisao top/bottom). **Identico ao modo BID+ASK** — usuario espera
que apertar tecla 3 → tecla 4 nao mude os numeros.

```python
# Codigo unificado pra BID+ASK e ASK/BID (Delta tem branch separado):
vol_txt = f"{total/1000:.1f}K" if total >= 1000 else str(total)
c.create_text(x, lv_y, text=vol_txt, ...)
```

## Atalho de teclado

`<Key-4>` global, via `_safe_mode_shortcut(event, 'ASK/BID')`. Guard
de focus identico aos outros modos.

## REGRAS PROTEGIDAS — NAO MEXER

1. **Numero exibido = `ASK + BID`** (igual ao BID+ASK). User confirmou
   que esperar a tecla 3 → tecla 4 NAO deve mudar os numeros. NAO trocar
   pra `|ASK - BID|` (isso eh o modo Delta).
2. **POC = max `ASK + BID`** (vem do engine, sem override). Identico
   ao BID+ASK.
3. **POC outline em largura COMPLETA do cluster** (`bar_left` ate
   `bar_left + bw*2`), nao apenas ate `max(ask_right, bid_right)`.
4. **Divisao horizontal do nivel**: cada nivel = 2 metades verticais
   (top/bottom) com altura `step_h/2` cada. NAO trocar pra 1 barra
   unica (isso eh o modo BID+ASK normal).
5. **ASK em CIMA (azul), BID EMBAIXO (vermelho)**: convencao do
   indicador. NAO inverter.
6. **Largura proporcional ao max ASK+BID do cluster** (`max_lv`):
   normaliza pelo mesmo criterio do modo BID+ASK.
7. **Metades SEM outline** (`outline='', width=0`): evita linha
   horizontal visivel no meio do nivel POC.
8. **Atalho tecla 4**: NAO trocar pra outra tecla.
9. **Guards `ask > 0` e `bid > 0`**: se um lado eh zero, sua metade
   nao eh desenhada.

## Comparacao com outros modos

| Aspecto | BID+ASK (3) | Delta (1) | ASK/BID (4) |
|---------|-------------|-----------|-------------|
| Numero exibido | `ASK + BID` | `|ASK - BID|` | `ASK + BID` |
| Largura barra | max `ASK+BID` | max `|ASK-BID|` | max `ASK+BID` (por lado) |
| Forma da barra | 1 barra horizontal | 1 barra horizontal | 2 metades top/bottom |
| Top half | n/a | n/a | ASK azul |
| Bottom half | n/a | n/a | BID vermelho |
| POC | max `ASK+BID` (engine) | max `|ASK-BID|` (override) | max `ASK+BID` (engine) |
| POC largura | proporcional a vol | proporcional a delta | LARGURA COMPLETA |

## Caso de uso

Cluster com nivel:
- ASK=2000, BID=500

**Modo BID+ASK (3):** 1 barra azul (porque ASK>BID), largura
proporcional a 2500 (ASK+BID). Numero "2500" centralizado.

**Modo Delta (1):** 1 barra azul, largura proporcional a 1500
(|ASK-BID|). Numero "1500" centralizado.

**Modo ASK/BID (4):**
- Top half: barra azul, largura proporcional a 2000 (ASK)
- Bottom half: barra vermelha pequena, largura proporcional a 500 (BID)
- Numero "2500" centralizado entre as duas metades (igual ao BID+ASK)

User ve **DUAS faixas** dentro do mesmo nivel — uma azul mais larga
(ASK dominante), uma vermelha mais curta (BID). Mesmo numero do modo 3.

## Historico

- **Maio/2026 v1**: implementado como 2 POCs simultaneos azul+vermelho.
  Errado — user explicou que o indicador divide o nivel em 2 metades.
- **Maio/2026 v2**: refeito como nivel dividido. Numero exibido era
  `|ASK-BID|` (igual Delta). User reclamou que esperava o mesmo numero
  do modo BID+ASK (volume total).
- **Maio/2026 v3**: numero exibido trocado pra `ASK+BID`, POC volta a
  ser do engine (max `ASK+BID`), retangulo POC cobre largura completa.

## Arquivos relacionados

- `Engine_master.py` -> `_draw` (~linha 30150 setup POC; ~linha 30240
  branch `mode == 'ASK/BID'` com 2 rectangles top/bottom)
- `Engine_master.py` -> `_apply_shortcut_mode`, `_safe_mode_shortcut`
- `.claude/rules/agentes-super-visual/plotagem-delta.md` — modo irmao (`|ASK-BID|`)
- `.claude/rules/agentes-super-visual/plotagem-bid-mais-ask.md` — modo equivalente (1 barra)
