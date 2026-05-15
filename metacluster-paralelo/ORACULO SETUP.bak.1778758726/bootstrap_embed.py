"""Bootstrap Python embedded com Tkinter + deps pra empacotar no setup.

Roda 1x (ou quando mudar deps/versao Python). Gera build/python_embed/
contendo Python 3.13 standalone + Tkinter + todos wheels do
requirements.txt instalados. ISS empacota tudo direto.

Cliente final (PC novo, sem Python instalado): clica setup.exe -> instala ->
abre MetaCluster -> launcher.vbs invoca {app}\\python\\pythonw.exe -> roda.

Etapas:
    1. Baixa python-3.13.X-embed-amd64.zip da python.org
    2. Extrai pra build/python_embed/
    3. Edita python313._pth (descomenta `import site`)
    4. Baixa get-pip.py + instala pip
    5. pip install -r requirements.txt --target Lib/site-packages
    6. Pra Tkinter: instala Python 3.13 full silent num temp dir,
       copia tcl/, _tkinter.pyd, tcl86t.dll, tk86t.dll, lib/tkinter,
       remove a instalacao temp.
    7. Verifica: roda python.exe -c "import tkinter, requests, ..."

Custo: ~5min na primeira run (downloads). Reusa cache se ja baixou.
Tamanho final do build/python_embed/: ~50MB descompactado.
"""
import os
import re
import sys
import shutil
import urllib.request
import urllib.error
import subprocess
import zipfile
from pathlib import Path

# ============================================================
# Config
# ============================================================

PYTHON_VERSION = "3.13.1"  # versao alvo do embedded
HERE = Path(__file__).resolve().parent
BUILD_DIR = HERE / 'build'
EMBED_DIR = BUILD_DIR / 'python_embed'
CACHE_DIR = BUILD_DIR / '_bootstrap_cache'
REQ_FILE = HERE / 'requirements.txt'

PYTHON_EMBED_URL = (
    f"https://www.python.org/ftp/python/{PYTHON_VERSION}/"
    f"python-{PYTHON_VERSION}-embed-amd64.zip"
)
PYTHON_FULL_URL = (
    f"https://www.python.org/ftp/python/{PYTHON_VERSION}/"
    f"python-{PYTHON_VERSION}-amd64.exe"
)
GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"

# Pra extrair o major.minor (ex: 313) pro nome do _pth
_VER_PARTS = PYTHON_VERSION.split('.')
PYTHON_MAJOR_MINOR = f"{_VER_PARTS[0]}{_VER_PARTS[1]}"  # ex: "313"
PTH_FILENAME = f"python{PYTHON_MAJOR_MINOR}._pth"


# ============================================================
# Helpers
# ============================================================

def log(msg):
    print(msg, flush=True)


def download(url, dest):
    """Baixa url -> dest. Cacheia: se dest existe, skip."""
    dest = Path(dest)
    if dest.exists() and dest.stat().st_size > 0:
        log(f"  cache hit: {dest.name} ({dest.stat().st_size:,} bytes)")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    log(f"  baixando {url}")
    log(f"    -> {dest}")
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            data = r.read()
        dest.write_bytes(data)
        log(f"    OK ({len(data):,} bytes)")
        return dest
    except urllib.error.URLError as e:
        log(f"    ERRO download: {e}")
        raise


def run(cmd, cwd=None, check=True, capture=False):
    """Roda subprocess. Retorna (returncode, stdout, stderr)."""
    log(f"  $ {' '.join(str(c) for c in cmd)}")
    proc = subprocess.run(
        cmd, cwd=str(cwd) if cwd else None,
        capture_output=capture, text=True, timeout=600)
    if check and proc.returncode != 0:
        if capture:
            log(f"    stdout: {proc.stdout[-500:]}")
            log(f"    stderr: {proc.stderr[-500:]}")
        raise RuntimeError(
            f"Comando falhou (rc={proc.returncode}): {cmd}")
    return proc.returncode, proc.stdout if capture else '', \
           proc.stderr if capture else ''


# ============================================================
# Steps
# ============================================================

def step_extract_python_embed():
    """Etapas 1-3: download + extract + enable site-packages."""
    log("[1/6] Baixando Python embedded...")
    embed_zip = CACHE_DIR / f'python-{PYTHON_VERSION}-embed-amd64.zip'
    download(PYTHON_EMBED_URL, embed_zip)

    log("[2/6] Extraindo pra build/python_embed/...")
    if EMBED_DIR.exists():
        shutil.rmtree(EMBED_DIR)
    EMBED_DIR.mkdir(parents=True)
    with zipfile.ZipFile(embed_zip) as z:
        z.extractall(EMBED_DIR)
    log(f"  extraido: {sum(1 for _ in EMBED_DIR.rglob('*'))} arquivos")

    log("[3/6] Habilitando import site no _pth...")
    pth = EMBED_DIR / PTH_FILENAME
    if not pth.exists():
        # fallback: procura qualquer _pth
        candidates = list(EMBED_DIR.glob('python*._pth'))
        if not candidates:
            raise RuntimeError(f"_pth nao encontrado em {EMBED_DIR}")
        pth = candidates[0]
        log(f"  usando {pth.name}")
    content = pth.read_text(encoding='utf-8')
    # descomenta linha "#import site"
    new_content = re.sub(r'^#\s*import\s+site\s*$',
                          'import site', content, flags=re.MULTILINE)
    if new_content == content:
        # ja descomentado ou formato diferente — adiciona no final
        if 'import site' not in content:
            new_content = content.rstrip() + '\nimport site\n'
        else:
            log("  ja habilitado")
            return
    pth.write_text(new_content, encoding='utf-8')
    log(f"  {pth.name} atualizado")


def step_install_pip():
    """Etapa 4: instala pip no embedded."""
    log("[4/6] Instalando pip no Python embedded...")
    get_pip = CACHE_DIR / 'get-pip.py'
    download(GET_PIP_URL, get_pip)
    py_exe = EMBED_DIR / 'python.exe'
    run([str(py_exe), str(get_pip), '--no-warn-script-location'],
        cwd=EMBED_DIR)
    # Verifica
    rc, out, err = run([str(py_exe), '-m', 'pip', '--version'],
                        capture=True, check=False)
    log(f"  pip: {out.strip()}")


def step_install_deps():
    """Etapa 5: instala wheels do requirements.txt."""
    log("[5/6] Instalando deps do requirements.txt...")
    if not REQ_FILE.exists():
        raise RuntimeError(f"requirements.txt nao encontrado: {REQ_FILE}")
    py_exe = EMBED_DIR / 'python.exe'
    target = EMBED_DIR / 'Lib' / 'site-packages'
    target.mkdir(parents=True, exist_ok=True)
    run([str(py_exe), '-m', 'pip', 'install',
         '-r', str(REQ_FILE),
         '--target', str(target),
         '--no-warn-script-location',
         '--upgrade'])
    # Lista o que ficou instalado
    if target.exists():
        installed = [d.name for d in target.iterdir()
                     if d.is_dir() and not d.name.endswith('.dist-info')]
        log(f"  pacotes instalados: {len(installed)}")
        for name in sorted(installed)[:20]:
            log(f"    - {name}")


def _find_existing_python_full():
    """Procura Python {PYTHON_MAJOR_MINOR} ja instalado pra reaproveitar
    Tkinter. Tenta `py -3.13`, depois paths comuns. Retorna Path do prefix
    (ex: C:/Users/.../Python313) ou None."""
    # Estrategia 1: py launcher (mais confiavel se existe)
    try:
        rc, out, _ = run(
            ['py', f'-{_VER_PARTS[0]}.{_VER_PARTS[1]}',
             '-c', 'import sys; print(sys.prefix)'],
            capture=True, check=False)
        if rc == 0 and out.strip():
            p = Path(out.strip())
            if (p / 'python.exe').exists():
                return p
    except Exception:
        pass
    # Estrategia 2: paths comuns
    candidates = [
        Path(f"C:/Python{PYTHON_MAJOR_MINOR}"),
        Path(os.environ.get('LOCALAPPDATA', '')) /
            f'Programs/Python/Python{PYTHON_MAJOR_MINOR}',
        Path(os.environ.get('PROGRAMFILES', '')) /
            f'Python{PYTHON_MAJOR_MINOR}',
        Path(os.environ.get('PROGRAMFILES(X86)', '')) /
            f'Python{PYTHON_MAJOR_MINOR}',
    ]
    for p in candidates:
        if p and (p / 'python.exe').exists():
            return p
    return None


def step_install_python_full_for_tkinter():
    """Etapa 6a: localiza ou instala Python {PYTHON_VERSION} full pra
    extrair Tkinter.

    Estrategia:
    1. Reaproveita instalacao Python 3.13 ja existente no sistema
       (busca via `py -3.13` e paths padrao).
    2. Se nao achou, baixa e instala silent num temp dir.

    O Python embeddable NAO inclui Tkinter — tcl/tk + _tkinter.pyd vem
    so na instalacao completa.
    """
    # Tenta reaproveitar instalacao existente primeiro
    existing = _find_existing_python_full()
    if existing is not None:
        log(f"[6a/6] Python {PYTHON_MAJOR_MINOR} ja instalado em {existing}")
        log("  reutilizando pra extrair Tkinter (nao precisa baixar)")
        return existing

    log(f"[6a/6] Python {PYTHON_MAJOR_MINOR} nao encontrado no sistema")
    log("[6a/6] Baixando Python full installer pra extrair Tkinter...")
    full_dir = BUILD_DIR / '_python_full_temp'
    if (full_dir / 'python.exe').exists():
        log(f"  cache: Python full em {full_dir}")
        return full_dir
    installer = CACHE_DIR / f'python-{PYTHON_VERSION}-amd64.exe'
    download(PYTHON_FULL_URL, installer)
    log(f"[6a/6] Instalando Python {PYTHON_VERSION} full em temp dir (silent)...")
    if full_dir.exists():
        shutil.rmtree(full_dir, ignore_errors=True)
    full_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(installer),
        '/quiet',
        'InstallAllUsers=0',
        'PrependPath=0',
        'AssociateFiles=0',
        'Shortcuts=0',
        'Include_doc=0',
        'Include_launcher=0',
        'InstallLauncherAllUsers=0',
        'Include_test=0',
        'Include_dev=0',
        'CompileAll=0',
        f'TargetDir={full_dir}',
    ]
    rc, out, err = run(cmd, capture=True, check=False)
    if rc != 0:
        log(f"  installer rc={rc}")
        log(f"  stdout: {out[-500:]}")
        log(f"  stderr: {err[-500:]}")
        if rc == 1638:
            raise RuntimeError(
                f"Installer rc=1638 (outra versao do Python {PYTHON_MAJOR_MINOR} "
                f"ja instalada). Mas _find_existing_python_full() nao detectou. "
                f"Tente 'py -{_VER_PARTS[0]}.{_VER_PARTS[1]} -c \"import sys; print(sys.prefix)\"'")
        raise RuntimeError(f"Python full installer falhou (rc={rc})")
    if not (full_dir / 'python.exe').exists():
        raise RuntimeError(
            f"Python full nao instalou em {full_dir} "
            "(installer terminou mas python.exe nao existe)")
    log(f"  OK: {full_dir / 'python.exe'}")
    return full_dir


def step_copy_tkinter():
    """Etapa 6b: copia Tkinter (tcl + DLLs + lib) pro embedded."""
    log("[6b/6] Copiando Tkinter pro embedded...")
    full_dir = step_install_python_full_for_tkinter()

    # 1) tcl/ folder (raiz da instalacao full)
    src_tcl = full_dir / 'tcl'
    dst_tcl = EMBED_DIR / 'tcl'
    if src_tcl.exists():
        if dst_tcl.exists():
            shutil.rmtree(dst_tcl)
        shutil.copytree(src_tcl, dst_tcl)
        log(f"  copiado tcl/ ({sum(1 for _ in dst_tcl.rglob('*'))} arquivos)")
    else:
        log(f"  AVISO: {src_tcl} nao existe — pode quebrar Tkinter")

    # 2) DLLs/_tkinter.pyd, tcl86t.dll, tk86t.dll, zlib1.dll
    dlls_src = full_dir / 'DLLs'
    needed_dlls = ['_tkinter.pyd', 'tcl86t.dll', 'tk86t.dll', 'zlib1.dll']
    for name in needed_dlls:
        src = dlls_src / name
        if src.exists():
            dst = EMBED_DIR / name  # embedded usa mesmo dir do python.exe
            shutil.copy2(src, dst)
            log(f"  copiado {name}")
        else:
            log(f"  AVISO: {name} nao encontrado em {dlls_src}")

    # 3) Lib/tkinter/ + Lib/idlelib/ (idlelib nao e necessario, so tkinter)
    lib_src = full_dir / 'Lib'
    site_packages = EMBED_DIR / 'Lib' / 'site-packages'
    # Tkinter pode ir em Lib/site-packages/tkinter (junto com pip deps)
    src_tk = lib_src / 'tkinter'
    if src_tk.exists():
        dst_tk = site_packages / 'tkinter'
        if dst_tk.exists():
            shutil.rmtree(dst_tk)
        shutil.copytree(src_tk, dst_tk,
                         ignore=shutil.ignore_patterns('__pycache__'))
        log(f"  copiado tkinter/ ({sum(1 for _ in dst_tk.rglob('*'))} arquivos)")
    else:
        log(f"  AVISO: {src_tk} nao existe")


def step_cleanup_temp():
    """Remove instalacao Python full temp (libera ~100MB)."""
    full_dir = BUILD_DIR / '_python_full_temp'
    if full_dir.exists():
        log("[cleanup] removendo Python full temp...")
        try:
            shutil.rmtree(full_dir)
            log("  OK")
        except Exception as e:
            log(f"  AVISO: nao removeu {full_dir}: {e}")


def step_verify():
    """Verifica que imports criticos funcionam no embedded."""
    log("[verify] Testando imports no Python embedded...")
    py_exe = EMBED_DIR / 'python.exe'
    test_code = (
        "import sys; "
        "import tkinter; "
        "import requests; "
        "import cryptography; "
        "import psutil; "
        "import numpy; "
        "import MetaTrader5; "
        "print(f'Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro} OK'); "
        "print(f'tkinter {tkinter.TkVersion}, requests {requests.__version__}'); "
        "print(f'numpy {numpy.__version__}, MT5 {MetaTrader5.__version__}'); "
    )
    rc, out, err = run([str(py_exe), '-c', test_code],
                        capture=True, check=False)
    if rc != 0:
        log(f"  FALHOU (rc={rc})")
        log(f"  stdout: {out}")
        log(f"  stderr: {err}")
        raise RuntimeError("Imports falharam — embedded incompleto")
    for line in out.strip().splitlines():
        log(f"  {line}")


def step_size_report():
    """Mostra tamanho do build/python_embed/."""
    total = sum(p.stat().st_size for p in EMBED_DIR.rglob('*') if p.is_file())
    log(f"[size] build/python_embed/ = {total / 1024 / 1024:.1f} MB "
        f"({sum(1 for _ in EMBED_DIR.rglob('*'))} arquivos)")


# ============================================================
# Main
# ============================================================

def main():
    log(f"=== Bootstrap Python {PYTHON_VERSION} embedded ===")
    log(f"  HERE: {HERE}")
    log(f"  EMBED_DIR: {EMBED_DIR}")
    log(f"  REQ_FILE: {REQ_FILE}")
    log("")

    if not REQ_FILE.exists():
        log(f"ERRO: {REQ_FILE} nao existe")
        return 2

    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    try:
        step_extract_python_embed()
        step_install_pip()
        step_install_deps()
        step_copy_tkinter()
        step_verify()
        step_cleanup_temp()
        step_size_report()
        log("")
        log("=== BOOTSTRAP OK ===")
        log(f"Python embedded pronto em {EMBED_DIR}")
        log("Agora roda: python build_release_headless.py 1.0.6")
        return 0
    except Exception as e:
        import traceback
        log(f"=== ERRO: {e} ===")
        log(traceback.format_exc())
        return 1


if __name__ == '__main__':
    sys.exit(main())
