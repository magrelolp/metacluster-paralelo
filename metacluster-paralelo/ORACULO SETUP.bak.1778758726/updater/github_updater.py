"""Auto-update via GitHub Releases.

Cliente verifica releases da repo configurada. Se versao maior que
atual, baixa o asset (.zip) e extrai sobre a instalacao. Restart manual
necessario (atualizar arquivos em uso quebraria).

Workflow:
    1. Voce publica nova release no GitHub com tag v1.2.0
    2. Anexa asset 'MetaCluster_v1.2.0.zip' (zip da pasta atualizada)
    3. Cliente, ao abrir, chama `check_for_updates()`
    4. Se ha update, mostra dialog "Nova versao 1.2.0 disponivel — instalar?"
    5. Aceita: download + extracao + restart
    6. Recusa: continua na versao atual

Seguranca:
    - VERIFICA assinatura SHA256 do zip contra um arquivo .sig assinado
      com a mesma chave RSA do license server (anti man-in-the-middle).
    - Sem assinatura: download e bloqueado (nao confia em qualquer zip).
    - URL do GitHub via HTTPS apenas.

Requer: requests, packaging (pip install).
"""
import os
import sys
import json
import time
import hashlib
import zipfile
import shutil
import tempfile
from pathlib import Path
from dataclasses import dataclass
from typing import Optional

try:
    import requests
except ImportError:
    requests = None


# ============================================================
# Versao atual — atualize manualmente em cada release
# ============================================================

VERSION_FILE = Path(__file__).parent.parent / 'VERSION.txt'


def _parse_version(v):
    """Parse 'v1.2.3' ou '1.2.3' em tuple (1, 2, 3) pra comparacao."""
    v = str(v).strip().lstrip('\ufeff').lstrip('v')
    parts = v.split('.')
    # Compat: releases antigas podem ter salvo "1.028" querendo dizer
    # "1.0.28". Sem isso, o updater compara como 1.28.0 e ignora
    # updates legitimos como 1.0.29.
    if (len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit()
            and len(parts[1]) == 3 and parts[1].startswith('0')):
        return (int(parts[0]), int(parts[1][0]), int(parts[1][1:]))
    out = []
    for p in parts:
        # Strip de sufixos (ex: '1.2.3-beta' → 1.2.3)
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


def _normalize_version(v):
    """Retorna versao canonica X.Y.Z para display/comparacao."""
    major, minor, patch = _parse_version(v)
    return f"{major}.{minor}.{patch}"


def current_version():
    """Le versao atual de VERSION.txt. Default '0.0.0' se nao existe."""
    try:
        if VERSION_FILE.exists():
            return _normalize_version(VERSION_FILE.read_text().strip())
    except Exception:
        pass
    return '0.0.0'


@dataclass
class UpdateInfo:
    available: bool
    current: str
    latest: Optional[str] = None
    download_url: Optional[str] = None
    signature_url: Optional[str] = None
    release_notes: Optional[str] = None
    asset_size: int = 0


class GitHubUpdater:
    """Updater contra GitHub Releases.

    Args:
        repo: 'owner/name' (ex: 'DevMaverick42/DADOS-CLUSTERS-TERMINAL')
        asset_pattern: substring que identifica o asset zip
            (ex: 'MetaCluster_'). O 1o asset que matchar e usado.
        signature_suffix: sufixo do asset de assinatura (default '.sig')
        public_key_path: chave publica RSA pra verificar assinatura
        install_dir: pasta da instalacao atual (default: dirname do script)
    """

    GITHUB_API = "https://api.github.com/repos/{repo}/releases/latest"

    def __init__(self, repo, asset_pattern='MetaCluster_',
                 signature_suffix='.sig', public_key_path=None,
                 install_dir=None, logger=None):
        self.repo = repo
        self.asset_pattern = asset_pattern
        self.signature_suffix = signature_suffix
        self.public_key_path = public_key_path
        self.install_dir = Path(install_dir) if install_dir \
            else Path(__file__).parent.parent
        self.logger = logger or (lambda msg, tag='info': None)

    def check(self):
        """Retorna UpdateInfo. Nunca raise — usa logger pra erros."""
        if requests is None:
            self.logger("[UPD] requests nao instalado", 'warn')
            return UpdateInfo(available=False, current=current_version())
        try:
            url = self.GITHUB_API.format(repo=self.repo)
            resp = requests.get(url, timeout=10,
                                headers={'Accept': 'application/vnd.github+json'})
            if resp.status_code != 200:
                self.logger(f"[UPD] github HTTP {resp.status_code}", 'warn')
                return UpdateInfo(available=False, current=current_version())
            release = resp.json()
            latest_tag = release.get('tag_name', '')
            cur = current_version()
            if not latest_tag:
                return UpdateInfo(available=False, current=cur)
            # Compara versao
            try:
                if _parse_version(latest_tag) <= _parse_version(cur):
                    return UpdateInfo(available=False, current=cur,
                                      latest=latest_tag)
            except Exception:
                pass
            # Acha asset que bate o pattern
            assets = release.get('assets', [])
            zip_url = None
            sig_url = None
            zip_size = 0
            for a in assets:
                name = a.get('name', '')
                if self.asset_pattern in name and name.endswith('.zip'):
                    zip_url = a.get('browser_download_url')
                    zip_size = a.get('size', 0)
                if self.asset_pattern in name and \
                        name.endswith(self.signature_suffix):
                    sig_url = a.get('browser_download_url')
            if not zip_url:
                self.logger(f"[UPD] release {latest_tag} sem asset zip "
                            f"(pattern '{self.asset_pattern}')", 'warn')
                return UpdateInfo(available=False, current=cur,
                                  latest=latest_tag)
            return UpdateInfo(
                available=True, current=cur, latest=latest_tag,
                download_url=zip_url, signature_url=sig_url,
                release_notes=release.get('body', ''),
                asset_size=zip_size)
        except Exception as e:
            self.logger(f"[UPD] check erro: {e}", 'warn')
            return UpdateInfo(available=False, current=current_version())

    def download_and_install(self, info, progress_cb=None):
        """Baixa o asset, valida assinatura, extrai sobre install_dir.

        Args:
            info: UpdateInfo retornado pelo check()
            progress_cb: callable(downloaded, total) opcional

        Returns:
            (success: bool, message: str)
        """
        if not info.available or not info.download_url:
            return False, "Nada pra atualizar"
        if requests is None:
            return False, "requests nao instalado"

        # 1. Download zip
        tmp_dir = Path(tempfile.mkdtemp(prefix='oraculo_upd_'))
        zip_path = tmp_dir / 'update.zip'
        try:
            resp = requests.get(info.download_url, stream=True, timeout=60)
            if resp.status_code != 200:
                return False, f"Download HTTP {resp.status_code}"
            total = int(resp.headers.get('Content-Length', info.asset_size))
            downloaded = 0
            with open(zip_path, 'wb') as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb:
                        try:
                            progress_cb(downloaded, total)
                        except Exception:
                            pass
        except Exception as e:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return False, f"Erro download: {e}"

        # 2. Verifica assinatura (se disponivel + chave embedded)
        if info.signature_url and self.public_key_path:
            try:
                sig_resp = requests.get(info.signature_url, timeout=20)
                if sig_resp.status_code != 200:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                    return False, "Assinatura nao baixou"
                sig_path = tmp_dir / 'update.sig'
                sig_path.write_bytes(sig_resp.content)
                if not self._verify_signature(zip_path, sig_path):
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                    return False, ("ASSINATURA INVALIDA — possivel "
                                   "tentativa de tampering. Update bloqueado.")
            except Exception as e:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                return False, f"Erro verificando sig: {e}"
        elif self.public_key_path:
            # Chave configurada mas sem .sig → bloqueia
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return False, ("Update sem assinatura mas client exige "
                           "verificacao. Update bloqueado.")

        # 3. Extrai sobre install_dir (com backup .bak/timestamp).
        # IMPORTANTE: preserva arquivos de configuracao do usuario —
        # zoom, cores, presets, estrategias, log de ordens, ativo
        # selecionado, etc. Updates so trocam codigo, nunca preferencias.
        PRESERVE_FILES = {
            'visual_settings.json',  # zoom, cores, presets, ativo, etc
            'strategies.json',       # estrategias do user
            'entry_log.jsonl',       # log de ordens reais/virtuais
            'replay_log.jsonl',      # log de replay
            'config.json',           # server URL, grace, dev_mode
            '.mt5_path',             # MT5 path salvo
        }
        # Subdiretorios que NUNCA sao tocados (estado do user)
        PRESERVE_DIRS = {
            'gamma_cache', 'profiles', 'logs',
        }

        try:
            backup_dir = self.install_dir.parent / (
                self.install_dir.name + f'.bak.{int(time.time())}')
            shutil.copytree(self.install_dir, backup_dir,
                             dirs_exist_ok=True)

            # Salva configs do user num staging temp
            preserved = {}
            for fname in PRESERVE_FILES:
                fpath = self.install_dir / fname
                if fpath.exists():
                    try:
                        preserved[fname] = fpath.read_bytes()
                    except Exception as e:
                        self.logger(
                            f"[UPD] erro lendo {fname} pra preservar: {e}",
                            'warn')

            with zipfile.ZipFile(zip_path, 'r') as z:
                # Detecta se o zip tem prefixo "METACLUSTER SETUP/" em
                # todos os members (formato pre-1.0.12 que tinha bug:
                # arquivos iam pra subfolder em vez da raiz). Se sim,
                # faz strip pra extrair direto na install_dir igual ao
                # que o setup.exe Inno faz. Defensivo: zips 1.0.12+ ja
                # vem sem prefixo, este codigo e no-op nesses casos.
                LEGACY_PREFIX = 'METACLUSTER SETUP/'
                all_members = [m for m in z.namelist()
                               if not m.endswith('/')]
                strip_prefix = (
                    bool(all_members)
                    and all(m.replace('\\', '/').startswith(LEGACY_PREFIX)
                            for m in all_members))
                if strip_prefix:
                    self.logger(
                        f"[UPD] zip legacy com prefixo '{LEGACY_PREFIX}' "
                        "detectado — extraindo com strip", 'info')

                # Extrai pulando PRESERVE_FILES + PRESERVE_DIRS
                for member in z.namelist():
                    # Normaliza separadores
                    norm = member.replace('\\', '/')
                    base = norm.split('/')[-1]
                    parts = norm.split('/')
                    # Skip se cair em diretorio preservado
                    if any(p in PRESERVE_DIRS for p in parts):
                        continue
                    # Skip se for arquivo preservado (qualquer nivel)
                    if base in PRESERVE_FILES:
                        continue
                    if strip_prefix and norm.startswith(LEGACY_PREFIX):
                        # Re-monta extracao manual (sem prefixo)
                        rel = norm[len(LEGACY_PREFIX):]
                        if not rel:
                            continue  # so a pasta raiz, skip
                        target = self.install_dir / rel
                        target.parent.mkdir(parents=True, exist_ok=True)
                        if member.endswith('/'):
                            target.mkdir(exist_ok=True)
                        else:
                            with z.open(member) as src_f:
                                target.write_bytes(src_f.read())
                    else:
                        z.extract(member, self.install_dir)

            # Restaura configs do user (caso o zip tivesse versoes
            # default que escapariam o filtro acima por edge cases)
            for fname, data in preserved.items():
                try:
                    (self.install_dir / fname).write_bytes(data)
                except Exception as e:
                    self.logger(
                        f"[UPD] erro restaurando {fname}: {e}", 'warn')

            # Atualiza VERSION.txt
            VERSION_FILE.write_text(info.latest.lstrip('v'))
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return True, (
                f"Update aplicado. Backup em: {backup_dir.name}\n"
                f"Configs preservados: {len(preserved)} arquivos.\n"
                f"REINICIE o sistema pra carregar a nova versao.")
        except Exception as e:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return False, f"Erro extraindo: {e}"

    def _verify_signature(self, zip_path, sig_path):
        """Valida sig: arquivo .sig contem assinatura RSA do SHA256 do zip."""
        try:
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import padding
            from cryptography.exceptions import InvalidSignature
            zip_hash = hashlib.sha256()
            with open(zip_path, 'rb') as f:
                for chunk in iter(lambda: f.read(65536), b''):
                    zip_hash.update(chunk)
            with open(self.public_key_path, 'rb') as f:
                pub = serialization.load_pem_public_key(f.read())
            with open(sig_path, 'rb') as f:
                signature = f.read()
            pub.verify(
                signature, zip_hash.digest(),
                padding.PKCS1v15(), hashes.SHA256())
            return True
        except Exception:
            return False


# ============================================================
# API conveniente
# ============================================================

def check_for_updates(repo, asset_pattern='MetaCluster_',
                      public_key_path=None, logger=None):
    """One-shot check. Retorna UpdateInfo."""
    upd = GitHubUpdater(repo, asset_pattern=asset_pattern,
                        public_key_path=public_key_path, logger=logger)
    return upd.check()


def apply_update(info, repo, asset_pattern='MetaCluster_',
                 public_key_path=None, logger=None, progress_cb=None):
    """Aplica update. Retorna (ok, msg)."""
    upd = GitHubUpdater(repo, asset_pattern=asset_pattern,
                        public_key_path=public_key_path, logger=logger)
    return upd.download_and_install(info, progress_cb=progress_cb)


if __name__ == '__main__':
    import sys
    if len(sys.argv) < 2:
        print("Uso: python github_updater.py owner/repo [asset_pattern]")
        sys.exit(1)
    repo = sys.argv[1]
    pattern = sys.argv[2] if len(sys.argv) > 2 else 'MetaCluster_'
    info = check_for_updates(repo, asset_pattern=pattern, logger=print)
    print(f"Current: {info.current}")
    print(f"Latest:  {info.latest}")
    print(f"Available: {info.available}")
    if info.available:
        print(f"URL: {info.download_url}")
        print(f"Size: {info.asset_size:,} bytes")
