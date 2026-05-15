# Agente: Checklist OBRIGATORIO Pre-Release

> Checklist a executar ANTES de publicar setup/zip no GitHub Releases.
> Cada item ja preveniu pelo menos um incidente em campo.

## Por que existe

Releases 1.0.21, 1.0.22 foram publicadas com bug critico que
crashava o app no boot (`UnboundLocalError: btn_log`). O bug saiu
porque pulei smoke test apos build OK — `python -m ast.parse`
passou (sintaxe valida), mas runtime crashava.

3 dias de loop de releases em hotfix. Esse checklist evita.

## Checklist (todos os itens — ordem importa)

### 1. Source consistency

```bash
# Confirmar arquivos .py do app sem syntax errors
cd "ORACULO SETUP"
python -c "import ast; [ast.parse(open(f, encoding='utf-8').read()) for f in [
    'MetaCluster.py', 'Engine_master.py', 'super_terminal.py',
    'order_executor.py', 'cluster_strategy.py', 'delta_ideal.py',
    'migrations.py', 'license/client.py', 'updater/github_updater.py',
    'server/app.py', 'telemetry/reporter.py', 'telemetry/collector.py']]; print('SYNTAX OK')"
```

Se algum falha, fix antes de prosseguir.

### 2. Canais de distribuicao sincronizados

Se voce ADICIONOU arquivo `.py` novo na raiz do `ORACULO SETUP/`:
- Esta em `build_release.py` `SETUP_INCLUDE_FILES`?
- Esta em `installer/MetaCluster.iss [Files]`?

Se ambos: OK. Se um faltar, adicionar antes de buildar.

```powershell
# Validacao: lista arquivos do zip vs .iss
$zip = "ORACULO SETUP/build/release_v1.0.X/MetaCluster_1.0.X.zip"
Add-Type -AssemblyName System.IO.Compression.FileSystem
$z = [System.IO.Compression.ZipFile]::OpenRead($zip)
$z.Entries | Where-Object { $_.FullName -notlike '*/*' -and $_.FullName -like '*.py' } | ForEach-Object { $_.FullName }
$z.Dispose()
# Comparar com [Files] do .iss visualmente
```

### 3. Build sucesso

```bash
cd "ORACULO SETUP"
python build_release_headless.py 1.0.X
```

Output esperado:
- `[VERSION] X.Y.Z -> X.Y.W`
- `[CLEAN] limpando artefatos antigos...`
- `[HASH] hash injetado em MetaCluster.py`
- `[INNO] setup gerado: MetaCluster_Setup_1.0.X.exe (~30 MB)`
- `[ZIP] zip OK: ~550 KB`
- `[SIGN] sig OK`
- `=== BUILD COMPLETO ===`

Se erro, fix e re-rodar.

### 4. ⚠️ SMOKE TEST (CRITICO)

**Build OK != app abrir.** Precisa rodar o app pra capturar
runtime errors (UnboundLocalError, ImportError, etc) que sintaxe
nao pega.

#### Opcao A: Rodar Python embedded direto (recomendado)

```powershell
$build = "ORACULO SETUP/build/python_embed"
$mc = "ORACULO SETUP"
& "$build/python.exe" "$mc/MetaCluster.py" 2>&1 | Tee-Object "smoke_test.log"
```

Espere a UI subir. Se UI aparece e fica estavel: OK.
Se "janela branca abre e fecha", VER `smoke_test.log` pro stack trace.

#### Opcao B: Instalar setup em PC de teste

1. Roda `MetaCluster_Setup_1.0.X.exe` em VM/PC limpo.
2. Abre app pelo atalho.
3. UI deve aparecer normal. Login com licenca.
4. Confirmar headers IND/SIM/REAL aparecem corretos.
5. Confirmar dropdowns 📈▾ 🤖▾ 💲▾ na toolbar.

#### O que checar visualmente

- Title da janela: "MetaCluster v1.0.X - Clusters em Tempo Real"
- Atalho desktop: "MetaCluster 1.0.X"
- Headers (linha de checkboxes): IND (azul), SIM (amarelo), REAL (vermelho)
- Toolbar superior: 3 dropdowns 📈▾ 🤖▾ 💲▾
- Click em 💲▾ → menu inclui "📋 Ver Log de Ordens" no fim

### 5. code-auditor (mandatorio por feedback do user)

Apos qualquer mudanca de codigo, rodar `code-auditor` agent. Em caso
de duvida sobre comportamento, ele deve buscar docs na web (WebFetch)
ou perguntar ao user.

Memoria: `feedback_code_auditor_mandatory.md`.

### 6. Atualizar CHANGELOG ou release notes do GitHub

Quando subir release no GitHub, descrever:
- O que mudou (1-2 bullets)
- Migration auto-trigger (se houver)
- Cliente em versao X precisa rodar setup.exe? (se mudou
  Python embedded, deps, ou .iss [Run])

### 7. Commit + push

```bash
cd "DADOS CLUSTERS TERMINAL"
git add "ORACULO SETUP/Engine_master.py" "ORACULO SETUP/MetaCluster.py" \
        "ORACULO SETUP/migrations.py" "ORACULO SETUP/installer/MetaCluster.iss" \
        "ORACULO SETUP/VERSION.txt" "ORACULO SETUP/installer/icon.ico"
        # NAO commitar build/ (gitignore ja ignora)
        # NAO commitar private_key.pem (gitignore protege)
git commit -m "Release 1.0.X: <descricao>

<detalhes>
"
git push origin paralelo-ricardo
```

### 8. Subir artefatos no GitHub Releases

3 arquivos de `ORACULO SETUP/build/release_v1.0.X/`:
- `MetaCluster_Setup_1.0.X.exe`
- `MetaCluster_1.0.X.zip`
- `MetaCluster_1.0.X.zip.sig`

Marcar como release (NAO draft). Cliente em versao anterior
detecta automaticamente.

### 9. Memoria atualizada (se aprendeu algo novo)

Se o trabalho revelou bug nao-documentado ou pattern novo, adicionar
agente em `.claude/rules/oraculo-setup/` ou atualizar agente existente.

Tambem atualizar `MEMORY.md` se feedback aplicavel a tudo.

## O que NAO fazer

- ❌ Pular smoke test "porque sintaxe ta OK".
- ❌ Publicar setup sem testar em PC limpo.
- ❌ Adicionar arquivo so em um dos 2 canais (zip OU .iss).
- ❌ Refactor grande sem auditoria.
- ❌ Migration que toca em `python/` embedded.
- ❌ `taskkill /F explorer.exe` em [Run] do Inno.
- ❌ Color emoji em fonte Consolas/Segoe UI bold (vira tofu).

## Em caso de release ruim em campo

1. Identificar versao quebrada pelo user (versao do title da janela).
2. Pedir diagnostico via PowerShell:
   ```powershell
   # Roda app via console pra capturar stack trace
   $mc = "$env:LOCALAPPDATA\MetaCluster"
   & "$mc\python\python.exe" "$mc\MetaCluster.py" 2>&1
   ```
3. Stack trace expoe causa real (UnboundLocalError, ImportError, etc).
4. Fix pontual + smoke test + nova release.
5. App quebrado nao consegue auto-update (nao abre). Cliente PRECISA
   instalar setup.exe novo manualmente.

## Lecoes-chave

1. **Build OK != app funciona.** Sempre smoke test runtime.
2. **Removi codigo? Varrer linhas adjacentes** procurando referencias dependentes.
3. **Migrations sao bombas.** Bug em migration quebra TODOS clientes que atualizam.
4. **Tk embedded e limitado.** ASCII texto puro e sempre seguro.
5. **Cache do Windows e cache do Python sao DIFERENTES.** Fix de um
   nao resolve o outro.
