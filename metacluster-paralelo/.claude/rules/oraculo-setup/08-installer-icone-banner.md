# Agente: Installer Icone + Banner

> `installer/make_icon.py` + `installer/make_wizard_banner.py` —
> geram assets visuais do setup a partir de imagens fonte.

## Pipeline visual

```
icons/alien.png         ──►  make_icon.py        ──►  installer/icon.ico
icons/alien_small.png   ──►  (opcional, pra 16/32/48)    + installer/icon_55.bmp
icons/setup1.png        ──►  make_wizard_banner.py ──►  installer/wizard_image.bmp
```

## make_icon.py

### Input
- `icons/alien.png` — imagem principal (qualquer tamanho, RGB ou RGBA)
- `icons/alien_small.png` (opcional) — versao SEM texto pra tamanhos
  pequenos. Se nao existe, usa alien.png pra todos os tamanhos.

### Output
- `installer/icon.ico` — multi-resolucao 16/32/48/64/128/256 pixels
- `installer/icon_55.bmp` — 55x55 BMP 24-bit pro wizard do Inno

### Crop tight automatico

`_crop_to_content()` detecta bbox do conteudo e elimina margens vazias:
- **RGBA:** usa canal alpha (threshold 10) pra detectar transparencia.
- **RGB:** usa cor do pixel (0,0) como bg, ImageChops.difference pra
  detectar pixels nao-bg (tolerancia 15).
- Se bbox cobre >=95% da imagem, mantem original (nao vale crop).

### Por que `alien_small.png` separado

Em tamanho 16x16 ou 32x32 (taskbar, atalho), texto fica ilegivel.
Imagem `alien.png` tem "METACLUSTER" + alien — texto vira ~3px de
altura na taskbar. Solucao: imagem `alien_small.png` SEM o texto,
so o alien preenchendo o quadrado.

`make_icon` divide:
- Tamanhos 16/32/48 → usa `alien_small.png` se existe
- Tamanhos 64/128/256 → usa `alien.png` (sempre)

### Multi-image-per-size no .ico

Pillow padrao `Image.save(format='ICO', sizes=...)` deriva todos
tamanhos da MESMA imagem source. Pra ter imagens DIFERENTES por
size, montamos `_write_ico_multi`:

```
ICONDIR header (6 bytes: reserved=0, type=1, count=N)
ICONDIRENTRY[N] (16 bytes cada: width, height, ..., dataoffset)
PNG data[N] (PNGs concatenados, suportado pelo Windows desde Vista)
```

Cada size embarcada como PNG → formato compacto.

## make_wizard_banner.py

### Input
- `icons/setup1.png` — imagem do banner (recomendado vertical-friendly)

### Output
- `installer/wizard_image.bmp` — 164x314 BMP 24-bit (sem alpha)

### Padrao Inno Setup

Inno Setup `WizardImageFile` esperar imagem 164x314 BMP. Apos
gerar, `MetaCluster.iss [Setup]`:
```ini
WizardImageFile=wizard_image.bmp
WizardImageAlphaFormat=none
```

### Implementacao

`make_banner()`:
1. Abre imagem fonte, converte pra RGBA se necessario.
2. Resize mantendo aspect ratio pra caber em 150x150.
3. Cria canvas 164x314 com bg `#0a0a14` (mesmo dark do app).
4. Cola imagem centralizada horizontalmente, no topo (offset 25px).
5. Salva como BMP 24-bit (sem alpha).

## Integracao no build_release_headless.py

```python
def step_regenerate_icons():
    src = HERE / 'icons' / 'alien.png'
    if not src.exists(): return True
    from make_icon import make_icon as _make_icon
    return _make_icon(str(src), str(HERE / 'installer' / 'icon.ico'))
```

Roda ANTES de `step_check_prereqs` em `main()`. Garante que toda
build pega a imagem MAIS RECENTE de `icons/alien.png`.

`make_wizard_banner.py` NAO e auto-rodado — user roda manualmente
quando trocar `setup1.png`. Razao: banner muda raramente vs icon
(cada release pode ter ico ligeiramente diferente).

## Regras

### 1. Sempre regenerar icon a cada build

Nao confiar em "icon.ico jah existe" — pode ser de imagem antiga.
`step_regenerate_icons` roda automatico no `build_release_headless.py`
desde 1.0.9.

### 2. alien.png vai pelo zip do auto-update + setup.exe

`installer/icon.ico` esta em `SETUP_INCLUDE_FILES` no build_release
(zip) E em `[Files]` do .iss (setup). Cliente recebe icone novo via
ambos canais.

### 3. Atalho do desktop atualizado pela migration

Apenas trocar `icon.ico` no disco NAO atualiza atalho/cache do Windows.
Migration `recreate_desktop_shortcut` (always_run) recria atalho
apontando pro icon novo. Ver agente 04.

### 4. Cache de icone do Windows persiste

Ate apos atualizar `icon.ico`, Windows pode mostrar icone antigo
cacheado (`iconcache_*.db`). Mitigacoes:
- Inno [Run]: `ie4uinit.exe -show` + `-ClearIconCache` (gentle)
- Migration `1.0.11.icon_cache_cleanup` (gentle)
- **NAO usar `taskkill /F explorer.exe`** (lecao 1.0.13: causa "desktop preto")
- Se persistir: cliente faz reboot

### 5. Banner do wizard so via setup.exe

`wizard_image.bmp` NAO esta no zip do auto-update. So aparece pra
clientes que rodam setup.exe. Aceitavel — banner so e visto durante
instalacao, nao no app rodando.

## Historico

- 1.0.7: Banner introduzido
- 1.0.9: `step_regenerate_icons` auto a cada build
- 1.0.13: Suporte a `alien_small.png` (icones pequenos legiveis na taskbar)
- 1.0.13: `_crop_to_content` com suporte RGB+RGBA
