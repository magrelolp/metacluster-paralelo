"""Build Release — UI grafica pra gerar setup.exe + release zip do MetaCluster.

Fluxo:
    1. Mostra versao atual (VERSION.txt)
    2. Pede nova versao
    3. Ao clicar BUILD:
        a. Valida pre-requisitos (ISCC, chaves, DLL)
        b. Atualiza VERSION.txt
        c. Limpa artefatos antigos (build/installer_out/, build/release_v*)
        d. Compila Inno Setup → setup.exe
        e. Empacota release zip (METACLUSTER SETUP/ + deps de Oraculo.py)
        f. Assina zip com private_key.pem (RSA SHA256) → .sig
        g. Habilita botoes "Abrir Setup" e "Abrir Release"
    4. Logs em tempo real numa text area
"""
import os
import sys
import shutil
import zipfile
import hashlib
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path

# ============================================================
# Config
# ============================================================

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent  # DADOS CLUSTERS TERMINAL
VERSION_FILE = HERE / 'VERSION.txt'
ISS_FILE = HERE / 'installer' / 'MetaCluster.iss'
PRIV_KEY = HERE / 'server' / 'private_key.pem'
DLL_FILE = HERE / 'native' / 'core_engine.dll'
PUB_KEY = HERE / 'public_key.pem'
BUILD_DIR = HERE / 'build'
INSTALLER_OUT = BUILD_DIR / 'installer_out'

# Caminhos comuns onde Inno Setup ISCC.exe pode estar instalado
ISCC_CANDIDATES = [
    Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files (x86)\Inno Setup 5\ISCC.exe"),
    Path(r"C:\Program Files\Inno Setup 5\ISCC.exe"),
]

# Arquivos do METACLUSTER SETUP que VAO no release zip (excluding server/build/installer)
# Agora self-contained: Engine_master + deps moram aqui dentro.
SETUP_INCLUDE_DIRS = ['license', 'telemetry', 'native', 'updater',
                       # AddOn + Indicator C# pro NinjaTrader 8.
                       # Cliente que escolher NT precisa copiar os .cs
                       # manualmente pro Documents/NinjaTrader 8/bin/Custom/.
                       'ninjatrader']
SETUP_INCLUDE_FILES = [
    'MetaCluster.py',
    'Engine_master.py',
    'super_terminal.py',
    'order_executor.py',
    'cluster_strategy.py',
    'delta_ideal.py',
    'migrations.py',  # framework de migrations pos-update (1.0.12+)
    'copy_client.py',  # COPY trading WebSocket client (1.0.36+)
    # TradingAdapter (Fase 4 — abstracao MT5 vs NinjaTrader)
    'trading_adapter.py',
    'mt5_adapter.py',
    'nt_adapter.py',
    'config.json.example',
    'public_key.pem',
    'VERSION.txt',
    'requirements.txt',
    'README.md',
    # Launchers — incluidos no zip do release pra updates via github_updater
    'installer/MetaCluster_launcher.vbs',
    'installer/MetaCluster_launcher.bat',
    # Icone — auto-update entrega icon.ico novo. Migration de boot
    # recria atalho do desktop apontando pra ele se versao mudou.
    'installer/icon.ico',
    # Icones do prompt de escolha de plataforma no boot (Fase 4b).
    # Opcionais — sem eles, dialogo usa texto fallback 'MT5' e 'NT'.
    'installer/platform_mt5.png',
    'installer/platform_nt.png',
]

# Vazio agora — tudo self-contained em METACLUSTER SETUP.
PARENT_INCLUDE_FILES = []


# ============================================================
# Helpers
# ============================================================

def find_iscc():
    """Procura ISCC.exe nos caminhos conhecidos."""
    for p in ISCC_CANDIDATES:
        if p.exists():
            return p
    return None


def read_current_version():
    try:
        return normalize_version(VERSION_FILE.read_text(encoding='utf-8').strip())
    except Exception:
        return '0.0.0'


def write_version(version):
    VERSION_FILE.write_text(version + '\n', encoding='utf-8')


def parse_version(v):
    """'1.2.3' → (1,2,3). 'v1.2.3' → (1,2,3)."""
    v = str(v).strip().lstrip('\ufeff').lstrip('v')
    parts = v.split('.')
    # Compat legado: "1.028" = "1.0.28". O build nunca deve propagar
    # esse formato, mas precisa le-lo corretamente se existir em disco.
    if (len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit()
            and len(parts[1]) == 3 and parts[1].startswith('0')):
        return (int(parts[0]), int(parts[1][0]), int(parts[1][1:]))
    out = []
    for p in parts:
        digits = ''
        for c in p:
            if c.isdigit():
                digits += c
            else:
                break
        out.append(int(digits) if digits else 0)
    while len(out) < 3:
        out.append(0)
    return tuple(out[:3])


def normalize_version(v):
    major, minor, patch = parse_version(v)
    return f"{major}.{minor}.{patch}"


def validate_version(s):
    """True se string e formato semver basico (X.Y.Z) com numeros."""
    s = s.strip().lstrip('\ufeff').lstrip('v')
    parts = s.split('.')
    if len(parts) != 3:
        return False
    return all(p.isdigit() for p in parts)


# ============================================================
# Build steps
# ============================================================

def step_inject_pubkey_hash(log):
    """Calcula SHA256 da public_key.pem e injeta em MetaCluster.py
    (anti-pirata: cliente valida que public_key nao foi adulterada).

    Roda ANTES do zip + ISCC, modificando MetaCluster.py in-place.
    Reverte ao final do build pra nao deixar source modificado.
    """
    import hashlib
    import re
    pubkey = HERE / 'public_key.pem'
    if not pubkey.exists():
        log("[HASH] public_key.pem nao existe — pula injecao")
        return None
    h = hashlib.sha256(pubkey.read_bytes()).hexdigest()
    log(f"[HASH] public_key SHA256 = {h[:32]}...")

    mc_path = HERE / 'MetaCluster.py'
    original = mc_path.read_text(encoding='utf-8')
    pattern = r'_EXPECTED_PUBKEY_SHA256 = (None|"[a-fA-F0-9]+")'
    if not re.search(pattern, original):
        log("[HASH] AVISO: marcador _EXPECTED_PUBKEY_SHA256 nao "
            "encontrado — pula")
        return None
    modified = re.sub(pattern,
                       f'_EXPECTED_PUBKEY_SHA256 = "{h}"',
                       original, count=1)
    mc_path.write_text(modified, encoding='utf-8')
    log("[HASH] hash injetado em MetaCluster.py")
    return original  # pra restaurar depois


def step_restore_metacluster(original_text, log):
    """Restaura MetaCluster.py original (apos inject_pubkey_hash)."""
    if original_text is None:
        return
    try:
        (HERE / 'MetaCluster.py').write_text(original_text, encoding='utf-8')
        log("[HASH] MetaCluster.py restaurado (source dev sem hash)")
    except Exception as e:
        log(f"[HASH] AVISO: nao consegui restaurar MetaCluster.py: {e}")


def step_clean_artifacts(version, log):
    """Remove setup.exe antigos e pasta release_v* antiga (mesma version)."""
    log(f"[CLEAN] limpando artefatos antigos...")
    INSTALLER_OUT.mkdir(parents=True, exist_ok=True)
    # Remove setup.exe da MESMA versao (re-build)
    for f in INSTALLER_OUT.glob(f"MetaCluster_Setup_{version}*.exe"):
        try:
            f.unlink()
            log(f"  removido: {f.name}")
        except Exception as e:
            log(f"  AVISO: nao removeu {f.name}: {e}")
    # Remove release_v{version}/ se existir
    rel_dir = BUILD_DIR / f'release_v{version}'
    if rel_dir.exists():
        try:
            shutil.rmtree(rel_dir)
            log(f"  removido: {rel_dir.name}/")
        except Exception as e:
            log(f"  AVISO: nao removeu {rel_dir.name}: {e}")


def step_check_prereqs(log):
    """Valida pre-reqs. Retorna lista de avisos (vazia = ok)."""
    warnings = []
    iscc = find_iscc()
    if not iscc:
        warnings.append(
            "Inno Setup nao encontrado. Instale de https://jrsoftware.org/isdl.php "
            f"em uma destas pastas: {[str(p) for p in ISCC_CANDIDATES]}")
    else:
        log(f"[CHECK] ISCC: {iscc}")
    if not PRIV_KEY.exists():
        warnings.append(
            f"private_key.pem nao encontrado em {PRIV_KEY}. "
            "Rode: cd license && python crypto.py genkey, depois move pra server/")
    else:
        log(f"[CHECK] private_key.pem: OK")
    if not PUB_KEY.exists():
        warnings.append(
            f"public_key.pem nao encontrado em {PUB_KEY}. "
            "Necessario pro client validar tokens.")
    else:
        log(f"[CHECK] public_key.pem: OK")
    if not DLL_FILE.exists():
        warnings.append(
            f"core_engine.dll nao encontrado em {DLL_FILE}. "
            "Compile com: cd native && build_dll.bat (ou build_dll_mingw.bat)")
    else:
        log(f"[CHECK] core_engine.dll: OK")
    if not ISS_FILE.exists():
        warnings.append(f"MetaCluster.iss nao encontrado em {ISS_FILE}.")
    # Icones (icon.ico + icon_55.bmp do wizard)
    icon_ico = ISS_FILE.parent / 'icon.ico'
    icon_bmp = ISS_FILE.parent / 'icon_55.bmp'
    if not icon_ico.exists() or not icon_bmp.exists():
        warnings.append(
            f"Icone faltando em {icon_ico.parent}.\n"
            f"  Gere com: python installer/make_icon.py "
            f"caminho/da/sua/imagem.png\n"
            f"  (precisa de Pillow: pip install pillow)\n"
            f"  Sem isso o setup vira sem icone customizado.")
    else:
        log(f"[CHECK] icon.ico + icon_55.bmp: OK")
    return warnings


def step_compile_inno(version, log):
    """Roda ISCC.exe. Retorna path do .exe gerado ou None."""
    iscc = find_iscc()
    if not iscc:
        log("[ERRO] ISCC.exe nao disponivel")
        return None
    log(f"[INNO] compilando setup com ISCC...")
    cmd = [
        str(iscc),
        f"/DMyAppVersion={version}",
        str(ISS_FILE),
    ]
    log(f"  cmd: {' '.join(cmd)}")
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=300)
        if proc.returncode != 0:
            log(f"[ERRO] ISCC retornou {proc.returncode}")
            log(f"  stdout: {proc.stdout[-500:]}")
            log(f"  stderr: {proc.stderr[-500:]}")
            return None
        log(f"  ISCC OK")
    except subprocess.TimeoutExpired:
        log("[ERRO] ISCC timeout (>5min)")
        return None
    except Exception as e:
        log(f"[ERRO] ISCC excecao: {e}")
        return None
    # Acha o .exe gerado
    candidates = list(INSTALLER_OUT.glob(f"MetaCluster_Setup_{version}*.exe"))
    if not candidates:
        log(f"[ERRO] setup.exe nao encontrado em {INSTALLER_OUT}")
        return None
    setup_exe = candidates[0]
    log(f"[INNO] setup gerado: {setup_exe.name} ({setup_exe.stat().st_size:,} bytes)")
    return setup_exe


def step_build_release_zip(version, log):
    """Empacota release zip. Retorna path do zip ou None."""
    rel_dir = BUILD_DIR / f'release_v{version}'
    rel_dir.mkdir(parents=True, exist_ok=True)
    zip_path = rel_dir / f'MetaCluster_{version}.zip'
    log(f"[ZIP] criando {zip_path.name}...")
    try:
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            # Arquivos sem prefixo de pasta (vao pra raiz do zip).
            # IMPORTANTE: zip pre-1.0.12 tinha prefixo "METACLUSTER SETUP/"
            # mas o github_updater extraia com `z.extract(member, dir)`
            # SEM strip do prefixo, fazendo arquivos pararem em
            # `{app}/METACLUSTER SETUP/...` em vez de `{app}/...` (raiz).
            # Como Inno Setup instala em `{app}/` (raiz), auto-update
            # ficava no folder errado e nao tomava efeito ate setup.exe
            # novo. Fix: zip sem prefixo. Updater do cliente em 1.0.11-
            # tambem extrai certo (member ja na raiz).
            for f in SETUP_INCLUDE_FILES:
                src = HERE / f
                if not src.exists():
                    log(f"  AVISO: faltando {f}")
                    continue
                z.write(src, arcname=f)
            for d in SETUP_INCLUDE_DIRS:
                src_dir = HERE / d
                if not src_dir.exists():
                    log(f"  AVISO: faltando dir {d}/")
                    continue
                for sub in src_dir.rglob('*'):
                    if sub.is_dir():
                        continue
                    # Skip caches
                    if '__pycache__' in sub.parts:
                        continue
                    if sub.suffix in ('.pyc', '.pyo', '.pdb', '.exp', '.lib'):
                        continue
                    rel = sub.relative_to(HERE)
                    z.write(sub, arcname=rel.as_posix())
            # Arquivos do PARENT (Oraculo.py + deps) — vai pra raiz do zip
            for f in PARENT_INCLUDE_FILES:
                src = PARENT / f
                if not src.exists():
                    log(f"  AVISO: faltando {f}")
                    continue
                z.write(src, arcname=f)
        log(f"  zip OK: {zip_path.stat().st_size:,} bytes")
    except Exception as e:
        log(f"[ERRO] empacotando zip: {e}")
        return None
    return zip_path


def step_sign_zip(zip_path, log):
    """Assina SHA256(zip) com private_key.pem. Salva .sig ao lado."""
    if not PRIV_KEY.exists():
        log("[ERRO] private_key.pem nao existe — sem assinatura")
        return None
    log(f"[SIGN] gerando assinatura RSA SHA256...")
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        # Hash do zip
        h = hashlib.sha256()
        with open(zip_path, 'rb') as f:
            for chunk in iter(lambda: f.read(65536), b''):
                h.update(chunk)
        digest = h.digest()
        # Sign
        with open(PRIV_KEY, 'rb') as f:
            priv = serialization.load_pem_private_key(f.read(), password=None)
        signature = priv.sign(digest, padding.PKCS1v15(), hashes.SHA256())
        sig_path = zip_path.with_suffix(zip_path.suffix + '.sig')
        sig_path.write_bytes(signature)
        log(f"  sig OK: {sig_path.name} ({len(signature)} bytes)")
        return sig_path
    except Exception as e:
        log(f"[ERRO] assinando: {e}")
        return None


def copy_setup_to_release(setup_exe, version, log):
    """Copia o setup.exe pra dentro da pasta release_v{version}/."""
    rel_dir = BUILD_DIR / f'release_v{version}'
    rel_dir.mkdir(parents=True, exist_ok=True)
    dst = rel_dir / setup_exe.name
    try:
        shutil.copy2(setup_exe, dst)
        log(f"[COPY] setup copiado pra {dst}")
        return dst
    except Exception as e:
        log(f"[AVISO] nao copiou setup pra release_dir: {e}")
        return None


def open_folder(path):
    """Abre pasta no Explorer (Windows)."""
    try:
        os.startfile(str(path))
    except Exception:
        try:
            subprocess.Popen(['explorer', str(path)])
        except Exception:
            pass


# ============================================================
# UI
# ============================================================

class BuildReleaseUI:
    def __init__(self, root):
        self.root = root
        root.title("MetaCluster — Build Release")
        root.geometry("700x540")
        root.configure(bg='#0a0a14')
        self._setup_paths = None
        self._release_dir = None

        # Header
        tk.Label(root, text="METACLUSTER — BUILD RELEASE",
                 font=('Consolas', 14, 'bold'),
                 bg='#0a0a14', fg='#ffaa00').pack(pady=(10, 4))

        # Versao atual
        cur = read_current_version()
        info_frame = tk.Frame(root, bg='#0a0a14')
        info_frame.pack(fill='x', padx=14)
        tk.Label(info_frame, text="Versao atual:",
                 font=('Consolas', 10), bg='#0a0a14',
                 fg='#888').pack(side='left')
        tk.Label(info_frame, text=cur,
                 font=('Consolas', 12, 'bold'),
                 bg='#0a0a14', fg='#44ff44').pack(side='left', padx=6)

        # Nova versao
        new_frame = tk.Frame(root, bg='#0a0a14')
        new_frame.pack(fill='x', padx=14, pady=(8, 4))
        tk.Label(new_frame, text="Nova versao:",
                 font=('Consolas', 10), bg='#0a0a14',
                 fg='#888').pack(side='left')
        # Sugestao auto: bump patch
        try:
            major, minor, patch = parse_version(cur)
            suggested = f"{major}.{minor}.{patch + 1}"
        except Exception:
            suggested = '1.0.0'
        self.new_ver_var = tk.StringVar(value=suggested)
        tk.Entry(new_frame, textvariable=self.new_ver_var, width=12,
                 font=('Consolas', 12, 'bold'),
                 bg='#1a1a2e', fg='#88ccff', insertbackground='#fff',
                 relief='flat').pack(side='left', padx=6)
        tk.Label(new_frame, text="(formato: X.Y.Z)",
                 font=('Consolas', 8), bg='#0a0a14',
                 fg='#555').pack(side='left', padx=4)

        # Botao BUILD
        self.btn_build = tk.Button(
            root, text="🔨 BUILD SETUP + RELEASE",
            font=('Consolas', 11, 'bold'),
            bg='#1a4a1a', fg='#44ff44', relief='flat',
            padx=20, pady=8,
            command=self._on_build)
        self.btn_build.pack(pady=8)

        # Log area
        log_frame = tk.Frame(root, bg='#0a0a14')
        log_frame.pack(fill='both', expand=True, padx=14, pady=4)
        tk.Label(log_frame, text="LOG:",
                 font=('Consolas', 9, 'bold'),
                 bg='#0a0a14', fg='#888').pack(anchor='w')
        log_inner = tk.Frame(log_frame, bg='#0a0a14')
        log_inner.pack(fill='both', expand=True)
        self.log_text = tk.Text(log_inner, height=14,
                                 bg='#000000', fg='#cccccc',
                                 font=('Consolas', 9),
                                 wrap='word', relief='flat')
        scroll = tk.Scrollbar(log_inner, orient='vertical',
                               command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.log_text.pack(side='left', fill='both', expand=True)

        # Botoes "Abrir pasta..." (inicialmente disabled)
        btn_frame = tk.Frame(root, bg='#0a0a14')
        btn_frame.pack(fill='x', padx=14, pady=8)
        self.btn_open_setup = tk.Button(
            btn_frame, text="📁 Abrir pasta do Setup",
            font=('Consolas', 10), bg='#1a3a5a', fg='#88ccff',
            relief='flat', padx=10, pady=4,
            state='disabled',
            command=self._open_setup_folder)
        self.btn_open_setup.pack(side='left', padx=4)

        self.btn_open_release = tk.Button(
            btn_frame, text="📦 Abrir pasta do Release",
            font=('Consolas', 10), bg='#3a1a5a', fg='#cc88ff',
            relief='flat', padx=10, pady=4,
            state='disabled',
            command=self._open_release_folder)
        self.btn_open_release.pack(side='left', padx=4)

        # Status pre-reqs (run once on start)
        self.log("=== Build Release UI iniciada ===")
        self._check_initial_prereqs()

    def log(self, msg):
        try:
            self.log_text.insert('end', msg + '\n')
            self.log_text.see('end')
            self.log_text.update_idletasks()
        except Exception:
            pass
        try:
            print(msg)
        except Exception:
            pass

    def _check_initial_prereqs(self):
        warns = step_check_prereqs(self.log)
        if warns:
            self.log("")
            self.log("AVISOS pre-reqs:")
            for w in warns:
                self.log(f"  - {w}")
        else:
            self.log("Todos os pre-reqs OK.")

    def _on_build(self):
        new_ver = self.new_ver_var.get().strip().lstrip('v')
        if not validate_version(new_ver):
            messagebox.showerror(
                "Versao invalida",
                "Use formato X.Y.Z com numeros (ex: 1.2.3)")
            return
        cur = read_current_version()
        if parse_version(new_ver) <= parse_version(cur):
            if not messagebox.askyesno(
                "Versao menor ou igual",
                f"Nova versao {new_ver} nao e maior que atual {cur}.\n"
                f"Continuar mesmo assim? (re-build da mesma versao)"):
                return
        # Disable botao + run em thread
        self.btn_build.config(state='disabled', text="⏳ BUILDING...")
        self.btn_open_setup.config(state='disabled')
        self.btn_open_release.config(state='disabled')
        threading.Thread(
            target=self._do_build, args=(new_ver,), daemon=True).start()

    def _do_build(self, version):
        try:
            self.log("")
            self.log(f"=== Build v{version} iniciando ===")
            self.log("")
            warns = step_check_prereqs(self.log)
            if warns:
                # Bloqueante: precisa de ISCC + chaves no minimo
                missing_critical = [
                    w for w in warns if 'ISCC' in w or 'private_key' in w
                ]
                if missing_critical:
                    self.log("")
                    self.log("=== BUILD ABORTADO (faltando criticos) ===")
                    for w in missing_critical:
                        self.log(f"  - {w}")
                    self._build_done(False, version)
                    return

            # Atualiza VERSION.txt
            self.log(f"[VERSION] atualizando VERSION.txt → {version}")
            write_version(version)

            # Limpa artefatos antigos
            step_clean_artifacts(version, self.log)

            # ANTI-PIRATA: injeta hash da public_key.pem no MetaCluster.py
            # antes do build (cliente vai validar integridade no startup).
            # try/finally garante que source dev volta sem o hash.
            original_mc = step_inject_pubkey_hash(self.log)
            try:
                # Compila Inno Setup
                setup_exe = step_compile_inno(version, self.log)
                if not setup_exe:
                    self.log("=== BUILD FALHOU (Inno Setup) ===")
                    self._build_done(False, version)
                    return

                # Empacota release zip
                zip_path = step_build_release_zip(version, self.log)
                if not zip_path:
                    self.log("=== BUILD FALHOU (zip) ===")
                    self._build_done(False, version)
                    return
            finally:
                step_restore_metacluster(original_mc, self.log)

            # Assina
            sig_path = step_sign_zip(zip_path, self.log)
            if not sig_path:
                self.log("=== AVISO: zip sem assinatura ===")
                self.log("(client com public_key configurado VAI BLOQUEAR esse update)")

            # Copia setup pra release_dir tambem (conveniente)
            copy_setup_to_release(setup_exe, version, self.log)

            self._setup_paths = setup_exe
            self._release_dir = BUILD_DIR / f'release_v{version}'

            self.log("")
            self.log("=== BUILD COMPLETO ===")
            self.log(f"  Setup:   {setup_exe}")
            self.log(f"  Release: {self._release_dir}")
            self._build_done(True, version)
        except Exception as e:
            import traceback
            self.log(f"=== EXCECAO: {e} ===")
            self.log(traceback.format_exc())
            self._build_done(False, version)

    def _build_done(self, success, version):
        def _apply():
            self.btn_build.config(
                state='normal',
                text="🔨 BUILD SETUP + RELEASE")
            if success:
                self.btn_open_setup.config(state='normal')
                self.btn_open_release.config(state='normal')
                messagebox.showinfo(
                    "Build OK",
                    f"Setup e release v{version} gerados com sucesso.\n\n"
                    f"Use os botoes pra abrir as pastas.")
            else:
                messagebox.showerror(
                    "Build FALHOU",
                    f"Veja o log pra detalhes.")
        try:
            self.root.after(0, _apply)
        except Exception:
            _apply()

    def _open_setup_folder(self):
        if not self._setup_paths:
            return
        open_folder(self._setup_paths.parent)

    def _open_release_folder(self):
        if not self._release_dir:
            return
        open_folder(self._release_dir)


def main():
    root = tk.Tk()
    BuildReleaseUI(root)
    root.mainloop()


if __name__ == '__main__':
    main()
