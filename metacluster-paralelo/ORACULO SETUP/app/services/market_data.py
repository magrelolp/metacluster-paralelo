# -*- coding: utf-8 -*-
"""
Serviço de Dados de Mercado.

Responsável por buscar e gerenciar dados do MT5:
- Ticks históricos e real-time
- Informações de símbolos
- Barras/candles para ATR
"""

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional, List, Callable, Dict, Any

from ..core.models import Tick


@dataclass
class SymbolInfo:
    """Informações de um símbolo."""
    name: str
    point: float
    tick_size: float
    trade_stops_level: int
    digits: int
    spread: int
    bid: float
    ask: float
    volume_min: float
    volume_max: float
    volume_step: float


@dataclass
class TickData:
    """Container para dados de tick."""
    time_msc: int
    bid: float
    ask: float
    last: float
    volume: int
    flags: int


class MarketDataService:
    """
    Serviço de dados de mercado.

    Responsabilidades:
    - Fetch de ticks históricos do MT5
    - Streaming de ticks real-time
    - Cache de informações de símbolos
    - Cálculo de ATR para auto-ajuste
    """

    def __init__(self, logger: Optional[Callable] = None):
        """
        Inicializa o serviço de dados.

        Args:
            logger: Função de log (msg, tag) -> None
        """
        self._logger = logger or (lambda msg, tag='info': None)

        # Cache
        self._symbol_cache: Dict[str, SymbolInfo] = {}
        self._symbol_cache_time: Dict[str, float] = {}
        self._tick_cache: Dict[str, TickData] = {}

        # Estado MT5
        self._mt5_initialized = False
        self._lock = threading.Lock()

    def initialize(self) -> bool:
        """Inicializa conexão com MT5."""
        try:
            import MetaTrader5 as mt5
            if not mt5.initialize():
                self._log("Falha ao inicializar MT5", 'error')
                return False
            self._mt5_initialized = True
            self._log("MT5 inicializado", 'info')
            return True
        except Exception as e:
            self._log(f"Erro ao inicializar MT5: {e}", 'error')
            return False

    def shutdown(self):
        """Encerra conexão com MT5."""
        if self._mt5_initialized:
            try:
                import MetaTrader5 as mt5
                mt5.shutdown()
                self._mt5_initialized = False
                self._log("MT5 encerrado", 'info')
            except Exception:
                pass

    def get_symbol_info(self, symbol: str, use_cache: bool = True) -> Optional[SymbolInfo]:
        """
        Retorna informações do símbolo.

        Args:
            symbol: Nome do símbolo
            use_cache: Se True, usa cache de 60 segundos

        Returns:
            SymbolInfo ou None se não encontrado
        """
        now = time.time()

        # Check cache
        if use_cache and symbol in self._symbol_cache:
            cache_age = now - self._symbol_cache_time.get(symbol, 0)
            if cache_age < 60:  # 60 segundos de cache
                return self._symbol_cache[symbol]

        try:
            import MetaTrader5 as mt5
            info = mt5.symbol_info(symbol)
            if info is None:
                return None

            sym_info = SymbolInfo(
                name=info.name,
                point=info.point,
                tick_size=info.trade_tick_size,
                trade_stops_level=info.trade_stops_level,
                digits=info.digits,
                spread=info.spread,
                bid=info.bid,
                ask=info.ask,
                volume_min=info.volume_min,
                volume_max=info.volume_max,
                volume_step=info.volume_step,
            )

            with self._lock:
                self._symbol_cache[symbol] = sym_info
                self._symbol_cache_time[symbol] = now

            return sym_info

        except Exception as e:
            self._log(f"Erro ao buscar symbol_info({symbol}): {e}", 'warn')
            return None

    def get_tick(self, symbol: str) -> Optional[TickData]:
        """
        Retorna tick atual do símbolo.

        Args:
            symbol: Nome do símbolo

        Returns:
            TickData ou None
        """
        try:
            import MetaTrader5 as mt5
            tick = mt5.symbol_info_tick(symbol)
            if tick is None:
                return None

            data = TickData(
                time_msc=tick.time_msc,
                bid=tick.bid,
                ask=tick.ask,
                last=tick.last,
                volume=tick.volume,
                flags=tick.flags,
            )

            with self._lock:
                self._tick_cache[symbol] = data

            return data

        except Exception as e:
            self._log(f"Erro ao buscar tick({symbol}): {e}", 'warn')
            return None

    def copy_ticks_from(
        self,
        symbol: str,
        date_from: datetime,
        count: int,
        flags: int = None
    ) -> Optional[List[Tick]]:
        """
        Copia ticks a partir de uma data.

        Args:
            symbol: Nome do símbolo
            date_from: Data/hora de início
            count: Quantidade máxima de ticks
            flags: Flags de filtro (COPY_TICKS_ALL, etc)

        Returns:
            Lista de Tick ou None
        """
        try:
            import MetaTrader5 as mt5

            if flags is None:
                flags = mt5.COPY_TICKS_ALL

            ticks = mt5.copy_ticks_from(symbol, date_from, count, flags)

            if ticks is None or len(ticks) == 0:
                return None

            return [
                Tick(
                    time_msc=int(t['time_msc']),
                    bid=float(t['bid']),
                    ask=float(t['ask']),
                    last=float(t['last']),
                    volume=int(t['volume']),
                    flags=int(t['flags']),
                )
                for t in ticks
            ]

        except Exception as e:
            self._log(f"Erro ao copiar ticks({symbol}): {e}", 'warn')
            return None

    def copy_ticks_range(
        self,
        symbol: str,
        date_from: datetime,
        date_to: datetime,
        flags: int = None
    ) -> Optional[List[Tick]]:
        """
        Copia ticks em um intervalo de datas.

        Args:
            symbol: Nome do símbolo
            date_from: Data/hora de início
            date_to: Data/hora de fim
            flags: Flags de filtro

        Returns:
            Lista de Tick ou None
        """
        try:
            import MetaTrader5 as mt5

            if flags is None:
                flags = mt5.COPY_TICKS_ALL

            ticks = mt5.copy_ticks_range(symbol, date_from, date_to, flags)

            if ticks is None or len(ticks) == 0:
                return None

            return [
                Tick(
                    time_msc=int(t['time_msc']),
                    bid=float(t['bid']),
                    ask=float(t['ask']),
                    last=float(t['last']),
                    volume=int(t['volume']),
                    flags=int(t['flags']),
                )
                for t in ticks
            ]

        except Exception as e:
            self._log(f"Erro ao copiar ticks range({symbol}): {e}", 'warn')
            return None

    def copy_rates_from(
        self,
        symbol: str,
        timeframe: int,
        date_from: datetime,
        count: int
    ) -> Optional[List[Dict[str, Any]]]:
        """
        Copia barras/candles a partir de uma data.

        Args:
            symbol: Nome do símbolo
            timeframe: Timeframe (TIMEFRAME_M1, etc)
            date_from: Data/hora de início
            count: Quantidade de barras

        Returns:
            Lista de dicts com OHLCV ou None
        """
        try:
            import MetaTrader5 as mt5

            rates = mt5.copy_rates_from(symbol, timeframe, date_from, count)

            if rates is None or len(rates) == 0:
                return None

            return [
                {
                    'time': int(r['time']),
                    'open': float(r['open']),
                    'high': float(r['high']),
                    'low': float(r['low']),
                    'close': float(r['close']),
                    'tick_volume': int(r['tick_volume']),
                    'spread': int(r['spread']),
                    'real_volume': int(r['real_volume']),
                }
                for r in rates
            ]

        except Exception as e:
            self._log(f"Erro ao copiar rates({symbol}): {e}", 'warn')
            return None

    def calculate_atr(self, symbol: str, period: int = 14) -> Optional[float]:
        """
        Calcula ATR do símbolo no timeframe M1.

        Args:
            symbol: Nome do símbolo
            period: Período do ATR (default 14)

        Returns:
            Valor do ATR ou None
        """
        try:
            import MetaTrader5 as mt5

            rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M1, 0, period + 1)

            if rates is None or len(rates) < period + 1:
                return None

            # True Range
            tr_list = []
            for i in range(1, len(rates)):
                high = rates[i]['high']
                low = rates[i]['low']
                prev_close = rates[i - 1]['close']

                tr = max(
                    high - low,
                    abs(high - prev_close),
                    abs(low - prev_close)
                )
                tr_list.append(tr)

            # Média
            atr = sum(tr_list[-period:]) / period
            return atr

        except Exception as e:
            self._log(f"Erro ao calcular ATR({symbol}): {e}", 'warn')
            return None

    def get_symbols(self) -> List[str]:
        """Retorna lista de símbolos disponíveis."""
        try:
            import MetaTrader5 as mt5
            symbols = mt5.symbols_get()
            if symbols:
                return [s.name for s in symbols]
            return []
        except Exception:
            return []

    def select_symbol(self, symbol: str) -> bool:
        """Seleciona símbolo no Market Watch."""
        try:
            import MetaTrader5 as mt5
            return mt5.symbol_select(symbol, True)
        except Exception:
            return False

    def get_spread(self, symbol: str) -> float:
        """Retorna spread atual do símbolo."""
        info = self.get_symbol_info(symbol)
        if info:
            return info.ask - info.bid
        return 0.0

    def is_market_open(self, symbol: str) -> bool:
        """Verifica se o mercado está aberto para o símbolo."""
        tick = self.get_tick(symbol)
        if tick is None:
            return False
        # Se tem bid/ask válidos, mercado está aberto
        return tick.bid > 0 and tick.ask > 0

    def _log(self, msg: str, tag: str = 'info'):
        """Log interno."""
        self._logger(f"[MarketData] {msg}", tag)
