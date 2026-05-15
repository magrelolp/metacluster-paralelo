"""Copy Trading Client (WebSocket via Socket.IO).

Conecta no server, escuta eventos 'copy_order' (vindo de outros users
que sao masters deste user), e emite 'order_opened' quando o user
local abre uma ordem (pra slaves dele copiarem).

Roda em thread daemon. Reconect automatico. Sem impacto na UI
(Tkinter) nem na engine de clusters.

Uso:
    cc = CopyClient(server_url, user_id, hardware_hash,
                    on_copy_order=lambda payload: ...,
                    on_notify_user=lambda msg: ...)
    cc.start()
    # ...quando user abre ordem:
    cc.emit_order_opened(symbol, direction, volume, entry, sl, tp,
                          price_step, criterion)
    # ...slave executou (ou falhou):
    cc.emit_copy_result(master_user_id, symbol, direction, status,
                         reason, volume, ticket)
    cc.stop()
"""
import time as _time
import threading

try:
    import socketio  # python-socketio[client]
    _SOCKETIO_AVAILABLE = True
except ImportError:
    socketio = None
    _SOCKETIO_AVAILABLE = False


class CopyClient:
    """Cliente WebSocket pra copy trading. Thread daemon, reconect auto."""

    def __init__(self, server_url, user_id, hardware_hash,
                 on_copy_order=None, on_notify_user=None,
                 on_copy_status=None, on_copy_modify_order=None,
                 on_copy_params_change=None, logger=None):
        """
        server_url: ex 'https://license.blackfraudscore.com.br'
        user_id: user logado
        hardware_hash: hash do hardware (mesma logica do license/telemetry)
        on_copy_order: callback(payload_dict) — chamado em event 'copy_order'.
            Roda no thread do socketio, NAO no main thread. Caller deve
            agendar UI via root.after(0, ...).
        on_notify_user: callback(msg_dict) — opcional, pra notificacoes
            tipo "saldo insuficiente". msg_dict = {title, message, kind}.
        logger: callable(msg, tag='info') — pra logs.
        """
        self.server_url = server_url.rstrip('/')
        self.user_id = user_id
        self.hardware_hash = hardware_hash
        self.on_copy_order = on_copy_order or (lambda _p: None)
        self.on_notify_user = on_notify_user or (lambda _m: None)
        self.on_copy_status = on_copy_status or (lambda _s: None)
        self.on_copy_modify_order = (on_copy_modify_order or
                                       (lambda _p: None))
        self.on_copy_params_change = (on_copy_params_change or
                                        (lambda _p: None))
        self.logger = logger or (lambda msg, tag='info': None)

        self._sio = None
        self._thread = None
        self._stop = threading.Event()
        self._connected = False

    def available(self):
        """Retorna True se a lib socketio esta instalada."""
        return _SOCKETIO_AVAILABLE

    def is_connected(self):
        return self._connected and self._sio is not None

    def start(self):
        """Inicia thread de conexao + reconect loop."""
        if not _SOCKETIO_AVAILABLE:
            self.logger("[COPY-WS] python-socketio nao instalado — disabled",
                         'warn')
            return False
        if self._thread is not None:
            return True  # ja rodando
        self._stop.clear()
        self._sio = socketio.Client(
            reconnection=True,
            reconnection_attempts=0,  # infinito
            reconnection_delay=2,
            reconnection_delay_max=30,
            logger=False, engineio_logger=False)
        self._register_handlers()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        return True

    def stop(self):
        self._stop.set()
        if self._sio is not None:
            try:
                self._sio.disconnect()
            except Exception:
                pass

    def _register_handlers(self):
        sio = self._sio

        @sio.event
        def connect():
            self._connected = True
            self.logger("[COPY-WS] CONECTADO ao server", 'info')

        @sio.event
        def disconnect():
            self._connected = False
            self.logger("[COPY-WS] desconectado", 'warn')

        @sio.event
        def connected(data):
            """Handshake confirmado pelo server."""
            self.logger(f"[COPY-WS] handshake OK user_id="
                         f"{(data or {}).get('user_id', '?')}", 'info')

        @sio.on('copy_order')
        def on_copy_order(payload):
            """Master abriu ordem. Vamos copiar (se valido)."""
            try:
                self.on_copy_order(payload or {})
            except Exception as e:
                self.logger(f"[COPY-WS] erro em on_copy_order: {e}",
                             'warn')

        @sio.on('notify_user')
        def on_notify_user(payload):
            """Server pediu pra mostrar popup ao user."""
            try:
                self.on_notify_user(payload or {})
            except Exception as e:
                self.logger(f"[COPY-WS] erro em on_notify_user: {e}",
                             'warn')

        @sio.on('copy_status')
        def on_copy_status(payload):
            """Server push do status COPY do slave (pairs, modes, badges)."""
            try:
                self.on_copy_status(payload or {})
            except Exception as e:
                self.logger(f"[COPY-WS] erro em on_copy_status: {e}",
                             'warn')

        @sio.on('copy_modify_order')
        def on_copy_modify_order(payload):
            """Master arrastou TP/SL — slave replica."""
            try:
                self.on_copy_modify_order(payload or {})
            except Exception as e:
                self.logger(
                    f"[COPY-WS] erro em on_copy_modify_order: {e}",
                    'warn')

        @sio.on('copy_params_change')
        def on_copy_params_change(payload):
            """Master mudou passo/delta — slave aplica."""
            try:
                self.on_copy_params_change(payload or {})
            except Exception as e:
                self.logger(
                    f"[COPY-WS] erro em on_copy_params_change: {e}",
                    'warn')

    def _run_loop(self):
        """Conecta + segura a thread ate stop."""
        backoff = 2
        while not self._stop.is_set():
            try:
                self.logger(f"[COPY-WS] conectando em {self.server_url}",
                             'info')
                self._sio.connect(
                    self.server_url,
                    auth={'user_id': self.user_id,
                          'hardware_hash': self.hardware_hash},
                    transports=['websocket', 'polling'],
                    wait_timeout=10)
                # Bloqueia ate desconectar
                self._sio.wait()
                backoff = 2  # reset
            except Exception as e:
                self.logger(f"[COPY-WS] falha conexao: {e}", 'warn')
                if self._stop.wait(backoff):
                    break
                backoff = min(backoff * 2, 30)

    # ============================================================
    # Emit (chamado pelo Engine_master / boleta)
    # ============================================================

    def emit_order_opened(self, symbol, direction, volume,
                          entry, sl=None, tp=None,
                          price_step=None, criterion=None,
                          magic=None, comment='', master_log_id=None):
        """Master local abriu ordem. Server vai relayar pros slaves
        com mesmo symbol + step + criterion.
        master_log_id: id do log entry da ordem no master, usado pelo
        slave pra correlacionar futuros eventos (modify, close) com a
        copia local. Sem ele, slave nao consegue mover TP/SL quando
        master arrasta tag."""
        if not self.is_connected():
            return False
        payload = {
            'symbol': symbol or '',
            'direction': direction or '',
            'volume': float(volume) if volume is not None else 0.0,
            'entry': float(entry) if entry is not None else 0.0,
            'sl': float(sl) if sl is not None else 0.0,
            'tp': float(tp) if tp is not None else 0.0,
            'price_step': float(price_step) if price_step is not None else 0.0,
            'criterion': int(criterion) if criterion is not None else 0,
            'magic': int(magic) if magic is not None else 0,
            'comment': str(comment or '')[:64],
            'master_log_id': str(master_log_id) if master_log_id else '',
            # Timestamp do master no momento do emit. Server propaga pro
            # slave e o slave devolve em copy_result pra calcular latencia
            # total (master_clique -> slave_reportou). Custo: 1 microseg.
            'master_emit_ts': _time.time(),
        }
        try:
            self._sio.emit('order_opened', payload)
            return True
        except Exception as e:
            self.logger(f"[COPY-WS] emit order_opened falhou: {e}",
                         'warn')
            return False

    def emit_params_changed(self, price_step, criterion):
        """Master mudou passo/delta (manual ou auto-ajuste). Server
        relaya pros slaves elegiveis (mesmo symbol) que aplicam o novo
        step/delta imediatamente, garantindo que copies futuras passem
        no filtro de match. Sem isso, slaves rejeitavam ordens com
        'price_step/criterion diferente' apos auto-ajuste."""
        if not self.is_connected():
            return False
        try:
            self._sio.emit('params_changed', {
                'price_step': float(price_step),
                'criterion': int(criterion),
            })
            return True
        except Exception as e:
            self.logger(f"[COPY-WS] emit params_changed falhou: {e}",
                         'warn')
            return False

    def emit_order_modified(self, master_log_id, field, new_value,
                             symbol='', direction=''):
        """Master moveu TP ou SL. Server relaya pros slaves que tem
        ordem com esse master_log_id.
        field: 'sl' ou 'tp'."""
        if not self.is_connected():
            return False
        if not master_log_id or field not in ('sl', 'tp'):
            return False
        try:
            self._sio.emit('order_modified', {
                'master_log_id': str(master_log_id),
                'field': field,
                'new_value': float(new_value),
                'symbol': symbol or '',
                'direction': direction or '',
            })
            return True
        except Exception as e:
            self.logger(f"[COPY-WS] emit order_modified falhou: {e}",
                         'warn')
            return False

    def emit_copy_result(self, master_user_id, symbol, direction,
                          status, reason='', volume=0, ticket=None,
                          master_emit_ts=None):
        """Slave local relata resultado da execucao da ordem copiada.
        status: 'executed' | 'failed' | 'skipped'.
        master_emit_ts: timestamp do master (vindo no payload copy_order).
        Server usa pra calcular latency_ms = (now - master_emit_ts) * 1000.
        """
        if not self.is_connected():
            return False
        try:
            self._sio.emit('copy_result', {
                'master_user_id': master_user_id or '',
                'symbol': symbol or '',
                'direction': direction or '',
                'status': status,
                'reason': reason or '',
                'volume': float(volume) if volume is not None else 0.0,
                'ticket': ticket,
                'master_emit_ts': (float(master_emit_ts)
                                    if master_emit_ts else 0.0),
            })
            return True
        except Exception as e:
            self.logger(f"[COPY-WS] emit copy_result falhou: {e}",
                         'warn')
            return False
