"""Migrations pos-update do MetaCluster.

Sistema simples e modular pra rodar tarefas one-time quando o usuario
sobe de versao (auto-update via zip OU setup.exe novo). Substitui o
problema de "fix do Inno Setup [Run] nao chega via auto-update".

Funcionamento:
    1. MetaCluster.py no boot le VERSION.txt (versao atual instalada).
    2. Le %APPDATA%\\MetaCluster\\last_seen_version.txt (versao da ultima
       sessao). Se nao existe, e primeira execucao apos install.
    3. Compara: se versao atual > last_seen, identifica as migrations
       que precisam rodar (versoes entre as duas).
    4. Roda na ordem (versao mais antiga primeiro).
    5. Atualiza last_seen_version.txt.

Cada migration e uma funcao registrada em MIGRATIONS, com:
    name: chave unica (ex '1.0.11.icon_cache_cleanup')
    target_version: versao a partir da qual roda (semver str)
    fn: callable(install_dir, app_name, app_version, logger) -> bool
    description: 1-line pra log

Migrations falham silenciosamente (logger warn) — nunca bloqueiam boot.
"""
import os
import sys
import time
import subprocess
from pathlib import Path


# ============================================================
# Helpers
# ============================================================

def _parse_version(v):
    """'1.2.3' -> (1, 2, 3). 'v1.2.3' tambem aceito. Falha -> (0,0,0)."""
    try:
        v = str(v).strip().lstrip('\ufeff').lstrip('v')
        parts = v.split('.')
        # Compat legado: "1.028" deve ser tratado como "1.0.28".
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
    except Exception:
        return (0, 0, 0)


def _last_seen_path():
    """Path do arquivo de cache: %APPDATA%\\MetaCluster\\last_seen_version.txt"""
    appdata = os.environ.get('APPDATA', '')
    if not appdata:
        appdata = str(Path.home())
    base = Path(appdata) / 'MetaCluster'
    base.mkdir(parents=True, exist_ok=True)
    return base / 'last_seen_version.txt'


def get_last_seen_version():
    """Le versao salva. None se primeira execucao."""
    path = _last_seen_path()
    try:
        if path.exists():
            v = path.read_text(encoding='utf-8').strip()
            return v if v else None
    except Exception:
        pass
    return None


def set_last_seen_version(version):
    """Salva versao atual."""
    path = _last_seen_path()
    try:
        path.write_text(str(version).strip(), encoding='utf-8')
    except Exception:
        pass


# ============================================================
# Migrations (cada uma e uma funcao independente)
# ============================================================

def migration_icon_cache_cleanup(install_dir, app_name, app_version, logger):
    """1.0.11+: forca refresh do icon cache do Windows.

    VERSAO GENTIL (apos incidente do 1.0.13): chama apenas
    ie4uinit.exe -show e -ClearIconCache. Antes esta migration matava
    explorer.exe + apagava iconcache_*.db, mas em alguns sistemas o
    restart do explorer falhava e deixava o desktop preto. Agora e
    inocua: ie4uinit so dispara refresh nativo do shell sem mexer no
    explorer.

    Trade-off: nao garante 100% de refresh. Pra casos persistentes,
    cliente precisa reboot. Bem melhor que correr risco de quebrar
    o desktop.

    Equivalente ao [Run] do MetaCluster.iss mas via Python (entao
    funciona via auto-update zip tambem, nao so via setup.exe).
    """
    if sys.platform != 'win32':
        return True  # so faz sentido em Windows
    try:
        # ie4uinit -show: re-le o cache de icones do disco e re-aplica
        # nos atalhos. Operacao gentil — nao toca explorer.exe.
        # ie4uinit -ClearIconCache: marca DBs como expired (Win10+).
        for arg in ('-show', '-ClearIconCache'):
            try:
                subprocess.Popen(
                    ['ie4uinit.exe', arg],
                    creationflags=subprocess.CREATE_NO_WINDOW
                        if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0,
                    shell=False)
            except FileNotFoundError:
                # Sistemas raros sem ie4uinit (XP/2003). Nada a fazer.
                pass
        logger("[MIGRATION] icon_cache_cleanup gentle (ie4uinit) "
               "disparado")
        return True
    except Exception as e:
        logger(f"[MIGRATION] icon_cache_cleanup falhou: {e}")
        return False


def migration_clean_pycache(install_dir, app_name, app_version, logger):
    """Apaga __pycache__ dos modulos do APP (lista fixa, NAO recursivo).

    Resolve bug critico: quando setup.exe ou auto-update via zip
    sobrescrevem .py com timestamp ANTIGO (data do build), Python
    pode usar .pyc cacheado da instalacao anterior (que tem mtime
    MAIS NOVO). Resultado: cliente nao ve UI atualizada apesar de
    fontes novas no disco.

    INCIDENTE 1.0.21 (corrigido aqui): a versao recursiva (rglob)
    apagava TAMBEM `python/Lib/site-packages/.../__pycache__` (numpy,
    cryptography etc) durante o boot. Como Python embedded ainda
    estava lazy-loading esses modulos, apagar cache em uso causava
    crash silencioso (janela branca abre e fecha).

    Solucao: lista FIXA com APENAS as pastas do APP (que mudam a
    cada release). Os pycaches do python/ embedded ficam intactos —
    invalida-los nao traz beneficio (deps nao mudam) e arrisca crash.

    always_run=True: roda em CADA upgrade pra garantir cache limpo
    dos modulos do APP. Custo: ~5ms (poucas pastas). Recompilacao
    na proxima abertura ~100ms.
    """
    if not install_dir:
        return False
    try:
        import shutil
        install_path = Path(install_dir)
        # Lista FIXA: somente subdirs do APP (Engine_master, MetaCluster,
        # license, telemetry, native, updater). NAO inclui python/ (Python
        # embedded com deps que NAO mudam a cada release).
        TARGETS = [
            install_path / '__pycache__',  # raiz: Engine_master, MetaCluster, etc
            install_path / 'license' / '__pycache__',
            install_path / 'telemetry' / '__pycache__',
            install_path / 'native' / '__pycache__',
            install_path / 'updater' / '__pycache__',
        ]
        removed = 0
        for sub in TARGETS:
            if sub.exists() and sub.is_dir():
                try:
                    shutil.rmtree(sub, ignore_errors=True)
                    removed += 1
                except Exception:
                    pass
        if removed > 0:
            logger(f"[MIGRATION] limpeza __pycache__: {removed} pastas")
        return True
    except Exception as e:
        logger(f"[MIGRATION] clean_pycache falhou: {e}")
        return False


def migration_recreate_desktop_shortcut(install_dir, app_name,
                                         app_version, logger):
    """1.0.12+: recria o atalho do desktop com nome+icone atualizados.

    Resolve o caso onde:
    - Auto-update entregou icon.ico novo no `{app}\\icon.ico`
    - Mas o atalho do desktop "MetaCluster 1.0.10.lnk" continua com nome
      antigo apontando pro icone (cacheado).

    Apos esta migration:
    - Atalho antigo "MetaCluster *.lnk" no desktop e removido
    - Atalho novo "MetaCluster {versao_atual}.lnk" e criado apontando
      pro launcher.vbs e icon.ico atuais.

    Implementacao: usa WScript.Shell via PowerShell pra criar o .lnk
    sem precisar de pywin32. Falha silenciosa se PowerShell ausente
    ou desktop nao acessivel.
    """
    if sys.platform != 'win32':
        return True
    try:
        desktop = os.environ.get('USERPROFILE', '')
        if not desktop:
            return False
        desktop_path = Path(desktop) / 'Desktop'
        if not desktop_path.exists():
            return False

        # 1. Remove atalhos antigos do app (preserva os de outros apps).
        # Filtra com regex pra evitar pegar nomes parecidos como
        # "MetaClusterPro.lnk" ou "MetaCluster_Backup.lnk" — so
        # `MetaCluster.lnk` ou `MetaCluster X.Y.Z.lnk`.
        import re
        pattern = re.compile(
            rf'^{re.escape(app_name)}(\s+v?\d+(\.\d+)*)?\.lnk$',
            re.IGNORECASE)
        removed = 0
        for lnk in desktop_path.glob(f'{app_name}*.lnk'):
            if not pattern.match(lnk.name):
                continue
            try:
                lnk.unlink()
                removed += 1
            except Exception:
                pass
        if removed > 0:
            logger(f"[MIGRATION] removidos {removed} atalhos antigos")

        # 2. Cria atalho novo via PowerShell
        new_name = f"{app_name} {app_version}.lnk"
        new_path = desktop_path / new_name
        target = Path(install_dir) / 'MetaCluster_launcher.vbs'
        icon = Path(install_dir) / 'icon.ico'
        if not target.exists():
            logger(f"[MIGRATION] launcher nao existe em {target}")
            return False

        # Script PowerShell pra criar .lnk via WScript.Shell COM.
        # IconLocation com ',0' indica indice 0 do .ico multi-size.
        ps_script = (
            f'$ws = New-Object -ComObject WScript.Shell; '
            f'$sc = $ws.CreateShortcut("{new_path}"); '
            f'$sc.TargetPath = "wscript.exe"; '
            f'$sc.Arguments = """{target}"""; '
            f'$sc.WorkingDirectory = "{install_dir}"; '
            f'$sc.IconLocation = "{icon},0"; '
            f'$sc.Description = "{app_name} {app_version}"; '
            f'$sc.Save()'
        )
        result = subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive',
             '-Command', ps_script],
            capture_output=True, timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW
                if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0)
        if result.returncode == 0 and new_path.exists():
            logger(f"[MIGRATION] atalho criado: {new_name}")
            return True
        logger(f"[MIGRATION] PowerShell falhou criando atalho "
               f"(rc={result.returncode})")
        return False
    except Exception as e:
        logger(f"[MIGRATION] recreate_desktop_shortcut falhou: {e}")
        return False


# ============================================================
# Registry de migrations (ordem importa: mais antiga primeiro)
# ============================================================

MIGRATIONS = [
    {
        'name': 'clean_pycache',
        'target_version': '1.0.20',
        'fn': migration_clean_pycache,
        'description': 'Apaga __pycache__ pra forcar recompilacao do source novo',
        # always_run: roda em CADA upgrade. Resolve bug critico onde
        # auto-update sobrescreve .py com mtime menor que .pyc cacheado
        # — Python ignora o source novo e usa o bytecode antigo.
        # IMPORTANTE: roda PRIMEIRO na lista (antes de outros que dependem
        # de imports do app — ainda nao ha imports apos boot do
        # MetaCluster.py, mas em release futura pode ter).
        'always_run': True,
    },
    {
        'name': '1.0.11.icon_cache_cleanup',
        'target_version': '1.0.11',
        'fn': migration_icon_cache_cleanup,
        'description': 'Limpa icon cache do Windows e reinicia explorer',
    },
    {
        'name': 'recreate_desktop_shortcut',
        'target_version': '1.0.12',
        'fn': migration_recreate_desktop_shortcut,
        'description': 'Recria atalho do desktop com nome+icone atual',
        # always_run: roda em TODO upgrade (cada vez que current > last),
        # independente de target_version. Razao: nome do atalho inclui
        # versao ('MetaCluster X.Y.Z.lnk') — entao precisa recriar a
        # cada upgrade pra refletir a versao nova. Sem isso, atalho
        # "MetaCluster 1.0.15.lnk" persiste mesmo depois de auto-update
        # pra 1.0.16+. target_version=1.0.12 fica como semantica
        # "introduzida no 1.0.12", mas a flag always_run sobrepoe.
        'always_run': True,
    },
]


# ============================================================
# Runner
# ============================================================

def run_pending_migrations(current_version, install_dir, app_name='MetaCluster',
                            logger=print):
    """Compara versao atual com last_seen e roda migrations pendentes.

    Args:
        current_version: versao atual do app (string '1.0.12').
        install_dir: caminho onde o app esta instalado.
        app_name: nome usado nos atalhos.
        logger: callable(msg) pra log.

    Retorna numero de migrations que rodaram.
    """
    last_seen = get_last_seen_version()
    cur = _parse_version(current_version)
    last = _parse_version(last_seen) if last_seen else (0, 0, 0)

    if cur <= last:
        return 0  # nenhuma migration pendente

    if last_seen is None:
        logger(f"[MIGRATION] primeira execucao (atual {current_version})")
    else:
        logger(f"[MIGRATION] subiu de {last_seen} para {current_version}")

    pending = []
    for m in MIGRATIONS:
        target = _parse_version(m['target_version'])
        # Logica de quando rodar:
        # - always_run=True: roda em TODO upgrade (cur > last). Usado
        #   pra tarefas que precisam executar a cada nova versao
        #   (ex: recriar atalho do desktop com nome da versao atual).
        # - default (one-shot): roda apenas na transicao que cruza
        #   target_version (target > last AND target <= cur).
        always = bool(m.get('always_run', False))
        if always:
            # cur > last ja foi garantido no inicio da funcao (linha
            # `if cur <= last: return 0`). Nao precisa re-checar.
            pending.append(m)
        elif target > last and target <= cur:
            pending.append(m)

    if not pending:
        # Mesmo sem migrations, atualiza last_seen pra evitar checagem
        # repetida em todo boot
        set_last_seen_version(current_version)
        return 0

    logger(f"[MIGRATION] {len(pending)} pendente(s)")
    ran = 0
    for m in pending:
        logger(f"[MIGRATION] rodando: {m['name']} ({m['description']})")
        try:
            ok = m['fn'](install_dir, app_name, current_version, logger)
            if ok:
                ran += 1
            else:
                logger(f"[MIGRATION] {m['name']} retornou False (skip)")
        except Exception as e:
            logger(f"[MIGRATION] {m['name']} excecao: {e}")

    # Atualiza last_seen mesmo que algumas falharam (evita loop).
    # Migrations falhas devem ser idempotentes — proxima release
    # corrige se necessario.
    set_last_seen_version(current_version)
    logger(f"[MIGRATION] concluiu: {ran}/{len(pending)} ok")
    return ran
