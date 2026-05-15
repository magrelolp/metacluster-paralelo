# Agente: MASTER ORACULO SETUP (Guardiao da pipeline de release)

> REGRA SUPREMA pro ORACULO SETUP. Tem prioridade sobre os outros agentes
> deste folder. NUNCA fazer alteracao que quebre uma feature funcionando.

## Escopo

Este agente cobre TUDO em `ORACULO SETUP/` — a versao distribuida do
MetaCluster (instalada via setup.exe nos PCs de clientes). NAO cobre
o `Oraculo.py` da raiz (que e codigo de DEV).

**Memoria critica do user:** mudancas pro MetaCluster vao em
`ORACULO SETUP/Engine_master.py`. JAMAIS tocar em `Oraculo.py`.

## Principio fundamental

Cada release que chega ao cliente passa por DOIS canais:
1. `MetaCluster_X.Y.Z.zip` — auto-update via github_updater
2. `MetaCluster_Setup_X.Y.Z.exe` — setup Inno (clean install)

Os dois precisam estar SINCRONIZADOS. Se o arquivo so esta em um,
clientes em canais diferentes ficam com instalacoes diferentes.
Ja causou bugs criticos (1.0.21/1.0.22 — `migrations.py` faltando
no .iss).

## Agentes deste folder (ordem de prioridade)

| # | Agente | O que protege |
|---|--------|---------------|
| 00 | master-setup (este) | Filosofia geral |
| 01 | canais-distribuicao | Zip + Inno: SETUP_INCLUDE_FILES e [Files] devem casar |
| 02 | build-release-pipeline | build_release_headless.py + step_regenerate_icons + Inno compile |
| 03 | python-embedded-bundle | bootstrap_embed.py + Python 3.13 + wheels + Tkinter copy |
| 04 | migrations-framework | migrations.py + always_run + last_seen_version |
| 05 | license-server-tunnel | Cloudflared service + Flask + admin_ui |
| 06 | cloud-sync-settings | /api/sync/user_settings (push via telemetry, pull no activate) |
| 07 | update-popup-dark | _ask_update_dark Toplevel customizado |
| 08 | installer-icone-banner | make_icon + make_wizard_banner + alien.png |
| 09 | tk-rendering-gotchas | Color emoji vira tofu, BMP shapes, fontes Arial vs Consolas |
| 10 | pycache-stale | Bug .pyc cached + fix com migration always_run |
| 11 | vcl-styles-dark-wizard | Inno wizard com tema Carbon |
| 12 | checklist-pre-release | OBRIGATORIO antes de publicar release |

## Regras de protecao globais

### 1. Antes de QUALQUER alteracao, consultar o agente especifico

Se mudar codigo de uma feature listada nos agentes 01-11, LER o
agente correspondente PRIMEIRO. Os agentes documentam invariantes
que NUNCA podem ser violados.

### 2. Antes de PUBLICAR release, executar o checklist (agente 12)

O checklist 12-checklist-pre-release.md tem itens obrigatorios:
- Sintaxe valida (ast.parse)
- Arquivo novo do app esta em build_release.py SETUP_INCLUDE_FILES
- Mesmo arquivo esta em MetaCluster.iss [Files]
- Smoke test: rodar `python MetaCluster.py` direto e ver se UI sobe
  (build OK != app abre — ja perdemos 3 dias com NameError em
  release nao testada)
- code-auditor agent rodado
- Memoria atualizada se descobriu nova lecao

### 3. Quando remover bloco de codigo, varrer linhas adjacentes

NameError em Python embedded NAO eh capturado pelo `pythonw.exe`
silent — app crash com janela branca, sem stderr visivel. Pra
detectar: rodar `python MetaCluster.py` (com console) num PC de
teste antes de fazer release.

Pattern de bug recorrente: removo `btn_xxx = tk.Button(...)` mas
deixo `self._add_tooltip(btn_xxx, ...)` ou `btn_xxx.bind(...)`
algumas linhas abaixo. Em runtime: `UnboundLocalError`.

### 4. Migrations sao caminho perigoso — testar em PC limpo

Migrations rodam no boot APOS auto-update. Bug em migration
quebra TODOS os clients que atualizarem (e nao tem rollback).

Lecao do 1.0.20/1.0.21:
- `clean_pycache` com `rglob('__pycache__')` recursivo apagava
  tambem `python/Lib/site-packages/.../__pycache__` durante uso
  do Python embedded — crash silencioso
- Fix: lista FIXA de pycaches do APP (nao recursivo)

Sempre que adicionar migration, ler `04-migrations-framework.md`.

### 5. Setup tema dark NAO mata explorer

Lecao do 1.0.13: cleanup agressivo de icon cache (kill
explorer.exe + del DBs + start explorer) causa "desktop preto"
em alguns Win10/11. Fix: usar so `ie4uinit.exe -show` no [Run]
do Inno + cleanup gentle nas migrations.

### 6. Auto-update e setup.exe entregam coisas DIFERENTES

| Mudanca | Auto-update entrega | Setup.exe entrega |
|---------|---------------------|-------------------|
| Codigo .py | SIM | SIM |
| icon.ico | SIM (no zip a partir do 1.0.12) | SIM |
| Python embedded (numpy, deps) | NAO (arquivos `python/` nao no zip) | SIM |
| Logica do Inno [Run] | NAO | SIM |
| Banner do wizard (wizard_image.bmp) | NAO | SIM |
| migrations.py | SIM (zip) | SIM (`.iss [Files]`) |

Pra mudar deps Python ou logica do Inno, cliente PRECISA de
setup.exe novo — nao da pra entregar via zip.

## Historico de bugs criticos (lecoes)

| Versao | Bug | Causa | Fix |
|--------|-----|-------|-----|
| 1.0.5 | Server caindo quando user fechava admin_ui | admin_ui rodava Flask em thread daemon | Cloudflared como Windows Service + admin_ui so usado pra admin |
| 1.0.6 | "requests nao instalado" no PC novo | Setup nao instalava deps; user precisava `pip install` manual | Bundlear Python embedded com wheels (1.0.6) |
| 1.0.10 | Auto-update via zip nao tomava efeito | github_updater nao strip "METACLUSTER SETUP/" prefix | Build sem prefix + updater defensivo (1.0.12) |
| 1.0.13 | "Desktop preto" pos-install | Inno [Run] matava explorer.exe agressivamente | Voltar pra ie4uinit gentle (1.0.14) |
| 1.0.16-19 | Headers IND/SIM/REAL viravam tofu (▼) | Color emoji nao renderiza no Tk embedded | Texto puro + bg colorido (1.0.19) |
| 1.0.20 | App crashava no boot apos upgrade | Migration `clean_pycache` apagava deps em uso | Lista fixa de paths, nao recursivo (1.0.22) |
| 1.0.21-22 | Janela branca e fecha | NameError `btn_log` orfao (tooltip nao removido junto com btn) | Limpar referencias adjacentes ao remover codigo (1.0.23) |
| 1.0.21-22 | "migrations.py ausente" no boot | `.iss [Files]` nao tinha migrations.py | Adicionar em ambos canais (1.0.23) |

## Como aplicar

Ao receber solicitacao de alteracao em ORACULO SETUP/:
1. Identificar quais agentes 01-11 podem ser afetados.
2. LER os agentes relevantes ANTES de editar.
3. Implementar a mudanca respeitando os invariantes.
4. ANTES DE PUBLICAR: executar checklist 12.
5. Apos audit, atualizar agente se descobriu lecao nova.

> Se for ambicioso e quebra alguma regra, AVISAR o user. Nunca
> "mover rapido e quebrar coisas" no ORACULO SETUP — cada release
> ruim quebra o app de cliente que ja confiou em ate 1.0.X.
