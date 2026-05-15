"""Build release headless — mesma logica de build_release.py sem UI Tk.
Uso: python build_release_headless.py <version>"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
# installer/ tem make_icon.py — adicionado ao path pra import direto
sys.path.insert(0, str(HERE / 'installer'))

from build_release import (
    BUILD_DIR, read_current_version, write_version, parse_version,
    validate_version, step_check_prereqs, step_clean_artifacts,
    step_inject_pubkey_hash, step_restore_metacluster,
    step_compile_inno, step_build_release_zip, step_sign_zip,
    copy_setup_to_release,
)


def log(msg):
    print(msg, flush=True)


def step_regenerate_icons():
    """Regenera installer/icon.ico e icon_55.bmp a partir de
    icons/alien.png. Roda a CADA build pra que mudancas na imagem
    fonte sejam refletidas automaticamente.

    Se a imagem fonte nao existe, mantem os icones atuais (no-op).
    Se Pillow nao esta instalado, avisa e segue (Inno aceita ficar
    sem icone customizado).
    """
    src = HERE / 'icons' / 'alien.png'
    if not src.exists():
        log(f"[ICON] {src} nao existe — mantendo icones atuais")
        return True
    try:
        from make_icon import make_icon as _make_icon
    except ImportError as e:
        log(f"[ICON] AVISO: nao importou make_icon ({e}) — pula regen")
        return False
    log(f"[ICON] regenerando installer/icon.ico de {src.name}...")
    dst = HERE / 'installer' / 'icon.ico'
    ok = _make_icon(str(src), str(dst))
    if not ok:
        log("[ICON] AVISO: regen falhou — usando icones existentes")
    return bool(ok)


def main():
    if len(sys.argv) < 2:
        version = read_current_version()
        log(f"Sem versao na CLI — usando VERSION.txt: {version}")
    else:
        version = sys.argv[1].strip().lstrip('v')
    if not validate_version(version):
        log(f"ERRO: versao invalida: {version!r}")
        return 2

    log(f"=== Build headless v{version} ===")

    # Regenera icones DA fonte (icons/alien.png) — garante que mudancas
    # na imagem fonte sao refletidas no setup sem rebuilds manuais.
    step_regenerate_icons()

    warns = step_check_prereqs(log)
    critical = [w for w in warns if 'ISCC' in w or 'private_key' in w]
    if critical:
        log("BUILD ABORTADO — pre-reqs criticos faltando:")
        for w in critical:
            log(f"  - {w}")
        return 3
    if warns:
        log("Avisos nao-criticos:")
        for w in warns:
            log(f"  - {w}")

    cur = read_current_version()
    if cur != version:
        log(f"[VERSION] {cur} -> {version}")
        write_version(version)
    else:
        log(f"[VERSION] mantendo {version}")

    step_clean_artifacts(version, log)

    original_mc = step_inject_pubkey_hash(log)
    try:
        setup_exe = step_compile_inno(version, log)
        if not setup_exe:
            log("BUILD FALHOU (Inno Setup)")
            return 4
        zip_path = step_build_release_zip(version, log)
        if not zip_path:
            log("BUILD FALHOU (zip)")
            return 5
    finally:
        step_restore_metacluster(original_mc, log)

    sig_path = step_sign_zip(zip_path, log)
    if not sig_path:
        log("AVISO: zip sem assinatura — clientes vao bloquear esse update")

    copy_setup_to_release(setup_exe, version, log)

    rel_dir = BUILD_DIR / f'release_v{version}'
    log("")
    log("=== BUILD COMPLETO ===")
    log(f"  Setup:   {setup_exe}")
    log(f"  Release: {rel_dir}")
    log("")
    log("Artefatos:")
    for p in sorted(rel_dir.glob('*')):
        log(f"  {p.name}  ({p.stat().st_size:,} bytes)")
    return 0


if __name__ == '__main__':
    sys.exit(main())
