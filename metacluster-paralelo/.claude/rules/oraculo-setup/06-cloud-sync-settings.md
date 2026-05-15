# Agente: Cloud Sync de Configuracoes

> Cliente que reinstala/troca PC e ativa com mesma `license_key` recupera
> automaticamente `visual_settings.json` + `strategies.json` do server.

## Fluxo

### Push (automatico, ja existia)

`POST /api/telemetry` recebe payload com `visual_settings` + `strategies`
junto com snapshots de trades. Cliente envia periodicamente
(`telemetry_interval_sec` no config.json, default 30s).

Server faz UPSERT na tabela `user_settings`:
```sql
INSERT OR REPLACE INTO user_settings (user_id, hardware_hash,
    visual_settings_json, strategies_json, updated_at) VALUES (?,?,?,?,?)
```

### Pull (introduzido em 1.0.15)

`GET /api/sync/user_settings` — auth via `X-HW-Hash` + `X-User-Id`.
Retorna ultimo blob salvo:
```json
{
  "visual_settings": {...} ou null,
  "strategies": [...] ou null,
  "updated_at": 1730000000 ou 0
}
```

### Quando o pull dispara

`MetaCluster.py _check_license`:
```python
if status == LicenseStatus.NOT_ACTIVATED:
    key = _prompt_license_key()
    ok, msg = client.activate(key)
    if ok:
        status, token = client.check()
        # PULL aqui:
        _restore_cloud_settings(client)
```

So roda no caminho `NOT_ACTIVATED → activate(success)`. Cliente ja
ativado (cache de token valido) NAO faz pull.

**Razao:** quem ja esta operando nao deve ter configs sobrescritas
silenciosamente. Pull e pra recuperacao em PC novo / reinstalacao
fresh.

## Implementacao

### Cliente: `LicenseClient.pull_user_settings()`

`license/client.py`:
```python
def pull_user_settings(self):
    if requests is None: return None
    user_id = self.get_user_id() or ''
    if not user_id: return None
    try:
        resp = requests.get(
            f"{self.server_url}/api/sync/user_settings",
            headers={
                'X-HW-Hash': self._hardware_hash,
                'X-User-Id': user_id,
            },
            timeout=10)
        if resp.status_code != 200: return None
        return resp.json()
    except Exception as e:
        return None
```

### Cliente: `_restore_cloud_settings()` em MetaCluster.py

```python
def _restore_cloud_settings(client):
    pulled = client.pull_user_settings()
    if not pulled: return
    vs = pulled.get('visual_settings')
    strats = pulled.get('strategies')
    if vs:
        (HERE / 'visual_settings.json').write_text(
            json.dumps(vs, indent=2, ensure_ascii=False),
            encoding='utf-8')
    if strats:
        (HERE / 'strategies.json').write_text(...)
    # Mostra toast "Configuracoes restauradas do servidor"
```

Operacao OPCIONAL (try/except). Se falhar, segue boot normal.

### Server: `GET /api/sync/user_settings`

`server/app.py`:
```python
@app.route('/api/sync/user_settings', methods=['GET'])
def sync_user_settings_pull():
    if not _gamma_auth(request):  # X-HW-Hash + X-User-Id
        return jsonify(error='unauthorized'), 403
    user_id = request.headers.get('X-User-Id', '')
    row = conn.execute(
        "SELECT visual_settings_json, strategies_json, updated_at "
        "FROM user_settings WHERE user_id=?", (user_id,)).fetchone()
    if not row:
        return jsonify(visual_settings=None, strategies=None, updated_at=0)
    return jsonify(...)
```

## Regras de protecao

### 1. Pull SOBRESCREVE local

`_restore_cloud_settings` reescreve `visual_settings.json` e
`strategies.json` localmente. Se cliente JA tem configs locais
diferentes (ex: comecou a editar antes de ativar), os locais sao
PERDIDOS.

Mitigacao atual: pull so roda no caminho `NOT_ACTIVATED → activate`,
que e momento natural pra "recomecar limpo". Cliente ja ativado nao
sofre sobrescrita.

### 2. Server e fonte da verdade APENAS no pull

Push NAO sobrescreve no cliente. Cliente pode editar local livremente —
proximo telemetry envia novo estado. Server apenas armazena.

### 3. Ordem do boot

```
1. Update check
1.5. Migrations
2. DLL nativa
3. Licenca check
   - se NOT_ACTIVATED → activate → pull_user_settings → escreve files
4. Importa Engine_master
5. Inicia UI (le visual_settings.json — agora restaurado)
```

Pull roda ANTES do Engine_master.py importar (que vai ler os JSONs).
Sequencia correta.

### 4. Conflito multi-PC

Se user usa MetaCluster em 2 PCs simultaneamente:
- PC A edita config X, telemetria envia
- PC B edita config Y, telemetria envia depois
- Server tem config Y (last write wins)
- PC A na proxima ativacao recebe Y
- Pode conflitar com edicoes locais de A se A reinstalar

Mitigacao: pull so apos clean install (NOT_ACTIVATED). Cliente
ativado mantem trabalho local.

### 5. Pull pode demorar 10s (timeout requests)

Sincrono no boot. Se server lento, atrasa entrada na UI. Aceitavel
porque so roda na primeira ativacao (raro).

## Que nao sincroniza

- `entry_log.jsonl` (push so via telemetry_diff, nao pull)
- `replay_log.jsonl` (idem)
- `last_seen_version.txt` (estado local)
- `license.token` (gerado per-PC pelo activate, nunca compartilha)
- Configs do PC (`config.json` — server URL, dev_mode etc)

## Como testar

1. PC A: configura cores, presets, estrategias
2. Aguarda 30s — telemetry envia
3. Verifica server tem o snapshot:
   ```sql
   SELECT updated_at, length(visual_settings_json), length(strategies_json)
   FROM user_settings WHERE user_id='<user>'
   ```
4. PC B (limpo): instala setup, ativa com mesma key
5. Apos `Ativacao OK`, espera toast "Configuracoes restauradas"
6. Abre app — visual_settings + strategies = A

## Historico

- 1.0.15: cloud sync introduzido. Push ja existia em /api/telemetry
  desde release anterior. Pull GET /api/sync/user_settings novo.
