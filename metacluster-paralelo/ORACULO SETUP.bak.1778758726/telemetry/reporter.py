"""Reporter: thread em background que envia snapshots ao server.

- Coleta a cada N segundos (default 30s) — leve.
- Envia ao /api/telemetry do server.
- Falhas silenciosas (server offline nao trava cliente).
- Buffer de 10 snapshots em caso de falha temporaria — re-envia depois.
"""
import time
import threading
import json
from collections import deque

try:
    import requests
except ImportError:
    requests = None

from .collector import collect_snapshot


class TelemetryReporter:
    """Background reporter. Roda em thread daemon.

    Uso:
        rep = TelemetryReporter(server_url, vt, version='1.0.0',
                                user_id='abc', hardware_hash='hash...',
                                interval_sec=30, logger=print)
        rep.start()
        # ...
        rep.stop()
    """

    DEFAULT_INTERVAL_SEC = 30
    BUFFER_MAX = 10

    def __init__(self, server_url, vt, version='unknown', user_id=None,
                 hardware_hash=None, interval_sec=None, logger=None,
                 ws_client=None):
        """ws_client: opcional CopyClient (ou qualquer obj com is_connected()
        e ._sio.emit()). Se conectado, snapshots vao via WebSocket
        (latencia ~1ms) em vez de HTTP POST (~30-150ms). Fallback
        automatico pra HTTP em caso de WS down."""
        self.server_url = server_url.rstrip('/')
        self.vt = vt
        self.version = version
        self.user_id = user_id
        self.hardware_hash = hardware_hash
        self.interval_sec = interval_sec or self.DEFAULT_INTERVAL_SEC
        self.logger = logger or (lambda msg, tag='info': None)
        self._ws_client = ws_client

        self._buffer = deque(maxlen=self.BUFFER_MAX)
        self._stop = threading.Event()
        # Event separado pra "wake up" sem stop. trigger_immediate_send()
        # seta esse event — _loop sai do wait() na hora e envia snapshot
        # imediatamente. Usado quando user salva settings (APLICAR) pra
        # nao esperar 30s do ciclo normal.
        self._wake = threading.Event()
        self._thread = None

    def start(self):
        if self._thread is not None:
            return
        if requests is None:
            self.logger("[TELE] requests nao instalado — disabled", 'warn')
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()  # acorda o loop pra checar stop imediatamente

    def trigger_immediate_send(self):
        """Acorda o loop pra enviar snapshot ASAP em vez de esperar
        interval_sec. Idempotente — multiplos triggers em sequencia
        coalescem em 1 envio. Usado quando user clica APLICAR em
        settings/strategies — server ve a mudanca em ~1s em vez de 30s."""
        self._wake.set()

    def _loop(self):
        # SEMPRE sync ANTES de enviar telemetria. Admin pode ter deletado
        # trades — cliente precisa remover local PRIMEIRO, senao a
        # telemetria ressuscita o que admin acabou de deletar.
        self._sync_trades_diff()
        # Envia 1x logo no start (avisa server que cliente subiu)
        self._collect_and_send()
        # Loop principal — wait() retorna True se _wake.set() rodou,
        # False se timeout. Em ambos casos enviamos snapshot.
        while not self._stop.is_set():
            self._wake.wait(self.interval_sec)
            self._wake.clear()  # consome o wake (proximo precisa setar dn)
            if self._stop.is_set():
                break
            # Sync FIRST, send SECOND
            self._sync_trades_diff()
            self._collect_and_send()
        # Ao parar, envia 1 ultimo snapshot com flag offline
        self._collect_and_send(offline=True)

    def _sync_trades_diff(self):
        """Sync com server: pega lista de IDs locais, server diz quais
        foram deletados. Cliente remove esses do log local pra refletir
        admin actions (deletar trade no server = sumir do cliente).

        Sincroniza AMBOS os logs (entry e replay) sempre — se um nao
        existe, segue pro outro.
        """
        try:
            self.logger(f"[TELE-SYNC] start", 'info')
            # Sync entry_log (REAL apenas, apos split)
            self._sync_one_log(getattr(self.vt, '_entry_log_path', None),
                                 label='entry')
            # Sync sim_log (SIM/VIRTUAL, apos split)
            self._sync_one_log(getattr(self.vt, '_sim_log_path', None),
                                 label='sim')
            # Sync replay_log (REPLAY)
            self._sync_one_log(getattr(self.vt, '_replay_log_path', None),
                                 label='replay')
        except Exception as e:
            self.logger(f"[TELE-SYNC] erro: {e}", 'warn')

    def _DEPRECATED_sync_trades_diff_old(self):
        """Versao antiga — bug: retornava se entry_log nao existia."""
        try:
            from pathlib import Path
            import json as _json
            # Path do entry_log do user (nao admin-view)
            log_path = getattr(self.vt, '_entry_log_path', None)
            self.logger(f"[TELE-SYNC] start — entry_log_path={log_path}",
                         'info')
            if not log_path or not Path(log_path).exists():
                self.logger(f"[TELE-SYNC] log_path invalido ou nao existe",
                             'warn')
                return
            # Le todos os IDs locais
            local_ids = []
            local_lines = []
            try:
                with open(log_path, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        local_lines.append(line)
                        try:
                            obj = _json.loads(line)
                            tid = obj.get('id')
                            if tid:
                                local_ids.append(tid)
                        except Exception:
                            pass
            except Exception:
                return
            if not local_ids:
                self.logger("[TELE-SYNC] log vazio, nada pra sync", 'info')
                return
            # POST pro server
            self.logger(
                f"[TELE-SYNC] POST trades_diff com {len(local_ids)} ids "
                f"(user={self.user_id})", 'info')
            try:
                resp = requests.post(
                    f"{self.server_url}/api/sync/trades_diff",
                    json={'ids': local_ids},
                    headers={
                        'X-HW-Hash': self.hardware_hash or '',
                        'X-User-Id': self.user_id or '',
                    },
                    timeout=8)
            except Exception as e:
                self.logger(f"[TELE-SYNC] POST falhou: {e}", 'warn')
                return
            self.logger(
                f"[TELE-SYNC] resp status={resp.status_code} "
                f"body={resp.text[:200]}", 'info')
            if resp.status_code != 200:
                return
            deleted = (resp.json() or {}).get('deleted') or []
            if not deleted:
                self.logger(
                    "[TELE-SYNC] server nao tem deletados — "
                    "verifica se reiniciou server + se admin deletou trade",
                    'info')
                return
            deleted_set = set(deleted)
            # Reescreve log sem os IDs deletados
            kept_lines = []
            for line in local_lines:
                try:
                    obj = _json.loads(line)
                    if obj.get('id') in deleted_set:
                        continue  # skip — foi deletado no server
                except Exception:
                    pass
                kept_lines.append(line)
            try:
                with open(log_path, 'w', encoding='utf-8') as f:
                    f.write('\n'.join(kept_lines))
                    if kept_lines:
                        f.write('\n')
                self.logger(
                    f"[TELE] sync: {len(deleted)} trade(s) deletado(s) "
                    f"localmente (admin removeu)", 'info')
                # Tambem limpa cache de hashes pra trades deletados
                cache = getattr(self.vt, '_trades_sent_hashes', None)
                if cache:
                    for tid in deleted:
                        cache.pop(tid, None)
                # Tambem remove do _replay_orders se estiver la
                try:
                    self.vt._replay_orders = [
                        o for o in (self.vt._replay_orders or [])
                        if o.get('id') not in deleted_set
                    ]
                except Exception:
                    pass
            except Exception as e:
                self.logger(
                    f"[TELE] erro reescrevendo log apos sync: {e}",
                    'warn')
            # Mesma logica pro replay log
            self._sync_one_log(getattr(self.vt, '_replay_log_path', None))
        except Exception as e:
            self.logger(f"[TELE] sync_trades_diff erro: {e}", 'warn')

    def _sync_one_log(self, log_path, label='log'):
        """Sync de 1 log especifico (REAL ou REPLAY).
        Le IDs locais, pergunta ao server quais foram deletados,
        reescreve sem eles."""
        if not log_path:
            self.logger(f"[TELE-SYNC] {label}: sem path", 'info')
            return
        from pathlib import Path
        import json as _json
        if not Path(log_path).exists():
            self.logger(f"[TELE-SYNC] {label}: arquivo nao existe ({log_path})",
                         'info')
            return
        try:
            local_ids = []
            local_lines = []
            with open(log_path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    local_lines.append(line)
                    try:
                        obj = _json.loads(line)
                        tid = obj.get('id')
                        if tid:
                            local_ids.append(tid)
                    except Exception:
                        pass
            if not local_ids:
                self.logger(f"[TELE-SYNC] {label}: sem ids", 'info')
                return
            self.logger(
                f"[TELE-SYNC] {label}: POST trades_diff com "
                f"{len(local_ids)} ids", 'info')
            try:
                resp = requests.post(
                    f"{self.server_url}/api/sync/trades_diff",
                    json={'ids': local_ids},
                    headers={
                        'X-HW-Hash': self.hardware_hash or '',
                        'X-User-Id': self.user_id or '',
                    },
                    timeout=8)
            except Exception as e:
                self.logger(f"[TELE-SYNC] {label}: POST falhou: {e}",
                             'warn')
                return
            if resp.status_code != 200:
                self.logger(
                    f"[TELE-SYNC] {label}: HTTP {resp.status_code} "
                    f"body={resp.text[:200]}", 'warn')
                return
            deleted = (resp.json() or {}).get('deleted') or []
            if not deleted:
                self.logger(
                    f"[TELE-SYNC] {label}: 0 deletados", 'info')
                return
            self.logger(
                f"[TELE-SYNC] {label}: removendo {len(deleted)} "
                f"trade(s) deletados pelo admin", 'info')
            deleted_set = set(deleted)
            kept_lines = []
            for line in local_lines:
                try:
                    obj = _json.loads(line)
                    if obj.get('id') in deleted_set:
                        continue
                except Exception:
                    pass
                kept_lines.append(line)
            with open(log_path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(kept_lines))
                if kept_lines:
                    f.write('\n')
            # Limpa hash cache + replay_orders em memoria
            cache = getattr(self.vt, '_trades_sent_hashes', None)
            if cache:
                for tid in deleted:
                    cache.pop(tid, None)
            try:
                self.vt._replay_orders = [
                    o for o in (self.vt._replay_orders or [])
                    if o.get('id') not in deleted_set
                ]
            except Exception:
                pass
        except Exception as e:
            self.logger(f"[TELE-SYNC] {label}: erro inesperado: {e}",
                         'warn')

    def _collect_and_send(self, offline=False):
        try:
            snap = collect_snapshot(
                self.vt, version=self.version, user_id=self.user_id,
                hardware_hash=self.hardware_hash)
            if offline:
                snap['shutdown'] = True
        except Exception as e:
            self.logger(f"[TELE] erro coletando: {e}", 'warn')
            return

        # Tenta drain do buffer primeiro (snapshots antigos)
        sent_buffered = 0
        while self._buffer and sent_buffered < 5:  # max 5 por ciclo
            buf_snap = self._buffer[0]
            if self._send(buf_snap):
                self._buffer.popleft()
                sent_buffered += 1
            else:
                break

        # Envia o snapshot atual
        if not self._send(snap):
            self._buffer.append(snap)

    def set_ws_client(self, ws_client):
        """Late-binding: CopyClient eh criado APOS o TelemetryReporter
        em MetaCluster.main(). Permite atachar o cliente WS depois.
        Idempotente."""
        self._ws_client = ws_client

    def _send(self, snap):
        """Envia 1 snapshot. Prefere WebSocket (latencia ~1ms) se
        conectado, fallback HTTP (~50-200ms). Retorna True se OK."""
        # 1. Tenta WebSocket primeiro
        ws = self._ws_client
        try:
            if ws is not None and ws.is_connected():
                sio = getattr(ws, '_sio', None)
                if sio is not None:
                    sio.emit('telemetry_snapshot', snap)
                    return True
        except Exception as e:
            # WS falhou no emit (raro — connection drop entre check e
            # emit). Cai pro HTTP.
            self.logger(f"[TELE-WS] emit falhou, fallback HTTP: {e}",
                         'warn')
        # 2. Fallback HTTP
        try:
            resp = requests.post(
                f"{self.server_url}/api/telemetry",
                json=snap, timeout=8)
            return resp.status_code == 200
        except Exception:
            return False
