# Agente: License Server + Cloudflare Tunnel

> Server centralizado pra ativacao + heartbeat + telemetria + sync.
> Acessivel via tunnel Cloudflare em `https://license.blackfraudscore.com.br`.

## Arquitetura

```
Cliente MetaCluster (qualquer PC, qualquer rede)
       │  HTTPS 443
       ▼
license.blackfraudscore.com.br  (Cloudflare DNS)
       │  Edge Cloudflare
       ▼
Cloudflare Tunnel "metacluster"  (Windows Service)
       │  HTTP localhost:5000
       ▼
Flask app.py (server)  (no PC dev do admin)
       │
       ▼
SQLite license_db.sqlite
```

## Componentes (no PC do admin)

### 1. Cloudflared (Windows Service)

- **Nome do service:** `Cloudflared`
- **Path:** `C:\cloudflared\cloudflared.exe tunnel --config "C:\ProgramData\Cloudflare\cloudflared\config.yml" run metacluster`
- **StartType:** Automatic (sobrevive reboot)
- **Roda como:** LocalSystem
- **Status esperado:** Running

**Verificar:**
```powershell
Get-Service Cloudflared
```

### 2. Flask app.py (license server)

- **Path:** `ORACULO SETUP/server/app.py`
- **Porta:** 5000 (`0.0.0.0:5000` — escuta todas interfaces)
- **Iniciado por:** `admin_ui.py` (UI do admin) ou direto via `python app.py`
- **DB:** `ORACULO SETUP/server/license_db.sqlite`
- **Chave RSA privada:** `ORACULO SETUP/server/private_key.pem` (NUNCA commitar)

### 3. admin_ui.py

UI Tkinter pra gerenciar licencas, ver users, logs, etc. Inicia o
Flask em thread daemon ao abrir.

**ATENCAO CRITICA:** se o admin fechar `admin_ui.py`, o Flask thread
morre junto. Server fica down. Cloudflared continua rodando mas
retorna 502 porque nao tem nada em localhost:5000.

**Pra producao real (24/7):** usar NSSM ou Task Scheduler pra rodar
`app.py` como servico independente. Atualmente esta no PC dev do user
e roda enquanto admin_ui.py esta aberto.

## Endpoints (cliente facing)

| Endpoint | Auth | Funcao |
|----------|------|--------|
| `POST /api/activate` | license_key + hardware_hash | Primeira ativacao em PC novo |
| `POST /api/heartbeat` | hardware_hash + token user_id | Renova token TTL 1h |
| `POST /api/telemetry` | X-HW-Hash + X-User-Id | Push de snapshots/trades/settings |
| `GET /api/sync/user_settings` | X-HW-Hash + X-User-Id | Pull de visual_settings + strategies |
| `GET /api/gamma/<asset>/<date>` | X-HW-Hash + X-User-Id | Download de dados gamma |
| `GET /health` | (publico) | Healthcheck |

## Endpoints (admin facing — `X-Admin-Token` required)

- `GET /api/admin/users` — lista users
- `GET /api/admin/user/<user_id>` — detalhes + snapshots
- `POST /api/admin/create_license` — criar licenca
- `POST /api/admin/edit_license` — mudar tipo/dias/username
- `POST /api/admin/revoke` — revogar
- `POST /api/admin/transfer` — mudar hardware_hash (transferir PC)
- `GET /api/admin/user_settings/<user_id>` — ler configs do user
- `GET /api/admin/trades/<user_id>` — listar trades
- `POST /api/admin/gamma/upload` — upload manual de gamma JSON
- ...

`ADMIN_TOKEN` em `server/admin_token.txt` (gerado automaticamente
no primeiro boot do admin_ui).

## STRICT MODE (anti-pirata)

Token assinado tem TTL CURTO (1h). Cliente PRECISA renovar via
heartbeat periodico. Se cliente perder contato com server alem do
`grace_minutes` (30 min default), trava o sistema.

Resultado: pirata copiando token cache nao roda alem de 30 min sem
o server.

## Tabelas do DB

| Tabela | Conteudo |
|--------|----------|
| licenses | id, key, user_id, username, license_type, expires_at, hardware_hash, revoked, ... |
| activations | log de cada ativacao (license_id, hardware_hash, components, ip, ts) |
| snapshots | telemetria periodica de cada cliente |
| trades | 1 row por ordem (real/replay) — sync via /api/telemetry |
| user_settings | visual_settings_json + strategies_json por user_id |
| user_clusters | snapshot dos clusters por user/symbol/date (pra admin-view offline) |
| deleted_trades | tombstones de trades que admin deletou (pra cliente apagar local tb) |

## Como qualquer PC novo se conecta

1. Cliente baixa `MetaCluster_Setup_X.Y.Z.exe`.
2. Inno instala em `%LOCALAPPDATA%\MetaCluster\` com `config.json` apontando pra
   `https://license.blackfraudscore.com.br`.
3. Roda app — pede license_key (popup primeiro boot).
4. App bate `POST /api/activate` com `{license_key, hardware_hash, components}`.
5. Server valida + retorna token RSA-assinado TTL 1h.
6. Cliente cacheia token em `%APPDATA%\MetaCluster\license.token` (XOR com hardware_hash).
7. Heartbeat a cada 30s renova token.
8. **Bonus 1.0.15+:** apos activate, cliente pull automatic de visual_settings + strategies
   do server (cloud sync — ver agente 06).

## Pre-requisitos pra qualquer PC do mundo conectar

- DNS resolve `license.blackfraudscore.com.br` (publico, qualquer rede com saida HTTPS)
- TLS handshake OK (Cloudflare termina, proxy pro tunnel)
- Tunnel rodando (Cloudflared service Up)
- Flask server respondendo em :5000

**Sem firewall/port-forward necessario:** tunnel Cloudflare usa saida
HTTPS:443, atravessa qualquer NAT/CGNAT.

## License keys (geracao)

3 caminhos pra criar nova:

a) **Admin UI** (`server/admin_ui.py`): botao "Criar licenca" → popup com nome/email/tipo.

b) **API direta** (PowerShell):
```powershell
$adminToken = Get-Content "ORACULO SETUP/server/admin_token.txt" -Raw
Invoke-RestMethod `
    -Uri "https://license.blackfraudscore.com.br/api/admin/create_license" `
    -Method Post `
    -Headers @{"X-Admin-Token" = $adminToken.Trim()} `
    -ContentType "application/json" `
    -Body (@{
        user_id = "fulano@email.com"
        username = "Fulano"
        license_type = "FULL"  # ou "TRIAL" + days
    } | ConvertTo-Json)
```

c) **SQLite direto** (nao recomendado).

## Regras de protecao

### 1. NUNCA commitar `private_key.pem` ou `admin_token.txt`

Ja esta no `.gitignore`:
```
ORACULO SETUP/server/private_key.pem
ORACULO SETUP/server/admin_token.txt
```

Vazamento = comprometimento total da seguranca. Rotacionar par RSA
e regenerar tokens emergencialmente.

### 2. Tunnel sempre rodando

Cloudflared Service deve estar Running. Reboot OK (Automatic
start). Se Down, server inacessivel mesmo com Flask up.

### 3. Server (Flask) tem que estar UP enquanto admin_ui aberto

Solucao temporaria atual. Pra producao: sair do admin_ui significa
server down. Migrar pra service Windows (NSSM) quando user pedir.

### 4. /health sempre publico

Endpoint `/health` SEM auth — usado pra monitoramento externo.
Resposta `{"ok": true, "ts": <unix_ts>}`.

### 5. SQLite db backup

`license_db.sqlite` tem TODAS as licencas + historico. Perda = perda
de TUDO. Backup periodico recomendado (manual por enquanto).

## Historico

- 1.0.5: tunnel Cloudflare introduzido (antes era localhost so)
- 1.0.7: Inno wizard com tema dark + banner
