# Agente: Bug do `.pyc` Stale

> Setup ou auto-update grava `.py` com mtime ANTIGO (data do build).
> Se `.pyc` cacheado da instalacao anterior tem mtime MAIS NOVO,
> Python USA o bytecode antigo e ignora o source novo.

## Causa raiz

Python segue regra: usa `.pyc` cacheado se `mtime(.pyc) >= mtime(.py)`.

Setup.exe do Inno copia arquivos preservando o timestamp do build
local (data antiga). Se cliente ja tinha `__pycache__/Engine_master.cpython-313.pyc`
compilado em runtime na sessao anterior, esse `.pyc` tem mtime
**mais novo** que o `.py` recem-instalado.

Resultado: cliente nao ve UI atualizada apesar de `Engine_master.py`
no disco ter mudancas novas.

## Diagnostico

```powershell
$em = "$env:LOCALAPPDATA\MetaCluster\Engine_master.py"
$pyc = "$env:LOCALAPPDATA\MetaCluster\__pycache__\Engine_master.cpython-313.pyc"

"py:  $((Get-Item $em).LastWriteTime)"
"pyc: $((Get-Item $pyc).LastWriteTime)"
# Se pyc > py → Python usa cache antigo
```

Caso documentado (incidente 1.0.20):
```
Engine_master.py  mtime 14:37:46  (instalado pelo setup 1.0.19)
Engine_master.pyc mtime 14:51:04  (compilado de 1.0.18 antes)
```

## Fix em 2 frentes (1.0.20+)

### Frente 1: Inno `[InstallDelete]`

`MetaCluster.iss`:
```ini
[InstallDelete]
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\license\__pycache__"
Type: filesandordirs; Name: "{app}\telemetry\__pycache__"
Type: filesandordirs; Name: "{app}\native\__pycache__"
Type: filesandordirs; Name: "{app}\updater\__pycache__"
```

Apaga TODOS pycaches do app ANTES de copiar arquivos novos.
Cobre clean install + install por cima.

### Frente 2: Migration `clean_pycache` (always_run)

`migrations.py`:
```python
def migration_clean_pycache(install_dir, ...):
    install_path = Path(install_dir)
    TARGETS = [
        install_path / '__pycache__',
        install_path / 'license' / '__pycache__',
        install_path / 'telemetry' / '__pycache__',
        install_path / 'native' / '__pycache__',
        install_path / 'updater' / '__pycache__',
    ]
    for sub in TARGETS:
        if sub.exists() and sub.is_dir():
            shutil.rmtree(sub, ignore_errors=True)
```

`always_run=True` no MIGRATIONS — roda em CADA upgrade. Cobre
auto-update via zip (que NAO roda Inno).

## ⚠️ REGRA CRITICA: NAO usar `rglob` recursivo

Lecao do 1.0.20 → fix no 1.0.22:

A primeira versao da migration usava `install_path.rglob('__pycache__')`
recursivo. Apagava TAMBEM `python/Lib/site-packages/.../__pycache__`
(numpy, cryptography, urllib3 etc).

Como o Python embedded ainda estava em meio do boot, fazendo
**lazy-load** de modulos pesados (numpy de fato so e importado
quando Engine_master sobe), apagar `.pyc` em uso causou crash
silencioso ("janela branca abre e fecha").

**FIX:** lista FIXA de paths do APP. NAO incluir `python/` —
deps nao mudam release-a-release entao invalidar cache delas e
inutil + arrisca crash.

## Por que `python/Lib/.../__pycache__` NAO precisa de invalidacao

- Wheels (numpy, cryptography etc) NAO mudam no auto-update via
  zip (zip nao traz `python/`).
- Wheels SO mudam quando user roda setup.exe novo com
  `bootstrap_embed.py` rodado novamente. Inno [InstallDelete]
  NAO inclui `python/__pycache__` — Inno escreve novos `.py` (das
  wheels) e Python recompila normalmente porque o `.pyc` antigo
  fica com mtime menor que os novos arquivos.

## Custo

- `clean_pycache`: ~5ms (5 pastas pequenas, deletadas via rmtree).
- Recompilacao na proxima abertura: ~100ms (Engine_master + deps
  do app, nao deps Python).

Aceitavel.

## Trigger de recompilacao

Apos cleanup, primeira execucao do app:
```
import Engine_master
# Python ve: nao ha .pyc → compila do .py source → salva .pyc novo
# .pyc novo tem mtime ATUAL > .py timestamp → entra em cache pra futuras
```

## Quando este bug aparece

- Auto-update (zip) sobre app rodando: ALTO risco. Zip extract
  preserva timestamps; cache anterior fica mais novo.
- Setup.exe sobre instalacao previa (overwrite): RISCO.
- Setup.exe em PC limpo: ZERO risco (sem cache).

Migration `clean_pycache` (1.0.20+) cobre os dois primeiros casos.
Inno `[InstallDelete]` (1.0.20+) cobre o segundo. Reduant pra
defesa em profundidade.

## Historico

- 1.0.20: introducao do fix (Inno + migration)
- 1.0.21: bug critico — migration recursiva apagava deps em uso → "janela branca"
- 1.0.22: hotfix — migration vira lista fixa
- 1.0.23: NameError nao-relacionado mas reportado junto (botoes orfaos)
