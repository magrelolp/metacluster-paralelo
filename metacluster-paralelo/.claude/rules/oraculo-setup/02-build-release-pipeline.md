# Agente: Build Release Pipeline

> Documenta o processo completo de build de uma release.
> Arquivos: `build_release.py`, `build_release_headless.py`, `bootstrap_embed.py`,
> `installer/make_icon.py`, `installer/make_wizard_banner.py`.

## Pipeline completo

```
icons/alien.png  ─►  make_icon.py     ─►  installer/icon.ico + icon_55.bmp
icons/setup1.png ─►  make_wizard_banner.py ─► installer/wizard_image.bmp
                                                            │
                                                            ▼
build/python_embed/  ◄──  bootstrap_embed.py (Python 3.13 + wheels + Tkinter)
                                                            │
                                                            ▼
                            build_release_headless.py 1.0.X
                                                            │
                ┌───────────────────────────┼───────────────────────────┐
                ▼                           ▼                           ▼
         step_regenerate_icons      step_compile_inno          step_build_release_zip
         (auto a cada build)         (Inno Setup)              (zipfile)
                                            │                           │
                                            ▼                           ▼
                            MetaCluster_Setup_X.Y.Z.exe         MetaCluster_X.Y.Z.zip
                                                                        │
                                                                        ▼
                                                            step_sign_zip (RSA SHA256)
                                                                        │
                                                                        ▼
                                                              MetaCluster_X.Y.Z.zip.sig
```

## Comandos

### Build normal (90% dos casos)

```bash
cd "ORACULO SETUP"
python build_release_headless.py 1.0.X
```

Faz tudo automaticamente:
1. Regenera `icon.ico` de `icons/alien.png` (auto a cada build).
2. Valida pre-reqs (ISCC.exe, private_key.pem, public_key.pem, core_engine.dll, icon.ico).
3. Atualiza `VERSION.txt` se diferente.
4. Limpa artefatos antigos da mesma versao.
5. Injeta SHA256 da public_key.pem no MetaCluster.py (anti-tampering).
6. Compila Inno Setup → `setup.exe`.
7. Empacota zip do release.
8. Restaura MetaCluster.py (sem o hash, pra source dev limpo).
9. Assina o zip com private_key.pem (RSA SHA256) → `.sig`.
10. Copia setup.exe pra `build/release_v1.0.X/`.

**Saida:**
```
build/release_v1.0.X/
  MetaCluster_Setup_1.0.X.exe   (~30 MB com Python embedded)
  MetaCluster_1.0.X.zip         (~550 KB so app)
  MetaCluster_1.0.X.zip.sig     (256 bytes)
```

### Recriar Python embedded (raro — quando muda deps)

Se mudou `requirements.txt` OU quer atualizar versao Python:

```bash
cd "ORACULO SETUP"
python bootstrap_embed.py
```

1. Baixa Python 3.13.X embed amd64 zip da python.org → `build/python_embed/`.
2. Habilita `import site` no `python313._pth`.
3. Baixa `get-pip.py`, instala pip no embedded.
4. `pip install -r requirements.txt --target Lib/site-packages`.
5. Localiza Python 3.13 full no sistema (via `py -3.13` ou paths comuns).
6. Copia Tkinter (tcl/, _tkinter.pyd, tcl86t.dll, tk86t.dll, zlib1.dll, Lib/tkinter)
   da instalacao full pro embedded.
7. Testa `python embedded -c "import tkinter, requests, MT5, numpy..."`.

Resultado: `build/python_embed/` ~106 MB descompactado, ~50 MB no setup.

**Pra reusar em proximas releases:** o `MetaCluster.iss` aponta pra
`..\build\python_embed\*`, entao toda compilacao Inno reusa o mesmo
embedded ate que voce rode `bootstrap_embed.py` de novo.

### Smoke test antes de publicar (CRITICO)

```bash
cd "ORACULO SETUP"
python -c "import ast; ast.parse(open('Engine_master.py', 'r', encoding='utf-8').read()); print('OK syntax')"
```

**Mas isso so pega syntax errors.** Pra pegar `UnboundLocalError`,
`ImportError`, etc em RUNTIME:

```bash
# RODAR O APP de fato — UI tem que abrir
cd "%LOCALAPPDATA%\MetaCluster"  # ou o caminho de instalacao
python\python.exe MetaCluster.py
```

A janela tem que aparecer. Se "branca abre e fecha", tem bug runtime.
Stack trace aparece no console. **NUNCA publicar release sem fazer
esse smoke test em PC de teste.**

Lecao 1.0.21-22: build sucesso != app abrir. Pulei smoke test e
liberei 3 releases com `NameError btn_log` que crashava no boot.

## Pre-reqs do build

| Item | Onde | Erro se faltar |
|------|------|----------------|
| ISCC.exe | C:\Program Files (x86)\Inno Setup 6\ISCC.exe | "ISCC nao encontrado — instale Inno Setup" |
| private_key.pem | server/private_key.pem | "Sem chave privada — assina com `cd license && python crypto.py genkey`" |
| public_key.pem | public_key.pem (raiz do ORACULO SETUP/) | "Necessario pro client validar tokens" |
| core_engine.dll | native/core_engine.dll | Aviso, nao bloqueia. Compile com `native/build_dll.bat` |
| icon.ico + icon_55.bmp | installer/ | Auto-gerado a partir de icons/alien.png |
| build/python_embed/ | gerado pelo bootstrap_embed.py | Inno falha — setup sem Python |

## Estrutura de diretorios apos build

```
ORACULO SETUP/
  build/
    _bootstrap_cache/      ← caches de bootstrap (Python embed zip, get-pip.py, full installer)
    python_embed/          ← Python 3.13 + Tkinter + wheels (gerado por bootstrap_embed)
    installer_out/         ← .exe gerados por ISCC (atual e historicos)
    release_v1.0.X/        ← release final desta versao (zip + sig + exe copia)
```

`build/` e ignorado pelo `.gitignore` — artefatos nao vao pro git.

## Versionamento

- `VERSION.txt` na raiz do `ORACULO SETUP/` e a fonte da verdade.
- `MetaCluster.py` le `_read_version()` daqui.
- `Engine_master.py` le no `__init__` pra `self._app_version` (mostrado no title da janela).
- `MetaCluster.iss` pega via `/DMyAppVersion=X.Y.Z` na linha de comando do ISCC.
- Auto-incremento: `build_release_headless.py 1.0.X` atualiza VERSION.txt automaticamente.

## Anti-pirata: hash injection

Antes de compilar Inno, `step_inject_pubkey_hash` calcula SHA256 de
`public_key.pem` e injeta em `_EXPECTED_PUBKEY_SHA256` do MetaCluster.py:

```python
_EXPECTED_PUBKEY_SHA256 = "6849c2b9..."  # injetado em build
```

Cliente valida no boot que public_key.pem nao foi adulterada
(antitampering). Apos compilar, `step_restore_metacluster` reverte
o source pra `_EXPECTED_PUBKEY_SHA256 = None` (deixa source dev limpo).

**REGRA:** nunca commitar MetaCluster.py com hash injetado.

## Historico de evolucao do pipeline

| Versao | Mudanca |
|--------|---------|
| 1.0.0 | Build manual via UI Tkinter (build_release.py) |
| 1.0.5 | Headless build (build_release_headless.py) |
| 1.0.6 | bootstrap_embed.py adiciona Python 3.13 + wheels + Tkinter |
| 1.0.7 | wizard_image.bmp + tema dark Carbon (VCL Styles) |
| 1.0.9 | step_regenerate_icons auto a cada build |
| 1.0.12 | Zip sem prefixo "METACLUSTER SETUP/" (corrige extracao) |
