"""Gera o banner lateral do wizard (164x314 BMP) a partir de uma imagem.

Uso:
    python make_wizard_banner.py <imagem.png>

Saida: installer/wizard_image.bmp
    164x314 BMP sem alpha, fundo dark #0a0a14 (mesmo tom do app),
    com a imagem centralizada na parte superior.

Requer: Pillow.

O Inno Setup usa essa imagem na area lateral esquerda das paginas
'Welcome' e 'Finish' do wizard. Tem que ser BMP 24-bit (sem alpha).
Dimensoes oficiais: 164x314 (modern style).
"""
import sys
from pathlib import Path


# Banner config
CANVAS_W = 164
CANVAS_H = 314
BG_COLOR = (10, 10, 20)        # #0a0a14, mesmo tom do app
IMAGE_MAX_W = 150              # imagem cabe em 150x150 (margem 7px lateral)
IMAGE_TOP_OFFSET = 25          # pixels do topo (deixa "respiro" superior)


def make_banner(src_path, dst_path=None):
    try:
        from PIL import Image
    except ImportError:
        print("ERRO: Pillow nao instalado. pip install pillow")
        return False

    src = Path(src_path)
    if not src.exists():
        print(f"ERRO: imagem nao existe: {src}")
        return False

    if dst_path is None:
        dst_path = Path(__file__).resolve().parent / 'wizard_image.bmp'
    dst = Path(dst_path)

    # Abre a imagem
    img = Image.open(src)
    print(f"Source: {src.name} {img.size} {img.mode}")
    if img.mode != 'RGBA':
        img = img.convert('RGBA')

    # Resize mantendo aspect ratio pra caber em IMAGE_MAX_W x IMAGE_MAX_W
    w, h = img.size
    scale = IMAGE_MAX_W / max(w, h)
    new_w = int(w * scale)
    new_h = int(h * scale)
    img_resized = img.resize((new_w, new_h), Image.LANCZOS)
    print(f"Resized pra: {new_w}x{new_h}")

    # Cria canvas vertical com fundo dark
    canvas = Image.new('RGB', (CANVAS_W, CANVAS_H), BG_COLOR)

    # Cola imagem centralizada horizontalmente, no topo (com offset)
    x = (CANVAS_W - new_w) // 2
    y = IMAGE_TOP_OFFSET + (IMAGE_MAX_W - new_h) // 2
    canvas.paste(img_resized, (x, y), img_resized)
    print(f"Posicionada em: ({x}, {y})")

    # Salva como BMP 24-bit (sem alpha — Inno Setup nao aceita 32-bit)
    canvas.save(dst, format='BMP')
    print(f"OK: {dst} ({dst.stat().st_size:,} bytes)")
    return True


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    src = sys.argv[1]
    dst = sys.argv[2] if len(sys.argv) > 2 else None
    ok = make_banner(src, dst)
    sys.exit(0 if ok else 1)
