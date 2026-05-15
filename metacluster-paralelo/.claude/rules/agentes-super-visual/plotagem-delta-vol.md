# Agente: Plotagem DELTA/VOL (tecla 2)

> Arquivo: ORACULO SETUP/Engine_master.py -> bloco `if levels:` em `_draw`
> Atalho global: tecla **2** (Key-2 com guard de focus)
> Variavel: `self._cluster_display_mode = 'DELTA/VOL'`
> Implementado em maio/2026 baseado no DeltaProfile do NinjaScript

## Visao geral

Modo de visualizacao hibrido que mostra:
- **ESQUERDA**: gradiente de `|delta|/total` (transparente = absorcao/equilibrio)
- **DIREITA**: barra de volume total proporcional ao POC
- **CENTRO**: linha divisoria vertical

Util pra ver absorções (niveis com volume alto mas delta baixo) de
forma intuitiva — niveis equilibrados ficam praticamente invisiveis
no lado esquerdo.

## Formula de exibicao

### Lado direito (volume vs POC)
```python
vol_ratio = total / max_lv  # max_lv = volume do POC
right_w = bw * vol_ratio
# Barra de x ate x + right_w
```

### Lado esquerdo (gradiente delta%)
```python
delta_abs = abs(lv['ask'] - lv['bid'])
delta_pct = delta_abs / total  # 0.0 a 1.0

# Abaixo de 2% nao desenha (absorcao = transparente)
if delta_pct >= 0.02:
    # Alpha cresce de 30% (limiar 2%) ate 100% (delta puro)
    alpha_pct = 30 + int((delta_pct - 0.02) / 0.98 * 70)
    base_color = cc['delta_buy'] if ask > bid else cc['delta_sell']
    blended = self._blend_color(base_color, alpha_pct, cluster_bg)
    # Barra de x - bw ate x
```

## Numeros exibidos

Diferente dos outros modos, mostra DOIS valores:
- **Esquerda**: `% delta` (ex: "45%") — cor segue vencedor (text_ask/text_bid)
- **Direita**: `volume total` (ex: "2.5K") — cor neutra (text_numbers)

```python
d_pct = int(round(d_abs / total * 100))  # ex: 45
d_txt = f"{d_pct}%"
d_color = cc['text_ask'] if ask_wins else cc['text_bid']
c.create_text(x - bw * 0.5, lv_y, text=d_txt, fill=d_color)

vol_txt = f"{total/1000:.1f}K" if total >= 1000 else str(total)
c.create_text(x + bw * 0.5, lv_y, text=vol_txt, fill=cc['text_numbers'])
```

## POC

POC usa o `cluster['poc']` original do engine (max `ASK+BID`). O
contorno cobre o nivel inteiro (lado esquerdo + lado direito):
```python
c.create_rectangle(x - bw, lv_top, x + right_w, lv_bot,
                  fill='', outline=outline_c, width=outline_w)
```

## Divisor central

Linha vertical fina no centro (`x`) separando os dois lados:
```python
c.create_line(x, lv_top, x, lv_bot, fill=cc['grid'], width=1)
```

## Interpretacao visual

| Delta % | Alpha | Visual (lado esquerdo) |
|---------|-------|------------------------|
| < 2% | 0 | Transparente (absorcao) |
| ~10% | ~36% | Muito suave |
| ~50% | ~65% | Moderado |
| ~100% | 100% | Solido |

Niveis com delta% baixo (2-10%) indicam **absorções** — alto volume
sem direcao definida. Niveis com delta% alto indicam **agressao**
direcional (compradores ou vendedores dominando).

## Atalho de teclado

`<Key-2>` global, via `_apply_shortcut_mode('DELTA/VOL')`.

## REGRAS PROTEGIDAS — NAO MEXER

1. **Formula do gradiente**: alpha cresce linearmente de 30% a 100%
   no range 2%-100%. NAO mudar os thresholds sem testar visualmente.
2. **Limiar 2%**: abaixo disso e absorção, nao desenha no lado
   esquerdo. NAO remover este guard.
3. **Blend com bg do cluster**: usa `bg_buy` ou `bg_sell` como base
   do blend, nao o bg geral. Isso mantem o nivel visualmente
   integrado ao cluster.
4. **POC outline cobre ambos os lados**: nao apenas o lado direito.
5. **Divisor central sempre visivel**: usa cor `grid`.
6. **Numeros em posicoes diferentes**: % delta na esquerda (x - bw*0.5),
   volume na direita (x + bw*0.5). NAO centralizar.

## Comparacao com outros modos

| Aspecto | BID+ASK (3) | Delta (1) | DELTA/VOL (2) | ASK/BID (4) |
|---------|-------------|-----------|---------------|-------------|
| Numero exibido | `ASK + BID` | `|ASK - BID|` | `%delta` + `ASK+BID` | `ASK + BID` |
| Lado esquerdo | n/a | n/a | gradiente delta% | n/a |
| Lado direito | n/a | n/a | volume vs POC | n/a |
| Forma da barra | 1 barra horizontal | 1 barra horizontal | 2 lados + divisor | 2 metades top/bottom |
| POC | max `ASK+BID` (engine) | max `|ASK-BID|` (override) | max `ASK+BID` (engine) | max `ASK+BID` (engine) |

## Caso de uso

Cluster com nivel:
- ASK=1200, BID=800, total=2000
- delta = |1200-800| = 400
- delta% = 400/2000 = 20%

**Visual:**
- Lado esquerdo: barra azul (ASK>BID) com alpha ~43% (suave)
- Lado direito: barra proporcional a 2000/max_lv
- Textos: "20%" em azul na esquerda, "2.0K" em cinza na direita

Nivel com absorção:
- ASK=1000, BID=980, total=1980
- delta% = 20/1980 = ~1%

**Visual:**
- Lado esquerdo: TRANSPARENTE (absorcao, delta% < 2%)
- Lado direito: barra proporcional a 1980/max_lv
- Textos: "1%" na esquerda, "2.0K" na direita

## Historico

- **Maio/2026**: implementado baseado no commit `1dcd650` do projeto
  Ricardo (ALTERACOES_GIAN.md).

## Arquivos relacionados

- `Engine_master.py` -> `_draw` (~linha 30950, bloco `mode == 'DELTA/VOL'`)
- `Engine_master.py` -> `_apply_shortcut_mode`, `_safe_mode_shortcut`
- `.claude/rules/agentes-super-visual/plotagem-bid-mais-ask.md` — modo irmao (vol total)
- `.claude/rules/agentes-super-visual/plotagem-delta.md` — modo irmao (delta abs)
- `.claude/rules/agentes-super-visual/plotagem-ask-bid.md` — modo irmao (niveis divididos)
