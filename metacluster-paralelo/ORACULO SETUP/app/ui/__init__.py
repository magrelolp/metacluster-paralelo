# -*- coding: utf-8 -*-
"""
app.ui - User Interface Layer (Tkinter)

Camada de apresentacao - substituivel por outra tecnologia.
Componentes: tema, widgets base, paineis, controladores de UI.

Estrutura:
- theme.py: Cores, fontes e estilos do tema dark
- base.py: Classes base para widgets customizados
- panels/: Paineis principais (chart, toolbar, sidebar)
- widgets/: Widgets reutilizaveis (cluster, order, marker)
"""

from .theme import (
    Theme,
    ColorPalette,
    FontConfig,
    get_theme,
    set_theme,
    blend_color,
)

from .base import (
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
)

from .panels import (
    ChartPanel,
    ChartConfig,
    ClusterDrawData,
    ToolbarPanel,
    ToolbarConfig,
)

from .widgets import (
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
    # Theme
    'Theme',
    'ColorPalette',
    'FontConfig',
    'get_theme',
    'set_theme',
    'blend_color',
    # Base widgets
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
    # Panels
    'ChartPanel',
    'ChartConfig',
    'ClusterDrawData',
    'ToolbarPanel',
    'ToolbarConfig',
    # Widgets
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
