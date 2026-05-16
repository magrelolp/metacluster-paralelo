# -*- coding: utf-8 -*-
"""
app - MetaCluster Application Package

Arquitetura em 3 camadas:
- Core: Logica de negocios pura (modelos, engine, analyzer)
- Services: Orquestracao (trading, market data, settings, simulator)
- UI: Apresentacao Tkinter (substituivel por outra tecnologia)

Uso:
    from app.core import Cluster, ClusterEngine, ClusterAnalyzer
    from app.services import TradingService, MarketDataService, SimulatorService
    from app.ui import ChartPanel, StatusBar, get_theme
"""

__version__ = '1.0.0'

# Core layer - modelos e logica pura
from .core import (
    # Paths
    Paths,
    get_paths,
    # Modelos de dados
    Cluster,
    ClusterSide,
    Tick,
    Level,
    Order,
    OrderDirection,
    # Enums
    ClusterType,
    AnalysisType,
    # Engine e Analyzer
    ClusterEngine,
    ClusterData,
    VolumeLevel,
    ClusterAnalyzer,
    Zone,
    nps,
)

# Core layer - Condition types e helpers (fonte da verdade)
# NOTA: patched_rebuild_conditions_ui NAO existe aqui - o Engine_master.py
# faz seu proprio monkey-patch via _patched_rebuild_conds_with_demo_btn
from .core.analyzer import (
    EXTRA_CONDITION_TYPES,
    EXTRA_ORDER_COND_BUY,
    EXTRA_ORDER_COND_SELL,
    EXTRA_MIN_PCT_TYPES,
    NIVEL_GRANDE_TYPES,
    POC_VOL_TYPES,
    POC_REF_ONLY_TYPES,
    WICK_PATTERN_TYPES,
    WICK_COUNT_TYPES,
    get_retracao_eval_mode,
    patched_update_cond_min_pct,
    patched_update_cond_wick_pattern,
    patched_update_cond_field,
)

# Services layer - orquestracao
from .services import (
    # Trading
    TradingService,
    OrderRequest,
    OrderResult,
    Position,
    # Market Data
    MarketDataService,
    SymbolInfo,
    TickData,
    # Settings
    SettingsService,
    VisualSettings,
    ColorSettings,
    ZoomSettings,
    AnalysisSettings,
    AutoAdjustSettings,
    # Simulator
    SimulatorService,
    VirtualOrder,
    SimulationResult,
    SimulationStats,
)

# UI layer - componentes visuais
from .ui import (
    # Theme
    Theme,
    ColorPalette,
    FontConfig,
    get_theme,
    set_theme,
    blend_color,
    # Base widgets
    BaseWidget,
    StyledFrame,
    StyledLabel,
    StyledButton,
    StyledEntry,
    StyledCheckbutton,
    StyledCanvas,
    ScrollableFrame,
    MenuItem,
    DropdownMenu,
    # Panels
    ChartPanel,
    ChartConfig,
    ClusterDrawData,
    ToolbarPanel,
    ToolbarConfig,
    # Widgets
    ClusterInfo,
    ClusterInfoPopup,
    show_cluster_info,
    StatusBar,
    StatusBarConfig,
    OrderDrawStatus,
    OrderType,
    OrderDrawData,
    OrderOverlay,
    create_order_draw_data,
)

__all__ = [
    '__version__',
    # Core - Paths
    'Paths',
    'get_paths',
    # Core - Models
    'Cluster',
    'ClusterSide',
    'Tick',
    'Level',
    'Order',
    'OrderDirection',
    # Core - Enums
    'ClusterType',
    'AnalysisType',
    # Core - Engine/Analyzer
    'ClusterEngine',
    'ClusterData',
    'VolumeLevel',
    'ClusterAnalyzer',
    'Zone',
    'nps',
    # Core - Condition Types (fonte da verdade)
    'EXTRA_CONDITION_TYPES',
    'EXTRA_ORDER_COND_BUY',
    'EXTRA_ORDER_COND_SELL',
    'EXTRA_MIN_PCT_TYPES',
    'NIVEL_GRANDE_TYPES',
    'POC_VOL_TYPES',
    'POC_REF_ONLY_TYPES',
    'WICK_PATTERN_TYPES',
    'WICK_COUNT_TYPES',
    'get_retracao_eval_mode',
    'patched_update_cond_min_pct',
    'patched_update_cond_wick_pattern',
    'patched_update_cond_field',
    # Services - Trading
    'TradingService',
    'OrderRequest',
    'OrderResult',
    'Position',
    # Services - Market Data
    'MarketDataService',
    'SymbolInfo',
    'TickData',
    # Services - Settings
    'SettingsService',
    'VisualSettings',
    'ColorSettings',
    'ZoomSettings',
    'AnalysisSettings',
    'AutoAdjustSettings',
    # Services - Simulator
    'SimulatorService',
    'VirtualOrder',
    'SimulationResult',
    'SimulationStats',
    # UI - Theme
    'Theme',
    'ColorPalette',
    'FontConfig',
    'get_theme',
    'set_theme',
    'blend_color',
    # UI - Base
    'BaseWidget',
    'StyledFrame',
    'StyledLabel',
    'StyledButton',
    'StyledEntry',
    'StyledCheckbutton',
    'StyledCanvas',
    'ScrollableFrame',
    'MenuItem',
    'DropdownMenu',
    # UI - Panels
    'ChartPanel',
    'ChartConfig',
    'ClusterDrawData',
    'ToolbarPanel',
    'ToolbarConfig',
    # UI - Widgets
    'ClusterInfo',
    'ClusterInfoPopup',
    'show_cluster_info',
    'StatusBar',
    'StatusBarConfig',
    'OrderDrawStatus',
    'OrderType',
    'OrderDrawData',
    'OrderOverlay',
    'create_order_draw_data',
]
