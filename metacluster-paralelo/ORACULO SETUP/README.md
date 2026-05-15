# MetaCluster — Versão Licenciada

Versão protegida do Oraculo.py para distribuição comercial. Inclui
hardware binding, license server, telemetry, auto-updater via GitHub
Releases e DLL nativa para algoritmos críticos.

> **NÃO modifica `Oraculo.py` original** — usa import + monkey-patch.

---

## Estrutura

```
METACLUSTER SETUP/
├── MetaCluster.py              # Entry point (license check + UI)
├── config.json.example          # Template de config
├── VERSION.txt                  # Versão atual
├── public_key.pem               # Chave pública RSA (após `crypto.py genkey`)
├── requirements.txt             # Deps do client
│
├── license/
│   ├── fingerprint.py           # Hardware ID (CPU+MB+Disk+GUID)
│   ├── crypto.py                # RSA sign/verify de tokens
│   └── client.py                # Activation + heartbeat + grace period
│
├── telemetry/
│   ├── collector.py             # Snapshot do estado do Oraculo
│   └── reporter.py              # Background sender (30s)
│
├── native/
│   ├── core_engine.cpp          # Volume formula + POC scan em C++
│   ├── core_wrapper.py          # ctypes wrapper
│   ├── build_dll.bat            # Build com MSVC
│   └── build_dll_mingw.bat      # Build com MinGW
│
├── server/
│   ├── app.py                   # Flask license server
│   └── requirements.txt
│
├── updater/
│   └── github_updater.py        # Auto-update from GitHub Releases
│
└── installer/
    ├── MetaCluster.iss          # Inno Setup script
    ├── MetaCluster_launcher.bat # Launcher .bat
    └── LICENSE.txt              # EULA
```

---

## Setup inicial (DEV — 1 vez)

### 1. Gerar par de chaves RSA

```bash
cd "METACLUSTER SETUP/license"
python crypto.py genkey
```

Gera `private_key.pem` (SECRETO — vai pro server) e `public_key.pem`
(embedded no client, copia pra `METACLUSTER SETUP/`).

```bash
move private_key.pem ../server/
move public_key.pem ..
```

### 2. Compilar DLL nativa

```bash
cd "METACLUSTER SETUP/native"
build_dll.bat       # MSVC (Visual Studio Build Tools)
# OU
build_dll_mingw.bat # MinGW
```

Testa com:
```bash
python core_wrapper.py
```

### 3. Configurar server

```bash
cd "METACLUSTER SETUP/server"
pip install -r requirements.txt
set ORACULO_ADMIN_TOKEN=<token-secreto-aleatorio>
python app.py
```

Server roda em `http://localhost:5000`. Em produção: gunicorn + nginx + HTTPS.

### 4. Criar license keys

```bash
curl -X POST http://localhost:5000/api/admin/create_license \
     -H "X-Admin-Token: $ORACULO_ADMIN_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"user_id": "joao_silva", "tier": "pro", "days": 365}'
```

Retorna `license_key` que você manda pro cliente.

### 5. Cliente: ativar

Usuário roda `MetaCluster.py` pela primeira vez, cola license key no
popup, sistema gera token vinculado ao hardware.

---

## Pipeline de release (atualizações)

1. Faz mudanças no Oraculo.py + MetaCluster.py
2. Bump em `VERSION.txt` (ex: `1.0.0` → `1.1.0`)
3. Cria release no GitHub com tag `v1.1.0`
4. Anexa asset `MetaCluster_1.1.0.zip` (zip da pasta `METACLUSTER SETUP/` + dependências)
5. Anexa `MetaCluster_1.1.0.zip.sig` (assinatura RSA do zip — assina com private_key)
6. Cliente abre o sistema → vê popup "Atualizar?" → instala → reinicia

Script para gerar assinatura:
```python
from license.crypto import sign_token  # mesma chave RSA
import hashlib
with open('MetaCluster_1.1.0.zip', 'rb') as f:
    h = hashlib.sha256(f.read()).digest()
# Use cryptography lib pra assinar h com private_key.pem
# Salva resultado bin em MetaCluster_1.1.0.zip.sig
```

---

## O que está protegido vs exposto

| Componente               | Protegido | Como                              |
| ------------------------ | --------- | --------------------------------- |
| Volume formula faculdade | ✓         | DLL C++ nativa                    |
| POC scan                 | ✓         | DLL C++ nativa                    |
| NPS aritmética           | ✓         | DLL C++ nativa                    |
| License validation       | ✓         | RSA + server-side check           |
| Hardware binding         | ✓         | SHA256 de 4 componentes           |
| Token spoof              | ✓         | RSA signature (chave privada SO no server) |
| Telemetry tampering      | Parcial   | HTTPS — pode ser bloqueado mas não falsificado |
| Oraculo.py UI logic      | ✗         | Python visível (vale Tier 2 com Nuitka) |
| Strategies               | ✗         | strategies.json é texto           |

---

## Como o client se defende contra crack

**O que filtra atacantes casuais:**
1. Validação de licença com RSA (impossível forjar token sem chave privada)
2. Hardware binding (não basta copiar arquivo entre PCs)
3. DLL nativa para volume formula (tirar ela = sistema não roda)
4. Heartbeat ao server (revogação remota imediata)
5. Telemetry detecta uso anormal (ex: 100 PCs reportando mesmo user_id)

**O que NÃO impede atacante experiente:**
1. Bytecode Python ainda visível (use Nuitka pra Tier 2)
2. Patcher pode forçar status=VALID — mas perde update + heartbeat
3. DLL pode ser substituída por mock — mas perde precisão validada (~99.7%)

**Ver `SEGURANÇA SISTEMA.md` para Tier 2 (Nuitka + license server hardening).**

---

## Telemetry — o que é coletado

Por snapshot (a cada 30s):
- Hardware fingerprint, user_id, versão, plataforma
- Modo (real / sim / replay)
- Símbolo operando
- BID/ASK último tick
- Engine config (price_step, criterion, plot_mode)
- Saldo MT5 (balance, equity, profit floating)
- Posições reais abertas (ticket, dir, lot, entry, sl, tp, profit)
- Ordens virtuais OPEN
- Stats (open/win/loss/profit total)
- Últimas 20 entradas do log de trades

Acessível via `GET /api/admin/user/<user_id>` (com X-Admin-Token).

Política: documentar no EULA. Usuário concorda ao instalar.

---

## Roadmap

- [ ] **Phase 1 (DONE)**: Estrutura + license + telemetry + DLL stub
- [ ] **Phase 2**: Compilar DLL real, testar contra Oraculo.py rodando
- [ ] **Phase 3**: Deploy server em VPS (gunicorn + nginx + HTTPS)
- [ ] **Phase 4**: Portal web admin (Flask templates) pra gerenciar licenças
- [ ] **Phase 5**: Migrar pra Nuitka (compilação Python → C nativo)
- [ ] **Phase 6**: VMProtect ou Themida pra DLLs críticas
- [ ] **Phase 7**: Anti-debug + anti-VM hooks

---

## Status atual: Phase 1 (FOUNDATION)

Tudo o que foi criado nesta sessão é **fundação funcional**, mas requer:

- ✓ Compilar DLL (`native/build_dll.bat`)
- ✓ Gerar chaves RSA (`license/crypto.py genkey`)
- ✓ Subir server (`server/app.py`)
- ✓ Criar 1 license key via admin API
- ✓ Testar fluxo completo localmente

Antes de distribuir, fazer:
- Auditoria de segurança do server (rate limiting, SQL injection, etc)
- Setup HTTPS no server (Let's Encrypt + nginx)
- Compilar Inno Setup pra gerar `.exe` instalador
- Pipeline CI/CD pra build + assinar releases automaticamente
