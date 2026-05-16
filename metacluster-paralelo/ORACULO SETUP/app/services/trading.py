# -*- coding: utf-8 -*-
"""
Serviço de Trading - Orquestração de Ordens.

Encapsula a lógica de envio de ordens ao MT5, gerenciamento de posições,
breakeven e trailing stop. Abstrai o OrderExecutor existente.
"""

import threading
import time
from dataclasses import dataclass, field
from typing import Optional, Dict, List, Callable, Any
from enum import Enum, auto

from ..core.models import Order, OrderDirection, OrderStatus


class ExecutionMode(Enum):
    """Modo de execução da ordem."""
    MARKET = auto()  # Execução imediata a mercado
    LIMIT = auto()   # Ordem pendente (limite)


@dataclass
class OrderRequest:
    """Requisição de ordem para envio."""
    symbol: str
    direction: OrderDirection
    volume: float
    entry_price: float = 0.0  # 0 = mercado
    tp_price: float = 0.0
    sl_price: float = 0.0
    magic: int = 1100
    strategy_name: str = ''
    comment: str = ''
    breakeven_pts: int = 0
    trailing_step_pts: int = 0
    execution_mode: ExecutionMode = ExecutionMode.MARKET
    limit_expiration_sec: int = 60


@dataclass
class OrderResult:
    """Resultado do envio de ordem."""
    success: bool
    ticket: Optional[int] = None
    message: str = ''
    error_code: Optional[int] = None


@dataclass
class Position:
    """Posição aberta no broker."""
    ticket: int
    symbol: str
    direction: OrderDirection
    volume: float
    price_open: float
    price_current: float
    sl: float
    tp: float
    profit: float
    magic: int
    comment: str = ''


class TradingService:
    """
    Serviço de trading que orquestra operações no broker.

    Responsabilidades:
    - Envio de ordens (market e limit)
    - Gerenciamento de posições
    - Breakeven automático
    - Trailing stop
    - Monitoramento de posições órfãs
    """

    def __init__(
        self,
        adapter=None,
        magic_base: int = 1100,
        deviation: int = 10,
        logger: Optional[Callable] = None
    ):
        """
        Inicializa o serviço de trading.

        Args:
            adapter: Adaptador do broker (MT5Adapter ou NTAdapter)
            magic_base: Magic number base para ordens
            deviation: Desvio máximo em pontos
            logger: Função de log (msg, tag) -> None
        """
        self._adapter = adapter
        self._magic_base = magic_base
        self._deviation = deviation
        self._logger = logger or (lambda msg, tag='info': None)

        # Estado
        self._managed: Dict[int, Dict[str, Any]] = {}  # Posições gerenciadas (BE/trail)
        self._sent_tickets: set = set()  # Tickets enviados nesta sessão
        self._orphan_retries: Dict[int, int] = {}  # Retries por posição órfã
        self._pending: Dict[int, Dict[str, Any]] = {}  # Ordens pendentes

        # Thread de gerenciamento
        self._lock = threading.Lock()
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def start(self):
        """Inicia a thread de gerenciamento (BE + trailing)."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._manage_loop, daemon=True)
        self._thread.start()
        self._log("Trading service iniciado", 'info')

    def stop(self):
        """Para a thread de gerenciamento."""
        self._running = False
        self._log("Trading service parado", 'info')

    def send_order(self, request: OrderRequest) -> OrderResult:
        """
        Envia uma ordem ao broker.

        Fluxo em 2 etapas (estilo Boleta MQ5):
        1. DEAL sem SL/TP (entrada rápida)
        2. SLTP aplicado sobre preço real de abertura

        Args:
            request: Requisição da ordem

        Returns:
            OrderResult com sucesso/falha e ticket
        """
        if self._adapter is None:
            return OrderResult(False, message="Adapter não configurado")

        # Valida símbolo
        if not self._adapter.symbol_select(request.symbol, True):
            return OrderResult(
                False,
                message=f"Não foi possível selecionar {request.symbol}"
            )

        # Roteamento por modo
        if request.execution_mode == ExecutionMode.LIMIT:
            return self._send_limit_order(request)

        return self._send_market_order(request)

    def _send_market_order(self, request: OrderRequest) -> OrderResult:
        """Envia ordem a mercado em 2 etapas."""
        tick = self._adapter.get_tick(request.symbol)
        if tick is None:
            return OrderResult(False, message="Tick não disponível")

        # Preço de mercado
        if request.direction == OrderDirection.BUY:
            price = tick.ask
        else:
            price = tick.bid

        # ETAPA 1: Entrada rápida sem SL/TP
        import MetaTrader5 as mt5

        order_type = (mt5.ORDER_TYPE_BUY
                     if request.direction == OrderDirection.BUY
                     else mt5.ORDER_TYPE_SELL)

        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": request.symbol,
            "volume": request.volume,
            "type": order_type,
            "price": round(price, 5),
            "sl": 0.0,
            "tp": 0.0,
            "deviation": self._deviation,
            "magic": request.magic or self._magic_base,
            "comment": (request.comment or request.strategy_name or "Oraculo")[:31],
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._get_filling_mode(request.symbol),
        }

        self._log(f"ETAPA1: {request.direction.name} {request.symbol} "
                 f"vol={request.volume} price={price:.3f}", 'header')

        result = self._adapter.order_send(self._dict_to_request(req))
        if result is None or result.retcode != 10009:  # TRADE_RETCODE_DONE
            err = f"order_send falhou: {result.retcode if result else 'None'}"
            self._log(err, 'warn')
            return OrderResult(False, message=err,
                             error_code=result.retcode if result else None)

        ticket = int(result.order)
        time.sleep(0.1)

        # Busca ticket da posição
        position_ticket = self._find_position_ticket(
            request.symbol, request.magic or self._magic_base, ticket
        )

        if position_ticket:
            with self._lock:
                self._sent_tickets.add(int(position_ticket))

        # ETAPA 2: Aplica SL/TP
        stage2_ok = True
        if position_ticket and (request.sl_price > 0 or request.tp_price > 0):
            stage2_ok = self._apply_sltp(
                position_ticket,
                request.symbol,
                request.direction,
                request.sl_price,
                request.tp_price
            )

            if not stage2_ok:
                # Fecha posição órfã
                self._log(f"ETAPA2 falhou - fechando posição {position_ticket}", 'error')
                self.close_position(position_ticket)
                return OrderResult(
                    False,
                    ticket=position_ticket,
                    message="stage2_failed_orphan_closed"
                )

        # Registra para gerenciamento BE/trailing
        if position_ticket and (request.breakeven_pts > 0 or request.trailing_step_pts > 0):
            with self._lock:
                self._managed[position_ticket] = {
                    'symbol': request.symbol,
                    'direction': request.direction.name,
                    'entry': float(price),
                    'initial_sl': float(request.sl_price),
                    'breakeven_pts': request.breakeven_pts,
                    'trailing_step_pts': request.trailing_step_pts,
                    'be_active': False,
                    'trail_active': request.trailing_step_pts > 0,
                    'last_sl': float(request.sl_price),
                }

        self._log(f"Ordem executada! ticket={position_ticket}", 'info')
        return OrderResult(True, ticket=position_ticket, message="OK")

    def _send_limit_order(self, request: OrderRequest) -> OrderResult:
        """Envia ordem pendente (LIMIT)."""
        tick = self._adapter.get_tick(request.symbol)
        if tick is None:
            return OrderResult(False, message="Tick não disponível")

        if request.entry_price <= 0:
            return OrderResult(False, message="Entry price inválido para LIMIT")

        import MetaTrader5 as mt5

        entry_price = round(request.entry_price, 5)

        # Valida direção vs preço atual
        if request.direction == OrderDirection.BUY:
            order_type = mt5.ORDER_TYPE_BUY_LIMIT
            if entry_price >= tick.ask:
                return OrderResult(
                    False,
                    message=f"BUY_LIMIT entry >= ASK atual ({tick.ask:.3f})"
                )
        else:
            order_type = mt5.ORDER_TYPE_SELL_LIMIT
            if entry_price <= tick.bid:
                return OrderResult(
                    False,
                    message=f"SELL_LIMIT entry <= BID atual ({tick.bid:.3f})"
                )

        req = {
            "action": mt5.TRADE_ACTION_PENDING,
            "symbol": request.symbol,
            "volume": request.volume,
            "type": order_type,
            "price": entry_price,
            "sl": round(request.sl_price, 5) if request.sl_price else 0.0,
            "tp": round(request.tp_price, 5) if request.tp_price else 0.0,
            "deviation": self._deviation,
            "magic": request.magic or self._magic_base,
            "comment": (request.comment or request.strategy_name)[:31],
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._get_filling_mode(request.symbol),
        }

        result = self._adapter.order_send(self._dict_to_request(req))
        if result is None or result.retcode not in (10009, 10008):  # DONE, PLACED
            err = f"LIMIT falhou: {result.retcode if result else 'None'}"
            return OrderResult(False, message=err,
                             error_code=result.retcode if result else None)

        ticket = int(result.order)

        # Registra pending para tracking
        with self._lock:
            self._pending[ticket] = {
                'symbol': request.symbol,
                'direction': request.direction.name,
                'breakeven_pts': request.breakeven_pts,
                'trailing_step_pts': request.trailing_step_pts,
            }

        return OrderResult(True, ticket=ticket, message="LIMIT colocada")

    def _apply_sltp(
        self,
        ticket: int,
        symbol: str,
        direction: OrderDirection,
        sl_price: float,
        tp_price: float
    ) -> bool:
        """Aplica SL/TP com retry e validação."""
        import MetaTrader5 as mt5

        positions = self._adapter.get_positions(ticket=ticket)
        if not positions:
            return False

        real_open = positions[0].price_open
        sinfo = self._adapter.get_symbol_info(symbol)
        pt = sinfo.point if sinfo else 0.01
        stops_lvl = int(sinfo.trade_stops_level) if sinfo else 0
        min_dist = stops_lvl * pt

        # Retry com distância crescente
        for attempt, mult in enumerate([1.1, 1.5, 2.0], 1):
            need_dist = min_dist * mult

            if direction == OrderDirection.BUY:
                sl_dist = max(real_open - sl_price, need_dist) if sl_price > 0 else 0
                tp_dist = max(tp_price - real_open, need_dist) if tp_price > 0 else 0
                final_sl = round(real_open - sl_dist, 5) if sl_dist > 0 else 0.0
                final_tp = round(real_open + tp_dist, 5) if tp_dist > 0 else 0.0
            else:
                sl_dist = max(sl_price - real_open, need_dist) if sl_price > 0 else 0
                tp_dist = max(real_open - tp_price, need_dist) if tp_price > 0 else 0
                final_sl = round(real_open + sl_dist, 5) if sl_dist > 0 else 0.0
                final_tp = round(real_open - tp_dist, 5) if tp_dist > 0 else 0.0

            req = {
                "action": mt5.TRADE_ACTION_SLTP,
                "symbol": symbol,
                "position": ticket,
                "sl": final_sl,
                "tp": final_tp,
            }

            result = self._adapter.order_send(self._dict_to_request(req))
            if result and result.retcode == 10009:
                # Confirma persistência
                confirm = self._adapter.get_positions(ticket=ticket)
                if confirm and (confirm[0].sl > 0 or sl_price == 0):
                    self._log(f"SLTP aplicado (tentativa {attempt}) "
                             f"sl={final_sl:.3f} tp={final_tp:.3f}", 'info')
                    return True

            self._log(f"SLTP falhou (tentativa {attempt})", 'warn')
            time.sleep(0.15)

        return False

    def close_position(self, ticket: int) -> OrderResult:
        """Fecha uma posição aberta."""
        import MetaTrader5 as mt5

        positions = self._adapter.get_positions(ticket=ticket)
        if not positions:
            return OrderResult(False, message="Posição não encontrada")

        pos = positions[0]

        # Tipo oposto
        order_type = (mt5.ORDER_TYPE_SELL
                     if pos.type == mt5.POSITION_TYPE_BUY
                     else mt5.ORDER_TYPE_BUY)

        tick = self._adapter.get_tick(pos.symbol)
        if tick is None:
            return OrderResult(False, message="Tick não disponível")

        price = tick.bid if order_type == mt5.ORDER_TYPE_SELL else tick.ask

        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": pos.symbol,
            "volume": pos.volume,
            "type": order_type,
            "position": ticket,
            "price": round(price, 5),
            "deviation": self._deviation,
            "magic": pos.magic,
            "comment": "close",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._get_filling_mode(pos.symbol),
        }

        result = self._adapter.order_send(self._dict_to_request(req))
        if result and result.retcode == 10009:
            # Remove do gerenciamento
            with self._lock:
                self._managed.pop(ticket, None)
                self._sent_tickets.discard(ticket)
            return OrderResult(True, ticket=ticket, message="Fechada")

        return OrderResult(
            False,
            message=f"Erro ao fechar: {result.retcode if result else 'None'}"
        )

    def get_positions(self, symbol: str = None) -> List[Position]:
        """Retorna posições abertas."""
        if self._adapter is None:
            return []

        raw = self._adapter.get_positions(symbol=symbol)
        if not raw:
            return []

        return [
            Position(
                ticket=int(p.ticket),
                symbol=p.symbol,
                direction=OrderDirection.BUY if p.type == 0 else OrderDirection.SELL,
                volume=p.volume,
                price_open=p.price_open,
                price_current=p.price_current,
                sl=p.sl,
                tp=p.tp,
                profit=p.profit,
                magic=p.magic,
                comment=getattr(p, 'comment', ''),
            )
            for p in raw
        ]

    def has_open_position(self, magic: int = None) -> bool:
        """Verifica se há posição aberta com o magic especificado."""
        positions = self.get_positions()
        if magic is None:
            magic = self._magic_base
        return any(p.magic == magic for p in positions)

    def _manage_loop(self):
        """Loop de gerenciamento de BE/trailing (roda em thread)."""
        while self._running:
            try:
                self._process_breakeven()
                self._process_trailing()
                self._audit_orphan_positions()
            except Exception as e:
                self._log(f"Erro no manage_loop: {e}", 'error')

            time.sleep(0.5)

    def _process_breakeven(self):
        """Processa breakeven para posições gerenciadas."""
        with self._lock:
            managed = dict(self._managed)

        for ticket, cfg in managed.items():
            if cfg.get('be_active') or cfg['breakeven_pts'] <= 0:
                continue

            positions = self._adapter.get_positions(ticket=ticket)
            if not positions:
                continue

            pos = positions[0]
            entry = cfg['entry']
            be_pts = cfg['breakeven_pts']

            sinfo = self._adapter.get_symbol_info(pos.symbol)
            pt = sinfo.point if sinfo else 0.01
            be_price_move = be_pts * pt

            is_buy = cfg['direction'] == 'BUY'

            if is_buy:
                if pos.price_current >= entry + be_price_move:
                    new_sl = entry + pt  # 1 ponto acima do entry
                    if new_sl > pos.sl:
                        self._modify_sl(ticket, pos.symbol, new_sl)
                        with self._lock:
                            self._managed[ticket]['be_active'] = True
            else:
                if pos.price_current <= entry - be_price_move:
                    new_sl = entry - pt
                    if new_sl < pos.sl or pos.sl == 0:
                        self._modify_sl(ticket, pos.symbol, new_sl)
                        with self._lock:
                            self._managed[ticket]['be_active'] = True

    def _process_trailing(self):
        """Processa trailing stop para posições gerenciadas."""
        with self._lock:
            managed = dict(self._managed)

        for ticket, cfg in managed.items():
            if not cfg.get('trail_active') or cfg['trailing_step_pts'] <= 0:
                continue

            positions = self._adapter.get_positions(ticket=ticket)
            if not positions:
                continue

            pos = positions[0]
            trail_pts = cfg['trailing_step_pts']

            sinfo = self._adapter.get_symbol_info(pos.symbol)
            pt = sinfo.point if sinfo else 0.01
            trail_dist = trail_pts * pt

            is_buy = cfg['direction'] == 'BUY'
            last_sl = cfg.get('last_sl', 0)

            if is_buy:
                ideal_sl = pos.price_current - trail_dist
                if ideal_sl > last_sl:
                    self._modify_sl(ticket, pos.symbol, ideal_sl)
                    with self._lock:
                        self._managed[ticket]['last_sl'] = ideal_sl
            else:
                ideal_sl = pos.price_current + trail_dist
                if last_sl == 0 or ideal_sl < last_sl:
                    self._modify_sl(ticket, pos.symbol, ideal_sl)
                    with self._lock:
                        self._managed[ticket]['last_sl'] = ideal_sl

    def _audit_orphan_positions(self):
        """Audita posições órfãs (sem SL) e tenta corrigir."""
        with self._lock:
            sent = set(self._sent_tickets)

        positions = self._adapter.get_positions()
        if not positions:
            return

        for pos in positions:
            ticket = int(pos.ticket)

            # Só audita posições enviadas por nós
            if ticket not in sent:
                continue

            # Sem SL é problema
            if pos.sl == 0:
                retries = self._orphan_retries.get(ticket, 0)

                if retries >= 5:
                    # Fecha após 5 falhas
                    self._log(f"Fechando órfã {ticket} após 5 falhas", 'error')
                    self.close_position(ticket)
                    continue

                # Tenta aplicar SL de emergência
                sinfo = self._adapter.get_symbol_info(pos.symbol)
                pt = sinfo.point if sinfo else 0.01
                stops_lvl = int(sinfo.trade_stops_level) if sinfo else 50

                emergency_dist = stops_lvl * pt * 2

                is_buy = pos.type == 0
                if is_buy:
                    emergency_sl = pos.price_current - emergency_dist
                else:
                    emergency_sl = pos.price_current + emergency_dist

                if self._modify_sl(ticket, pos.symbol, emergency_sl):
                    self._log(f"SL emergência aplicado: {ticket}", 'warn')
                else:
                    self._orphan_retries[ticket] = retries + 1

    def _modify_sl(self, ticket: int, symbol: str, new_sl: float) -> bool:
        """Modifica SL de uma posição."""
        import MetaTrader5 as mt5

        positions = self._adapter.get_positions(ticket=ticket)
        if not positions:
            return False

        req = {
            "action": mt5.TRADE_ACTION_SLTP,
            "symbol": symbol,
            "position": ticket,
            "sl": round(new_sl, 5),
            "tp": positions[0].tp,
        }

        result = self._adapter.order_send(self._dict_to_request(req))
        return result and result.retcode == 10009

    def _find_position_ticket(self, symbol: str, magic: int, order_ticket: int) -> Optional[int]:
        """Encontra o ticket da posição a partir do ticket da ordem."""
        positions = self._adapter.get_positions(symbol=symbol)
        if not positions:
            return None

        # Prioriza posição com mesmo magic
        for pos in positions:
            if pos.magic == magic:
                return int(pos.ticket)

        # Fallback: retorna a mais recente
        return int(positions[-1].ticket) if positions else None

    def _get_filling_mode(self, symbol: str) -> int:
        """Detecta modo de filling suportado pelo símbolo."""
        try:
            import MetaTrader5 as mt5
            info = mt5.symbol_info(symbol)
        except Exception:
            info = None

        if info is None:
            return 1  # IOC

        modes = getattr(info, 'filling_mode', 0)
        if modes & 1:  # FOK
            return 0
        if modes & 2:  # IOC
            return 1
        return 2  # RETURN

    def _dict_to_request(self, req: dict):
        """Converte dict para OrderRequest do adapter."""
        from trading_adapter import OrderRequest as AdapterRequest
        return AdapterRequest(
            action=int(req.get('action', 0)),
            symbol=str(req.get('symbol', '')),
            volume=float(req.get('volume', 0.0)),
            type=int(req.get('type', 0)),
            price=float(req.get('price', 0.0)),
            sl=float(req.get('sl', 0.0)),
            tp=float(req.get('tp', 0.0)),
            deviation=int(req.get('deviation', 10)),
            magic=int(req.get('magic', 0)),
            comment=str(req.get('comment', '')),
            type_time=int(req.get('type_time', 0)),
            type_filling=int(req.get('type_filling', 0)),
            position=int(req.get('position', 0)),
        )

    def _log(self, msg: str, tag: str = 'info'):
        """Log interno."""
        self._logger(f"[TradingService] {msg}", tag)
