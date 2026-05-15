"""License Server (Flask + SQLite + RSA) — STRICT MODE.

Endpoints:
    POST /api/activate        — primeira ativacao (license_key + hardware)
    POST /api/heartbeat       — periodico (renova token TTL curto + valida)
    POST /api/telemetry       — recebe snapshots
    GET  /api/admin/users     — admin: lista usuarios
    GET  /api/admin/user/<id> — admin: detalhes + ultimos snapshots
    POST /api/admin/revoke    — admin: revoga licenca
    POST /api/admin/transfer  — admin: transfere licenca pra novo PC
    POST /api/admin/edit_license — admin: muda tipo/dias/username

LICENCA: cada licenca tem
    license_type: 'TRIAL' (com expires_at) ou 'FULL' (eterna)
    username: nome cadastrado (mostrado na UI do cliente)
    user_id: identificador unico (email/login)

STRICT MODE:
    - Token assinado tem TTL CURTO (1h por padrao)
    - Cliente precisa contatar server periodicamente pra renovar
    - Se cliente fica >GRACE_MINUTES sem contato, vira BLOCKED
    - Pirata copiando token nao roda offline alem do TTL curto

Schema SQLite (auto-criado/migrado em primeira run):
    licenses(id, key, user_id, username, license_type, tier,
             expires_at, hardware_hash, activated_at, revoked,
             created_at, notes)
    snapshots(id, hardware_hash, user_id, ts, payload_json, ip)
    activations(id, license_id, hardware_hash, components_json,
                activated_at, ip)
"""
import os
import sys
import json
import time
import sqlite3
import secrets
from pathlib import Path

# Ajusta path pra import do crypto.py do license/
sys.path.insert(0, str(Path(__file__).parent.parent))
from license.crypto import sign_token

try:
    from flask import Flask, request, jsonify
except ImportError:
    print("ERRO: flask nao instalado. pip install flask cryptography")
    sys.exit(1)

# Flask-SocketIO pra COPY trading (master -> slaves real-time).
# Opcional — se nao instalada, server continua funcionando sem WS.
try:
    from flask_socketio import SocketIO, emit, join_room, leave_room
    _SOCKETIO_AVAILABLE = True
except ImportError:
    SocketIO = None
    emit = join_room = leave_room = None
    _SOCKETIO_AVAILABLE = False
    print("[WS] flask-socketio nao instalado — COPY trading desativado. "
          "pip install flask-socketio")


HERE = Path(__file__).parent
DB_PATH = HERE / 'license_db.sqlite'
PRIV_KEY = HERE / 'private_key.pem'
PUB_KEY = HERE / 'public_key.pem'
ADMIN_TOKEN = os.environ.get('ORACULO_ADMIN_TOKEN', 'change-me-please')

# Tier defaults
DEFAULT_TIER = 'pro'

# Token TTL: 1h. Heartbeat a cada 30s renova bem antes de expirar.
# Antes era 5min (muito agressivo — qualquer interrupcao curta do
# server fazia cliente bloquear na proxima abertura). 1h da margem
# pra reinicios de server, micro-quedas de internet etc. Anti-pirata
# continua: pirata sem server roda no max 1h antes de expirar.
TOKEN_TTL_SEC = 3600

# Timestamp "eterno" pra licenca FULL (year 2099, ~2.3 bilhoes de segundos)
ETERNAL_EXPIRES_AT = 4070908800  # 2099-01-01 UTC


# ============================================================
# DB init + migration
# ============================================================

def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def _has_column(conn, table, col):
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r['name'] == col for r in rows)


def init_db():
    conn = get_db()
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS licenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key TEXT UNIQUE NOT NULL,
            user_id TEXT NOT NULL,
            tier TEXT DEFAULT 'pro',
            expires_at INTEGER NOT NULL,
            hardware_hash TEXT,
            activated_at INTEGER,
            revoked INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL,
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            hardware_hash TEXT NOT NULL,
            user_id TEXT,
            ts INTEGER NOT NULL,
            payload_json TEXT NOT NULL,
            ip TEXT
        );

        CREATE TABLE IF NOT EXISTS activations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            license_id INTEGER NOT NULL,
            hardware_hash TEXT NOT NULL,
            components_json TEXT,
            activated_at INTEGER NOT NULL,
            ip TEXT,
            FOREIGN KEY(license_id) REFERENCES licenses(id)
        );

        CREATE INDEX IF NOT EXISTS idx_snap_hw ON snapshots(hardware_hash);
        CREATE INDEX IF NOT EXISTS idx_snap_user ON snapshots(user_id);
        CREATE INDEX IF NOT EXISTS idx_snap_ts ON snapshots(ts);
        CREATE INDEX IF NOT EXISTS idx_snap_user_ts ON snapshots(user_id, ts);
        CREATE INDEX IF NOT EXISTS idx_lic_key ON licenses(key);
        CREATE INDEX IF NOT EXISTS idx_lic_user ON licenses(user_id);
    """)
    # Migracoes incrementais — adiciona colunas se nao existem
    if not _has_column(conn, 'licenses', 'username'):
        c.execute("ALTER TABLE licenses ADD COLUMN username TEXT DEFAULT ''")
    if not _has_column(conn, 'licenses', 'license_type'):
        c.execute("ALTER TABLE licenses ADD COLUMN license_type TEXT DEFAULT 'FULL'")
    if not _has_column(conn, 'licenses', 'last_heartbeat_at'):
        c.execute("ALTER TABLE licenses ADD COLUMN last_heartbeat_at INTEGER")

    # Tabela trades — 1 row por ordem unica (id e o log_id do cliente).
    # Atualizada quando ordem fecha (result OPEN -> WIN/LOSS).
    # payload_json contem snapshot completo (cluster context, MT5 info,
    # account, etc) — usado pelo Inspector pra reconstituir a entrada.
    # log_source: 'REAL' (entry_log.jsonl), 'SIM' (sim_log.jsonl) ou
    # 'REPLAY' (replay_log.jsonl).
    c.execute("""
        CREATE TABLE IF NOT EXISTS trades (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            hardware_hash TEXT,
            log_source TEXT DEFAULT 'REAL',
            symbol TEXT,
            strategy TEXT,
            direction TEXT,
            mode TEXT,
            mt5_server TEXT,
            mt5_login INTEGER,
            entry REAL,
            tp REAL,
            sl REAL,
            result TEXT,
            opened_at TEXT,
            closed_at TEXT,
            closed_price REAL,
            pnl_usd REAL,
            payload_json TEXT NOT NULL,
            updated_at INTEGER NOT NULL
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_trades_user ON trades(user_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_trades_result ON trades(result)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_trades_opened ON trades(opened_at)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_trades_source ON trades(log_source)")
    # Migracao se tabela existia sem log_source
    if not _has_column(conn, 'trades', 'log_source'):
        c.execute("ALTER TABLE trades ADD COLUMN log_source TEXT DEFAULT 'REAL'")

    # Tabela user_settings — armazena visual_settings + strategies do user.
    # 1 row por user (atualizada cada telemetria). Usado por Inspector e
    # admin-view (admin abre MetaCluster com configs identicas do user).
    c.execute("""
        CREATE TABLE IF NOT EXISTS user_settings (
            user_id TEXT PRIMARY KEY,
            hardware_hash TEXT,
            visual_settings_json TEXT,
            strategies_json TEXT,
            updated_at INTEGER NOT NULL
        )
    """)
    # Migracao: adiciona strategies_json se faltava
    if not _has_column(conn, 'user_settings', 'strategies_json'):
        c.execute("ALTER TABLE user_settings "
                  "ADD COLUMN strategies_json TEXT")

    # Tabela deleted_trades — TOMBSTONES de trades que admin deletou.
    # Necessario porque cliente continua enviando trades via telemetria —
    # sem tombstone, server ressuscita o que admin acabou de deletar.
    # Cliente ao sincronizar le essa tabela e remove local tambem.
    c.execute("""
        CREATE TABLE IF NOT EXISTS deleted_trades (
            id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            deleted_at INTEGER NOT NULL,
            PRIMARY KEY (id, user_id)
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_deleted_user "
              "ON deleted_trades(user_id)")

    # Tabela user_clusters — snapshot dos clusters do user por dia/symbol.
    # Permite admin-view OFFLINE (sem MT5 do admin precisar do mesmo
    # broker do user). 1 row por (user_id, symbol, date) — UPSERT.
    c.execute("""
        CREATE TABLE IF NOT EXISTS user_clusters (
            user_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            date TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            symbol_info_json TEXT,
            count INTEGER DEFAULT 0,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (user_id, symbol, date)
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_clusters_user "
              "ON user_clusters(user_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_clusters_date "
              "ON user_clusters(date)")

    # Tabela settings_events — log de mudancas em visual_settings.json
    # e strategies.json. Cliente computa diff em _save_settings e envia
    # via POST /api/settings_event. Permite admin ver historico tipo
    # "user mudou bg_color de #000 pra #111 em 2026-05-11 14:32".
    c.execute("""
        CREATE TABLE IF NOT EXISTS settings_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            hardware_hash TEXT,
            ts INTEGER NOT NULL,
            field_path TEXT NOT NULL,
            old_value TEXT,
            new_value TEXT,
            source TEXT DEFAULT 'visual_settings'
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_settings_events_user "
              "ON settings_events(user_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_settings_events_ts "
              "ON settings_events(ts)")

    # Tabela copy_pairs — COPY TRADING (master -> slaves).
    # Quando master abre ordem, server emite via WebSocket pros slaves
    # ativos que tenham mesma symbol + price_step + criterion. Slaves
    # offline sao ignorados (sem fila).
    # copy_mode: 'real_only' (so REAL no slave), 'sim_only' (so virtual),
    #            'both' (REAL se ativo, senao virtual).
    # notify_slave_on_error: popup no slave se ordem falhar (saldo etc).
    # show_status_badge: badge discreto no rodape do slave mostrando o
    # status atual do copy (REAL/SIM/AMBOS) — opt-in por pair.
    c.execute("""
        CREATE TABLE IF NOT EXISTS copy_pairs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            master_user_id TEXT NOT NULL,
            slave_user_id TEXT NOT NULL,
            enabled INTEGER DEFAULT 1,
            notify_slave_on_error INTEGER DEFAULT 0,
            copy_mode TEXT DEFAULT 'real_only',
            show_status_badge INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL,
            UNIQUE(master_user_id, slave_user_id)
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_copy_master "
              "ON copy_pairs(master_user_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_copy_slave "
              "ON copy_pairs(slave_user_id)")
    # Migrations incrementais — adiciona colunas em DBs ja criadas
    if not _has_column(conn, 'copy_pairs', 'copy_mode'):
        c.execute("ALTER TABLE copy_pairs ADD COLUMN "
                  "copy_mode TEXT DEFAULT 'real_only'")
    if not _has_column(conn, 'copy_pairs', 'show_status_badge'):
        c.execute("ALTER TABLE copy_pairs ADD COLUMN "
                  "show_status_badge INTEGER DEFAULT 0")

    # Tabela copy_events — log de eventos do copy (auditoria).
    # Tipos: 'order_relayed' (master->N slaves), 'slave_executed',
    # 'slave_failed' (saldo, broker, etc), 'slave_skipped' (offline,
    # symbol diferente, etc).
    c.execute("""
        CREATE TABLE IF NOT EXISTS copy_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts INTEGER NOT NULL,
            master_user_id TEXT,
            slave_user_id TEXT,
            event_type TEXT NOT NULL,
            symbol TEXT,
            direction TEXT,
            volume REAL,
            payload_json TEXT
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_copy_events_master "
              "ON copy_events(master_user_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_copy_events_slave "
              "ON copy_events(slave_user_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_copy_events_ts "
              "ON copy_events(ts)")

    # Migration: coluna latency_ms (end-to-end master->slave em ms).
    # Computada quando slave reporta copy_result com master_emit_ts.
    if not _has_column(conn, 'copy_events', 'latency_ms'):
        c.execute("ALTER TABLE copy_events ADD COLUMN latency_ms INTEGER")

    conn.commit()
    conn.close()


# ============================================================
# App
# ============================================================

app = Flask(__name__)
init_db()

# Inicia Flask-SocketIO pra COPY trading. async_mode='threading' usa
# threads Python normais — compativel com o resto do server (sem
# eventlet/gevent). cors_allowed_origins='*' permite client de
# qualquer dominio (controle de acesso fica no auth do connect).
if _SOCKETIO_AVAILABLE:
    socketio = SocketIO(app, cors_allowed_origins='*',
                         async_mode='threading',
                         logger=False, engineio_logger=False)
else:
    socketio = None

# Mapa user_id -> sid (session id do WebSocket). Permite emit direto pra
# usuario sem broadcast. Acesso protegido por _ws_lock pra thread-safety.
import threading as _ws_threading
_ws_lock = _ws_threading.Lock()
_user_sids = {}      # user_id -> set of sids (mesmo user pode ter multiplas sessoes)
_sid_to_user = {}    # sid -> user_id (reverse lookup)


def _build_copy_status(slave_uid):
    """Constroi o payload de status COPY pra um slave.
    Lista todos os masters configurados pra esse slave + flags.

    Retorna: {pairs: [{master_uid, copy_mode, show_badge, notify}, ...],
              any_show_badge: bool, summary_mode: str}
    summary_mode resume os modos: 'none', 'real', 'sim', 'both', 'mixed'."""
    try:
        conn = get_db()
        rows = conn.execute(
            "SELECT master_user_id, copy_mode, show_status_badge, "
            "notify_slave_on_error FROM copy_pairs "
            "WHERE slave_user_id=? AND enabled=1",
            (slave_uid,)).fetchall()
        conn.close()
    except Exception:
        rows = []
    pairs = []
    modes = set()
    any_badge = False
    for r in rows:
        mode = (r['copy_mode'] or 'real_only')
        pairs.append({
            'master_uid': r['master_user_id'],
            'copy_mode': mode,
            'show_badge': bool(r['show_status_badge']),
            'notify': bool(r['notify_slave_on_error']),
        })
        modes.add(mode)
        if r['show_status_badge']:
            any_badge = True
    # Sumario do modo (pra UI exibir uma label resumida)
    if not pairs:
        summary = 'none'
    elif len(modes) == 1:
        only = next(iter(modes))
        summary = {'real_only': 'real',
                    'sim_only': 'sim',
                    'both': 'both'}.get(only, 'real')
    else:
        summary = 'mixed'
    return {
        'pairs': pairs,
        'any_show_badge': any_badge,
        'summary_mode': summary,
    }


def _emit_copy_status_to_slave(slave_uid):
    """Push 'copy_status' WS pro slave atualizar badge + cache.
    No-op se WS desativado OU slave offline."""
    if not _SOCKETIO_AVAILABLE or socketio is None:
        return
    with _ws_lock:
        if slave_uid not in _user_sids:
            return  # offline
    try:
        payload = _build_copy_status(slave_uid)
        socketio.emit('copy_status', payload, room=f'user_{slave_uid}')
    except Exception as e:
        print(f"[WS] erro emitindo copy_status pra {slave_uid}: {e}")


def _ws_log_event(master_uid, slave_uid, event_type, symbol=None,
                   direction=None, volume=None, payload=None,
                   latency_ms=None):
    """Insere row em copy_events pra auditoria.
    latency_ms: end-to-end em ms (master_emit_ts -> server now)."""
    try:
        conn = get_db()
        conn.execute(
            "INSERT INTO copy_events (ts, master_user_id, slave_user_id, "
            "event_type, symbol, direction, volume, payload_json, "
            "latency_ms) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (int(time.time()), master_uid, slave_uid, event_type,
             symbol, direction, volume,
             json.dumps(payload) if payload else None,
             int(latency_ms) if latency_ms is not None else None))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"[WS-LOG] erro inserindo evento: {e}")


# Inicia scheduler de gamma (fetch periodico das URLs externas)
try:
    from gamma_scheduler import get_scheduler as _get_gamma_scheduler
    _gamma_sched = _get_gamma_scheduler(
        logger=lambda m: print(f"[GAMMA-SCHED] {m}"))
    _gamma_sched.start()
    print(f"[GAMMA-SCHED] iniciado — fetch a cada "
          f"{_gamma_sched.interval_sec}s, ativos: {_gamma_sched.assets}")
except Exception as _e:
    print(f"[GAMMA-SCHED] FALHOU iniciar: {_e}")
    _gamma_sched = None


def _require_keys():
    """Server precisa SOMENTE da chave privada (assina tokens)."""
    if not PRIV_KEY.exists():
        return ("Setup incompleto: chave privada faltando.\n"
                "Rode no PC dev: cd METACLUSTER SETUP/license && "
                "python crypto.py genkey, mova private_key.pem pra ./server/.")
    return None


def _admin_check(req):
    return req.headers.get('X-Admin-Token') == ADMIN_TOKEN


def _client_ip(req):
    return req.headers.get('X-Forwarded-For', req.remote_addr or '')


def _make_token(row, hw_hash, now):
    """Gera token assinado com TTL curto + metadata da licenca."""
    # token_expires_at = TTL curto (forca renovacao via heartbeat)
    # license_expires_at = quando a LICENCA real expira (TRIAL ou ETERNAL)
    token_expires = now + TOKEN_TTL_SEC
    license_type = row['license_type'] or 'FULL'
    license_expires = row['expires_at']  # data real (TRIAL) ou ETERNAL_EXPIRES_AT
    # TTL nao pode ultrapassar a expiracao real da licenca
    if token_expires > license_expires:
        token_expires = license_expires
    payload = {
        'user_id': row['user_id'],
        'username': row['username'] or '',
        'license_id': row['id'],
        'hardware_hash': hw_hash,
        'tier': row['tier'],
        'license_type': license_type,
        'license_expires_at': license_expires,
        'issued_at': now,
        'expires_at': token_expires,  # TTL curto pro cliente
    }
    return sign_token(payload, str(PRIV_KEY))


# ============================================================
# Endpoints
# ============================================================

@app.route('/api/activate', methods=['POST'])
def activate():
    err = _require_keys()
    if err:
        return jsonify(error=err), 500

    data = request.get_json() or {}
    key = data.get('license_key')
    hw_hash = data.get('hardware_hash')
    components = data.get('components', {})

    if not key or not hw_hash:
        return jsonify(error='license_key + hardware_hash required'), 400

    conn = get_db()
    c = conn.cursor()
    row = c.execute(
        "SELECT * FROM licenses WHERE key=? AND revoked=0", (key,)).fetchone()
    if not row:
        conn.close()
        return jsonify(error='License key invalida ou revogada'), 403

    now = int(time.time())
    if row['expires_at'] < now:
        conn.close()
        return jsonify(error='License key expirada'), 403

    # Se ja ativada em OUTRO hardware → rejeita (admin pode transferir)
    if row['hardware_hash'] and row['hardware_hash'] != hw_hash:
        conn.close()
        return jsonify(
            error='License ja ativada em outro PC. '
                  'Acesse o portal pra transferir.'), 403

    # Vincula hardware
    c.execute(
        "UPDATE licenses SET hardware_hash=?, activated_at=?, "
        "last_heartbeat_at=? WHERE id=?",
        (hw_hash, now, now, row['id']))
    c.execute(
        "INSERT INTO activations (license_id, hardware_hash, "
        "components_json, activated_at, ip) VALUES (?,?,?,?,?)",
        (row['id'], hw_hash, json.dumps(components), now,
         _client_ip(request)))
    conn.commit()
    # Re-le row pra pegar campos atualizados (username, license_type)
    row = c.execute("SELECT * FROM licenses WHERE id=?",
                    (row['id'],)).fetchone()
    conn.close()
    token_str = _make_token(row, hw_hash, now)
    return jsonify(token=token_str)


@app.route('/api/heartbeat', methods=['POST'])
def heartbeat():
    """Cliente pinga periodicamente. Sempre retorna refreshed_token (TTL curto).
    Server pode revogar (403) ou bloquear se licenca expirou."""
    err = _require_keys()
    if err:
        return jsonify(error=err), 500
    data = request.get_json() or {}
    hw_hash = data.get('hardware_hash')
    user_id = data.get('token_user_id')
    if not hw_hash:
        return jsonify(error='hardware_hash required'), 400

    conn = get_db()
    c = conn.cursor()
    row = c.execute(
        "SELECT * FROM licenses WHERE hardware_hash=? AND user_id=? "
        "AND revoked=0", (hw_hash, user_id)).fetchone()
    if not row:
        conn.close()
        return jsonify(error='No active license for this hardware'), 403

    now = int(time.time())
    if row['expires_at'] < now:
        conn.close()
        return jsonify(error='expired'), 403

    # Update heartbeat timestamp (pra admin saber quem ta vivo)
    c.execute("UPDATE licenses SET last_heartbeat_at=? WHERE id=?",
              (now, row['id']))
    conn.commit()
    conn.close()

    # Sempre renova token (TTL curto = strict mode)
    refreshed = _make_token(row, hw_hash, now)
    return jsonify(
        ok=True,
        refreshed_token=refreshed,
        license_type=row['license_type'] or 'FULL',
        license_expires_at=row['expires_at'],
        username=row['username'] or '',
    )


def _process_telemetry_payload(data, client_ip=None):
    """Helper compartilhado entre HTTP /api/telemetry e WebSocket
    'telemetry_snapshot'. Faz o trabalho real de:
    - dedup snapshot por fingerprint
    - upsert trades (REAL/SIM/REPLAY)
    - upsert user_settings
    - merge cluster snapshots
    Retorna (ok: bool, error_msg: str|None).
    """
    data = data or {}
    hw_hash = data.get('hardware_hash')
    user_id = data.get('user_id')
    ts = data.get('ts', int(time.time()))
    if not hw_hash:
        return False, 'hardware_hash required'

    conn = get_db()
    c = conn.cursor()
    try:
        _telemetry_persist_body(data, hw_hash, user_id, ts, client_ip, c)
        conn.commit()
        return True, None
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        return False, str(e)
    finally:
        conn.close()


@app.route('/api/telemetry', methods=['POST'])
def telemetry():
    """Recebe snapshot do cliente. Salva no DB.

    Tambem extrai pra tabelas dedicadas:
    - trades: cada log_entry vira row na tabela trades (UPSERT por id)
    - user_settings: visual_settings (UPSERT por user_id)
    Isso permite consulta rapida pra inspector + UI.
    """
    data = request.get_json() or {}
    ok, err = _process_telemetry_payload(data, client_ip=_client_ip(request))
    if not ok:
        return jsonify(error=err or 'telemetry failed'), 400
    return jsonify(ok=True)


def _telemetry_persist_body(data, hw_hash, user_id, ts, client_ip, c):
    """Persiste 1 snapshot recebido. Body original do /api/telemetry,
    isolado pra ser chamado por HTTP e WS. Recebe cursor c (commit fica
    com o caller). Excecoes propagam pro caller fazer rollback."""

    # DEDUP DE SNAPSHOTS: antes era 1 row por heartbeat (a cada 30s).
    # Resultado: tabela snapshots crescia muito mesmo sem o user fazer
    # nada — milhares de rows identicas (so mudam ts, last_bid, equity).
    # Agora: so insere se fingerprint dos campos meaningful mudou.
    # Trades vao pra tabela separada `trades` (sempre upsertados,
    # independente do snapshot — sem perda de dados).
    def _snapshot_fingerprint(d):
        """Hash dos campos que realmente importam (ignora ticks/equity)."""
        import hashlib as _hl
        acc = d.get('account') or {}
        fp = {
            'mode': d.get('mode'),
            'sim_mode_on': d.get('sim_mode_on'),
            'sim_real_on': d.get('sim_real_on'),
            'replay_mode': d.get('replay_mode'),
            # Shutdown precisa entrar no fingerprint. Sem isso, o snapshot
            # final enviado ao fechar o MetaCluster pode ser considerado
            # duplicado e descartado, deixando o Admin esperar o timeout.
            'shutdown': bool(d.get('shutdown', False)),
            'symbol': d.get('symbol'),
            # balance: muda so com depositos/saques/trades fechados
            'balance': acc.get('balance'),
            'real_positions_count': d.get('real_positions_count'),
            'virtual_open_count': d.get('virtual_open_count'),
            # Stats (wins/losses incrementam quando algo acontece)
            'stats': d.get('stats'),
            # Hash do visual_settings e strategies — mudam quando user
            # edita config (gera novo snapshot row pra trackear)
            'vs_hash': _hl.sha256(
                json.dumps(d.get('visual_settings') or {},
                            sort_keys=True).encode()
                ).hexdigest()[:16] if d.get('visual_settings') else None,
            'st_hash': _hl.sha256(
                json.dumps(d.get('strategies') or [],
                            sort_keys=True).encode()
                ).hexdigest()[:16] if d.get('strategies') else None,
            # Numero de trades sendo enviados (se >0, snap muda)
            'n_trades': (
                len(d.get('log_entries_real') or [])
                + len(d.get('log_entries_sim') or [])
                + len(d.get('log_entries_replay') or [])
                + len(d.get('log_entries') or [])),
        }
        return _hl.sha256(
            json.dumps(fp, sort_keys=True).encode()).hexdigest()
    cur_fp = _snapshot_fingerprint(data)
    should_insert = True
    if user_id:
        try:
            last_row = c.execute(
                "SELECT payload_json FROM snapshots "
                "WHERE user_id=? ORDER BY ts DESC LIMIT 1",
                (user_id,)).fetchone()
            if last_row:
                last_data = json.loads(last_row['payload_json'])
                if _snapshot_fingerprint(last_data) == cur_fp:
                    should_insert = False
        except Exception:
            pass  # fail-open: insere se erro na comparacao
    if should_insert:
        c.execute(
            "INSERT INTO snapshots (hardware_hash, user_id, ts, "
            "payload_json, ip) VALUES (?,?,?,?,?)",
            (hw_hash, user_id, ts, json.dumps(data),
             client_ip or ''))

    # Extrai trades dos 3 logs (REAL, SIM, REPLAY).
    # Compat com versoes antigas: se nao tiver log_entries_real, usa log_entries
    real_entries = (data.get('log_entries_real')
                    or data.get('log_entries') or [])
    sim_entries = data.get('log_entries_sim') or []
    replay_entries = data.get('log_entries_replay') or []
    now = int(time.time())

    # Carrega tombstones (IDs que admin deletou) — server NAO ressuscita
    # esses trades mesmo se cliente reenviar via telemetria.
    tombstones = set()
    if user_id:
        try:
            tomb_rows = c.execute(
                "SELECT id FROM deleted_trades WHERE user_id=?",
                (user_id,)).fetchall()
            tombstones = {r['id'] for r in tomb_rows}
        except Exception:
            pass

    def _upsert_trade(entry, source):
        try:
            entry_id = entry.get('id')
            if not entry_id:
                return
            # TOMBSTONE: trade foi deletado pelo admin — ignora
            if entry_id in tombstones:
                return
            c.execute(
                "INSERT OR REPLACE INTO trades "
                "(id, user_id, hardware_hash, log_source, symbol, "
                " strategy, direction, mode, mt5_server, mt5_login, "
                " entry, tp, sl, result, opened_at, closed_at, "
                " closed_price, pnl_usd, payload_json, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (entry_id, user_id, hw_hash, source,
                 entry.get('symbol'),
                 entry.get('strategy'),
                 entry.get('direction'),
                 entry.get('mode'),
                 entry.get('mt5_server'),
                 entry.get('mt5_login'),
                 entry.get('entry'),
                 entry.get('tp'),
                 entry.get('sl'),
                 entry.get('result'),
                 entry.get('ts'),  # opened_at
                 entry.get('closed_at'),
                 entry.get('closed_price'),
                 entry.get('pnl_usd'),
                 json.dumps(entry),
                 now))
        except Exception as _e:
            print(f"[TELE] erro processando trade {source}: {_e}")

    for e in real_entries:
        _upsert_trade(e, 'REAL')
    for e in sim_entries:
        _upsert_trade(e, 'SIM')
    for e in replay_entries:
        _upsert_trade(e, 'REPLAY')

    # Visual settings + strategies (UPSERT por user)
    vs = data.get('visual_settings')
    strats = data.get('strategies')
    if (vs or strats) and user_id:
        try:
            c.execute(
                "INSERT OR REPLACE INTO user_settings "
                "(user_id, hardware_hash, visual_settings_json, "
                " strategies_json, updated_at) "
                "VALUES (?,?,?,?,?)",
                (user_id, hw_hash,
                 json.dumps(vs) if vs else None,
                 json.dumps(strats) if strats else None,
                 now))
        except Exception as _e:
            print(f"[TELE] erro salvando user_settings: {_e}")

    # Clusters snapshot (pra admin-view 100% offline).
    # IMPORTANTE: faz MERGE com clusters ja salvos do mesmo (user,
    # symbol, date) — preserva clusters antigos da sessao mesmo se
    # cliente envia so os ULTIMOS 300 (snapshot rolling). Sem isso,
    # operacoes de manha somem quando cliente envia snapshot a tarde.
    # Dedup por t_open (timestamp). Limite 5000 clusters por dia pra
    # nao explodir DB.
    MAX_CLUSTERS_PER_DAY = 5000
    cs = data.get('clusters_snapshot')
    sym_info = data.get('symbol_info') or {}
    if cs and user_id:
        try:
            symbol = (sym_info.get('symbol') or
                       data.get('symbol') or 'UNKNOWN')
            # Agrupa clusters por dia (t_open inicial do cluster)
            by_date = {}
            for cl in cs.get('clusters') or []:
                t = cl.get('t_open', '')
                date_key = t[:10] if len(t) >= 10 else 'unknown'
                by_date.setdefault(date_key, []).append(cl)
            sym_info_json = (json.dumps(sym_info)
                              if sym_info else None)
            for date_key, group in by_date.items():
                if date_key == 'unknown' or not group:
                    continue
                # Le clusters ja salvos pra esse (user, symbol, date)
                existing_row = c.execute(
                    "SELECT payload_json FROM user_clusters "
                    "WHERE user_id=? AND symbol=? AND date=?",
                    (user_id, symbol, date_key)).fetchone()
                merged = {}  # t_open -> cluster_dict
                if existing_row and existing_row['payload_json']:
                    try:
                        old = json.loads(existing_row['payload_json'])
                        for old_cl in old.get('clusters') or []:
                            t = old_cl.get('t_open', '')
                            if t:
                                merged[t] = old_cl
                    except Exception:
                        pass
                # Adiciona/sobrescreve com os novos (mais recentes ganham)
                for new_cl in group:
                    t = new_cl.get('t_open', '')
                    if t:
                        merged[t] = new_cl
                # Ordena por t_open e limita
                all_clusters = sorted(merged.values(),
                                        key=lambda c_: c_.get('t_open', ''))
                if len(all_clusters) > MAX_CLUSTERS_PER_DAY:
                    # Mantem os MAIS RECENTES (corte da cabeca)
                    all_clusters = all_clusters[-MAX_CLUSTERS_PER_DAY:]
                payload = {
                    'symbol': symbol,
                    'date': date_key,
                    'clusters': all_clusters,
                    'count': len(all_clusters),
                }
                c.execute(
                    "INSERT OR REPLACE INTO user_clusters "
                    "(user_id, symbol, date, payload_json, "
                    " symbol_info_json, count, updated_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (user_id, symbol, date_key,
                     json.dumps(payload), sym_info_json,
                     len(all_clusters), now))
        except Exception as _e:
            print(f"[TELE] erro salvando clusters: {_e}")
    # Caller (_process_telemetry_payload) faz commit + close.


# ============================================================
# Admin endpoints
# ============================================================

@app.route('/api/admin/users')
def admin_users():
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    conn = get_db()
    c = conn.cursor()
    rows = c.execute(
        "SELECT id, key, user_id, username, license_type, tier, "
        "expires_at, hardware_hash, activated_at, last_heartbeat_at, "
        "revoked, created_at FROM licenses "
        "ORDER BY created_at DESC").fetchall()
    out = [dict(r) for r in rows]
    conn.close()
    return jsonify(licenses=out)


@app.route('/api/admin/user/<user_id>')
def admin_user_detail(user_id):
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    conn = get_db()
    c = conn.cursor()
    licenses = [dict(r) for r in c.execute(
        "SELECT * FROM licenses WHERE user_id=?", (user_id,)).fetchall()]
    snaps = [dict(r) for r in c.execute(
        "SELECT id, ts, payload_json FROM snapshots "
        "WHERE user_id=? ORDER BY ts DESC LIMIT 50",
        (user_id,)).fetchall()]
    for s in snaps:
        try:
            p = json.loads(s['payload_json'])
            s['mode'] = p.get('mode')
            s['symbol'] = p.get('symbol')
            s['real_pos'] = p.get('real_positions_count', 0)
            s['virtual_open'] = p.get('virtual_open_count', 0)
            s['account'] = p.get('account')
            s['stats'] = p.get('stats', {})
        except Exception:
            pass
    conn.close()
    return jsonify(licenses=licenses, snapshots=snaps)


@app.route('/api/admin/create_license', methods=['POST'])
def admin_create():
    """Cria licenca. Aceita:
        user_id (obrigatorio): email/login unico
        username: nome cadastrado (mostrado na UI do cliente)
        license_type: 'TRIAL' ou 'FULL' (default FULL)
        days: so se TRIAL, dias de validade
        tier, notes: opcionais
    """
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    data = request.get_json() or {}
    user_id = data.get('user_id')
    username = data.get('username', '')
    license_type = (data.get('license_type', 'FULL') or 'FULL').upper()
    if license_type not in ('TRIAL', 'FULL'):
        license_type = 'FULL'
    tier = data.get('tier', DEFAULT_TIER)
    notes = data.get('notes', '')
    if not user_id:
        return jsonify(error='user_id required'), 400

    now = int(time.time())
    if license_type == 'TRIAL':
        days = int(data.get('days', 7))
        if days <= 0:
            return jsonify(error='days deve ser > 0 pra TRIAL'), 400
        expires = now + days * 86400
    else:  # FULL
        expires = ETERNAL_EXPIRES_AT

    key = secrets.token_urlsafe(16)
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "INSERT INTO licenses (key, user_id, username, license_type, "
        "tier, expires_at, created_at, notes) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (key, user_id, username, license_type, tier, expires, now, notes))
    conn.commit()
    conn.close()
    return jsonify(license_key=key, expires_at=expires,
                   license_type=license_type)


@app.route('/api/admin/trades/<user_id>')
def admin_trades_list(user_id):
    """Lista trades de um usuario. Mais recente primeiro.
    Query params:
      limit (default 200)
      result (filter: WIN/LOSS/OPEN)
      source (filter: REAL, SIM ou REPLAY — default tudo)
      copy_only (1=so trades COPY — strategy LIKE 'COPY:%')
    """
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    try:
        limit = int(request.args.get('limit', 200))
    except ValueError:
        limit = 200
    result_filter = request.args.get('result')
    source_filter = request.args.get('source')
    copy_only = request.args.get('copy_only') in ('1', 'true', 'True')

    where = ["user_id=?"]
    params = [user_id]
    if result_filter:
        where.append("result=?")
        params.append(result_filter)
    if source_filter:
        where.append("log_source=?")
        params.append(source_filter)
    if copy_only:
        where.append("strategy LIKE 'COPY:%'")
    params.append(limit)

    conn = get_db()
    c = conn.cursor()
    rows = c.execute(
        f"SELECT id, log_source, symbol, strategy, direction, mode, "
        f"mt5_server, mt5_login, entry, tp, sl, result, opened_at, "
        f"closed_at, closed_price, pnl_usd FROM trades "
        f"WHERE {' AND '.join(where)} "
        f"ORDER BY opened_at DESC LIMIT ?",
        params).fetchall()
    out = [dict(r) for r in rows]
    conn.close()
    return jsonify(trades=out, count=len(out))


@app.route('/api/admin/trade/<trade_id>')
def admin_trade_detail(trade_id):
    """Retorna o payload completo de um trade especifico
    (snapshot de clusters, MT5 info, account, etc)."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    conn = get_db()
    c = conn.cursor()
    row = c.execute(
        "SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone()
    conn.close()
    if not row:
        return jsonify(error='trade nao encontrado'), 404
    out = dict(row)
    # Inclui payload parseado
    try:
        out['payload'] = json.loads(out['payload_json'])
    except Exception:
        out['payload'] = None
    return jsonify(out)


@app.route('/api/admin/trade/<trade_id>/delete', methods=['POST'])
def admin_trade_delete(trade_id):
    """Deleta 1 trade especifico + cria tombstone pra cliente
    nao ressuscitar via telemetria."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    conn = get_db()
    c = conn.cursor()
    # Pega user_id antes de deletar
    row = c.execute("SELECT user_id FROM trades WHERE id=?",
                     (trade_id,)).fetchone()
    user_id = row['user_id'] if row else None
    c.execute("DELETE FROM trades WHERE id=?", (trade_id,))
    deleted = c.rowcount
    if user_id:
        c.execute(
            "INSERT OR IGNORE INTO deleted_trades "
            "(id, user_id, deleted_at) VALUES (?,?,?)",
            (trade_id, user_id, int(time.time())))
    conn.commit()
    conn.close()
    return jsonify(ok=True, deleted=deleted)


@app.route('/api/admin/trades/<user_id>/delete_all', methods=['POST'])
def admin_trades_delete_all(user_id):
    """Deleta TODOS os trades de um usuario + tombstones.
    Query param: source (REAL, SIM, REPLAY ou nada = todos)."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    source = request.args.get('source')
    conn = get_db()
    c = conn.cursor()
    # Pega IDs antes de deletar (pra criar tombstones)
    if source:
        ids = [r['id'] for r in c.execute(
            "SELECT id FROM trades WHERE user_id=? AND log_source=?",
            (user_id, source)).fetchall()]
        c.execute("DELETE FROM trades WHERE user_id=? AND log_source=?",
                  (user_id, source))
    else:
        ids = [r['id'] for r in c.execute(
            "SELECT id FROM trades WHERE user_id=?",
            (user_id,)).fetchall()]
        c.execute("DELETE FROM trades WHERE user_id=?", (user_id,))
    deleted = c.rowcount
    now = int(time.time())
    for tid in ids:
        c.execute(
            "INSERT OR IGNORE INTO deleted_trades "
            "(id, user_id, deleted_at) VALUES (?,?,?)",
            (tid, user_id, now))
    conn.commit()
    conn.close()
    return jsonify(ok=True, deleted=deleted)


@app.route('/api/admin/user_settings/<user_id>')
def admin_user_settings(user_id):
    """Retorna visual_settings + strategies do usuario (pra admin-view)."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    conn = get_db()
    c = conn.cursor()
    row = c.execute(
        "SELECT * FROM user_settings WHERE user_id=?",
        (user_id,)).fetchone()
    conn.close()
    if not row:
        return jsonify(error='settings nao encontrado'), 404
    out = dict(row)
    try:
        out['visual_settings'] = (json.loads(out['visual_settings_json'])
                                    if out.get('visual_settings_json') else None)
    except Exception:
        out['visual_settings'] = None
    try:
        out['strategies'] = (json.loads(out['strategies_json'])
                               if out.get('strategies_json') else None)
    except Exception:
        out['strategies'] = None
    return jsonify(out)


@app.route('/api/admin/user_clusters/<user_id>/list')
def admin_user_clusters_list(user_id):
    """Lista (symbol, date) com clusters disponiveis pro user.
    Mais recente primeiro."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    conn = get_db()
    rows = conn.execute(
        "SELECT symbol, date, count, updated_at FROM user_clusters "
        "WHERE user_id=? ORDER BY date DESC, symbol ASC",
        (user_id,)).fetchall()
    conn.close()
    return jsonify(items=[dict(r) for r in rows], count=len(rows))


@app.route('/api/admin/user_clusters/<user_id>/<symbol>/<date>')
def admin_user_clusters_get(user_id, symbol, date):
    """Retorna clusters de um (user, symbol, date) especifico."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM user_clusters "
        "WHERE user_id=? AND symbol=? AND date=?",
        (user_id, symbol, date)).fetchone()
    conn.close()
    if not row:
        return jsonify(error='nao encontrado'), 404
    out = dict(row)
    try:
        out['payload'] = json.loads(out['payload_json'])
    except Exception:
        out['payload'] = None
    try:
        out['symbol_info'] = (json.loads(out['symbol_info_json'])
                                if out.get('symbol_info_json') else None)
    except Exception:
        out['symbol_info'] = None
    return jsonify(out)


@app.route('/api/admin/user_logs/<user_id>')
def admin_user_logs(user_id):
    """Retorna entry_log, sim_log e replay_log do user em formato
    JSONL — pronto pra escrever em arquivos no admin-view do MetaCluster.

    Query param: source (REAL, SIM, REPLAY ou tudo)
    """
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    source = request.args.get('source')
    conn = get_db()
    c = conn.cursor()
    where = ["user_id=?"]
    params = [user_id]
    if source:
        where.append("log_source=?")
        params.append(source)
    rows = c.execute(
        f"SELECT log_source, payload_json FROM trades "
        f"WHERE {' AND '.join(where)} "
        f"ORDER BY opened_at ASC", params).fetchall()
    conn.close()
    real_lines = []
    sim_lines = []
    replay_lines = []
    for r in rows:
        src = r['log_source'] or 'REAL'
        pj = r['payload_json'] or ''
        if src == 'REAL':
            real_lines.append(pj)
        elif src == 'SIM':
            sim_lines.append(pj)
        elif src == 'REPLAY':
            replay_lines.append(pj)
    return jsonify(
        user_id=user_id,
        entry_log_jsonl='\n'.join(real_lines),
        sim_log_jsonl='\n'.join(sim_lines),
        replay_log_jsonl='\n'.join(replay_lines),
        real_count=len(real_lines),
        sim_count=len(sim_lines),
        replay_count=len(replay_lines),
    )


@app.route('/api/admin/edit_license', methods=['POST'])
def admin_edit_license():
    """Edita licenca existente: muda tipo, dias, username. Permite admin
    converter TRIAL -> FULL (compra) ou estender dias do TRIAL."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    data = request.get_json() or {}
    license_id = data.get('license_id')
    if not license_id:
        return jsonify(error='license_id required'), 400

    conn = get_db()
    c = conn.cursor()
    row = c.execute("SELECT * FROM licenses WHERE id=?",
                    (license_id,)).fetchone()
    if not row:
        conn.close()
        return jsonify(error='license_id nao encontrado'), 404

    updates = []
    params = []
    if 'username' in data:
        updates.append('username=?')
        params.append(data['username'] or '')
    if 'license_type' in data:
        new_type = (data['license_type'] or 'FULL').upper()
        if new_type not in ('TRIAL', 'FULL'):
            new_type = 'FULL'
        updates.append('license_type=?')
        params.append(new_type)
        # Se virou FULL: expira eterno. Se virou TRIAL: precisa de days.
        if new_type == 'FULL':
            updates.append('expires_at=?')
            params.append(ETERNAL_EXPIRES_AT)
    if 'days' in data:
        # Aplica days a partir de AGORA (renovacao/extensao)
        days = int(data['days'])
        if days > 0:
            new_exp = int(time.time()) + days * 86400
            updates.append('expires_at=?')
            params.append(new_exp)
    if 'tier' in data:
        updates.append('tier=?')
        params.append(data['tier'])
    if 'notes' in data:
        updates.append('notes=?')
        params.append(data['notes'])

    if not updates:
        conn.close()
        return jsonify(error='nada pra atualizar'), 400

    params.append(license_id)
    c.execute(f"UPDATE licenses SET {', '.join(updates)} WHERE id=?",
              params)
    conn.commit()
    row = c.execute("SELECT * FROM licenses WHERE id=?",
                    (license_id,)).fetchone()
    conn.close()
    return jsonify(ok=True, license=dict(row))


@app.route('/api/admin/revoke', methods=['POST'])
def admin_revoke():
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    data = request.get_json() or {}
    license_id = data.get('license_id')
    if not license_id:
        return jsonify(error='license_id required'), 400
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE licenses SET revoked=1 WHERE id=?", (license_id,))
    conn.commit()
    conn.close()
    return jsonify(ok=True)


@app.route('/api/admin/unrevoke', methods=['POST'])
def admin_unrevoke():
    """Reativa licenca revogada. Cliente recupera no proximo heartbeat."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    data = request.get_json() or {}
    license_id = data.get('license_id')
    if not license_id:
        return jsonify(error='license_id required'), 400
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE licenses SET revoked=0 WHERE id=?", (license_id,))
    conn.commit()
    conn.close()
    return jsonify(ok=True)


@app.route('/api/admin/transfer', methods=['POST'])
def admin_transfer():
    """Reseta hardware_hash (cliente pode reativar em novo PC)."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    data = request.get_json() or {}
    license_id = data.get('license_id')
    if not license_id:
        return jsonify(error='license_id required'), 400
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "UPDATE licenses SET hardware_hash=NULL, activated_at=NULL "
        "WHERE id=?", (license_id,))
    conn.commit()
    conn.close()
    return jsonify(ok=True)


# ============================================================
# Gamma cache — server centraliza, cliente nao baixa direto
# ============================================================

GAMMA_CACHE_DIR = HERE / 'gamma_cache'
GAMMA_CACHE_DIR.mkdir(exist_ok=True)


def _is_active_license(hw_hash, user_id):
    """Valida que existe licenca ativa pra esse hardware+user.
    Usado pra autenticar requests de gamma (so cliente licenciado le)."""
    if not hw_hash or not user_id:
        return False
    conn = get_db()
    c = conn.cursor()
    row = c.execute(
        "SELECT id, expires_at, revoked FROM licenses "
        "WHERE hardware_hash=? AND user_id=? AND revoked=0",
        (hw_hash, user_id)).fetchone()
    conn.close()
    if not row:
        return False
    if row['expires_at'] < int(time.time()):
        return False
    return True


def _gamma_auth(req):
    """Headers: X-HW-Hash + X-User-Id."""
    hw = req.headers.get('X-HW-Hash')
    uid = req.headers.get('X-User-Id')
    return _is_active_license(hw, uid)


@app.route('/api/gamma/list/<asset>')
def gamma_list(asset):
    """Lista datas disponiveis pra um ativo. Retorna {dates: [...]}."""
    if not _gamma_auth(request):
        return jsonify(error='unauthorized — license invalid'), 403
    asset = asset.upper()
    prefix = f"{asset}_"
    dates = []
    try:
        for fname in os.listdir(GAMMA_CACHE_DIR):
            if fname.startswith(prefix) and fname.endswith('.json'):
                date_str = fname[len(prefix):-5]
                dates.append(date_str)
        dates.sort(reverse=True)  # mais recente primeiro
    except Exception as e:
        return jsonify(error=str(e)), 500
    return jsonify(asset=asset, dates=dates, count=len(dates))


@app.route('/api/gamma/<asset>/<date>')
def gamma_get(asset, date):
    """Retorna o JSON de gamma pra um ativo+data especifico.

    Args:
        asset: ex 'XAUUSD'
        date: YYYY-MM-DD ou 'latest' (pega mais recente <= hoje)
              ou 'nearest' (mais proximo <= hoje)
    """
    if not _gamma_auth(request):
        return jsonify(error='unauthorized — license invalid'), 403
    asset = asset.upper()
    prefix = f"{asset}_"

    # Resolve date especial
    if date in ('latest', 'nearest'):
        try:
            today = time.strftime('%Y-%m-%d')
            candidates = []
            for fname in os.listdir(GAMMA_CACHE_DIR):
                if fname.startswith(prefix) and fname.endswith('.json'):
                    d = fname[len(prefix):-5]
                    if d <= today:
                        candidates.append(d)
            if not candidates:
                return jsonify(error='nenhum gamma disponivel'), 404
            candidates.sort(reverse=True)
            date = candidates[0]
        except Exception as e:
            return jsonify(error=str(e)), 500

    fname = f"{prefix}{date}.json"
    fpath = GAMMA_CACHE_DIR / fname
    if not fpath.exists():
        return jsonify(error=f'gamma {asset} {date} nao encontrado'), 404

    try:
        with open(fpath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return jsonify(data)
    except Exception as e:
        return jsonify(error=f'erro lendo gamma: {e}'), 500


@app.route('/api/admin/gamma/upload', methods=['POST'])
def admin_gamma_upload():
    """Admin sobe arquivo gamma. Body JSON: {asset, date, data}.
    Server salva como ASSET_DATE.json em gamma_cache/."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    body = request.get_json() or {}
    asset = (body.get('asset') or '').upper()
    date = body.get('date')
    data = body.get('data')
    if not asset or not date or not data:
        return jsonify(error='asset, date, data required'), 400
    fname = f"{asset}_{date}.json"
    fpath = GAMMA_CACHE_DIR / fname
    try:
        with open(fpath, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        return jsonify(error=str(e)), 500
    return jsonify(ok=True, file=fname, size=fpath.stat().st_size)


@app.route('/api/admin/gamma/list')
def admin_gamma_list():
    """Admin lista todos os arquivos gamma disponiveis (todos os ativos)."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    files = []
    try:
        for fname in sorted(os.listdir(GAMMA_CACHE_DIR), reverse=True):
            if fname.endswith('.json'):
                fpath = GAMMA_CACHE_DIR / fname
                files.append({
                    'name': fname,
                    'size': fpath.stat().st_size,
                    'mtime': int(fpath.stat().st_mtime),
                })
    except Exception as e:
        return jsonify(error=str(e)), 500
    return jsonify(files=files, count=len(files))


@app.route('/api/admin/gamma/status')
def admin_gamma_status():
    """Status do scheduler de gamma (rodando? quando ultimo fetch?)."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    if _gamma_sched is None:
        return jsonify(error='scheduler nao inicializado'), 500
    return jsonify(_gamma_sched.get_status())


@app.route('/api/admin/gamma/fetch_now', methods=['POST'])
def admin_gamma_fetch_now():
    """Forca um fetch imediato de todas as gammas (botao 'fetch agora')."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    if _gamma_sched is None:
        return jsonify(error='scheduler nao inicializado'), 500
    _gamma_sched.fetch_now()
    return jsonify(ok=True)


@app.route('/api/admin/gamma/delete', methods=['POST'])
def admin_gamma_delete():
    """Admin deleta um arquivo gamma."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    body = request.get_json() or {}
    fname = body.get('file')
    if not fname or '/' in fname or '\\' in fname:
        return jsonify(error='file invalido'), 400
    fpath = GAMMA_CACHE_DIR / fname
    if not fpath.exists():
        return jsonify(error='nao existe'), 404
    try:
        fpath.unlink()
    except Exception as e:
        return jsonify(error=str(e)), 500
    return jsonify(ok=True)


@app.route('/api/sync/trades_diff', methods=['POST'])
def sync_trades_diff():
    """Cliente envia lista de trade_ids LOCAIS, server retorna quais
    foram deletados (existem no cliente mas nao no server). Cliente
    remove esses do log local — sincroniza com admin actions.

    Auth: hw_hash + user_id (mesma logica do gamma).
    Body: {ids: [list of trade_ids]}
    Response: {deleted: [ids que NAO existem mais no server]}
    """
    if not _gamma_auth(request):
        return jsonify(error='unauthorized — license invalid'), 403
    data = request.get_json() or {}
    local_ids = data.get('ids') or []
    if not local_ids:
        return jsonify(deleted=[])

    user_id = request.headers.get('X-User-Id', '')
    conn = get_db()
    c = conn.cursor()
    # SO retorna como deletado os que tem TOMBSTONE EXPLICITO.
    # Sem tombstone, server NAO marca como deletado — pode ser trade
    # NOVO que ainda nao foi enviado via telemetria. Marcar trades
    # novos como deletados causaria perda de dados (cliente apagaria
    # entries acabadas de criar antes de chegarem ao server).
    placeholders = ','.join('?' * len(local_ids))
    tomb_rows = c.execute(
        f"SELECT id FROM deleted_trades WHERE user_id=? "
        f"AND id IN ({placeholders})",
        [user_id] + local_ids).fetchall()
    deleted = [r['id'] for r in tomb_rows]
    conn.close()
    return jsonify(deleted=deleted, tombstones_count=len(deleted))


@app.route('/api/sync/user_settings', methods=['GET'])
def sync_user_settings_pull():
    """Cliente puxa visual_settings + strategies do server.

    O PUSH ja acontece via /api/telemetry (cliente envia esses campos
    a cada snapshot). Este endpoint complementa pra PULL: apos cliente
    instalar em PC novo / reativar licenca, puxa as configs salvas
    no server pra restaurar a UX exata da instalacao anterior.

    Auth: X-HW-Hash + X-User-Id (mesma logica do gamma).

    Response (200):
        {
          "visual_settings": {...} ou null,
          "strategies": [...] ou null,
          "updated_at": 1730000000 ou 0
        }

    Response 403 se licenca invalida, 400 se faltar user_id.
    """
    if not _gamma_auth(request):
        return jsonify(error='unauthorized — license invalid'), 403
    user_id = request.headers.get('X-User-Id', '')
    if not user_id:
        return jsonify(error='missing X-User-Id'), 400
    conn = get_db()
    row = conn.execute(
        "SELECT visual_settings_json, strategies_json, updated_at "
        "FROM user_settings WHERE user_id=?",
        (user_id,)).fetchone()
    conn.close()
    if not row:
        return jsonify(
            visual_settings=None, strategies=None, updated_at=0)
    try:
        vs = (json.loads(row['visual_settings_json'])
              if row['visual_settings_json'] else None)
    except Exception:
        vs = None
    try:
        strats = (json.loads(row['strategies_json'])
                  if row['strategies_json'] else None)
    except Exception:
        strats = None
    return jsonify(
        visual_settings=vs,
        strategies=strats,
        updated_at=row['updated_at'] or 0,
    )


@app.route('/api/settings_event', methods=['POST'])
def settings_event_push():
    """Cliente envia diff de settings (campo X mudou de A pra B).

    Auth: X-HW-Hash + X-User-Id.

    Body JSON:
        {
          "events": [
            {"field": "colors.bg", "old": "#000", "new": "#111", "ts": 1730000000},
            {"field": "zoom_x", "old": 1.0, "new": 1.5},
            ...
          ],
          "source": "visual_settings"  // opcional, default 'visual_settings'
        }

    Cada event vira 1 row em settings_events.
    Response: {"ok": true, "inserted": N}
    """
    if not _gamma_auth(request):
        return jsonify(error='unauthorized'), 403
    user_id = request.headers.get('X-User-Id', '')
    hw_hash = request.headers.get('X-HW-Hash', '')
    if not user_id:
        return jsonify(error='missing X-User-Id'), 400
    data = request.get_json() or {}
    events = data.get('events') or []
    source = data.get('source', 'visual_settings')
    if not events:
        return jsonify(ok=True, inserted=0)
    now = int(time.time())
    conn = get_db()
    c = conn.cursor()
    inserted = 0
    for ev in events:
        try:
            field = ev.get('field') or ''
            if not field:
                continue
            old_v = ev.get('old')
            new_v = ev.get('new')
            ts = int(ev.get('ts') or now)
            c.execute(
                "INSERT INTO settings_events "
                "(user_id, hardware_hash, ts, field_path, "
                " old_value, new_value, source) "
                "VALUES (?,?,?,?,?,?,?)",
                (user_id, hw_hash, ts, field,
                 json.dumps(old_v, ensure_ascii=False)
                    if old_v is not None else None,
                 json.dumps(new_v, ensure_ascii=False)
                    if new_v is not None else None,
                 source))
            inserted += 1
        except Exception as e:
            print(f"[SETTINGS-EVENT] erro inserindo {ev}: {e}")
    conn.commit()
    conn.close()
    return jsonify(ok=True, inserted=inserted)


@app.route('/api/admin/settings_events/<user_id>')
def admin_settings_events(user_id):
    """Admin: lista historico de mudancas de settings de um user.

    Query params: limit (default 200)
    """
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    try:
        limit = int(request.args.get('limit', 200))
    except (ValueError, TypeError):
        limit = 200
    limit = max(1, min(limit, 1000))
    conn = get_db()
    rows = conn.execute(
        "SELECT id, ts, field_path, old_value, new_value, source "
        "FROM settings_events WHERE user_id=? "
        "ORDER BY ts DESC LIMIT ?",
        (user_id, limit)).fetchall()
    conn.close()
    events = []
    for r in rows:
        try:
            old_v = (json.loads(r['old_value'])
                     if r['old_value'] is not None else None)
        except Exception:
            old_v = r['old_value']
        try:
            new_v = (json.loads(r['new_value'])
                     if r['new_value'] is not None else None)
        except Exception:
            new_v = r['new_value']
        events.append({
            'id': r['id'],
            'ts': r['ts'],
            'field': r['field_path'],
            'old': old_v,
            'new': new_v,
            'source': r['source'],
        })
    return jsonify(events=events, count=len(events))


# ============================================================
# COPY TRADING — Admin endpoints (REST) + SocketIO handlers
# ============================================================

@app.route('/api/admin/copy_pairs')
def admin_copy_pairs_list():
    """Lista todos os pairs configurados.

    Response: {pairs: [{id, master_user_id, slave_user_id, enabled,
                         notify_slave_on_error, created_at}, ...]}
    """
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    conn = get_db()
    rows = conn.execute(
        "SELECT id, master_user_id, slave_user_id, enabled, "
        "notify_slave_on_error, created_at "
        "FROM copy_pairs ORDER BY master_user_id, slave_user_id"
    ).fetchall()
    conn.close()
    return jsonify(pairs=[dict(r) for r in rows])


@app.route('/api/admin/copy_pair/set', methods=['POST'])
def admin_copy_pair_set():
    """Cria ou atualiza um pair master->slave.

    Body: {master_user_id, slave_user_id, enabled (0/1),
            notify_slave_on_error (0/1),
            copy_mode ('real_only'|'sim_only'|'both'),
            show_status_badge (0/1)}
    """
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    data = request.get_json() or {}
    master = data.get('master_user_id')
    slave = data.get('slave_user_id')
    if not master or not slave:
        return jsonify(error='master_user_id e slave_user_id obrigatorios'), 400
    if master == slave:
        return jsonify(error='master nao pode ser slave de si mesmo'), 400
    enabled = int(bool(data.get('enabled', 1)))
    notify = int(bool(data.get('notify_slave_on_error', 0)))
    copy_mode = str(data.get('copy_mode', 'real_only')).strip().lower()
    if copy_mode not in ('real_only', 'sim_only', 'both'):
        copy_mode = 'real_only'
    show_badge = int(bool(data.get('show_status_badge', 0)))
    conn = get_db()
    c = conn.cursor()
    # UPSERT manual (sem ON CONFLICT antigo do SQLite)
    existing = c.execute(
        "SELECT id FROM copy_pairs WHERE master_user_id=? AND slave_user_id=?",
        (master, slave)).fetchone()
    if existing:
        c.execute(
            "UPDATE copy_pairs SET enabled=?, notify_slave_on_error=?, "
            "copy_mode=?, show_status_badge=? WHERE id=?",
            (enabled, notify, copy_mode, show_badge, existing['id']))
    else:
        c.execute(
            "INSERT INTO copy_pairs (master_user_id, slave_user_id, "
            "enabled, notify_slave_on_error, copy_mode, show_status_badge, "
            "created_at) VALUES (?,?,?,?,?,?,?)",
            (master, slave, enabled, notify, copy_mode, show_badge,
             int(time.time())))
    conn.commit()
    conn.close()
    # Push real-time pro slave atualizar badge / config
    try:
        _emit_copy_status_to_slave(slave)
    except Exception as _e:
        print(f"[WS] erro emit copy_status apos pair set: {_e}")
    return jsonify(ok=True)


@app.route('/api/admin/copy_pair/remove', methods=['POST'])
def admin_copy_pair_remove():
    """Remove um pair pelo master+slave.

    Bloqueio: nao remove se ha ordens COPY abertas entre master e slave
    (slave tem trade COPY:<master_uid> com result=OPEN). Pra forcar
    mesmo assim, passar `force=true` no body."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    data = request.get_json() or {}
    master = data.get('master_user_id')
    slave = data.get('slave_user_id')
    force = bool(data.get('force', False))
    if not master or not slave:
        return jsonify(error='master_user_id e slave_user_id obrigatorios'), 400
    conn = get_db()
    if not force:
        # Verifica ordens COPY abertas no slave referenciando o master.
        # Strategy='COPY:<master_uid>' identifica origem da copia.
        open_rows = conn.execute(
            "SELECT id, symbol, direction, opened_at FROM trades "
            "WHERE user_id=? AND strategy=? AND result='OPEN' "
            "ORDER BY opened_at DESC LIMIT 50",
            (slave, f'COPY:{master}')).fetchall()
        if open_rows:
            conn.close()
            details = [{'id': r['id'], 'symbol': r['symbol'],
                        'direction': r['direction'],
                        'opened_at': r['opened_at']} for r in open_rows]
            return jsonify(
                error='open_orders',
                message=(f'Slave {slave} tem {len(open_rows)} ordem(ns) '
                         f'COPY do master {master} ainda aberta(s). '
                         f'Aguarde fechar (TP/SL/manual) ou passe '
                         f'force=true pra remover mesmo assim.'),
                open_orders=details), 409
    conn.execute(
        "DELETE FROM copy_pairs WHERE master_user_id=? AND slave_user_id=?",
        (master, slave))
    conn.commit()
    conn.close()
    # Push pro slave atualizar badge (deixar de mostrar)
    try:
        _emit_copy_status_to_slave(slave)
    except Exception:
        pass
    return jsonify(ok=True)


@app.route('/api/admin/copy_events')
def admin_copy_events():
    """Lista eventos de copy (auditoria).
    Query params: limit (default 100), master_user_id (opcional).
    """
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    try:
        limit = max(1, min(int(request.args.get('limit', 100)), 1000))
    except (ValueError, TypeError):
        limit = 100
    master_uid = request.args.get('master_user_id', '')
    conn = get_db()
    if master_uid:
        rows = conn.execute(
            "SELECT * FROM copy_events WHERE master_user_id=? "
            "ORDER BY ts DESC LIMIT ?", (master_uid, limit)).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM copy_events ORDER BY ts DESC LIMIT ?",
            (limit,)).fetchall()
    conn.close()
    return jsonify(events=[dict(r) for r in rows])


@app.route('/api/admin/copy_online')
def admin_copy_online():
    """Retorna lista de user_ids atualmente conectados via WebSocket.
    Usado pelo admin UI pra mostrar quem esta apto a copy."""
    if not _admin_check(request):
        return jsonify(error='unauthorized'), 401
    with _ws_lock:
        online = sorted(list(_user_sids.keys()))
    return jsonify(online=online, count=len(online))


# ============================================================
# SocketIO event handlers (real-time copy trading)
# ============================================================

def _ws_auth(auth_dict):
    """Valida handshake do WS. auth_dict tem hardware_hash + user_id.

    Valida: licenca existe, NAO revogada, NAO expirada.
    Antes faltava o check de expires_at — licencas expiradas
    continuavam conectando indefinidamente."""
    if not auth_dict:
        return None
    hw_hash = auth_dict.get('hardware_hash', '')
    user_id = auth_dict.get('user_id', '')
    if not hw_hash or not user_id:
        return None
    try:
        now = int(time.time())
        conn = get_db()
        row = conn.execute(
            "SELECT id, expires_at FROM licenses "
            "WHERE hardware_hash=? AND user_id=? AND revoked=0",
            (hw_hash, user_id)).fetchone()
        conn.close()
        if not row:
            return None
        # Licenca expirada? (ETERNAL_EXPIRES_AT pra FULL e ~ano 2099,
        # sempre maior que now — entao FULL passa direto)
        if row['expires_at'] and int(row['expires_at']) < now:
            return None
        return user_id
    except Exception:
        return None


if _SOCKETIO_AVAILABLE:
    @socketio.on('connect')
    def _ws_on_connect(auth):
        """Handshake: valida licenca + registra sid no mapa."""
        from flask import request as _req
        user_id = _ws_auth(auth)
        if not user_id:
            print(f"[WS] connect REJECTED sid={_req.sid} auth_keys="
                   f"{list((auth or {}).keys())}")
            return False  # rejeita conexao
        sid = _req.sid
        with _ws_lock:
            sids = _user_sids.setdefault(user_id, set())
            sids.add(sid)
            _sid_to_user[sid] = user_id
        join_room(f'user_{user_id}')
        print(f"[WS] CONNECT user={user_id} sid={sid[:8]} "
              f"(total sessions: {len(_user_sids)})")
        emit('connected', {'ok': True, 'user_id': user_id})
        # Push copy_status inicial — cliente ja recebe estado atual
        # de todos os pairs onde ele e slave (badge config, copy_mode, etc).
        # Sem isso, slave precisa esperar primeira atualizacao do admin.
        try:
            initial_status = _build_copy_status(user_id)
            emit('copy_status', initial_status)
        except Exception as _e:
            print(f"[WS] erro copy_status initial pra {user_id}: {_e}")
        return True

    @socketio.on('disconnect')
    def _ws_on_disconnect():
        from flask import request as _req
        sid = _req.sid
        with _ws_lock:
            user_id = _sid_to_user.pop(sid, None)
            if user_id:
                sids = _user_sids.get(user_id)
                if sids:
                    sids.discard(sid)
                    if not sids:
                        _user_sids.pop(user_id, None)
        print(f"[WS] DISCONNECT sid={sid[:8]} user={user_id}")

    @socketio.on('order_opened')
    def _ws_on_order_opened(data):
        """Master abriu ordem. Relay pros slaves elegiveis.

        data = {symbol, direction, volume, entry, sl, tp,
                price_step, criterion, magic, comment}
        """
        from flask import request as _req
        sid = _req.sid
        with _ws_lock:
            master_uid = _sid_to_user.get(sid)
        if not master_uid:
            return
        symbol = (data or {}).get('symbol', '')
        direction = (data or {}).get('direction', '')
        volume = (data or {}).get('volume', 0)
        master_step = (data or {}).get('price_step')
        master_crit = (data or {}).get('criterion')
        # Carrega pairs onde esse user e master
        conn = get_db()
        pairs = conn.execute(
            "SELECT slave_user_id, notify_slave_on_error, copy_mode, "
            "show_status_badge FROM copy_pairs "
            "WHERE master_user_id=? AND enabled=1",
            (master_uid,)).fetchall()
        conn.close()
        if not pairs:
            return  # nada a relayar

        n_relayed = 0
        n_offline = 0
        for p in pairs:
            slave_uid = p['slave_user_id']
            notify_err = bool(p['notify_slave_on_error'])
            copy_mode = (p['copy_mode'] or 'real_only')
            # Slave online?
            with _ws_lock:
                slave_online = slave_uid in _user_sids
            if not slave_online:
                n_offline += 1
                _ws_log_event(master_uid, slave_uid, 'slave_skipped',
                               symbol, direction, volume,
                               {'reason': 'offline'})
                continue
            # Emit pro room do slave. Slave faz validacao final
            # (symbol/step/criterion match + copy_mode vs _sim_real_mode).
            payload = dict(data or {})
            payload['master_user_id'] = master_uid
            payload['notify_on_error'] = notify_err
            payload['copy_mode'] = copy_mode  # 'real_only'|'sim_only'|'both'
            socketio.emit('copy_order', payload,
                           room=f'user_{slave_uid}')
            n_relayed += 1
            _ws_log_event(master_uid, slave_uid, 'order_relayed',
                           symbol, direction, volume,
                           {'master_step': master_step,
                            'master_crit': master_crit,
                            'copy_mode': copy_mode})
        print(f"[WS] order_opened master={master_uid} symbol={symbol} "
              f"-> relayed={n_relayed} offline={n_offline}")

    @socketio.on('telemetry_snapshot')
    def _ws_on_telemetry_snapshot(data):
        """Recebe telemetria via WebSocket (substitui o POST /api/telemetry
        de 30s pra latencia ~1ms). Server processa exatamente igual ao
        HTTP — mesmo helper _process_telemetry_payload. Cliente faz
        fallback HTTP automatico se WS desconectado.

        Anti-spoof: ignora user_id/hardware_hash do body se diferentes do
        autenticado no handshake (impede usuario A enviar telemetria
        como usuario B)."""
        from flask import request as _req
        sid = _req.sid
        with _ws_lock:
            user_id = _sid_to_user.get(sid)
        if not user_id:
            return
        data = dict(data or {})
        # Forca user_id pelo socket auth (anti-spoofing)
        data['user_id'] = user_id
        ok, err = _process_telemetry_payload(data, client_ip=None)
        try:
            emit('telemetry_ack', {'ok': bool(ok),
                                     'error': err if not ok else None})
        except Exception:
            pass

    @socketio.on('params_changed')
    def _ws_on_params_changed(data):
        """Master mudou step/delta — relay pros slaves dele aplicarem.

        Anti-spoof: master_uid vem do socket auth, nao do body.
        Sem este sync, o filtro do slave (criterion+step match) rejeita
        ordens enquanto o master estiver com valores ajustados pelo auto.
        """
        from flask import request as _req
        sid = _req.sid
        with _ws_lock:
            master_uid = _sid_to_user.get(sid)
        if not master_uid:
            return
        data = data or {}
        try:
            price_step = float(data.get('price_step', 0) or 0)
            criterion = int(data.get('criterion', 0) or 0)
        except (TypeError, ValueError):
            return
        if price_step <= 0 or criterion <= 0:
            return
        conn = get_db()
        pairs = conn.execute(
            "SELECT slave_user_id FROM copy_pairs "
            "WHERE master_user_id=? AND enabled=1",
            (master_uid,)).fetchall()
        conn.close()
        if not pairs:
            return
        payload = {
            'master_user_id': master_uid,
            'price_step': price_step,
            'criterion': criterion,
        }
        for p in pairs:
            slave_uid = p['slave_user_id']
            with _ws_lock:
                if slave_uid not in _user_sids:
                    continue
            socketio.emit('copy_params_change', payload,
                           room=f'user_{slave_uid}')

    @socketio.on('order_modified')
    def _ws_on_order_modified(data):
        """Master arrastou TP/SL — relay pros slaves que tem a copia.

        Anti-spoof: master_uid vem do socket auth, nao do body.
        Relay vai pra TODOS os slaves do master (server nao sabe quais
        especificamente tem essa ordem; slave filtra por master_log_id).
        """
        from flask import request as _req
        sid = _req.sid
        with _ws_lock:
            master_uid = _sid_to_user.get(sid)
        if not master_uid:
            return
        data = data or {}
        master_log_id = str(data.get('master_log_id') or '')
        field = data.get('field')
        if not master_log_id or field not in ('sl', 'tp'):
            return
        conn = get_db()
        pairs = conn.execute(
            "SELECT slave_user_id FROM copy_pairs "
            "WHERE master_user_id=? AND enabled=1",
            (master_uid,)).fetchall()
        conn.close()
        if not pairs:
            return
        payload = dict(data)
        payload['master_user_id'] = master_uid
        for p in pairs:
            slave_uid = p['slave_user_id']
            with _ws_lock:
                if slave_uid not in _user_sids:
                    continue
            socketio.emit('copy_modify_order', payload,
                           room=f'user_{slave_uid}')

    @socketio.on('copy_result')
    def _ws_on_copy_result(data):
        """Slave reporta resultado da execucao da ordem copiada.

        data = {master_user_id, symbol, direction, status, reason,
                volume, ticket}
        status: 'executed' | 'failed' | 'skipped'
        reason: descricao humana (saldo, symbol diferente, broker erro, etc)
        """
        from flask import request as _req
        sid = _req.sid
        with _ws_lock:
            slave_uid = _sid_to_user.get(sid)
        if not slave_uid:
            return
        master_uid = (data or {}).get('master_user_id', '')
        status = (data or {}).get('status', 'unknown')
        symbol = (data or {}).get('symbol', '')
        direction = (data or {}).get('direction', '')
        volume = (data or {}).get('volume', 0)
        reason = (data or {}).get('reason', '')
        # Latencia end-to-end: master emite com master_emit_ts, slave
        # propaga sem alterar. Server calcula contra server now.
        # Assume drift master<->server < 100ms (NTP). Slave clock nao
        # entra na conta — ele soh devolve o ts que recebeu.
        master_emit_ts = (data or {}).get('master_emit_ts', 0) or 0
        latency_ms = None
        try:
            if master_emit_ts > 0:
                latency_ms = int((time.time() - float(master_emit_ts))
                                  * 1000)
                if latency_ms < 0:
                    # Drift de clock: master adiantado vs server. Clamp.
                    latency_ms = 0
        except (TypeError, ValueError):
            latency_ms = None
        event_map = {
            'executed': 'slave_executed',
            'failed': 'slave_failed',
            'skipped': 'slave_skipped',
        }
        event_type = event_map.get(status, 'slave_unknown')
        _ws_log_event(master_uid, slave_uid, event_type, symbol,
                       direction, volume,
                       {'reason': reason,
                        'ticket': (data or {}).get('ticket')},
                       latency_ms=latency_ms)
        print(f"[WS] copy_result slave={slave_uid} status={status} "
              f"latency={latency_ms}ms reason={reason!r}")


@app.route('/health')
def health():
    return jsonify(ok=True, ts=int(time.time()))


if __name__ == '__main__':
    print(f"License Server iniciando — DB: {DB_PATH}")
    print(f"ADMIN_TOKEN: {ADMIN_TOKEN[:8]}...")
    print(f"TOKEN_TTL: {TOKEN_TTL_SEC}s ({TOKEN_TTL_SEC // 60}min)")
    print("Endpoints:")
    print("  POST /api/activate")
    print("  POST /api/heartbeat")
    print("  POST /api/telemetry")
    print("  GET  /api/admin/users (header X-Admin-Token)")
    print("  POST /api/admin/create_license")
    print("  POST /api/admin/edit_license")
    print("  POST /api/admin/revoke")
    print("  POST /api/admin/transfer")
    if _SOCKETIO_AVAILABLE:
        print("  WS   /socket.io (COPY trading real-time)")
        print(f"[WS] flask-socketio ativo")
        # socketio.run lida com WS + HTTP no mesmo port
        socketio.run(app, host='0.0.0.0', port=5000, debug=False,
                      allow_unsafe_werkzeug=True)
    else:
        print("[WS] DESATIVADO (flask-socketio nao instalado)")
        app.run(host='0.0.0.0', port=5000, debug=False)
