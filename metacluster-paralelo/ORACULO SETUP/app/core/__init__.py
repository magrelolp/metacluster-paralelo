# -*- coding: utf-8 -*-
"""
app.core - Business Logic Layer

Camada de lógica de negócio sem dependência de UI.
Contém o motor de clusters, analisador e modelos de dados.

Componentes:
- ClusterEngine: tick→cluster conversion (volume formula "faculdade")
- ClusterAnalyzer: análise de padrões (swings, EC/EV, progressões, etc)
- Models: dataclasses para Cluster, Tick, Level, Order
- Paths: gerenciamento centralizado de caminhos
"""

from .paths import Paths, get_paths

from .models import (
    Cluster,
    ClusterSide,
    Tick,
    Level,
    Order,
    OrderDirection,
    OrderStatus,
)

from .engine import (
    ClusterEngine,
    ClusterType,
    ClusterData,
    VolumeLevel,
)

from .analyzer import (
    ClusterAnalyzer,
    AnalysisType,
    Zone,
    nps,
)

__all__ = [
    # Paths
    'Paths',
    'get_paths',
    # Models
    'Cluster',
    'ClusterSide',
    'Tick',
    'Level',
    'Order',
    'OrderDirection',
    'OrderStatus',
    # Engine
    'ClusterEngine',
    'ClusterType',
    'ClusterData',
    'VolumeLevel',
    # Analyzer
    'ClusterAnalyzer',
    'AnalysisType',
    'Zone',
    'nps',
]
