# -*- coding: utf-8 -*-
"""
Modelos de dados do MetaCluster.

Define as estruturas de dados fundamentais usadas em toda a aplicação.
Usa dataclasses para clareza e type hints para documentação.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Dict, Optional, Any
from enum import Enum, auto


class ClusterSide(Enum):
    """Direção do cluster baseada no delta."""
    BUY = auto()   # delta > 0
    SELL = auto()  # delta < 0


class OrderStatus(Enum):
    """Status de uma ordem."""
    PENDING = auto()    # Aguardando execução
    OPEN = auto()       # Aberta/em andamento
    WIN = auto()        # Fechada com lucro
    LOSS = auto()       # Fechada com prejuízo
    CANCELLED = auto()  # Cancelada


class OrderDirection(Enum):
    """Direção da ordem."""
    BUY = auto()
    SELL = auto()


@dataclass
class Level:
    """
    Nível de preço dentro de um cluster.

    Cada nível representa um preço específico (normalizado pelo price_step)
    e contém os volumes de compra (ASK) e venda (BID) naquele preço.
    """
    price: float
    ask: int = 0   # Volume de compra (agressões no ASK)
    bid: int = 0   # Volume de venda (agressões no BID)
    nask: int = 0  # Número de trades no ASK
    nbid: int = 0  # Número de trades no BID

    @property
    def total(self) -> int:
        """Volume total do nível (ASK + BID)."""
        return self.ask + self.bid

    @property
    def delta(self) -> int:
        """Delta do nível (ASK - BID)."""
        return self.ask - self.bid

    @property
    def is_buy(self) -> bool:
        """True se o nível é dominado por compras."""
        return self.ask > self.bid

    @property
    def is_sell(self) -> bool:
        """True se o nível é dominado por vendas."""
        return self.bid > self.ask

    def to_dict(self) -> Dict[str, Any]:
        """Converte para dicionário (compatibilidade)."""
        return {
            'price': self.price,
            'p': self.price,  # Alias legado
            'ask': self.ask,
            'bid': self.bid,
            'nask': self.nask,
            'nbid': self.nbid,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Level':
        """Cria Level a partir de dicionário."""
        return cls(
            price=data.get('price', data.get('p', 0.0)),
            ask=data.get('ask', 0),
            bid=data.get('bid', 0),
            nask=data.get('nask', 0),
            nbid=data.get('nbid', 0),
        )


@dataclass
class Tick:
    """
    Tick de mercado (cotação).

    Representa um ponto de dados do feed de ticks do MT5.
    """
    time_msc: int          # Timestamp em milissegundos
    bid: float             # Preço BID
    ask: float             # Preço ASK
    last: float            # Último preço negociado
    volume: int = 0        # Volume do tick
    flags: int = 0         # Flags MT5 (TICK_FLAG_BUY, TICK_FLAG_SELL, etc)

    @property
    def time(self) -> datetime:
        """Converte timestamp para datetime."""
        return datetime.fromtimestamp(self.time_msc / 1000.0)

    @property
    def spread(self) -> float:
        """Spread atual (ASK - BID)."""
        return self.ask - self.bid

    @property
    def mid(self) -> float:
        """Preço médio (ponto médio entre BID e ASK)."""
        return (self.bid + self.ask) / 2.0

    def to_dict(self) -> Dict[str, Any]:
        """Converte para dicionário."""
        return {
            'time_msc': self.time_msc,
            'bid': self.bid,
            'ask': self.ask,
            'last': self.last,
            'volume': self.volume,
            'flags': self.flags,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Tick':
        """Cria Tick a partir de dicionário."""
        return cls(
            time_msc=data.get('time_msc', 0),
            bid=data.get('bid', 0.0),
            ask=data.get('ask', 0.0),
            last=data.get('last', 0.0),
            volume=data.get('volume', 0),
            flags=data.get('flags', 0),
        )


@dataclass
class Cluster:
    """
    Cluster de volume (footprint).

    Um cluster agrupa ticks até atingir um critério de fechamento
    (ex: delta >= 1500). Contém OHLC, volumes por lado, POC e níveis.
    """
    # Identificação
    index: int = 0                    # Índice na lista de clusters

    # Timestamps
    t_open: Optional[datetime] = None   # Quando o cluster abriu
    t_close: Optional[datetime] = None  # Quando fechou

    # OHLC
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    close: float = 0.0

    # Volumes
    ask_total: int = 0    # Volume total de compras
    bid_total: int = 0    # Volume total de vendas

    # Contadores
    count: int = 0        # Número de ticks/trades

    # POC (Point of Control)
    poc: float = 0.0      # Preço do nível com maior volume

    # Níveis
    levels: List[Level] = field(default_factory=list)
    level_data: List[Dict[str, Any]] = field(default_factory=list)  # Formato legado

    # Metadados
    _step: float = 0.0    # Price step usado na criação
    _delta: int = 0       # Delta criterion usado

    @property
    def delta(self) -> int:
        """Delta do cluster (ASK - BID)."""
        return self.ask_total - self.bid_total

    @property
    def side(self) -> ClusterSide:
        """Direção do cluster baseada no delta."""
        return ClusterSide.BUY if self.delta > 0 else ClusterSide.SELL

    @property
    def is_buy(self) -> bool:
        """True se cluster de compra (delta > 0)."""
        return self.delta > 0

    @property
    def is_sell(self) -> bool:
        """True se cluster de venda (delta < 0)."""
        return self.delta < 0

    @property
    def total_volume(self) -> int:
        """Volume total (ASK + BID)."""
        return self.ask_total + self.bid_total

    @property
    def body(self) -> float:
        """Tamanho do corpo (|close - open|)."""
        return abs(self.close - self.open)

    @property
    def range(self) -> float:
        """Range do cluster (high - low)."""
        return self.high - self.low

    @property
    def num_levels(self) -> int:
        """Número de níveis no cluster."""
        return len(self.levels) if self.levels else len(self.level_data)

    def get_poc_level(self) -> Optional[Level]:
        """Retorna o nível da POC."""
        if not self.levels:
            return None
        for lv in self.levels:
            if abs(lv.price - self.poc) < 0.001:
                return lv
        return None

    def to_dict(self) -> Dict[str, Any]:
        """Converte para dicionário (compatibilidade com código legado)."""
        return {
            'index': self.index,
            't_open': self.t_open,
            't_close': self.t_close,
            'open': self.open,
            'high': self.high,
            'low': self.low,
            'close': self.close,
            'ask_total': self.ask_total,
            'bid_total': self.bid_total,
            'ask_vol': self.ask_total,  # Alias
            'bid_vol': self.bid_total,  # Alias
            'delta': self.delta,
            'count': self.count,
            'poc': self.poc,
            'level_data': self.level_data or [lv.to_dict() for lv in self.levels],
            '_step': self._step,
            '_delta': self._delta,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Cluster':
        """Cria Cluster a partir de dicionário."""
        levels = []
        level_data = data.get('level_data', [])

        # Converte level_data para objetos Level
        for ld in level_data:
            levels.append(Level.from_dict(ld))

        return cls(
            index=data.get('index', 0),
            t_open=data.get('t_open'),
            t_close=data.get('t_close'),
            open=data.get('open', 0.0),
            high=data.get('high', 0.0),
            low=data.get('low', 0.0),
            close=data.get('close', 0.0),
            ask_total=data.get('ask_total', data.get('ask_vol', 0)),
            bid_total=data.get('bid_total', data.get('bid_vol', 0)),
            count=data.get('count', 0),
            poc=data.get('poc', 0.0),
            levels=levels,
            level_data=level_data,
            _step=data.get('_step', 0.0),
            _delta=data.get('_delta', 0),
        )


@dataclass
class Order:
    """
    Ordem de trading (virtual ou real).

    Representa uma ordem aberta pelo simulador ou enviada ao MT5.
    """
    # Identificação
    id: str = ''                      # ID único
    log_id: Optional[str] = None      # ID no entry_log
    real_ticket: Optional[int] = None  # Ticket MT5 (se real)

    # Estratégia
    strategy_name: str = ''
    strategy_index: int = 0

    # Parâmetros da ordem
    direction: OrderDirection = OrderDirection.BUY
    entry_price: float = 0.0
    tp_price: float = 0.0
    sl_price: float = 0.0
    lot_size: float = 0.01

    # Status
    status: OrderStatus = OrderStatus.PENDING
    is_real: bool = False             # True se ordem real (MT5)

    # Timestamps
    opened_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None

    # Resultado
    closed_price: Optional[float] = None
    profit: Optional[float] = None

    # Contexto
    cluster_idx: int = 0              # Índice do cluster quando abriu
    day_id: Optional[int] = None      # ID do cluster no dia

    # Configurações de gerenciamento
    breakeven_pts: int = 0            # Pontos para BE
    trailing_step_pts: int = 0        # Passos do trailing

    @property
    def is_buy(self) -> bool:
        """True se ordem de compra."""
        return self.direction == OrderDirection.BUY

    @property
    def is_sell(self) -> bool:
        """True se ordem de venda."""
        return self.direction == OrderDirection.SELL

    @property
    def is_open(self) -> bool:
        """True se ordem está aberta."""
        return self.status == OrderStatus.OPEN

    @property
    def is_closed(self) -> bool:
        """True se ordem está fechada (WIN ou LOSS)."""
        return self.status in (OrderStatus.WIN, OrderStatus.LOSS)

    @property
    def is_win(self) -> bool:
        """True se ordem fechou com lucro."""
        return self.status == OrderStatus.WIN

    @property
    def is_loss(self) -> bool:
        """True se ordem fechou com prejuízo."""
        return self.status == OrderStatus.LOSS

    def check_hit(self, high: float, low: float) -> Optional[OrderStatus]:
        """
        Verifica se TP ou SL foi atingido.

        Args:
            high: Preço máximo a verificar
            low: Preço mínimo a verificar

        Returns:
            OrderStatus.WIN se TP hit, OrderStatus.LOSS se SL hit, None se nenhum
        """
        if self.is_buy:
            if high >= self.tp_price:
                return OrderStatus.WIN
            if low <= self.sl_price:
                return OrderStatus.LOSS
        else:  # SELL
            if low <= self.tp_price:
                return OrderStatus.WIN
            if high >= self.sl_price:
                return OrderStatus.LOSS
        return None

    def to_dict(self) -> Dict[str, Any]:
        """Converte para dicionário."""
        return {
            'id': self.id,
            'log_id': self.log_id,
            'real_ticket': self.real_ticket,
            'strategy': self.strategy_name,
            'strategy_idx': self.strategy_index,
            'direction': 'BUY' if self.is_buy else 'SELL',
            'entry': self.entry_price,
            'tp': self.tp_price,
            'sl': self.sl_price,
            'lot': self.lot_size,
            'status': self.status.name,
            'is_real': self.is_real,
            'opened_at': self.opened_at.isoformat() if self.opened_at else None,
            'closed_at': self.closed_at.isoformat() if self.closed_at else None,
            'closed_price': self.closed_price,
            'profit': self.profit,
            'cluster_idx': self.cluster_idx,
            'day_id': self.day_id,
            'breakeven_pts': self.breakeven_pts,
            'trailing_step_pts': self.trailing_step_pts,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Order':
        """Cria Order a partir de dicionário."""
        direction = OrderDirection.BUY if data.get('direction', 'BUY') == 'BUY' else OrderDirection.SELL

        status_str = data.get('status', 'PENDING')
        status = OrderStatus[status_str] if status_str in OrderStatus.__members__ else OrderStatus.PENDING

        opened_at = None
        if data.get('opened_at'):
            if isinstance(data['opened_at'], str):
                opened_at = datetime.fromisoformat(data['opened_at'])
            else:
                opened_at = data['opened_at']

        closed_at = None
        if data.get('closed_at'):
            if isinstance(data['closed_at'], str):
                closed_at = datetime.fromisoformat(data['closed_at'])
            else:
                closed_at = data['closed_at']

        return cls(
            id=data.get('id', ''),
            log_id=data.get('log_id'),
            real_ticket=data.get('real_ticket'),
            strategy_name=data.get('strategy', ''),
            strategy_index=data.get('strategy_idx', 0),
            direction=direction,
            entry_price=data.get('entry', 0.0),
            tp_price=data.get('tp', 0.0),
            sl_price=data.get('sl', 0.0),
            lot_size=data.get('lot', 0.01),
            status=status,
            is_real=data.get('is_real', False),
            opened_at=opened_at,
            closed_at=closed_at,
            closed_price=data.get('closed_price'),
            profit=data.get('profit'),
            cluster_idx=data.get('cluster_idx', 0),
            day_id=data.get('day_id'),
            breakeven_pts=data.get('breakeven_pts', 0),
            trailing_step_pts=data.get('trailing_step_pts', 0),
        )


# =========================================================================
# Análises (para uso futuro com ClusterAnalyzer)
# =========================================================================

@dataclass
class ExcessAusence:
    """Registro de Excesso ou Ausência de Compra/Venda."""
    cluster_idx: int
    type: str  # 'EC', 'AC', 'EV', 'AV'
    pct: float  # Porcentagem de diferença


@dataclass
class Progression:
    """Registro de Progressão ou Regressão."""
    cluster_idx: int
    type: str  # 'PC', 'RC', 'PV', 'RV'


@dataclass
class POCCrossing:
    """Registro de cruzamento de POC."""
    cluster_idx: int
    direction: str  # 'UP', 'DOWN'
    poc_price: float


@dataclass
class Swing:
    """Registro de swing (pivot)."""
    cluster_idx: int
    price: float
    type: str  # 'HIGH', 'LOW'
    is_active: bool = True


@dataclass
class ExcessTopBottom:
    """Registro de EX.SAI Topo/Fundo."""
    cluster_idx: int  # Índice do cluster de confirmação
    type: str  # 'TOPO', 'FUNDO'
    peak_idx: int  # Índice do pico/vale
    peak_price: float  # Preço do pico/vale
