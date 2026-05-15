# Agente: Migrations Framework

> `migrations.py` — tarefas one-time ou always-run que rodam APOS upgrade.
> CRITICO: bug em migration quebra TODOS clientes que atualizarem.
> Sem rollback. Testar SEMPRE em PC limpo.

## Arquitetura

```python
# migrations.py
MIGRATIONS = [
    {
        'name': 'unique_name',
        'target_version': '1.0.X',
        'fn': callable(install_dir, app_name, app_version, logger) -> bool,
        'description': '1-line summary',
        'always_run': True/False,  # opcional, default False
    },
]

def run_pending_migrations(current_version, install_dir, app_name, logger):
    last_seen = get_last_seen_version()  # de %APPDATA%\\MetaCluster\\last_seen_version.txt
    if cur <= last: return 0
    for m in MIGRATIONS:
        if m.get('always_run'):
            pending.append(m)
        elif target > last AND target <= cur:
            pending.append(m)
    # Roda todas. Atualiza last_seen NO FIM (mesmo se algumas falham).
```

## Boot integration

`MetaCluster.py` STEP 1.5 (depois do update check, antes do native DLL):

```python
try:
    from migrations import run_pending_migrations
    run_pending_migrations(
        current_version=version,
        install_dir=str(HERE),
        app_name='MetaCluster',
        logger=lambda m: _boot_log(m))
except ImportError:
    _boot_log("STEP 1.5: migrations.py ausente (skip)")
except Exception as e:
    _boot_log(f"STEP 1.5: erro: {e}")
```

ImportError tratado: clientes pre-1.0.12 podem nao ter migrations.py.
Exception generica: nao quebra boot mesmo com migration crashada.

## Migrations registradas (atual)

### `clean_pycache` (always_run, 1.0.20+)

Apaga `__pycache__` de modulos do APP a cada upgrade. Resolve bug
critico onde `.pyc` cacheado da versao anterior tem mtime > .py
nova → Python ignora source e usa bytecode antigo.

**REGRA CRITICA (lecao do 1.0.21):** usar LISTA FIXA de paths,
NAO `rglob('__pycache__')` recursivo. Se for recursivo, apaga
`python/Lib/site-packages/.../__pycache__` durante o boot — Python
embedded ainda esta lazy-loading deps → CRASH SILENCIOSO.

```python
TARGETS = [
    install_path / '__pycache__',          # raiz do app
    install_path / 'license' / '__pycache__',
    install_path / 'telemetry' / '__pycache__',
    install_path / 'native' / '__pycache__',
    install_path / 'updater' / '__pycache__',
]
# NAO INCLUIR: install_path / 'python' / ... (Python embedded em uso)
```

### `1.0.11.icon_cache_cleanup` (one-shot)

Roda `ie4uinit.exe -show` e `-ClearIconCache` pra refresh dos
icones de atalhos. **GENTLE — NAO mata explorer.exe** (lecao do
1.0.13 onde matar explorer causou desktop preto).

### `recreate_desktop_shortcut` (always_run)

Recria atalho `{app_name} {version}.lnk` no desktop a cada upgrade.
Garante que nome reflete versao atual (ex: "MetaCluster 1.0.18.lnk"
vira "MetaCluster 1.0.19.lnk").

Tambem regex restritivo `^{app_name}(\s+v?\d+(\.\d+)*)?\.lnk$` pra
nao pegar atalhos de outros apps que comecam com "MetaCluster".

## Regras de protecao

### 1. SEMPRE migrations idempotentes

Migration pode rodar 2x sem causar dano (ex: bug que rolla bracket
duas vezes). `last_seen_version.txt` e atualizado APOS rodar — se
crash entre fn() e save, proxima execucao roda de novo.

Exemplo bom (idempotente):
```python
def migration_recreate_shortcut(...):
    # Apaga atalho antigo (se existir)
    # Cria atalho novo (sobrescreve se existir)
```

Exemplo ruim (nao idempotente):
```python
def migration_increment_counter(...):
    counter_file.write_text(str(int(counter_file.read_text()) + 1))
    # Cada execucao incrementa — bug em rerun
```

### 2. SEMPRE try/except generico

Migration que crash NAO pode quebrar boot. Sempre wrap em try/except
e retornar False. O runner ja tem catch externo, mas defesa em
profundidade.

### 3. NUNCA tocar em `python/` embedded

Tudo dentro de `{app}/python/` (Python embedded + deps) eh INTOCAVEL
durante o boot. Apagar/modificar arquivos la enquanto Python esta
rodando = crash silencioso.

### 4. Prefer `subprocess.Popen` detached pra operacoes pesadas

Migrations rodam SINCRONO no boot — bloqueiam UI ate terminar. Pra
operacoes pesadas (kill explorer, rede, etc), usar `subprocess.Popen`
detached fire-and-forget pra nao travar boot:

```python
subprocess.Popen(
    ['cmd', '/c', cmd],
    creationflags=subprocess.CREATE_NO_WINDOW
        if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0,
    shell=False)
# Nao chama wait() — fire and forget
```

### 5. Sempre adicionar migration NO FIM da lista

Ordem de execucao = ordem na lista. Adicionar nova migration no FIM
mantem ordem cronologica e nao re-ordena migrations passadas.

EXCECAO: se migration depende de outra rodar primeiro, colocar
DEPOIS dela na lista (ex: `clean_pycache` esta na posicao 0 pra
garantir que cache esta limpo antes das outras lerem .py atualizado).

### 6. always_run para tarefas que precisam rodar a CADA upgrade

Use quando a tarefa depende de versao atual (ex: nome do atalho
inclui versao) ou quando bytecode pode ficar stale (ex: clean_pycache).

NAO use pra tarefas one-time (ex: migrar formato antigo de JSON pra
novo). Pra essas, target_version + sem always_run.

## Cache de versao

`%APPDATA%\\MetaCluster\\last_seen_version.txt`

- Salva ULTIMA versao que rodou no boot.
- Se nao existe (primeira execucao), `last = (0,0,0)` — TODAS migrations
  registradas rodam.
- Atualizado no FIM de `run_pending_migrations` (mesmo se algumas falharam,
  pra evitar loop).

## Historico

| Versao | Migration | Razao |
|--------|-----------|-------|
| 1.0.11 | (Inno [Run] gentle: ie4uinit) | Refresh icon cache pos-install |
| 1.0.12 | recreate_desktop_shortcut | Atalho reflete versao atual |
| 1.0.17 | always_run flag added | Atalho recria a cada upgrade |
| 1.0.20 | clean_pycache (rglob — bugado) | Bytecode stale |
| 1.0.22 | clean_pycache CIRURGICO (lista fixa) | Fix do bug 1.0.20 |
