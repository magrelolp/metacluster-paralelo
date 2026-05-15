"""Camada de abstracao sobre plataformas de trading.

Interface comum que isola o MetaCluster da plataforma especifica (MT5,
NinjaTrader, etc). O codigo do app fala SEMPRE com `TradingAdapter`,
nunca com `mt5.*` direto.

Implementacoes:
- `MT5Adapter` em `mt5_adapter.py`: wrap do package `MetaTrader5`
- `NTAdapter` em `nt_adapter.py` (futuro): cliente WebSocket pro AddOn
  C# do NinjaTrader 8

Boot do MetaCluster:
```python
from trading_adapter import get_adapter
adapter = get_adapter(platform='MT5')  # ou 'NT'
adapter.initialize(path=...)
tick = adapter.get_tick('XAUUSDm')
```

Princípios:
- Dataclasses imutaveis pra valores (Tick, Position, etc) — independentes
  da plataforma.
- Constantes/enums normalizados (OrderAction, OrderType, OrderFilling).
- Nao expor objetos nativos da plataforma (`mt5.symbol_info()` retorna
  named tuple proprio do MT5 — convertemos pra dataclass nossa).
- Falhas retornam None ou OrderResult com `ok=False`, nunca raise direto
  (consistente com como o codigo atual lida com erros do MT5).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum
from typing import Any, List, Optional, Tuple


# ============================================================
# Enums normalizados (mesmos valores do MT5 pra compatibilidade
# transparente — codigo legado que ainda passa mt5.ORDER_TYPE_BUY
# continua funcionando porque os valores numericos batem).
# ============================================================

class OrderAction(IntEnum):
    """Mapeia mt5.TRADE_ACTION_*. Valores identicos pra compat."""
    DEAL = 1     # mt5.TRADE_ACTION_DEAL
    PENDING = 5  # mt5.TRADE_ACTION_PENDING
    SLTP = 6     # mt5.TRADE_ACTION_SLTP
    MODIFY = 7   # mt5.TRADE_ACTION_MODIFY
    REMOVE = 8   # mt5.TRADE_ACTION_REMOVE
    CLOSE_BY = 10  # mt5.TRADE_ACTION_CLOSE_BY


class OrderType(IntEnum):
    """Mapeia mt5.ORDER_TYPE_*."""
    BUY = 0
    SELL = 1
    BUY_LIMIT = 2
    SELL_LIMIT = 3
    BUY_STOP = 4
    SELL_STOP = 5
    BUY_STOP_LIMIT = 6
    SELL_STOP_LIMIT = 7


class OrderTime(IntEnum):
    GTC = 0   # mt5.ORDER_TIME_GTC
    DAY = 1
    SPECIFIED = 2
    SPECIFIED_DAY = 3


class OrderFilling(IntEnum):
    FOK = 0
    IOC = 1
    RETURN = 2
    BOC = 3   # book-or-cancel


class TickFlag(IntEnum):
    """Mapeia mt5.TICK_FLAG_*. Bit flags compostas via OR."""
    BID = 2     # COPY_TICKS_INFO: bid mudou
    ASK = 4     # ask mudou
    LAST = 8    # last/trade
    VOLUME = 16
    BUY = 32    # agressor compra
    SELL = 64   # agressor venda


class TickCopyFlag(IntEnum):
    """mt5.COPY_TICKS_*."""
    INFO = 1     # so bid/ask
    TRADE = 2    # so trades
    ALL = -1     # tudo


class Timeframe(IntEnum):
    """mt5.TIMEFRAME_*. Valores em minutos pros < D, codigos especiais
    pros >= D1. Espelha valores do MT5 SDK."""
    M1 = 1
    M2 = 2
    M3 = 3
    M5 = 5
    M10 = 10
    M15 = 15
    M30 = 30
    H1 = 16385   # mt5.TIMEFRAME_H1
    H4 = 16388
    D1 = 16408
    W1 = 32769
    MN1 = 49153


# Retcodes principais do MT5 (mt5.TRADE_RETCODE_*)
TRADE_RETCODE_DONE = 10009
TRADE_RETCODE_DONE_PARTIAL = 10010  # fill parcial — caller decide se ok
TRADE_RETCODE_PLACED = 10008
TRADE_RETCODE_REQUOTE = 10004
TRADE_RETCODE_TRADE_DISABLED = 10017
TRADE_RETCODE_MARKET_CLOSED = 10018
TRADE_RETCODE_NO_MONEY = 10019
TRADE_RETCODE_PRICE_CHANGED = 10020
TRADE_RETCODE_PRICE_OFF = 10021
TRADE_RETCODE_INVALID_STOPS = 10016
TRADE_RETCODE_INVALID_VOLUME = 10014
TRADE_RETCODE_INVALID_FILL = 10030


# ============================================================
# Dataclasses (snapshots imutaveis)
# ============================================================

@dataclass(frozen=True)
class Tick:
    """Tick unico. time_msc em milissegundos UTC (chave de dedup)."""
    time_msc: int
    bid: float
    ask: float
    last: float = 0.0
    volume: float = 0.0
    flags: int = 0

    @property
    def time(self) -> datetime:
        return datetime.fromtimestamp(self.time_msc / 1000.0)


@dataclass(frozen=True)
class Bar:
    """Barra OHLC pra timeframes (M1, H1, D1, etc). Usada por
    delta_ideal.py pra calcular ATR."""
    time: datetime
    open: float
    high: float
    low: float
    close: float
    tick_volume: int = 0
    real_volume: int = 0
    spread: int = 0


@dataclass(frozen=True)
class SymbolInfo:
    """Metadados do simbolo. trade_stops_level em points."""
    symbol: str
    digits: int
    point: float           # tamanho do ponto (0.001 pra XAUUSD)
    tick_size: float       # menor variacao (geralmente == point)
    tick_value: float = 0.0
    volume_min: float = 0.01
    volume_max: float = 100.0
    volume_step: float = 0.01
    trade_stops_level: int = 0  # distancia minima SL/TP em points
    trade_contract_size: float = 1.0
    bid: float = 0.0       # ultimo bid cacheado
    ask: float = 0.0


@dataclass(frozen=True)
class AccountInfo:
    """Snapshot da conta. balance + profit nao realizado = equity."""
    login: int
    server: str
    balance: float
    equity: float
    profit: float          # P/L flutuante (posicoes abertas)
    margin: float = 0.0
    margin_free: float = 0.0
    margin_level: float = 0.0
    currency: str = 'USD'
    leverage: int = 100
    trade_allowed: bool = True
    name: str = ''         # nome do titular


@dataclass(frozen=True)
class TerminalInfo:
    """Estado do terminal/plataforma."""
    connected: bool
    trade_allowed: bool
    name: str = ''
    company: str = ''
    path: str = ''


@dataclass(frozen=True)
class Position:
    """Posicao aberta. type = OrderType.BUY ou SELL."""
    ticket: int
    symbol: str
    type: int           # OrderType (BUY=0, SELL=1)
    volume: float
    price_open: float
    sl: float
    tp: float
    profit: float
    swap: float = 0.0
    commission: float = 0.0
    time_msc: int = 0   # abertura
    magic: int = 0
    comment: str = ''
    price_current: float = 0.0


@dataclass(frozen=True)
class Order:
    """Ordem pendente (limit/stop) ainda nao executada."""
    ticket: int
    symbol: str
    type: int           # OrderType.BUY_LIMIT etc
    volume_initial: float
    volume_current: float
    price_open: float
    sl: float
    tp: float
    state: int = 0      # 0=placed, etc
    time_setup_msc: int = 0
    magic: int = 0
    comment: str = ''


@dataclass(frozen=True)
class Deal:
    """Trade fechado no historico."""
    ticket: int
    order: int           # ticket da ordem que originou
    position_id: int
    symbol: str
    type: int            # 0=buy, 1=sell
    entry: int           # 0=in, 1=out, 2=inout
    volume: float
    price: float
    profit: float
    swap: float = 0.0
    commission: float = 0.0
    time_msc: int = 0
    magic: int = 0
    comment: str = ''


@dataclass
class OrderRequest:
    """Pedido de ordem (mut: caller pode preencher por etapas)."""
    action: int           # OrderAction
    symbol: str
    volume: float
    type: int             # OrderType
    price: float = 0.0    # 0 = market pra DEAL
    sl: float = 0.0
    tp: float = 0.0
    deviation: int = 20   # slippage maximo em points
    magic: int = 0
    comment: str = ''
    type_time: int = OrderTime.GTC
    type_filling: int = OrderFilling.IOC
    # Modify-specific
    position: int = 0     # ticket da posicao (SLTP/CLOSE_BY)
    order: int = 0        # ticket da ordem pendente (MODIFY/REMOVE)


@dataclass(frozen=True)
class OrderResult:
    """Resposta do envio. ok=True se retcode == DONE."""
    ok: bool
    retcode: int
    deal: int = 0            # ticket do deal gerado
    order: int = 0           # ticket da ordem (pra pendentes)
    position: int = 0        # ticket da posicao (apos fill de market)
    volume: float = 0.0
    price: float = 0.0
    comment: str = ''
    request_id: int = 0


# ============================================================
# Interface abstrata
# ============================================================

class TradingAdapter(ABC):
    """Contrato unico que toda plataforma deve implementar.

    Implementacoes vivem em arquivos separados:
    - MT5Adapter -> mt5_adapter.py
    - NTAdapter  -> nt_adapter.py (futuro)
    """

    # ----- Identificacao -----

    @property
    @abstractmethod
    def platform_name(self) -> str:
        """'MT5' ou 'NT'."""

    # ----- Lifecycle -----

    @abstractmethod
    def initialize(self, **kwargs) -> bool:
        """Conecta na plataforma. kwargs: path (MT5), host/port (NT), etc.
        Retorna True se conectou."""

    @abstractmethod
    def shutdown(self) -> None:
        """Desconecta. Idempotente."""

    @abstractmethod
    def last_error(self) -> Tuple[int, str]:
        """Ultimo erro. (code, msg). (0, '') se sem erro."""

    @abstractmethod
    def is_connected(self) -> bool:
        """True se conectado e healthy."""

    # ----- Symbol / Market data -----

    @abstractmethod
    def symbol_select(self, symbol: str, enable: bool = True) -> bool:
        """Habilita o simbolo no terminal (MT5) ou subscribe no feed (NT)."""

    @abstractmethod
    def get_symbol_info(self, symbol: str) -> Optional[SymbolInfo]:
        """Metadados do simbolo. None se nao existe."""

    @abstractmethod
    def get_tick(self, symbol: str) -> Optional[Tick]:
        """Ultimo tick (bid/ask snapshot atual)."""

    @abstractmethod
    def copy_ticks_from(self, symbol: str, from_dt: datetime,
                         count: int,
                         flag: int = TickCopyFlag.ALL):
        """Historico de ticks a partir de from_dt, limitado a count.

        Retorna **numpy structured array** (igual ao MT5 native) com
        dtype fields: time, bid, ask, last, volume, time_msc, flags,
        volume_real. Vazio (None ou array.size==0) se sem dados.

        Decisao de design: retornamos numpy nativo do MT5 em vez de
        List[Tick] (dataclass) por performance — ClusterEngine.feed()
        processa milhares de ticks/seg via numpy vectorized e
        converter pra dataclass + voltar pra array seria 10× mais
        lento. Implementacoes nao-MT5 (ex: NTAdapter) constroem o
        structured array equivalente."""

    @abstractmethod
    def copy_ticks_range(self, symbol: str, from_dt: datetime,
                          to_dt: datetime,
                          flag: int = TickCopyFlag.ALL):
        """Historico de ticks num intervalo. Retorna numpy structured
        array (mesma forma de copy_ticks_from). Caller pode precisar
        chunks pra intervalos grandes."""

    @abstractmethod
    def copy_rates_from(self, symbol: str, timeframe: int,
                         from_dt: datetime, count: int) -> List[Bar]:
        """Historico de barras OHLC (M1, H1, D1, etc) terminando em
        from_dt, limitado a count barras. Usado pra ATR/volatilidade."""

    # ----- Account / Terminal -----

    @abstractmethod
    def get_account_info(self) -> Optional[AccountInfo]:
        """Snapshot da conta. None se nao conectado."""

    @abstractmethod
    def get_terminal_info(self) -> Optional[TerminalInfo]:
        """Estado do terminal/AddOn."""

    @abstractmethod
    def get_history_deals(self, date_from: datetime,
                          date_to: datetime,
                          position: Optional[int] = None
                          ) -> List[Deal]:
        """Deals fechados no periodo. position=ticket filtra apenas
        deals daquela posicao especifica."""

    # ----- Trading -----

    @abstractmethod
    def order_send(self, request: OrderRequest) -> OrderResult:
        """Envia ordem (market/pending/sltp/close/modify).
        Sempre retorna OrderResult — ok=False em caso de falha."""

    @abstractmethod
    def get_positions(self, symbol: Optional[str] = None,
                      ticket: Optional[int] = None
                      ) -> List[Position]:
        """Posicoes abertas. Vazio se nada/erro."""

    @abstractmethod
    def get_orders(self, symbol: Optional[str] = None,
                   ticket: Optional[int] = None
                   ) -> List[Order]:
        """Ordens pendentes (limit/stop). Nao inclui posicoes ja
        executadas (use get_positions)."""


# ============================================================
# Factory
# ============================================================

def get_adapter(platform: str = 'MT5') -> TradingAdapter:
    """Instancia o adapter pra plataforma escolhida.

    platform: 'MT5' ou 'NT'.
    Raise ValueError se desconhecido.
    Raise NotImplementedError se 'NT' (ainda em desenvolvimento — Fase 3).
    """
    p = (platform or 'MT5').upper()
    if p == 'MT5':
        from mt5_adapter import MT5Adapter
        return MT5Adapter()
    if p == 'NT':
        try:
            from nt_adapter import NTAdapter  # noqa: F401
        except ImportError as e:
            raise NotImplementedError(
                "NTAdapter ainda nao implementado (Fase 3 do plano de "
                "integracao NinjaTrader). Por enquanto use 'MT5'.") from e
        return NTAdapter()
    raise ValueError(f"Plataforma desconhecida: {platform!r}. "
                     f"Use 'MT5' ou 'NT'.")
