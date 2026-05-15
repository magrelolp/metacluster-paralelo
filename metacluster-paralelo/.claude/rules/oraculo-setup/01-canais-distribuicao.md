# Agente: Canais de Distribuicao (zip auto-update + setup.exe Inno)

> Toda release passa por DOIS canais. Manter sincronizados e CRITICO.
> Bug do 1.0.21-22 foi causado por nao seguir esta regra.

## Os dois canais

### Canal 1: ZIP do auto-update via github_updater

**Arquivo:** `MetaCluster_X.Y.Z.zip`
**Conteudo definido em:** `ORACULO SETUP/build_release.py`
**Listas:**
- `SETUP_INCLUDE_FILES`: arquivos avulsos
- `SETUP_INCLUDE_DIRS`: subdirs inteiros (recursivos)

**Como o cliente recebe:**
1. App roda → `_check_updates_blocking` (em MetaCluster.py) consulta GitHub Releases.
2. Se ha versao mais nova, baixa o `.zip`.
3. `github_updater.py` extrai sobre `install_dir` (`%LOCALAPPDATA%\MetaCluster`).
4. PRESERVE_FILES (visual_settings.json, strategies.json, etc) sao protegidos.
5. App pede pra reiniciar.

**O que CABE neste canal:**
- Codigo Python (`.py`) do APP (Engine_master, MetaCluster, super_terminal, license, etc)
- Assets pequenos (`icon.ico`, `public_key.pem`, `VERSION.txt`)
- Configs default (`config.json.example`, `requirements.txt`, `README.md`)
- Launchers (`installer/MetaCluster_launcher.{vbs,bat}`)
- Modulos Python compilados nativos pequenos (`native/core_engine.dll`)

**O que NAO cabe (porque e grande demais ou muda raramente):**
- Python embedded (`python/` ~50MB)
- Wheels (`python/Lib/site-packages/numpy/...`)
- Plugins do Inno (`installer/VclStylesinno.dll`, `installer/Carbon.vsf`)
- Banner do wizard (`installer/wizard_image.bmp`)

### Canal 2: SETUP.EXE do Inno

**Arquivo:** `MetaCluster_Setup_X.Y.Z.exe`
**Conteudo definido em:** `ORACULO SETUP/installer/MetaCluster.iss`
**Bloco:** `[Files]`

**Como o cliente recebe:**
1. Cliente baixa setup.exe do GitHub Releases (ou recebe direto).
2. Executa o setup. Inno extrai pra `%LOCALAPPDATA%\MetaCluster\`.
3. `[InstallDelete]` apaga `__pycache__` e atalhos antigos.
4. `[Files]` copia tudo.
5. `[Run]` roda `ie4uinit.exe -show` pra refresh icon cache.
6. `[Code]` carrega VCL Style Carbon pro tema dark.

**O que CABE neste canal (alem do zip):**
- Tudo do canal 1
- Python embedded inteiro (`python/`)
- Plugin `installer/VclStylesinno.dll` + `Carbon.vsf` (Flag: dontcopy)
- Banner do wizard (`installer/wizard_image.bmp`)
- Atalhos do desktop e do menu Iniciar

## Regra de ouro

**Arquivo NOVO do app precisa ser adicionado em AMBAS as listas:**

```python
# build_release.py
SETUP_INCLUDE_FILES = [
    'MetaCluster.py',
    'Engine_master.py',
    ...
    'NOVO_ARQUIVO.py',  # <-- adicionar aqui
    ...
]
```

```ini
; MetaCluster.iss
[Files]
Source: "..\MetaCluster.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\Engine_master.py"; DestDir: "{app}"; Flags: ignoreversion
...
Source: "..\NOVO_ARQUIVO.py"; DestDir: "{app}"; Flags: ignoreversion
```

Esquecer um lado deixa cliente sem o arquivo dependendo do canal:
- Esqueceu no `.iss`: setup.exe nao instala, mas auto-update funciona.
  Cliente que faz CLEAN INSTALL fica sem o arquivo.
- Esqueceu no `build_release.py`: zip nao tem, mas setup.exe instala.
  Cliente que ja tem versao anterior NAO recebe o arquivo via update.

## Excecao: subdirs recursivos

Se o arquivo novo esta DENTRO de `license/`, `telemetry/`, `native/`,
`updater/`, NAO precisa adicao manual em nenhum dos lados — porque:

```python
# build_release.py
SETUP_INCLUDE_DIRS = ['license', 'telemetry', 'native', 'updater']
# (rglob recursivo dentro destes)
```

```ini
; MetaCluster.iss
Source: "..\license\*"; DestDir: "{app}\license"; Flags: ignoreversion recursesubdirs
Source: "..\telemetry\*"; DestDir: "{app}\telemetry"; Flags: ignoreversion recursesubdirs
; etc
```

So precisa adicionar manualmente arquivos NA RAIZ do `ORACULO SETUP/`.

## Validacao antes de release

```powershell
# Lista .py do zip 1.0.X
$zip = "ORACULO SETUP/build/release_v1.0.X/MetaCluster_1.0.X.zip"
Add-Type -AssemblyName System.IO.Compression.FileSystem
$z = [System.IO.Compression.ZipFile]::OpenRead($zip)
foreach ($e in $z.Entries) {
    if ($e.FullName -like '*.py') { Write-Host $e.FullName }
}
$z.Dispose()
```

Comparar com `[Files]` do .iss. Os `.py` da raiz do app precisam estar
em ambos.

## Historico de incidentes

**1.0.21-22 (resolvido em 1.0.23):**
`migrations.py` foi adicionado ao `build_release.py` SETUP_INCLUDE_FILES
mas NAO ao `MetaCluster.iss [Files]`. Auto-update entregava OK, mas
clean install via setup.exe deixava cliente sem o arquivo. STEP 1.5 do
boot logava "migrations.py ausente (skip)" e features dependentes
nao rodavam.

Fix: adicionar em ambos canais SIMULTANEAMENTE.
