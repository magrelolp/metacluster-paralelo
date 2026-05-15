"""Implementacao MT5 do TradingAdapter.

Wrap fino sobre o package `MetaTrader5`. Converte named tuples do MT5
em dataclasses do `trading_adapter` (independentes da plataforma).

Esta classe NAO contem logica de negocio — soh traducao MT5 → interface.
Logica de aplicacao (estrategias, BE, trailing) fica em Engine_master.py
e order_executor.py, que conversam com a interface TradingAdapter.

Pra trocar pra outra plataforma (ex: NinjaTrader), basta:
1. Mudar `platform='NT'` no config
2. Engine_master/order_executor continuam usando os mesmos metodos
   da interface — sem mudanca de codigo de aplicacao.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional, Tuple

import MetaTrader5 as mt5

from trading_adapter import (
    TRADE_RETCODE_DONE,
    TRADE_RETCODE_DONE_PARTIAL,
    TRADE_RETCODE_PLACED,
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


class MT5Adapter(TradingAdapter):
    """Wrap do MetaTrader5. Mantem comportamento atual do MetaCluster."""

    @property
    def platform_name(self) -> str:
        return 'MT5'

    # ----- Lifecycle -----

    def initialize(self, **kwargs) -> bool:
        """kwargs: path (str opcional). Sem path, MT5 auto-detect."""
        path = kwargs.get('path')
        if path:
            return bool(mt5.initialize(path=path))
        return bool(mt5.initialize())

    def shutdown(self) -> None:
        try:
            mt5.shutdown()
        except Exception:
            pass

    def last_error(self) -> Tuple[int, str]:
        try:
            err = mt5.last_error()
            if isinstance(err, tuple) and len(err) >= 2:
                return int(err[0]), str(err[1])
            if err:
                # Truthy mas nao-tuple: ha erro mas sem codigo claro
                return -1, str(err)
            return 0, ''
        except Exception:
            return -1, 'last_error nao disponivel'

    def is_connected(self) -> bool:
        try:
            ti = mt5.terminal_info()
            return ti is not None and bool(getattr(ti, 'connected', False))
        except Exception:
            return False

    # ----- Symbol / Market data -----

    def symbol_select(self, symbol: str, enable: bool = True) -> bool:
        try:
            return bool(mt5.symbol_select(symbol, enable))
        except Exception:
            return False

    def get_symbol_info(self, symbol: str) -> Optional[SymbolInfo]:
        info = mt5.symbol_info(symbol)
        if info is None:
            return None
        return SymbolInfo(
            symbol=symbol,
            digits=int(getattr(info, 'digits', 0) or 0),
            point=float(getattr(info, 'point', 0.0) or 0.0),
            tick_size=float(getattr(info, 'trade_tick_size',
                                     getattr(info, 'point', 0.0)) or 0.0),
            tick_value=float(getattr(info, 'trade_tick_value', 0.0) or 0.0),
            volume_min=float(getattr(info, 'volume_min', 0.01) or 0.01),
            volume_max=float(getattr(info, 'volume_max', 100.0) or 100.0),
            volume_step=float(getattr(info, 'volume_step', 0.01) or 0.01),
            trade_stops_level=int(getattr(info, 'trade_stops_level', 0) or 0),
            trade_contract_size=float(
                getattr(info, 'trade_contract_size', 1.0) or 1.0),
            bid=float(getattr(info, 'bid', 0.0) or 0.0),
            ask=float(getattr(info, 'ask', 0.0) or 0.0),
        )

    def get_tick(self, symbol: str) -> Optional[Tick]:
        t = mt5.symbol_info_tick(symbol)
        if t is None:
            return None
        return Tick(
            time_msc=int(getattr(t, 'time_msc', 0) or 0),
            bid=float(getattr(t, 'bid', 0.0) or 0.0),
            ask=float(getattr(t, 'ask', 0.0) or 0.0),
            last=float(getattr(t, 'last', 0.0) or 0.0),
            volume=float(getattr(t, 'volume_real',
                                  getattr(t, 'volume', 0.0)) or 0.0),
            flags=int(getattr(t, 'flags', 0) or 0),
        )

    def copy_ticks_from(self, symbol: str, from_dt: datetime,
                         count: int,
                         flag: int = TickCopyFlag.ALL):
        """Retorna numpy structured array nativo do MT5 (sem conversao
        pra dataclass). ClusterEngine.feed() acessa por field name
        (`ticks['last']`, `ticks['volume']`, etc) — converter pra
        List[Tick] custaria ~10x mais por milhao de ticks."""
        mt5_flag = self._copy_flag_to_mt5(flag)
        return mt5.copy_ticks_from(symbol, from_dt, count, mt5_flag)

    def copy_ticks_range(self, symbol: str, from_dt: datetime,
                          to_dt: datetime,
                          flag: int = TickCopyFlag.ALL):
        """Retorna numpy structured array nativo. Ver `copy_ticks_from`."""
        mt5_flag = self._copy_flag_to_mt5(flag)
        return mt5.copy_ticks_range(symbol, from_dt, to_dt, mt5_flag)

    def copy_rates_from(self, symbol: str, timeframe: int,
                         from_dt: datetime, count: int) -> List[Bar]:
        """Historico OHLC. timeframe usa valores do enum Timeframe
        (que batem com mt5.TIMEFRAME_*)."""
        arr = mt5.copy_rates_from(symbol, int(timeframe), from_dt, count)
        if arr is None or len(arr) == 0:
            return []
        out = []
        for r in arr:
            # r e numpy record com fields: time, open, high, low, close,
            # tick_volume, spread, real_volume
            try:
                out.append(Bar(
                    time=datetime.fromtimestamp(int(r['time'])),
                    open=float(r['open']),
                    high=float(r['high']),
                    low=float(r['low']),
                    close=float(r['close']),
                    tick_volume=int(r['tick_volume']),
                    real_volume=int(r['real_volume'])
                                  if 'real_volume' in r.dtype.names else 0,
                    spread=int(r['spread'])
                            if 'spread' in r.dtype.names else 0,
                ))
            except (KeyError, ValueError, TypeError):
                continue
        return out

    # ----- Account / Terminal -----

    def get_account_info(self) -> Optional[AccountInfo]:
        a = mt5.account_info()
        if a is None:
            return None
        return AccountInfo(
            login=int(getattr(a, 'login', 0) or 0),
            server=str(getattr(a, 'server', '') or ''),
            balance=float(getattr(a, 'balance', 0.0) or 0.0),
            equity=float(getattr(a, 'equity', 0.0) or 0.0),
            profit=float(getattr(a, 'profit', 0.0) or 0.0),
            margin=float(getattr(a, 'margin', 0.0) or 0.0),
            margin_free=float(getattr(a, 'margin_free', 0.0) or 0.0),
            margin_level=float(getattr(a, 'margin_level', 0.0) or 0.0),
            currency=str(getattr(a, 'currency', 'USD') or 'USD'),
            leverage=int(getattr(a, 'leverage', 100) or 100),
            trade_allowed=bool(getattr(a, 'trade_allowed', True)),
            name=str(getattr(a, 'name', '') or ''),
        )

    def get_terminal_info(self) -> Optional[TerminalInfo]:
        t = mt5.terminal_info()
        if t is None:
            return None
        return TerminalInfo(
            connected=bool(getattr(t, 'connected', False)),
            trade_allowed=bool(getattr(t, 'trade_allowed', False)),
            name=str(getattr(t, 'name', '') or ''),
            company=str(getattr(t, 'company', '') or ''),
            path=str(getattr(t, 'path', '') or ''),
        )

    def get_history_deals(self, date_from: datetime,
                           date_to: datetime,
                           position: Optional[int] = None
                           ) -> List[Deal]:
        if position is not None:
            arr = mt5.history_deals_get(position=position)
        else:
            arr = mt5.history_deals_get(date_from, date_to)
        if arr is None:
            return []
        out = []
        for d in arr:
            out.append(Deal(
                ticket=int(getattr(d, 'ticket', 0) or 0),
                order=int(getattr(d, 'order', 0) or 0),
                position_id=int(getattr(d, 'position_id', 0) or 0),
                symbol=str(getattr(d, 'symbol', '') or ''),
                type=int(getattr(d, 'type', 0) or 0),
                entry=int(getattr(d, 'entry', 0) or 0),
                volume=float(getattr(d, 'volume', 0.0) or 0.0),
                price=float(getattr(d, 'price', 0.0) or 0.0),
                profit=float(getattr(d, 'profit', 0.0) or 0.0),
                swap=float(getattr(d, 'swap', 0.0) or 0.0),
                commission=float(getattr(d, 'commission', 0.0) or 0.0),
                time_msc=int(getattr(d, 'time_msc', 0) or 0),
                magic=int(getattr(d, 'magic', 0) or 0),
                comment=str(getattr(d, 'comment', '') or ''),
            ))
        return out

    # ----- Trading -----

    def order_send(self, request: OrderRequest) -> OrderResult:
        # Constroi dict que mt5.order_send espera. Nomes batem porque
        # OrderRequest foi modelado em cima do request do MT5.
        req = {
            'action': int(request.action),
            'symbol': request.symbol,
            'volume': float(request.volume),
            'type': int(request.type),
            'price': float(request.price),
            'sl': float(request.sl),
            'tp': float(request.tp),
            'deviation': int(request.deviation),
            'magic': int(request.magic),
            'comment': str(request.comment),
            'type_time': int(request.type_time),
            'type_filling': int(request.type_filling),
        }
        if request.position:
            req['position'] = int(request.position)
        if request.order:
            req['order'] = int(request.order)
        # Remove 'price'/'sl'/'tp' = 0 quando irrelevantes — MT5 aceita
        # zero em market orders mas alguns brokers reclamam. Deixa o
        # caller decidir.
        try:
            res = mt5.order_send(req)
        except Exception as e:
            return OrderResult(
                ok=False, retcode=-1,
                comment=f'exception: {e}')
        if res is None:
            err = self.last_error()
            return OrderResult(
                ok=False, retcode=-1,
                comment=f'order_send=None last_error={err}')
        retcode = int(getattr(res, 'retcode', 0) or 0)
        # MT5 retcodes considerados "ok":
        #   DONE (10009): executou completo
        #   PLACED (10008): pending colocado
        #   DONE_PARTIAL (10010): executou parcialmente
        ok = retcode in (TRADE_RETCODE_DONE,
                         TRADE_RETCODE_PLACED,
                         TRADE_RETCODE_DONE_PARTIAL)
        # MT5 OrderSendResult expoe `order` (ticket da ordem) e em
        # market fills tambem expoe a posicao via `order` (o ticket
        # da ordem vira o ticket da posicao quando a ordem fecha em
        # posicao nova). Usamos getattr defensivo pra capturar caso
        # algum broker exponha `position` separadamente.
        order_ticket = int(getattr(res, 'order', 0) or 0)
        position_ticket = int(
            getattr(res, 'position', order_ticket) or order_ticket)
        return OrderResult(
            ok=ok,
            retcode=retcode,
            deal=int(getattr(res, 'deal', 0) or 0),
            order=order_ticket,
            position=position_ticket,
            volume=float(getattr(res, 'volume', 0.0) or 0.0),
            price=float(getattr(res, 'price', 0.0) or 0.0),
            comment=str(getattr(res, 'comment', '') or ''),
            request_id=int(getattr(res, 'request_id', 0) or 0),
        )

    def get_positions(self, symbol: Optional[str] = None,
                       ticket: Optional[int] = None
                       ) -> List[Position]:
        if ticket is not None:
            arr = mt5.positions_get(ticket=ticket)
        elif symbol is not None:
            arr = mt5.positions_get(symbol=symbol)
        else:
            arr = mt5.positions_get()
        if arr is None:
            return []
        return [self._position_from_record(p) for p in arr]

    def get_orders(self, symbol: Optional[str] = None,
                    ticket: Optional[int] = None
                    ) -> List[Order]:
        if ticket is not None:
            arr = mt5.orders_get(ticket=ticket)
        elif symbol is not None:
            arr = mt5.orders_get(symbol=symbol)
        else:
            arr = mt5.orders_get()
        if arr is None:
            return []
        out = []
        for o in arr:
            out.append(Order(
                ticket=int(getattr(o, 'ticket', 0) or 0),
                symbol=str(getattr(o, 'symbol', '') or ''),
                type=int(getattr(o, 'type', 0) or 0),
                volume_initial=float(
                    getattr(o, 'volume_initial', 0.0) or 0.0),
                volume_current=float(
                    getattr(o, 'volume_current', 0.0) or 0.0),
                price_open=float(getattr(o, 'price_open', 0.0) or 0.0),
                sl=float(getattr(o, 'sl', 0.0) or 0.0),
                tp=float(getattr(o, 'tp', 0.0) or 0.0),
                state=int(getattr(o, 'state', 0) or 0),
                time_setup_msc=int(getattr(o, 'time_setup_msc', 0) or 0),
                magic=int(getattr(o, 'magic', 0) or 0),
                comment=str(getattr(o, 'comment', '') or ''),
            ))
        return out

    # ============================================================
    # Helpers privados
    # ============================================================

    @staticmethod
    def _copy_flag_to_mt5(flag: int) -> int:
        """Traduz TickCopyFlag pra constante MT5 nativa."""
        if flag == TickCopyFlag.INFO:
            return mt5.COPY_TICKS_INFO
        if flag == TickCopyFlag.TRADE:
            return mt5.COPY_TICKS_TRADE
        # ALL eh -1 em ambos
        return mt5.COPY_TICKS_ALL

    @staticmethod
    def _tick_from_record(r) -> Tick:
        """Converte numpy record do mt5.copy_ticks_* em dataclass Tick.
        copy_ticks_* retorna numpy.recarray — acesso por nome de campo."""
        return Tick(
            time_msc=int(r['time_msc']),
            bid=float(r['bid']),
            ask=float(r['ask']),
            last=float(r['last']),
            volume=float(r['volume_real']
                          if 'volume_real' in r.dtype.names
                          else r['volume']),
            flags=int(r['flags']),
        )

    @staticmethod
    def _position_from_record(p) -> Position:
        return Position(
            ticket=int(getattr(p, 'ticket', 0) or 0),
            symbol=str(getattr(p, 'symbol', '') or ''),
            type=int(getattr(p, 'type', 0) or 0),
            volume=float(getattr(p, 'volume', 0.0) or 0.0),
            price_open=float(getattr(p, 'price_open', 0.0) or 0.0),
            sl=float(getattr(p, 'sl', 0.0) or 0.0),
            tp=float(getattr(p, 'tp', 0.0) or 0.0),
            profit=float(getattr(p, 'profit', 0.0) or 0.0),
            swap=float(getattr(p, 'swap', 0.0) or 0.0),
            commission=float(getattr(p, 'commission', 0.0) or 0.0),
            time_msc=int(getattr(p, 'time_msc', 0) or 0),
            magic=int(getattr(p, 'magic', 0) or 0),
            comment=str(getattr(p, 'comment', '') or ''),
            price_current=float(getattr(p, 'price_current', 0.0) or 0.0),
        )
