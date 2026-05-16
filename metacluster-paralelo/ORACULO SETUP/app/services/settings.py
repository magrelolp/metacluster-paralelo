# -*- coding: utf-8 -*-
"""
Serviço de Configurações.

Gerencia persistência e acesso a configurações:
- visual_settings.json (cores, zoom, presets)
- strategies.json (estratégias de trading)
- config.json (configurações do app)
"""

import json
import threading
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional, Dict, List, Any, Callable
from datetime import datetime


@dataclass
class ColorSettings:
    """Configurações de cores do gráfico."""
    bg: str = '#0a0a14'
    grid: str = '#1a1a2e'
    grid_text: str = '#666666'
    level_buy: str = '#2288ff'
    level_sell: str = '#ff4488'
    poc_outline_buy: str = '#44aaff'
    poc_outline_sell: str = '#ff66aa'
    border_buy: str = '#44ff88'
    border_sell: str = '#ff4466'
    bg_buy: str = '#0a1a1a'
    bg_sell: str = '#1a0a0a'
    wick_buy: str = '#44ff88'
    wick_sell: str = '#ff4466'
    text_numbers: str = '#cccccc'
    text_bid: str = '#ff6688'
    text_ask: str = '#6688ff'
    bar_delta_buy: str = '#2288ff'
    bar_delta_sell: str = '#ff4488'
    bar_vol_ask: str = '#2288ff'
    bar_vol_bid: str = '#ff4488'
    bar_delta_bg: str = '#0e0e1c'
    bar_vol_bg: str = '#0e0e1c'
    bar_gap_bg: str = '#0a0a14'
    bar_text: str = '#ffffff'
    time_bar_bg: str = '#1a1a2e'
    time_bar_text: str = '#888888'
    delta_buy: str = '#2288ff'
    delta_sell: str = '#ff4488'


@dataclass
class ZoomSettings:
    """Configurações de zoom."""
    zoom_x: float = 1.0
    zoom_y: float = 1.0
    view_count: int = 60
    sens_h: float = 0.04
    sens_v: float = 0.5
    forming_margin: int = 15


@dataclass
class AnalysisSettings:
    """Configurações de análise visual."""
    swings: bool = True
    swings_as_lines: bool = False
    exc_aus_compra: bool = True
    exc_aus_venda: bool = True
    prog_reg: bool = True
    poc_cross: bool = False
    ult_topo: bool = True
    ult_fundo: bool = True
    imbalance: bool = False
    imb_mult: float = 3.0
    ratio: bool = False
    ratio_min: float = 0.7
    ratio_max: float = 27.0
    pv_ativas: bool = False
    pv_quebradas: bool = False
    pc_ativas: bool = False
    pc_quebradas: bool = False
    intra_prog_reg: bool = False
    intra_prog_as_lines: bool = False


@dataclass
class AutoAdjustSettings:
    """Configurações de auto-ajuste step/delta."""
    enabled: bool = False
    target_speed: float = 25.0
    speed_threshold: float = 8.0
    spread_threshold: float = 1.5
    pos_interval: float = 0.5
    pause_delay: float = 3.0
    unpause_delay: float = 5.0


@dataclass
class VisualSettings:
    """Todas as configurações visuais."""
    colors: ColorSettings = field(default_factory=ColorSettings)
    alphas: Dict[str, int] = field(default_factory=dict)
    zoom: ZoomSettings = field(default_factory=ZoomSettings)
    analysis: AnalysisSettings = field(default_factory=AnalysisSettings)
    auto_adjust: AutoAdjustSettings = field(default_factory=AutoAdjustSettings)

    # Presets
    zoom_presets: Dict[str, Dict] = field(default_factory=dict)
    color_presets: Dict[str, Dict] = field(default_factory=dict)

    # Shortcuts
    shortcuts: Dict[str, Any] = field(default_factory=dict)

    # Cluster
    cluster_display_mode: str = 'BID+ASK'
    price_step: float = 0.150
    delta_criterion: int = 1500
    default_step: float = 0.150
    default_delta: int = 1500

    # Fontes
    font_markers: int = 7
    font_levels: int = 8


class SettingsService:
    """
    Serviço de gerenciamento de configurações.

    Responsabilidades:
    - Carregar/salvar visual_settings.json
    - Carregar/salvar strategies.json
    - Gerenciar presets
    - Notificar mudanças
    """

    def __init__(
        self,
        base_path: Optional[Path] = None,
        logger: Optional[Callable] = None
    ):
        """
        Inicializa o serviço de configurações.

        Args:
            base_path: Diretório base para arquivos de config
            logger: Função de log
        """
        self._base_path = base_path or Path('.')
        self._logger = logger or (lambda msg, tag='info': None)
        self._lock = threading.Lock()

        # Caches
        self._visual_settings: Optional[VisualSettings] = None
        self._strategies: Optional[List[Dict]] = None

        # Callbacks
        self._on_settings_change: List[Callable] = []
        self._on_strategies_change: List[Callable] = []

    @property
    def visual_settings_path(self) -> Path:
        """Caminho para visual_settings.json."""
        return self._base_path / 'visual_settings.json'

    @property
    def strategies_path(self) -> Path:
        """Caminho para strategies.json."""
        return self._base_path / 'strategies.json'

    def load_visual_settings(self) -> VisualSettings:
        """
        Carrega configurações visuais do JSON.

        Returns:
            VisualSettings carregadas ou defaults
        """
        with self._lock:
            if self._visual_settings is not None:
                return self._visual_settings

        settings = VisualSettings()

        try:
            if self.visual_settings_path.exists():
                with open(self.visual_settings_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)

                # Cores
                if 'colors' in data:
                    for key, value in data['colors'].items():
                        if hasattr(settings.colors, key):
                            setattr(settings.colors, key, value)

                # Alphas
                settings.alphas = data.get('alphas', {})

                # Zoom
                if 'zoom' in data:
                    for key, value in data['zoom'].items():
                        if hasattr(settings.zoom, key):
                            setattr(settings.zoom, key, value)

                # Analysis
                if 'analysis' in data:
                    for key, value in data['analysis'].items():
                        if hasattr(settings.analysis, key):
                            setattr(settings.analysis, key, value)

                # Auto-adjust
                if 'auto_adjust' in data:
                    for key, value in data['auto_adjust'].items():
                        if hasattr(settings.auto_adjust, key):
                            setattr(settings.auto_adjust, key, value)

                # Presets
                settings.zoom_presets = data.get('zoom_presets', {})
                settings.color_presets = data.get('color_presets', {})
                settings.shortcuts = data.get('shortcuts', {})

                # Cluster
                settings.cluster_display_mode = data.get('cluster_display_mode', 'BID+ASK')
                settings.price_step = data.get('price_step', 0.150)
                settings.delta_criterion = data.get('delta_criterion', 1500)
                settings.default_step = data.get('default_step', 0.150)
                settings.default_delta = data.get('default_delta', 1500)

                # Fontes
                settings.font_markers = data.get('font_markers', 7)
                settings.font_levels = data.get('font_levels', 8)

        except Exception as e:
            self._log(f"Erro ao carregar visual_settings: {e}", 'warn')

        with self._lock:
            self._visual_settings = settings

        return settings

    def save_visual_settings(self, settings: VisualSettings = None):
        """
        Salva configurações visuais no JSON.

        Args:
            settings: Configurações a salvar (usa cache se None)
        """
        if settings is None:
            settings = self._visual_settings

        if settings is None:
            return

        data = {
            'colors': asdict(settings.colors),
            'alphas': settings.alphas,
            'zoom': asdict(settings.zoom),
            'analysis': asdict(settings.analysis),
            'auto_adjust': asdict(settings.auto_adjust),
            'zoom_presets': settings.zoom_presets,
            'color_presets': settings.color_presets,
            'shortcuts': settings.shortcuts,
            'cluster_display_mode': settings.cluster_display_mode,
            'price_step': settings.price_step,
            'delta_criterion': settings.delta_criterion,
            'default_step': settings.default_step,
            'default_delta': settings.default_delta,
            'font_markers': settings.font_markers,
            'font_levels': settings.font_levels,
            '_saved_at': datetime.now().isoformat(),
        }

        try:
            with open(self.visual_settings_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

            with self._lock:
                self._visual_settings = settings

            self._notify_settings_change()

        except Exception as e:
            self._log(f"Erro ao salvar visual_settings: {e}", 'error')

    def load_strategies(self) -> List[Dict]:
        """
        Carrega estratégias do JSON.

        Returns:
            Lista de estratégias
        """
        with self._lock:
            if self._strategies is not None:
                return self._strategies

        strategies = []

        try:
            if self.strategies_path.exists():
                with open(self.strategies_path, 'r', encoding='utf-8') as f:
                    strategies = json.load(f)

                if not isinstance(strategies, list):
                    strategies = []

        except Exception as e:
            self._log(f"Erro ao carregar strategies: {e}", 'warn')

        with self._lock:
            self._strategies = strategies

        return strategies

    def save_strategies(self, strategies: List[Dict] = None):
        """
        Salva estratégias no JSON.

        Args:
            strategies: Lista de estratégias (usa cache se None)
        """
        if strategies is None:
            strategies = self._strategies

        if strategies is None:
            strategies = []

        try:
            with open(self.strategies_path, 'w', encoding='utf-8') as f:
                json.dump(strategies, f, indent=2, ensure_ascii=False)

            with self._lock:
                self._strategies = strategies

            self._notify_strategies_change()

        except Exception as e:
            self._log(f"Erro ao salvar strategies: {e}", 'error')

    def get_enabled_strategies(self) -> List[Dict]:
        """Retorna apenas estratégias habilitadas."""
        strategies = self.load_strategies()
        return [s for s in strategies if s.get('enabled', False)]

    def get_strategy_by_name(self, name: str) -> Optional[Dict]:
        """Busca estratégia pelo nome."""
        strategies = self.load_strategies()
        for s in strategies:
            if s.get('name') == name:
                return s
        return None

    def add_strategy(self, strategy: Dict):
        """Adiciona nova estratégia."""
        strategies = self.load_strategies()
        strategies.append(strategy)
        self.save_strategies(strategies)

    def update_strategy(self, name: str, updates: Dict):
        """Atualiza uma estratégia existente."""
        strategies = self.load_strategies()
        for i, s in enumerate(strategies):
            if s.get('name') == name:
                strategies[i].update(updates)
                break
        self.save_strategies(strategies)

    def delete_strategy(self, name: str):
        """Remove uma estratégia."""
        strategies = self.load_strategies()
        strategies = [s for s in strategies if s.get('name') != name]
        self.save_strategies(strategies)

    # Presets

    def save_zoom_preset(self, name: str, data: Dict):
        """Salva preset de zoom."""
        settings = self.load_visual_settings()
        settings.zoom_presets[name] = data
        self.save_visual_settings(settings)

    def load_zoom_preset(self, name: str) -> Optional[Dict]:
        """Carrega preset de zoom."""
        settings = self.load_visual_settings()
        return settings.zoom_presets.get(name)

    def delete_zoom_preset(self, name: str):
        """Remove preset de zoom."""
        settings = self.load_visual_settings()
        if name in settings.zoom_presets:
            del settings.zoom_presets[name]
            self.save_visual_settings(settings)

    def save_color_preset(self, name: str, colors: Dict, alphas: Dict):
        """Salva preset de cores."""
        settings = self.load_visual_settings()
        settings.color_presets[name] = {
            'colors': colors,
            'alphas': alphas,
        }
        self.save_visual_settings(settings)

    def load_color_preset(self, name: str) -> Optional[Dict]:
        """Carrega preset de cores."""
        settings = self.load_visual_settings()
        return settings.color_presets.get(name)

    def delete_color_preset(self, name: str):
        """Remove preset de cores."""
        settings = self.load_visual_settings()
        if name in settings.color_presets:
            del settings.color_presets[name]
            self.save_visual_settings(settings)

    # Callbacks

    def on_settings_change(self, callback: Callable):
        """Registra callback para mudanças de settings."""
        self._on_settings_change.append(callback)

    def on_strategies_change(self, callback: Callable):
        """Registra callback para mudanças de strategies."""
        self._on_strategies_change.append(callback)

    def _notify_settings_change(self):
        """Notifica callbacks de mudança de settings."""
        for callback in self._on_settings_change:
            try:
                callback()
            except Exception as e:
                self._log(f"Erro em callback de settings: {e}", 'warn')

    def _notify_strategies_change(self):
        """Notifica callbacks de mudança de strategies."""
        for callback in self._on_strategies_change:
            try:
                callback()
            except Exception as e:
                self._log(f"Erro em callback de strategies: {e}", 'warn')

    def invalidate_cache(self):
        """Invalida caches para forçar reload."""
        with self._lock:
            self._visual_settings = None
            self._strategies = None

    def _log(self, msg: str, tag: str = 'info'):
        """Log interno."""
        self._logger(f"[Settings] {msg}", tag)
