# -*- coding: utf-8 -*-
"""
app.services - Service/Orchestration Layer

Orquestra os componentes do core, fornecendo:
- TradingService: execução de ordens MT5 com lógica 2-etapas
- MarketDataService: fetch de dados do MT5 (ticks, barras, ATR)
- SettingsService: persistência de configurações (visual, estratégias)
- SimulatorService: avaliação de estratégias e ordens virtuais
"""

from .trading import (
    TradingService,
    OrderRequest,
    OrderResult,
    Position,
)

from .market_data import (
    MarketDataService,
    SymbolInfo,
    TickData,
)

from .settings import (
    SettingsService,
    VisualSettings,
    ColorSettings,
    ZoomSettings,
    AnalysisSettings,
    AutoAdjustSettings,
)

from .simulator import (
    SimulatorService,
    VirtualOrder,
    SimulationResult,
    SimulationStats,
)

__all__ = [
    # Trading
    'TradingService',
    'OrderRequest',
    'OrderResult',
    'Position',
    # Market Data
    'MarketDataService',
    'SymbolInfo',
    'TickData',
    # Settings
    'SettingsService',
    'VisualSettings',
    'ColorSettings',
    'ZoomSettings',
    'AnalysisSettings',
    'AutoAdjustSettings',
    # Simulator
    'SimulatorService',
    'VirtualOrder',
    'SimulationResult',
    'SimulationStats',
]
