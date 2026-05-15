# Agente: Python Embedded Bundle

> Setup distribuido inclui Python 3.13.1 amd64 + Tkinter + wheels do
> requirements.txt. Cliente nao precisa de Python instalado.

## Arquivo: `bootstrap_embed.py`

Roda 1x manual quando muda deps OU versao Python alvo. Gera
`build/python_embed/` que e empacotado pelo Inno em
`{app}/python/`.

## Regras criticas

### 1. Python 3.13.1 e a versao alvo (atualmente)

`PYTHON_VERSION = "3.13.1"` no `bootstrap_embed.py`. Mudar versao
requer:
- Re-rodar `bootstrap_embed.py` (re-baixa embed zip + reinstala wheels)
- Validar que TODAS as wheels do `requirements.txt` tem versao
  compativel com a nova versao Python (cp313 etc)
- Atualizar `MetaTrader5` etc se necessario
- Testar ample: importar tudo + abrir UI completa

### 2. Tkinter NAO vem no Python embed oficial

Python embeddable da python.org NAO inclui `_tkinter.pyd`,
`tcl86t.dll`, `tk86t.dll`, nem o folder `tcl/`. Sao copiados de uma
instalacao FULL do Python 3.13.

Estrategia em `_find_existing_python_full()`:
1. Tenta `py -3.13 -c "import sys; print(sys.prefix)"` (mais rapido).
2. Fallback: paths comuns (`C:/Python313`, `%LOCALAPPDATA%/Programs/Python/Python313`, etc).
3. Ultimo recurso: baixa `python-3.13.X-amd64.exe` da python.org e instala silent num
   temp dir (`build/_python_full_temp/`), copia, depois remove temp.

**SEM Python 3.13 full instalado, o bootstrap precisa de internet
pra baixar o full installer.**

### 3. Lista exata de arquivos copiados pra Tkinter

```
{full}/tcl/                        ─►  {embed}/tcl/
{full}/DLLs/_tkinter.pyd           ─►  {embed}/_tkinter.pyd
{full}/DLLs/tcl86t.dll             ─►  {embed}/tcl86t.dll
{full}/DLLs/tk86t.dll              ─►  {embed}/tk86t.dll
{full}/DLLs/zlib1.dll              ─►  {embed}/zlib1.dll
{full}/Lib/tkinter/                ─►  {embed}/Lib/site-packages/tkinter/
```

Note: `_tkinter.pyd` e DLLs vao pra RAIZ do embed (junto com `python.exe`),
nao em DLLs/. Tk no Windows procura DLLs no diretorio do executavel.

### 4. Habilitar `import site` no `_pth`

Python embed default tem `python313._pth` com `#import site` comentado.
Step `step_extract_python_embed` faz regex pra descomentar:

```python
re.sub(r'^#\s*import\s+site\s*$', 'import site', content, flags=re.MULTILINE)
```

Sem isso, `Lib/site-packages` nao entra no sys.path → wheels nao
sao encontrados.

### 5. Wheels instalados via `pip --target`

```bash
python.exe -m pip install -r requirements.txt --target Lib/site-packages
```

Isso instala em `Lib/site-packages/` ao inves do `Scripts/`. Padrao
do Python embedded.

### 6. Verificacao final do bootstrap

```python
# step_verify
python.exe -c "
import tkinter
import requests
import cryptography
import psutil
import numpy
import MetaTrader5
"
```

Se algum import falha, bootstrap aborta. Deve PASSAR antes de
fazer build de release.

## Wheels com versoes especificas (Windows amd64)

Confirmado funcionando em Python 3.13:
- requests >=2.31  (puro Python, qualquer cp)
- cryptography >=41.0 (cp311-abi3 — compativel cp313)
- psutil >=5.9 (cp37-abi3 — compativel)
- numpy >=1.26 (cp313-cp313)
- MetaTrader5 >=5.0.45 (cp313-cp313)
- cffi (cp313-cp313, transitivo)

## Cuidado em mudancas

### Mudanca de versao Python

- Verificar wheel cp313 disponivel no PyPI pra TODAS deps
- Testar bootstrap completo
- Smoke test: `python embedded MetaCluster.py` em PC limpo

### Mudanca em requirements.txt

- Re-rodar `bootstrap_embed.py`
- Verificar `Lib/site-packages/` tem todos os pacotes
- Testar imports em smoke test

### REGRA: Python embedded NAO atualiza via auto-update

`python/` (~50 MB) NAO esta em SETUP_INCLUDE_FILES nem
SETUP_INCLUDE_DIRS no build_release.py. So vai pelo setup.exe.

Cliente que precisa de versao nova de deps OU Python: precisa
rodar `setup.exe` novo. Auto-update via zip nao resolve.

## Tamanho

| Item | Tamanho |
|------|---------|
| `build/python_embed/` (descompactado) | ~106 MB |
| Encapsulado no setup.exe via Inno LZMA | ~25 MB extras |
| Setup.exe total (com app + plugins) | ~30 MB |

## Cleanup

`bootstrap_embed.py step_cleanup_temp` apaga `build/_python_full_temp/`
APENAS se o bootstrap baixou o full installer (~100 MB temp). Se
reusou instalacao real do user, `_find_existing_python_full` retornou
path real e cleanup nao toca nele. SEGURO.

## Historico

- 1.0.6: introduz Python embedded pra eliminar dependencia de Python pre-instalado
- 1.0.13: adiciona suporte a alien_small.png pra icones pequenos
