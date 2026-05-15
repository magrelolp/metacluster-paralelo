"""Implementacao NinjaTrader 8 do TradingAdapter.

Conecta no AddOn C# (MetaClusterBridge.cs) via TCP em 127.0.0.1:7777
usando protocolo JSON line-based. Ver ninjatrader/PROTOCOL.md.

Arquitetura:

    Engine_master.py (Python)
        ↓
    NTAdapter (este arquivo)
        ↓ TCP socket
    MetaClusterBridge (C# AddOn rodando dentro do NinjaTrader 8)
        ↓
    NinjaTrader engine (broker, market data, accounts)

Detalhes tecnicos:

- 1 thread receiver le linhas JSON do socket continuamente
- Responses (com `id`) vao pra queue por id; caller espera com timeout
- Notifications (sem `id`, ex: OnTick) preenchem o tick buffer local
- Tick buffer eh deque circular por symbol — emula o pull-based
  `copy_ticks_from` do MT5 a partir do stream push-based do NT
- Reconnect automatico em loop com backoff se socket cair
- Re-subscribe em todos symbols ativos apos reconnect

Fase 2 / 3 (atual):
- Leitura: get_tick, get_symbol_info, get_account_info, get_terminal_info,
  copy_ticks_from (do buffer)
- Subscribe/Unsubscribe stream de ticks

Fase 4 (futuro):
- Order send / modify / close
- Positions / orders get
- History deals
- copy_rates_from (GetBars no AddOn ainda eh placeholder)
"""
from __future__ import annotations

import json
import queue
import socket
import threading
import time
from collections import deque
from datetime import datetime
from typing import Dict, Deque, List, Optional, Set, Tuple

import numpy as np

from trading_adapter import (
    AccountInfo,
    Bar,
    Deal,
    Order,
    OrderRequest,
    OrderResult,
    Position,
    SymbolInfo,
    TerminalInfo,
    Tick,
    TickCopyFlag,
    TradingAdapter,
)


# Limite do buffer de ticks por symbol. 500k = ~9h pregao ES futures
# (@ ~16 ticks/s × 3600 × 9 ≈ 520k). Bridge tambem usa 500k. Memoria
# Python: ~64 bytes/Tick (dataclass + 6 floats/ints) × 500k = 32MB.
# Aceitavel pra ter pregao inteiro em buffer.
TICK_BUFFER_CAPACITY = 500_000

# Default request timeout (segundos). Localhost responde em ~5ms,
# entao 5s eh folgado pra detectar AddOn travado.
DEFAULT_REQUEST_TIMEOUT = 5.0

# Reconnect backoff em segundos. Cresce ate o max.
RECONNECT_DELAY_INITIAL = 1.0
RECONNECT_DELAY_MAX = 30.0


# dtype identico ao retornado por mt5.copy_ticks_*. ClusterEngine.feed()
# acessa via fields (ticks['last'], ticks['bid'], etc), entao precisamos
# do mesmo schema. volume_real eh duplicado de volume pra compat.
_MT5_TICK_DTYPE = np.dtype([
    ('time', 'i8'),         # epoch seconds
    ('bid', 'f8'),
    ('ask', 'f8'),
    ('last', 'f8'),
    ('volume', 'u8'),
    ('time_msc', 'i8'),     # epoch milliseconds
    ('flags', 'u4'),
    ('volume_real', 'f8'),
])


def _ticks_to_numpy(ticks):
    """Constroi numpy structured array com dtype igual ao MT5 a partir
    de iterable de Tick dataclasses."""
    n = len(ticks)
    arr = np.empty(n, dtype=_MT5_TICK_DTYPE)
    if n == 0:
        return arr
    for i, t in enumerate(ticks):
        arr[i]['time'] = t.time_msc // 1000
        arr[i]['bid'] = t.bid
        arr[i]['ask'] = t.ask
        arr[i]['last'] = t.last
        arr[i]['volume'] = max(0, int(t.volume))
        arr[i]['time_msc'] = t.time_msc
        arr[i]['flags'] = max(0, int(t.flags))
        arr[i]['volume_real'] = t.volume
    return arr


class NTAdapter(TradingAdapter):
    """TradingAdapter que conversa com NinjaTrader 8 via TCP."""

    def __init__(self, host: str = '127.0.0.1', port: int = 7777):
        self._host = host
        self._port = port
        # Socket + IO
        self._sock: Optional[socket.socket] = None
        self._sock_lock = threading.Lock()  # protege send
        # Receiver
        self._recv_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._connected = False
        # Request/response dispatching
        self._next_id = 1
        self._next_id_lock = threading.Lock()
        self._pending: Dict[int, queue.Queue] = {}
        self._pending_lock = threading.Lock()
        # Tick buffer pra emular copy_ticks_from pull-based
        self._tick_buffers: Dict[str, Deque[Tick]] = {}
        self._tick_buffers_lock = threading.Lock()
        # History sync: Bridge envia buffer historico antes de live stream.
        # _history_loading[sym] = total ticks esperados (anunciado por
        # OnHistoryBegin). _history_done[sym] = True quando OnHistoryEnd
        # chega — sinaliza "buffer pronto, pode processar".
        self._history_loading: Dict[str, int] = {}
        self._history_done: Dict[str, bool] = {}
        self._history_lock = threading.Lock()
        # Subscriptions ativas (pra re-subscribe pos-reconnect).
        # Lock protege iteracao concorrente em reconnect vs add/discard
        # via symbol_select.
        self._subscriptions: Set[str] = set()
        self._subscriptions_lock = threading.Lock()
        # Ultimo erro
        self._last_error_code = 0
        self._last_error_msg = ''
        # Reconnect thread
        self._reconnect_thread: Optional[threading.Thread] = None

    @property
    def platform_name(self) -> str:
        return 'NT'

    # ============================================================
    # Lifecycle
    # ============================================================

    def initialize(self, **kwargs) -> bool:
        """Conecta no AddOn. kwargs aceitos: host, port (sobrescrevem
        defaults do __init__). Retorna True se conexao TCP estabelecida
        e Ping respondeu OK."""
        self._host = kwargs.get('host', self._host)
        self._port = kwargs.get('port', self._port)
        self._stop_event.clear()
        ok = self._connect_socket_blocking()
        if not ok:
            return False
        # Inicia thread de reconnect (se ja conectou, fica idle ate cair)
        if (self._reconnect_thread is None
                or not self._reconnect_thread.is_alive()):
            self._reconnect_thread = threading.Thread(
                target=self._reconnect_loop,
                name='NTAdapter-Reconnect',
                daemon=True)
            self._reconnect_thread.start()
        return True

    def shutdown(self) -> None:
        self._stop_event.set()
        self._close_socket()
        # Threads sao daemon e vao morrer com o processo.
        # Aguarda recv thread joiner se possivel (curto).
        t = self._recv_thread
        if t is not None and t.is_alive():
            t.join(timeout=2.0)

    def last_error(self) -> Tuple[int, str]:
        return self._last_error_code, self._last_error_msg

    def is_connected(self) -> bool:
        return self._connected and self._sock is not None

    # ============================================================
    # Symbol / Market data
    # ============================================================

    def symbol_select(self, symbol: str, enable: bool = True) -> bool:
        """No NT, 'select' significa subscribe ao stream de ticks.
        Retorna True se server confirmou subscribed."""
        if enable:
            res = self._call('Subscribe', {'symbol': symbol}, timeout=5.0)
            ok = bool(res and res.get('subscribed'))
            if ok:
                with self._subscriptions_lock:
                    self._subscriptions.add(symbol)
                self._ensure_buffer(symbol)
                # Anuncia quantos ticks historicos vamos receber.
                # Bridge envia via OnHistoryBegin/End notifications.
                hist_count = int(res.get('history_count', 0))
                if hist_count > 0:
                    with self._history_lock:
                        self._history_loading[symbol] = hist_count
                        self._history_done[symbol] = False
            return ok
        else:
            res = self._call('Unsubscribe', {'symbol': symbol}, timeout=3.0)
            with self._subscriptions_lock:
                self._subscriptions.discard(symbol)
            with self._history_lock:
                self._history_loading.pop(symbol, None)
                self._history_done.pop(symbol, None)
            return bool(res and res.get('unsubscribed'))

    def wait_history_ready(self, symbol: str, timeout: float = 30.0
                             ) -> bool:
        """Bloqueia ate o Bridge terminar de enviar buffer historico
        (OnHistoryEnd) ou timeout. Retorna True se sincronizou OK."""
        import time as _t
        deadline = _t.time() + timeout
        # Se nao ha historico anunciado, retorna imediato.
        with self._history_lock:
            expected = self._history_loading.get(symbol, 0)
            if expected <= 0:
                return True
        while _t.time() < deadline:
            with self._history_lock:
                if self._history_done.get(symbol, False):
                    return True
                # Tambem aceita "done by buffer size": se buffer tem ao
                # menos o expected, considera done (fallback caso
                # OnHistoryEnd se perca por algum motivo).
            with self._tick_buffers_lock:
                buf = self._tick_buffers.get(symbol)
                if buf is not None and len(buf) >= expected:
                    return True
            _t.sleep(0.05)
        return False

    def get_history_progress(self, symbol: str) -> Tuple[int, int]:
        """Retorna (recebidos, esperados) durante o load historico.
        Util pra mostrar progresso no UI."""
        with self._history_lock:
            expected = self._history_loading.get(symbol, 0)
        with self._tick_buffers_lock:
            buf = self._tick_buffers.get(symbol)
            received = len(buf) if buf is not None else 0
        return received, expected

    def get_symbol_info(self, symbol: str) -> Optional[SymbolInfo]:
        res = self._call('GetSymbolInfo', {'symbol': symbol})
        if not res:
            return None
        try:
            return SymbolInfo(
                symbol=res.get('symbol', symbol),
                digits=int(res.get('digits', 5)),
                point=float(res.get('point', 0.00001)),
                tick_size=float(res.get('tick_size', 0.00001)),
                tick_value=float(res.get('tick_value', 0.0)),
                volume_min=float(res.get('volume_min', 0.01)),
                volume_max=float(res.get('volume_max', 100.0)),
                volume_step=float(res.get('volume_step', 0.01)),
                trade_stops_level=int(res.get('trade_stops_level', 0)),
                trade_contract_size=float(
                    res.get('trade_contract_size', 1.0)),
                bid=float(res.get('bid', 0.0)),
                ask=float(res.get('ask', 0.0)),
            )
        except (TypeError, ValueError):
            return None

    def get_tick(self, symbol: str) -> Optional[Tick]:
        # Preferencia 1: ultimo tick do buffer local (mais rapido,
        # sem round-trip TCP). Cluster engine chama get_tick a cada
        # 100ms — querer round-trip a cada vez seria desperdicio.
        with self._tick_buffers_lock:
            buf = self._tick_buffers.get(symbol)
            if buf is not None and len(buf) > 0:
                return buf[-1]
        # Buffer vazio (sem subscribe ainda ou stream parado).
        # Faz query unica no server.
        res = self._call('GetTick', {'symbol': symbol})
        if not res:
            return None
        try:
            return Tick(
                time_msc=int(res.get('time_msc', 0)),
                bid=float(res.get('bid', 0.0)),
                ask=float(res.get('ask', 0.0)),
                last=float(res.get('last', 0.0)),
                volume=float(res.get('volume', 0.0)),
                flags=int(res.get('flags', 0)),
            )
        except (TypeError, ValueError):
            return None

    def copy_ticks_from(self, symbol: str, from_dt: datetime,
                         count: int,
                         flag: int = TickCopyFlag.ALL):
        """Retorna numpy structured array (dtype igual ao MT5) com ticks
        do buffer local com time_msc >= from_dt, limitado a count.

        IMPORTANTE: o buffer eh acumulado em tempo real desde o
        Subscribe. Se from_dt eh antes do Subscribe, nao da pra
        recuperar — o NT nao expõe historico de ticks via API simples.
        Cluster engine deveria fazer Subscribe ANTES de carregar
        historico do mesmo periodo."""
        from_ms = int(from_dt.timestamp() * 1000)
        with self._tick_buffers_lock:
            buf = self._tick_buffers.get(symbol)
            if buf is None:
                return _ticks_to_numpy([])
            ticks = [t for t in buf if t.time_msc >= from_ms]
        if count > 0:
            ticks = ticks[:count]
        return _ticks_to_numpy(ticks)

    def copy_ticks_range(self, symbol: str, from_dt: datetime,
                          to_dt: datetime,
                          flag: int = TickCopyFlag.ALL):
        """Retorna numpy structured array. Ver `copy_ticks_from`."""
        from_ms = int(from_dt.timestamp() * 1000)
        to_ms = int(to_dt.timestamp() * 1000)
        with self._tick_buffers_lock:
            buf = self._tick_buffers.get(symbol)
            if buf is None:
                return _ticks_to_numpy([])
            ticks = [t for t in buf
                     if from_ms <= t.time_msc <= to_ms]
        return _ticks_to_numpy(ticks)

    def copy_rates_from(self, symbol: str, timeframe: int,
                         from_dt: datetime, count: int) -> List[Bar]:
        """GetBars ainda eh placeholder no AddOn (Fase 2).
        Retorna lista vazia — caller que precisar de bars (delta_ideal.py)
        deve ter fallback ou erro friendly."""
        return []

    # ============================================================
    # Account / Terminal
    # ============================================================

    def get_account_info(self) -> Optional[AccountInfo]:
        res = self._call('GetAccountInfo', {})
        if not res:
            return None
        try:
            return AccountInfo(
                login=int(res.get('login', 0)),
                server=str(res.get('server', '')),
                balance=float(res.get('balance', 0.0)),
                equity=float(res.get('equity', 0.0)),
                profit=float(res.get('profit', 0.0)),
                margin=float(res.get('margin', 0.0)),
                margin_free=float(res.get('margin_free', 0.0)),
                margin_level=float(res.get('margin_level', 0.0)),
                currency=str(res.get('currency', 'USD')),
                leverage=int(res.get('leverage', 100)),
                trade_allowed=bool(res.get('trade_allowed', True)),
                name=str(res.get('name', '')),
            )
        except (TypeError, ValueError):
            return None

    def get_terminal_info(self) -> Optional[TerminalInfo]:
        res = self._call('GetTerminalInfo', {})
        if not res:
            return None
        try:
            return TerminalInfo(
                connected=bool(res.get('connected', False)),
                trade_allowed=bool(res.get('trade_allowed', False)),
                name=str(res.get('name', 'NinjaTrader 8')),
                company=str(res.get('company', 'NinjaTrader')),
                path=str(res.get('path', '')),
            )
        except (TypeError, ValueError):
            return None

    def get_history_deals(self, date_from: datetime,
                           date_to: datetime,
                           position: Optional[int] = None
                           ) -> List[Deal]:
        params = {
            'date_from': int(date_from.timestamp() * 1000),
            'date_to': int(date_to.timestamp() * 1000),
        }
        if position is not None:
            params['position'] = int(position)
        res = self._call('GetHistoryDeals', params, timeout=8.0)
        if not res:
            return []
        out: List[Deal] = []
        for d in res.get('deals') or []:
            try:
                out.append(Deal(
                    ticket=int(d.get('ticket', 0)),
                    order=int(d.get('order', 0)),
                    position_id=int(d.get('position_id', 0)),
                    symbol=str(d.get('symbol', '')),
                    type=int(d.get('type', 0)),
                    entry=int(d.get('entry', 0)),
                    volume=float(d.get('volume', 0.0)),
                    price=float(d.get('price', 0.0)),
                    profit=float(d.get('profit', 0.0)),
                    swap=float(d.get('swap', 0.0)),
                    commission=float(d.get('commission', 0.0)),
                    time_msc=int(d.get('time_msc', 0)),
                    magic=int(d.get('magic', 0)),
                    comment=str(d.get('comment', '')),
                ))
            except (TypeError, ValueError):
                continue
        return out

    # ============================================================
    # Trading (Fase 4c)
    # ============================================================

    def order_send(self, request: OrderRequest) -> OrderResult:
        params = {
            'action': int(request.action),
            'symbol': request.symbol,
            'volume': float(request.volume),
            'type': int(request.type),
            'price': float(request.price),
            'sl': float(request.sl),
            'tp': float(request.tp),
            'deviation': int(request.deviation),
            'magic': int(request.magic),
            'comment': str(request.comment or ''),
        }
        if request.position:
            params['position'] = int(request.position)
        if request.order:
            params['order'] = int(request.order)
        # NT8 Submit eh async + polling de 3s no bridge — TCP timeout
        # generoso (8s) pra absorver fills lentos.
        res = self._call('OrderSend', params, timeout=8.0)
        if not res:
            return OrderResult(
                ok=False, retcode=-1,
                comment=self._last_error_msg or 'sem resposta do bridge')
        try:
            return OrderResult(
                ok=bool(res.get('ok', False)),
                retcode=int(res.get('retcode', 0)),
                deal=int(res.get('deal', 0)),
                order=int(res.get('order', 0)),
                position=int(res.get('position',
                                       res.get('order', 0))),
                volume=float(res.get('volume', 0.0)),
                price=float(res.get('price', 0.0)),
                comment=str(res.get('comment', '')),
                request_id=int(res.get('request_id', 0)),
            )
        except (TypeError, ValueError) as e:
            return OrderResult(
                ok=False, retcode=-1,
                comment=f'parse error: {e}')

    def get_positions(self, symbol: Optional[str] = None,
                       ticket: Optional[int] = None
                       ) -> List[Position]:
        params: dict = {}
        if symbol is not None:
            params['symbol'] = symbol
        if ticket is not None:
            params['ticket'] = int(ticket)
        res = self._call('GetPositions', params)
        if not res:
            return []
        out: List[Position] = []
        for p in res.get('positions') or []:
            try:
                out.append(Position(
                    ticket=int(p.get('ticket', 0)),
                    symbol=str(p.get('symbol', '')),
                    type=int(p.get('type', 0)),
                    volume=float(p.get('volume', 0.0)),
                    price_open=float(p.get('price_open', 0.0)),
                    sl=float(p.get('sl', 0.0)),
                    tp=float(p.get('tp', 0.0)),
                    profit=float(p.get('profit', 0.0)),
                    swap=float(p.get('swap', 0.0)),
                    commission=float(p.get('commission', 0.0)),
                    time_msc=int(p.get('time_msc', 0)),
                    magic=int(p.get('magic', 0)),
                    comment=str(p.get('comment', '')),
                    price_current=float(p.get('price_current', 0.0)),
                ))
            except (TypeError, ValueError):
                continue
        return out

    def get_orders(self, symbol: Optional[str] = None,
                    ticket: Optional[int] = None
                    ) -> List[Order]:
        params: dict = {}
        if symbol is not None:
            params['symbol'] = symbol
        if ticket is not None:
            params['ticket'] = int(ticket)
        res = self._call('GetOrders', params)
        if not res:
            return []
        out: List[Order] = []
        for o in res.get('orders') or []:
            try:
                out.append(Order(
                    ticket=int(o.get('ticket', 0)),
                    symbol=str(o.get('symbol', '')),
                    type=int(o.get('type', 0)),
                    volume_initial=float(o.get('volume_initial', 0.0)),
                    volume_current=float(o.get('volume_current', 0.0)),
                    price_open=float(o.get('price_open', 0.0)),
                    sl=float(o.get('sl', 0.0)),
                    tp=float(o.get('tp', 0.0)),
                    state=int(o.get('state', 0)),
                    time_setup_msc=int(o.get('time_setup_msc', 0)),
                    magic=int(o.get('magic', 0)),
                    comment=str(o.get('comment', '')),
                ))
            except (TypeError, ValueError):
                continue
        return out

    # ----- Helpers conveniencia (atalhos pra OrderSend variantes) -----

    def close_position(self, ticket: int,
                        volume: float = 0.0) -> OrderResult:
        """Atalho pra ClosePosition no bridge."""
        res = self._call('ClosePosition',
                          {'ticket': int(ticket),
                           'volume': float(volume)}, timeout=8.0)
        if not res:
            return OrderResult(
                ok=False, retcode=-1,
                comment=self._last_error_msg or 'sem resposta')
        return OrderResult(
            ok=bool(res.get('ok', False)),
            retcode=int(res.get('retcode', 0)),
            order=int(res.get('order', 0)),
            position=int(res.get('position', 0)),
            volume=float(res.get('volume', 0.0)),
            comment=str(res.get('comment', '')),
        )

    def modify_sltp(self, ticket: int, sl: float, tp: float
                     ) -> OrderResult:
        """Atalho pra ModifySLTP."""
        res = self._call('ModifySLTP',
                          {'ticket': int(ticket),
                           'sl': float(sl), 'tp': float(tp)},
                          timeout=5.0)
        if not res:
            return OrderResult(
                ok=False, retcode=-1,
                comment=self._last_error_msg or 'sem resposta')
        return OrderResult(
            ok=bool(res.get('ok', False)),
            retcode=int(res.get('retcode', 0)),
            comment=str(res.get('comment', '')),
        )

    # ============================================================
    # TCP / JSON internals
    # ============================================================

    def _connect_socket_blocking(self) -> bool:
        """Tenta conectar 1 vez. Retorna True se OK, False senao.
        Loop de retry fica em _reconnect_loop."""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(5.0)
            s.connect((self._host, self._port))
            # Apos connect, remove timeout pra recv bloqueante normal
            s.settimeout(None)
            self._sock = s
            self._connected = True
            self._last_error_code = 0
            self._last_error_msg = ''
            # Inicia receiver thread. Garante que thread anterior (de
            # uma conexao morta) ja terminou — evita race onde duas
            # receivers leem do mesmo socket OU uma nova receiver nao
            # eh criada porque a antiga ainda esta vista como `alive`.
            prev = self._recv_thread
            if prev is not None and prev.is_alive():
                prev.join(timeout=1.0)
            self._recv_thread = threading.Thread(
                target=self._receive_loop,
                name='NTAdapter-Receiver',
                daemon=True)
            self._recv_thread.start()
            # Re-subscribe simbolos ativos (snapshot sob lock).
            with self._subscriptions_lock:
                subs_snap = list(self._subscriptions)
            for sym in subs_snap:
                try:
                    self._call('Subscribe', {'symbol': sym}, timeout=2.0)
                except Exception:
                    pass
            return True
        except Exception as e:
            self._set_error(-1, f'connect falhou: {e}')
            return False

    def _close_socket(self) -> None:
        self._connected = False
        s = self._sock
        self._sock = None
        if s is not None:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                s.close()
            except Exception:
                pass

    def _reconnect_loop(self) -> None:
        """Loop em background. Se socket cair, tenta reconectar com
        backoff. Daemon thread — sai quando processo morre."""
        delay = RECONNECT_DELAY_INITIAL
        while not self._stop_event.is_set():
            time.sleep(0.5)
            if self._connected:
                delay = RECONNECT_DELAY_INITIAL
                continue
            # Tenta reconectar
            if self._connect_socket_blocking():
                delay = RECONNECT_DELAY_INITIAL
            else:
                if self._stop_event.wait(delay):
                    break
                delay = min(delay * 2, RECONNECT_DELAY_MAX)

    def _receive_loop(self) -> None:
        """Le linhas do socket continuamente. Linhas vazias ou erro
        marcam disconnect — reconnect loop reabre."""
        sock = self._sock
        if sock is None:
            return
        buf = b''
        try:
            while not self._stop_event.is_set():
                try:
                    chunk = sock.recv(8192)
                except (OSError, socket.error):
                    break
                if not chunk:
                    break
                buf += chunk
                # Processa todas linhas completas no buffer
                while b'\n' in buf:
                    line, buf = buf.split(b'\n', 1)
                    if not line.strip():
                        continue
                    self._handle_line(line.decode('utf-8',
                                                    errors='replace'))
        except Exception as e:
            self._set_error(-1, f'recv loop: {e}')
        finally:
            self._close_socket()

    def _handle_line(self, line: str) -> None:
        try:
            msg = json.loads(line)
        except (ValueError, TypeError):
            return
        if 'id' in msg:
            # Response: dispatch pra queue do id
            rid = msg.get('id')
            with self._pending_lock:
                q = self._pending.pop(rid, None)
            if q is not None:
                q.put(msg)
        else:
            # Notification: OnTick e similares
            method = msg.get('method')
            if method == 'OnTick':
                self._handle_on_tick(msg.get('params') or {})
            elif method == 'OnHistoryBegin':
                params = msg.get('params') or {}
                sym = params.get('symbol', '')
                cnt = int(params.get('count', 0))
                with self._history_lock:
                    self._history_loading[sym] = cnt
                    self._history_done[sym] = False
            elif method == 'OnHistoryEnd':
                params = msg.get('params') or {}
                sym = params.get('symbol', '')
                with self._history_lock:
                    self._history_done[sym] = True

    def _handle_on_tick(self, params: dict) -> None:
        try:
            symbol = params.get('symbol')
            if not symbol:
                return
            t = Tick(
                time_msc=int(params.get('time_msc', 0)),
                bid=float(params.get('bid', 0.0)),
                ask=float(params.get('ask', 0.0)),
                last=float(params.get('last', 0.0)),
                volume=float(params.get('volume', 0.0)),
                flags=int(params.get('flags', 0)),
            )
        except (TypeError, ValueError):
            return
        with self._tick_buffers_lock:
            buf = self._tick_buffers.get(symbol)
            if buf is None:
                buf = deque(maxlen=TICK_BUFFER_CAPACITY)
                self._tick_buffers[symbol] = buf
            buf.append(t)

    def _ensure_buffer(self, symbol: str) -> None:
        with self._tick_buffers_lock:
            if symbol not in self._tick_buffers:
                self._tick_buffers[symbol] = deque(
                    maxlen=TICK_BUFFER_CAPACITY)

    def _call(self, method: str, params: Optional[dict] = None,
                timeout: float = DEFAULT_REQUEST_TIMEOUT
                ) -> Optional[dict]:
        """Envia request e espera response do mesmo id. Retorna o dict
        do field `result` em sucesso, None em erro/timeout."""
        if not self._connected or self._sock is None:
            self._set_error(-1, 'nao conectado')
            return None
        # Aloca id
        with self._next_id_lock:
            rid = self._next_id
            self._next_id += 1
        # Registra queue pra response
        q: queue.Queue = queue.Queue(maxsize=1)
        with self._pending_lock:
            self._pending[rid] = q
        # Envia
        req = {'id': rid, 'method': method}
        if params:
            req['params'] = params
        line = (json.dumps(req, separators=(',', ':')) + '\n').encode(
            'utf-8')
        try:
            with self._sock_lock:
                self._sock.sendall(line)
        except (OSError, AttributeError) as e:
            with self._pending_lock:
                self._pending.pop(rid, None)
            self._set_error(-1, f'send falhou: {e}')
            return None
        # Espera response
        try:
            msg = q.get(timeout=timeout)
        except queue.Empty:
            with self._pending_lock:
                self._pending.pop(rid, None)
            self._set_error(-1, f'timeout em {method}')
            return None
        if 'error' in msg:
            self._set_error(-1, str(msg.get('error')))
            return None
        return msg.get('result') or {}

    def _set_error(self, code: int, msg: str) -> None:
        self._last_error_code = code
        self._last_error_msg = msg
