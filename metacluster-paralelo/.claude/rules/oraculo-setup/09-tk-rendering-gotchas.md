# Agente: Tk Rendering Gotchas no Windows

> Tk no Windows tem limitacoes de rendering Unicode que ja causaram
> 4+ releases em loop (1.0.16 → 1.0.19). Documentado aqui pra nunca
> mais cair nessa armadilha.

## Limitacao critica: NAO color emoji

Tk no Windows (incluindo o do Python embedded distribuido) **NAO
renderiza color emoji**. Caracteres do plano suplementar Unicode
(`U+1F000` a `U+1FFFF` — pictografos modernos) viram tofu (`▼`,
caixa, ou caractere fallback feio).

### Caracteres que VIRAM tofu no Tk embedded

```
🎯 (U+1F3AF TARGET)
🤖 (U+1F916 ROBOT FACE)
📋 (U+1F4CB CLIPBOARD)
📈 (U+1F4C8 CHART WITH UPWARDS TREND) — testado, OK em fonte ARIAL
🤝 (U+1F91D HANDSHAKE)
⚠ (U+26A0 WARNING SIGN) — bloco Misc Symbols, pode dar tofu tambem
```

### Caracteres que renderizam OK no Tk embedded

```
● (U+25CF BLACK CIRCLE) — bloco Geometric Shapes — confirmado
▶ (U+25B6 BLACK RIGHT-POINTING TRIANGLE) — confirmado
▲ (U+25B2 BLACK UP-POINTING TRIANGLE) — confirmado
▾ (U+25BE WHITE DOWN-POINTING SMALL TRIANGLE) — usado nos dropdowns
🔎 (U+1F50E LEFT-POINTING MAGNIFYING GLASS) — funciona em Arial bold
🎨 (U+1F3A8 ARTIST PALETTE) — funciona em Arial bold
📊 (U+1F4CA BAR CHART) — funciona em Arial bold
```

### Padrao detectado em campo (1.0.19 hotfix)

- **Color emojis no Tk embedded**: depende da FONTE.
  - `font=('Arial', 14, 'bold')` → renderiza ok
  - `font=('Consolas', 11, 'bold')` → vira tofu
  - `font=('Segoe UI', 11, 'bold')` → vira tofu (em Tk 8.6.X embedded)

  Razao: Arial tem fallback automatico pra Segoe UI Emoji em
  Windows DirectWrite. Consolas eh monoespacada e nao faz fallback.

- **Geometric Shapes (U+25xx)**: funcionam em qualquer fonte.

- **Misc Symbols (U+26xx)**: incertos. ⚠ funciona em Arial mas
  pode falhar em Consolas/Segoe UI bold.

## Solucao recomendada

### Opcao A: Texto ASCII puro + bg colorido

Mais robusto. Funciona em qualquer Tk em qualquer config.

```python
tk.Label(
    text="REAL",
    font=('Segoe UI', 12, 'bold'),
    bg='#2a1010',  # bg vermelho escuro
    fg='#ff8888'   # fg vermelho claro
)
```

Aplicado nos headers IND/SIM/REAL (atras das checkboxes da
ana_frame) — texto puro com bgs azul/amarelo/vermelho.

### Opcao B: Geometric Shapes (U+25xx)

Universal em qualquer fonte. Use pra "indicadores" decorativos.

```python
text="● Status"   # bullet
text="▶ Play"     # play triangle
text="▲ Up"       # up triangle
```

### Opcao C: Color emoji em fonte Arial bold

Pra botoes da toolbar tipo `_btn_zoom_dd`, `_btn_color_dd`,
`_btn_mode_dd` que usam Arial 14 bold — emoji COR funciona:

```python
btn = tk.Button(
    parent,
    text="\U0001F50E▾",  # 🔎▾
    font=('Arial', 14, 'bold'),  # CRITICO: Arial pra fallback emoji
)
```

NAO funciona com fonte Segoe UI 11 bold ou Consolas — testado em campo.

## Diagnostico rapido

Se um caractere aparece como `▼` (triangulinho fallback) no PC do
cliente:

1. Identificar qual fonte: `widget.cget('font')`
2. Se Consolas ou Segoe UI bold + emoji → trocar pra Arial 14 bold
3. Se Arial bold + emoji ainda da tofu → fallback pra Geometric Shapes
4. Se ate Geometric Shapes da tofu → texto ASCII puro

## Smoke test local

`Tk render test` script que comparei com o user (em `C:\Users\NEXUS\AppData\Local\Temp\test_tk_render.py`):

```python
import tkinter as tk
root = tk.Tk()
test_labels = [
    ('● IND',  ('Segoe UI', 11, 'bold'), '#1a3a5a', '#88ccff'),
    ('▶ SIM',  ('Segoe UI', 11, 'bold'), '#2a2416', '#ffcc66'),
    ('▲ REAL', ('Segoe UI', 11, 'bold'), '#2a1010', '#ff6666'),
    ('🎯 IND', ('Segoe UI', 11, 'bold'), '#1a3a5a', '#88ccff'),
    ('🤖 SIM', ('Segoe UI', 11, 'bold'), '#2a2416', '#ffcc66'),
    ('⚠ REAL', ('Segoe UI', 11, 'bold'), '#2a1010', '#ff6666'),
    ...
]
# screenshot apos render
```

Comparar imagem do PC dev vs PC do cliente: identifica se e renderizacao
local ou universal.

**Importante:** Tk 8.6.15 do Python 3.13 full instalado renderiza
TUDO ok (color emoji inclusive). Mas Tk do Python EMBEDDED bundled
no setup pode ter rendering limitado.

## Status chips REAL/SIM/REPLAY

Linha 7090-7103 do Engine_master.py — usa `●` (BLACK CIRCLE) +
texto "REAL"/"SIM"/"REPLAY" em fonte Segoe UI 10. **Funciona OK
em todos PCs testados** porque BLACK CIRCLE eh universalmente
suportado.

## Headers IND/SIM/REAL na ana_frame

Apos varias tentativas (1.0.16-1.0.19), a versao FINAL e:
```python
tk.Label(_ind_hdr, text="IND", font=('Segoe UI', 12, 'bold'),
         bg='#1a3a5a', fg='#aadcff')
tk.Label(grp_virtual, text="SIM", font=('Segoe UI', 12, 'bold'),
         bg='#2a2416', fg='#ffe28a')
tk.Label(grp_real, text="REAL", font=('Segoe UI', 12, 'bold'),
         bg='#2a1010', fg='#ff8888')
```

Texto puro ASCII + bg colorido distintivo. Sem prefix de simbolo.

## Dropdowns Ind/Sim/Real (toolbar superior)

Linhas 7378, 7421, 7459 — botoes que abrem menus cascade. Texto
final (1.0.21+):
```python
self._btn_ind          = ... text="\U0001F4C8▾"  # 📈▾
self._btn_sim_dropdown = ... text="\U0001F916▾"  # 🤖▾
self._btn_real_dropdown= ... text="\U0001F4B2▾"  # 💲▾
```

Fonte `Arial 14 bold` (em `_make_dropdown`) — renderiza color emoji
porque Arial faz fallback automatico pra Segoe UI Emoji.

## Historico de batalhas

| Versao | Tentativa | Resultado |
|--------|-----------|-----------|
| 1.0.15 | `text="IND"` etc com prefix `🎯 🤖 ⚠` em Consolas 9 bold | Tofu (▼) — fonte sem fallback |
| 1.0.16 | Trocou fonte pra Segoe UI 11 bold | Ainda tofu |
| 1.0.18 | Trocou prefix pra `●/▶/▲` (Geometric Shapes) | Ainda tofu (improvavel mas reportado em campo) |
| 1.0.19 | Texto puro ASCII + bg colorido | Funciona universalmente |

Lecao: pra widgets com texto bold em fonte custom, **assumir que
Tk embedded NAO renderiza Unicode rico**. Texto ASCII + bg colorido
e sempre seguro.
