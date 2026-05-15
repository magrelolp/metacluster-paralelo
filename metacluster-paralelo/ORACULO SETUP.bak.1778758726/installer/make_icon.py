"""Converte imagem PNG/JPG em assets do installer Inno Setup.

Uso:
    python make_icon.py <caminho_da_imagem_principal.png>

Gera (na pasta installer/):
    icon.ico       multi-resolucao (16/32/48/64/128/256) pro setup,
                   atalhos do desktop, taskbar, etc.
    icon_55.bmp    55x55 BMP que aparece no topo do wizard durante
                   a instalacao (Inno Setup quer BMP, nao ICO/PNG).

Imagem alternativa pra tamanhos pequenos (legibilidade na taskbar):
    Se existe `<src_dir>/<src_basename>_small.png` (ex:
    `icons/alien_small.png` quando src=`icons/alien.png`), usa essa
    imagem pros tamanhos 16/32/48 (versao simplificada — ideal: so
    o alien sem texto, mais zoom). Pros tamanhos 64/128/256 usa a
    imagem principal completa.

    Beneficio: na taskbar (Windows usa 24-32px), aparece a versao
    simplificada legivel; no Iniciar e proriedades (48-256px),
    aparece a versao completa com texto+grafico.

Crop tight automatico:
    Antes de redimensionar, o script faz crop do bounding box do
    conteudo nao-transparente (alpha > threshold). Elimina margens
    pretas/transparentes vazias que faziam o icone parecer "menor"
    que outros apps na taskbar. Aplicado em ambas imagens.

Requer: Pillow (pip install pillow)
"""
import sys
from pathlib import Path


def _crop_to_content(img, alpha_threshold=10, bg_tolerance=15):
    """Crop pro bounding box do conteudo (nao-fundo).

    - Imagem RGBA: usa alpha > threshold como criterio.
    - Imagem RGB: assume cor do pixel (0,0) como cor de fundo e
      detecta pixels com diferenca > bg_tolerance.

    Se bbox cobre quase tudo (>=95%) ou imagem inteira e fundo, retorna
    imagem original sem mudanca.
    """
    if img.mode == 'RGBA':
        # Detecta por alpha
        alpha = img.split()[-1]
        mask = alpha.point(lambda a: 255 if a > alpha_threshold else 0)
        bbox = mask.getbbox()
    else:
        # RGB: pega cor do canto (0,0) como bg, detecta pixels diferentes.
        # ImageChops.difference + getbbox e idiomatic pro caso.
        from PIL import ImageChops, Image as _PIL
        rgb = img.convert('RGB')
        bg_color = rgb.getpixel((0, 0))
        # Imagem solid de bg
        bg_solid = _PIL.new('RGB', rgb.size, bg_color)
        diff = ImageChops.difference(rgb, bg_solid)
        # Converte pra grayscale e thresholda na tolerancia
        gray = diff.convert('L')
        mask = gray.point(lambda v: 255 if v > bg_tolerance else 0)
        bbox = mask.getbbox()

    if bbox is None:
        return img  # imagem inteira e fundo
    bbox_w = bbox[2] - bbox[0]
    bbox_h = bbox[3] - bbox[1]
    if (bbox_w >= img.size[0] * 0.95
            and bbox_h >= img.size[1] * 0.95):
        return img
    return img.crop(bbox)


def _square_pad(img, bg_color=(0, 0, 0, 0)):
    """Padra imagem em quadrado (centralizada) com fundo transparente."""
    w, h = img.size
    if w == h:
        return img
    side = max(w, h)
    canvas = Image.new('RGBA', (side, side), bg_color)
    x = (side - w) // 2
    y = (side - h) // 2
    canvas.paste(img, (x, y), img if img.mode == 'RGBA' else None)
    return canvas


def _prepare_image(src_path, label='principal'):
    """Carrega + RGBA + crop tight + quadrado. Retorna PIL.Image."""
    img = Image.open(src_path)
    print(f"  {label}: {img.size[0]}x{img.size[1]} ({img.mode})")
    if img.mode != 'RGBA':
        img = img.convert('RGBA')
    cropped = _crop_to_content(img)
    if cropped.size != img.size:
        print(f"    crop tight: {cropped.size[0]}x{cropped.size[1]}")
    img = _square_pad(cropped)
    if img.size[0] != cropped.size[0]:
        print(f"    pad pra quadrado: {img.size[0]}x{img.size[1]}")
    return img


def make_icon(src_path, dst_path=None):
    global Image
    try:
        from PIL import Image
    except ImportError:
        print("ERRO: Pillow nao instalado.")
        print("Instale: pip install pillow")
        return False

    src = Path(src_path)
    if not src.exists():
        print(f"ERRO: arquivo nao encontrado: {src}")
        return False

    if dst_path is None:
        dst_path = Path(__file__).resolve().parent / 'icon.ico'
    dst = Path(dst_path)

    print(f"Imagem fonte: {src}")
    img_main = _prepare_image(src, 'principal')

    # Procura imagem alternativa pra tamanhos pequenos.
    # Convencao: <basename>_small.png na mesma pasta da fonte.
    small_path = src.parent / f"{src.stem}_small{src.suffix}"
    img_small = None
    if small_path.exists():
        print(f"Imagem small: {small_path}")
        img_small = _prepare_image(small_path, 'small')
    else:
        print(f"  (nao achou {small_path.name} — usando principal pra "
              "todos os tamanhos)")

    # Tamanhos do .ico multi-resolucao
    SMALL_SIZES = [(16, 16), (32, 32), (48, 48)]
    LARGE_SIZES = [(64, 64), (128, 128), (256, 256)]

    # Pillow ICO writer aceita o param `sizes` mas redimensiona da
    # imagem principal. Pra usar imagens DIFERENTES por size, geramos
    # cada uma manualmente e salvamos via `append_images`.
    all_sizes = SMALL_SIZES + LARGE_SIZES
    images = []
    for size in all_sizes:
        src_img = img_small if (img_small is not None
                                 and size in SMALL_SIZES) else img_main
        resized = src_img.resize(size, Image.LANCZOS)
        images.append(resized)

    # Pillow >= 9.1: save com sizes derivados das imagens listadas.
    # Workaround pra usar imagens diferentes: salvamos a maior como
    # base e dependemos do Pillow respeitar sizes. Como Pillow nao
    # suporta multi-image-per-size diretamente no save padrao,
    # usamos abordagem alternativa: gerar via ICO writer manual
    # com bytestream PNG por size.
    _write_ico_multi(images, dst)
    print(f"OK: {dst} ({dst.stat().st_size:,} bytes)")

    # BMP 55x55 do wizard — usa imagem principal (com texto, mais info)
    bmp_path = dst.parent / 'icon_55.bmp'
    bmp_img = img_main.resize((55, 55), Image.LANCZOS)
    bg = Image.new('RGB', (55, 55), (10, 10, 20))
    bg.paste(bmp_img, (0, 0), bmp_img if bmp_img.mode == 'RGBA' else None)
    bg.save(bmp_path, format='BMP')
    print(f"OK: {bmp_path} ({bmp_path.stat().st_size:,} bytes)")

    return True


def _write_ico_multi(pil_images, dst):
    """Escreve um .ico multi-size com IMAGENS diferentes por size.

    Pillow.save(format='ICO') derive todos os sizes da mesma imagem
    base (so redimensiona). Pra ter imagens DIFERENTES por size,
    montamos manualmente o formato ICO:
      ICONDIR (6 bytes header)
      ICONDIRENTRY[N] (16 bytes cada, descrevendo offset+size)
      DATA[N] (PNGs ou BMPs concatenados)

    Cada size eh embarcada como PNG (suportado pelo Windows desde
    Vista, formato compacto pra icones grandes).
    """
    import io
    import struct

    # Header ICONDIR (6 bytes)
    # uint16 reserved=0, uint16 type=1 (icon), uint16 count
    n = len(pil_images)
    out = io.BytesIO()
    out.write(struct.pack('<HHH', 0, 1, n))

    # Calcula tamanhos PNG de cada imagem
    png_data = []
    for img in pil_images:
        buf = io.BytesIO()
        img.save(buf, format='PNG')
        png_data.append(buf.getvalue())

    # ICONDIRENTRY[N] (16 bytes cada): width, height, ncolors,
    # reserved, planes, bitcount, datasize, dataoffset.
    # width/height: 0 se >= 256, senao tamanho real
    header_size = 6 + 16 * n
    offset = header_size
    for img, data in zip(pil_images, png_data):
        w = img.size[0] if img.size[0] < 256 else 0
        h = img.size[1] if img.size[1] < 256 else 0
        out.write(struct.pack(
            '<BBBBHHII',
            w, h,         # width, height (0=256)
            0,            # ncolors (0 = no palette)
            0,            # reserved
            1,            # planes
            32,           # bitcount (32-bit RGBA)
            len(data),    # datasize
            offset,       # dataoffset
        ))
        offset += len(data)

    # Data
    for data in png_data:
        out.write(data)

    dst.write_bytes(out.getvalue())


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    src = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) > 2 else None
    ok = make_icon(src, dst)
    sys.exit(0 if ok else 1)
