# -*- coding: utf-8 -*-
"""
app.ui.panels.chart_panel - Painel principal do grafico de clusters

Responsavel por:
- Canvas principal de desenho
- Renderizacao dos clusters (corpo, niveis, POC)
- Barras de volume e delta
- Barra de tempo
- Marcadores de analise (EC, EV, swings, etc)
- Pan e zoom
- Crosshair
"""

import tkinter as tk
from typing import Optional, Callable, Dict, Any, List, Tuple
from dataclasses import dataclass, field

from ..base import StyledCanvas, BaseWidget
from ..theme import get_theme, Theme, blend_color


@dataclass
class ChartConfig:
    """Configuracao do painel de grafico."""
    # Margens
    margin_top: int = 50
    margin_bottom: int = 80
    margin_left: int = 10
    margin_right: int = 80

    # Barras inferiores
    delta_bar_height: int = 40
    volume_bar_height: int = 40
    time_bar_height: int = 40
    gap_height: int = 15

    # Zoom inicial
    zoom_x: float = 1.0
    zoom_y: float = 1.0

    # Sensibilidade de pan
    pan_sens_h: float = 0.04
    pan_sens_v: float = 0.5

    # Margem do forming (% da tela)
    forming_margin: float = 15.0


@dataclass
class ClusterDrawData:
    """Dados necessarios para desenhar um cluster."""
    idx: int
    x: float  # posicao X central
    width: float  # largura do cluster
    open_price: float
    high_price: float
    low_price: float
    close_price: float
    poc_price: float
    delta: int
    ask_total: int
    bid_total: int
    side: str  # 'BUY' ou 'SELL'
    levels: List[Dict[str, Any]] = field(default_factory=list)
    is_forming: bool = False
    day_id: Optional[int] = None


class ChartPanel(StyledCanvas):
    """
    Painel principal do grafico de clusters.

    Este e o canvas onde os clusters sao renderizados.
    Gerencia pan, zoom, selecao e crosshair.
    """

    def __init__(
        self,
        parent: tk.Widget,
        config: Optional[ChartConfig] = None,
        theme: Optional[Theme] = None,
        on_cluster_click: Optional[Callable[[int], None]] = None,
        on_price_click: Optional[Callable[[float], None]] = None,
        **kwargs
    ):
        """
        Inicializa o painel de grafico.

        Args:
            parent: Widget pai
            config: Configuracao do grafico
            theme: Tema visual
            on_cluster_click: Callback ao clicar em cluster
            on_price_click: Callback ao clicar em preco
        """
        theme = theme or get_theme()
        super().__init__(parent, theme=theme, **kwargs)

        self.config = config or ChartConfig()
        self._theme = theme
        self._colors = theme.colors.to_dict()

        # Callbacks
        self._on_cluster_click = on_cluster_click
        self._on_price_click = on_price_click

        # Estado de navegacao
        self._view_start: int = 0
        self._view_count: int = 60
        self._zoom_x: float = self.config.zoom_x
        self._zoom_y: float = self.config.zoom_y
        self._pan_offset_y: float = 0.0
        self._user_scrolled: bool = False

        # Ancora
        self._anchor_h: bool = True  # segue forming
        self._anchor_v: bool = False  # trava zoom vertical

        # Crosshair
        self._crosshair_enabled: bool = False
        self._crosshair_x: int = 0
        self._crosshair_y: int = 0

        # Selecao
        self._selected_idx: Optional[int] = None

        # Dados de clusters para desenho
        self._clusters_data: List[ClusterDrawData] = []
        self._forming_data: Optional[ClusterDrawData] = None

        # Faixa de precos visivel
        self._price_high: float = 0.0
        self._price_low: float = 0.0
        self._fixed_price_range: bool = False

        # Modo de exibicao
        self._display_mode: str = 'BID+ASK'  # 'BID+ASK', 'Delta', 'ASK/BID', 'DELTA/VOL'

        # Posicoes clicaveis (para hit test)
        self._cluster_positions: List[Tuple[int, float, float, float, float]] = []

        # Bindings
        self._setup_bindings()

    def _setup_bindings(self) -> None:
        """Configura bindings de mouse e teclado."""
        # Mouse
        self.bind('<Button-1>', self._on_click)
        self.bind('<B1-Motion>', self._on_drag)
        self.bind('<ButtonRelease-1>', self._on_release)
        self.bind('<MouseWheel>', self._on_mousewheel)
        self.bind('<Motion>', self._on_motion)
        self.bind('<Leave>', self._on_leave)

        # Double click reset
        self.bind('<Double-Button-1>', self._on_double_click)

        # Ctrl + wheel = zoom vertical
        self.bind('<Control-MouseWheel>', self._on_ctrl_mousewheel)

        # Shift + wheel = zoom horizontal
        self.bind('<Shift-MouseWheel>', self._on_shift_mousewheel)

    # =========================================================================
    # METODOS PUBLICOS
    # =========================================================================

    def set_clusters(
        self,
        clusters: List[Dict[str, Any]],
        forming: Optional[Dict[str, Any]] = None,
        price_step: float = 0.150
    ) -> None:
        """
        Define os clusters a serem desenhados.

        Args:
            clusters: Lista de dicionarios com dados dos clusters
            forming: Dados do cluster em formacao (opcional)
            price_step: Passo de preco para calculo de niveis
        """
        self._clusters_data = []
        for i, cl in enumerate(clusters):
            data = self._cluster_to_draw_data(cl, i, price_step)
            self._clusters_data.append(data)

        if forming:
            self._forming_data = self._cluster_to_draw_data(
                forming, len(clusters), price_step, is_forming=True
            )
        else:
            self._forming_data = None

        # Recalcula range de precos se nao estiver travado
        if not self._fixed_price_range:
            self._calculate_price_range()

        self.draw()

    def set_display_mode(self, mode: str) -> None:
        """
        Define o modo de exibicao.

        Args:
            mode: 'BID+ASK', 'Delta', 'ASK/BID' ou 'DELTA/VOL'
        """
        if mode in ('BID+ASK', 'Delta', 'ASK/BID', 'DELTA/VOL'):
            self._display_mode = mode
            self.draw()

    def set_anchor_h(self, enabled: bool) -> None:
        """Habilita/desabilita ancora horizontal (seguir forming)."""
        self._anchor_h = enabled
        if enabled:
            self._scroll_to_forming()
            self.draw()

    def set_anchor_v(self, enabled: bool) -> None:
        """Habilita/desabilita ancora vertical (travar zoom)."""
        self._anchor_v = enabled
        if enabled:
            self._pan_offset_y = 0.0
            self.draw()

    def toggle_crosshair(self) -> bool:
        """Alterna crosshair on/off. Retorna novo estado."""
        self._crosshair_enabled = not self._crosshair_enabled
        self.draw()
        return self._crosshair_enabled

    def scroll_to_cluster(self, idx: int) -> None:
        """Centraliza a view em um cluster especifico."""
        if 0 <= idx < len(self._clusters_data):
            self._view_start = max(0, idx - self._view_count // 2)
            self._user_scrolled = True
            self.draw()

    def reset_view(self) -> None:
        """Reseta pan e zoom para valores padrao."""
        self._zoom_x = self.config.zoom_x
        self._zoom_y = self.config.zoom_y
        self._pan_offset_y = 0.0
        self._user_scrolled = False
        self._fixed_price_range = False
        self._calculate_price_range()
        if self._anchor_h:
            self._scroll_to_forming()
        self.draw()

    # =========================================================================
    # CONVERSORES
    # =========================================================================

    def _cluster_to_draw_data(
        self,
        cl: Dict[str, Any],
        idx: int,
        price_step: float,
        is_forming: bool = False
    ) -> ClusterDrawData:
        """Converte dicionario de cluster para ClusterDrawData."""
        return ClusterDrawData(
            idx=idx,
            x=0,  # calculado no draw
            width=0,  # calculado no draw
            open_price=cl.get('open', 0),
            high_price=cl.get('high', 0),
            low_price=cl.get('low', 0),
            close_price=cl.get('close', 0),
            poc_price=cl.get('poc', 0),
            delta=cl.get('delta', 0),
            ask_total=cl.get('ask_vol', cl.get('ask_total', 0)),
            bid_total=cl.get('bid_vol', cl.get('bid_total', 0)),
            side='BUY' if cl.get('delta', 0) > 0 else 'SELL',
            levels=cl.get('level_data', []),
            is_forming=is_forming,
            day_id=cl.get('day_id'),
        )

    def _price_to_y(self, price: float) -> float:
        """Converte preco para coordenada Y no canvas."""
        h = self.winfo_height()
        margin_top = self.config.margin_top
        margin_bot = self.config.margin_bottom

        chart_height = h - margin_top - margin_bot
        if self._price_high <= self._price_low:
            return margin_top + chart_height / 2

        ratio = (self._price_high - price) / (self._price_high - self._price_low)
        y = margin_top + ratio * chart_height + self._pan_offset_y
        return y

    def _y_to_price(self, y: float) -> float:
        """Converte coordenada Y para preco."""
        h = self.winfo_height()
        margin_top = self.config.margin_top
        margin_bot = self.config.margin_bottom

        chart_height = h - margin_top - margin_bot
        if chart_height <= 0:
            return self._price_low

        ratio = (y - margin_top - self._pan_offset_y) / chart_height
        price = self._price_high - ratio * (self._price_high - self._price_low)
        return price

    def _idx_to_x(self, idx: int) -> float:
        """Converte indice de cluster para coordenada X."""
        w = self.winfo_width()
        margin_left = self.config.margin_left
        margin_right = self.config.margin_right

        chart_width = w - margin_left - margin_right
        if self._view_count <= 0:
            return margin_left

        bar_width = chart_width / self._view_count
        rel_idx = idx - self._view_start
        x = margin_left + (rel_idx + 0.5) * bar_width
        return x

    # =========================================================================
    # CALCULO DE RANGE
    # =========================================================================

    def _calculate_price_range(self) -> None:
        """Calcula range de precos com base nos clusters visiveis."""
        if not self._clusters_data:
            self._price_high = 100
            self._price_low = 0
            return

        # Pega clusters visiveis
        start = max(0, self._view_start)
        end = min(len(self._clusters_data), self._view_start + self._view_count)
        visible = self._clusters_data[start:end]

        if self._forming_data:
            visible = visible + [self._forming_data]

        if not visible:
            return

        highs = [c.high_price for c in visible if c.high_price > 0]
        lows = [c.low_price for c in visible if c.low_price > 0]

        if not highs or not lows:
            return

        raw_high = max(highs)
        raw_low = min(lows)
        margin = (raw_high - raw_low) * 0.15

        self._price_high = raw_high + margin
        self._price_low = raw_low - margin

    def _scroll_to_forming(self) -> None:
        """Posiciona view para mostrar forming com margem."""
        total = len(self._clusters_data)
        if self._forming_data:
            total += 1

        margin_clusters = int(self._view_count * self.config.forming_margin / 100)
        target_start = total - self._view_count + margin_clusters
        self._view_start = max(0, target_start)

    # =========================================================================
    # DESENHO PRINCIPAL
    # =========================================================================

    def draw(self) -> None:
        """Redesenha todo o grafico."""
        self.delete('all')

        w = self.winfo_width()
        h = self.winfo_height()

        if w < 10 or h < 10:
            return

        cc = self._colors

        # Fundo
        self.create_rectangle(0, 0, w, h, fill=cc['bg'], outline='')

        # Grid horizontal (linhas de preco)
        self._draw_price_grid(w, h)

        # Clusters
        self._draw_clusters(w, h)

        # Barras de delta e volume
        self._draw_delta_bar(w, h)
        self._draw_volume_bar(w, h)

        # Barra de tempo
        self._draw_time_bar(w, h)

        # Escala de precos (lado direito)
        self._draw_price_scale(w, h)

        # Crosshair
        if self._crosshair_enabled:
            self._draw_crosshair(w, h)

    def _draw_price_grid(self, w: int, h: int) -> None:
        """Desenha grid de precos horizontais."""
        cc = self._colors
        margin_left = self.config.margin_left
        margin_right = self.config.margin_right

        if self._price_high <= self._price_low:
            return

        # Calcula intervalo de grid
        price_range = self._price_high - self._price_low
        grid_step = self._calculate_grid_step(price_range)

        # Desenha linhas
        price = (self._price_low // grid_step) * grid_step
        while price <= self._price_high:
            y = self._price_to_y(price)
            if self.config.margin_top <= y <= h - self.config.margin_bottom:
                self.create_line(
                    margin_left, y, w - margin_right, y,
                    fill=cc['grid'], width=1
                )
            price += grid_step

    def _calculate_grid_step(self, price_range: float) -> float:
        """Calcula passo ideal para o grid de precos."""
        if price_range <= 0:
            return 1.0

        # Queremos aproximadamente 8-12 linhas de grid
        raw_step = price_range / 10

        # Arredonda para valor "bonito"
        magnitude = 10 ** int(f"{raw_step:.0e}".split('e')[1])
        normalized = raw_step / magnitude

        if normalized < 1.5:
            nice = 1
        elif normalized < 3.5:
            nice = 2
        elif normalized < 7.5:
            nice = 5
        else:
            nice = 10

        return nice * magnitude

    def _draw_clusters(self, w: int, h: int) -> None:
        """Desenha os clusters visiveis."""
        cc = self._colors
        margin_left = self.config.margin_left
        margin_right = self.config.margin_right
        margin_top = self.config.margin_top
        margin_bot = self.config.margin_bottom

        chart_width = w - margin_left - margin_right
        if self._view_count <= 0:
            return

        bar_width = chart_width / self._view_count
        bar_half = bar_width * 0.4

        # Limpa posicoes clicaveis
        self._cluster_positions = []

        # Desenha clusters visiveis
        start = max(0, self._view_start)
        end = min(len(self._clusters_data), self._view_start + self._view_count)

        for i in range(start, end):
            cluster = self._clusters_data[i]
            x = self._idx_to_x(i)
            cluster.x = x
            cluster.width = bar_width

            self._draw_single_cluster(cluster, x, bar_half)

            # Salva posicao para hit test
            y_top = self._price_to_y(cluster.high_price)
            y_bot = self._price_to_y(cluster.low_price)
            self._cluster_positions.append((
                i, x - bar_half, x + bar_half, y_top, y_bot
            ))

        # Desenha forming
        if self._forming_data:
            rel_idx = len(self._clusters_data) - self._view_start
            if 0 <= rel_idx < self._view_count:
                x = self._idx_to_x(len(self._clusters_data))
                self._forming_data.x = x
                self._forming_data.width = bar_width
                self._draw_single_cluster(self._forming_data, x, bar_half)

    def _draw_single_cluster(
        self,
        cluster: ClusterDrawData,
        x: float,
        bar_half: float
    ) -> None:
        """Desenha um unico cluster."""
        cc = self._colors

        # Coordenadas Y
        y_high = self._price_to_y(cluster.high_price)
        y_low = self._price_to_y(cluster.low_price)
        y_open = self._price_to_y(cluster.open_price)
        y_close = self._price_to_y(cluster.close_price)
        y_poc = self._price_to_y(cluster.poc_price)

        # Cores baseadas na direcao
        is_buy = cluster.side == 'BUY'
        border_color = cc['border_buy'] if is_buy else cc['border_sell']
        bg_color = cc['bg_buy'] if is_buy else cc['bg_sell']
        wick_color = cc['wick_buy'] if is_buy else cc['wick_sell']

        # Pavio (high-low)
        wick_width = 2 if cluster.is_forming else 1
        self.create_line(
            x, y_high, x, y_low,
            fill=wick_color, width=wick_width
        )

        # Corpo (open-close)
        body_top = min(y_open, y_close)
        body_bot = max(y_open, y_close)

        # Fundo do corpo
        self.create_rectangle(
            x - bar_half, body_top,
            x + bar_half, body_bot,
            fill=bg_color, outline=''
        )

        # Desenha niveis
        if cluster.levels:
            self._draw_levels(cluster, x, bar_half)

        # Borda do corpo
        dash = (4, 2) if cluster.is_forming else None
        self.create_rectangle(
            x - bar_half, body_top,
            x + bar_half, body_bot,
            fill='', outline=border_color,
            width=1, dash=dash
        )

        # POC
        poc_color = cc['poc_outline_buy'] if is_buy else cc['poc_outline_sell']
        # Desenha outline grosso no nivel da POC
        step_h = (y_low - y_high) / max(1, len(cluster.levels)) if cluster.levels else 10
        poc_top = y_poc - step_h / 2
        poc_bot = y_poc + step_h / 2
        self.create_rectangle(
            x - bar_half, poc_top,
            x + bar_half, poc_bot,
            fill='', outline=poc_color, width=2
        )

        # Destaque de selecao
        if cluster.idx == self._selected_idx:
            self.create_rectangle(
                x - bar_half - 2, y_high - 2,
                x + bar_half + 2, y_low + 2,
                fill='', outline='#ffffff', width=2
            )

    def _draw_levels(
        self,
        cluster: ClusterDrawData,
        x: float,
        bar_half: float
    ) -> None:
        """Desenha os niveis internos do cluster."""
        cc = self._colors

        if not cluster.levels:
            return

        # Calcula volumes para normalizacao
        max_vol = max(
            (lv.get('ask', 0) + lv.get('bid', 0) for lv in cluster.levels),
            default=1
        )
        if max_vol < 1:
            max_vol = 1

        for lv in cluster.levels:
            price = lv.get('price', lv.get('p', 0))
            if price <= 0:
                continue

            ask = lv.get('ask', 0)
            bid = lv.get('bid', 0)
            total = ask + bid

            y = self._price_to_y(price)

            # Calcula altura do nivel
            step_h = bar_half * 0.8

            # Cor do nivel
            is_buy_level = ask > bid
            if self._display_mode == 'Delta':
                fill_c = cc['delta_buy'] if is_buy_level else cc['delta_sell']
            else:
                fill_c = cc['level_buy'] if is_buy_level else cc['level_sell']

            # Largura proporcional
            ratio = total / max_vol
            width = bar_half * 2 * ratio

            # Desenha barra
            self.create_rectangle(
                x - bar_half, y - step_h / 2,
                x - bar_half + width, y + step_h / 2,
                fill=fill_c, outline=''
            )

    def _draw_delta_bar(self, w: int, h: int) -> None:
        """Desenha a barra de delta abaixo do grafico."""
        cc = self._colors
        margin_left = self.config.margin_left
        margin_right = self.config.margin_right
        margin_bot = self.config.margin_bottom

        # Posicao da barra de delta
        delta_top = h - margin_bot
        delta_bot = delta_top + self.config.delta_bar_height

        # Fundo
        self.create_rectangle(
            margin_left, delta_top, w - margin_right, delta_bot,
            fill=cc['bar_delta_bg'], outline=''
        )

        # Encontra max delta visivel para normalizacao
        start = max(0, self._view_start)
        end = min(len(self._clusters_data), self._view_start + self._view_count)
        visible = self._clusters_data[start:end]

        if self._forming_data:
            visible = visible + [self._forming_data]

        if not visible:
            return

        max_delta = max(abs(c.delta) for c in visible) or 1

        chart_width = w - margin_left - margin_right
        if self._view_count <= 0:
            return

        bar_width = chart_width / self._view_count
        bar_half = bar_width * 0.2

        for cluster in visible:
            x = cluster.x
            dv = cluster.delta

            # Altura proporcional
            bar_h = max(4, self.config.delta_bar_height * abs(dv) / max_delta)

            # Cor
            d_color = cc['bar_delta_buy'] if dv > 0 else cc['bar_delta_sell']

            # Desenha de baixo pra cima
            self.create_rectangle(
                x - bar_half, delta_bot - bar_h,
                x + bar_half, delta_bot,
                fill=d_color, outline=''
            )

    def _draw_volume_bar(self, w: int, h: int) -> None:
        """Desenha a barra de volume abaixo da barra de delta."""
        cc = self._colors
        margin_left = self.config.margin_left
        margin_right = self.config.margin_right
        margin_bot = self.config.margin_bottom

        # Posicao
        vol_top = h - margin_bot + self.config.delta_bar_height
        vol_bot = vol_top + self.config.volume_bar_height

        # Fundo
        self.create_rectangle(
            margin_left, vol_top, w - margin_right, vol_bot,
            fill=cc['bar_vol_bg'], outline=''
        )

        # Dados
        start = max(0, self._view_start)
        end = min(len(self._clusters_data), self._view_start + self._view_count)
        visible = self._clusters_data[start:end]

        if self._forming_data:
            visible = visible + [self._forming_data]

        if not visible:
            return

        max_vol = max(c.ask_total + c.bid_total for c in visible) or 1

        chart_width = w - margin_left - margin_right
        bar_width = chart_width / self._view_count if self._view_count > 0 else 1
        bar_half = bar_width * 0.15

        for cluster in visible:
            x = cluster.x
            ask_vol = cluster.ask_total
            bid_vol = cluster.bid_total

            # Barras lado a lado
            ask_h = max(3, self.config.volume_bar_height * ask_vol / max_vol)
            bid_h = max(3, self.config.volume_bar_height * bid_vol / max_vol)

            # ASK (esquerda)
            self.create_rectangle(
                x - bar_half * 2, vol_bot - ask_h,
                x, vol_bot,
                fill=cc['bar_vol_ask'], outline=''
            )

            # BID (direita)
            self.create_rectangle(
                x, vol_bot - bid_h,
                x + bar_half * 2, vol_bot,
                fill=cc['bar_vol_bid'], outline=''
            )

    def _draw_time_bar(self, w: int, h: int) -> None:
        """Desenha a barra de tempo na parte inferior."""
        cc = self._colors
        margin_left = self.config.margin_left
        margin_right = self.config.margin_right

        # Posicao
        time_top = h - self.config.time_bar_height

        # Fundo
        self.create_rectangle(
            margin_left, time_top, w - margin_right, h,
            fill=cc['time_bar_bg'], outline=''
        )

        # Labels de tempo (simplificado - dados reais viriam dos clusters)
        # Por enquanto apenas estrutura
        pass

    def _draw_price_scale(self, w: int, h: int) -> None:
        """Desenha escala de precos no lado direito."""
        cc = self._colors
        margin_right = self.config.margin_right
        margin_top = self.config.margin_top
        margin_bot = self.config.margin_bottom

        # Fundo da escala
        self.create_rectangle(
            w - margin_right, margin_top,
            w, h - margin_bot,
            fill=cc['bg'], outline=''
        )

        if self._price_high <= self._price_low:
            return

        # Calcula intervalo
        price_range = self._price_high - self._price_low
        grid_step = self._calculate_grid_step(price_range)

        # Desenha labels
        price = (self._price_low // grid_step) * grid_step
        while price <= self._price_high:
            y = self._price_to_y(price)
            if margin_top <= y <= h - margin_bot:
                label = f"{price:.3f}"
                self.create_text(
                    w - margin_right + 5, y,
                    text=label, anchor='w',
                    font=self._theme.fonts.mono(7),
                    fill=cc['grid_text']
                )
            price += grid_step

    def _draw_crosshair(self, w: int, h: int) -> None:
        """Desenha crosshair na posicao atual do mouse."""
        cc = self._colors
        margin_left = self.config.margin_left
        margin_right = self.config.margin_right
        margin_top = self.config.margin_top
        margin_bot = self.config.margin_bottom

        x = self._crosshair_x
        y = self._crosshair_y

        # Linha horizontal
        self.create_line(
            margin_left, y, w - margin_right, y,
            fill='#ffffff', dash=(2, 2), width=1
        )

        # Linha vertical
        self.create_line(
            x, margin_top, x, h - margin_bot,
            fill='#ffffff', dash=(2, 2), width=1
        )

        # Label de preco
        price = self._y_to_price(y)
        label = f"{price:.3f}"
        self.create_text(
            w - margin_right + 5, y,
            text=label, anchor='w',
            font=self._theme.fonts.mono(8, bold=True),
            fill='#ffffff'
        )

    # =========================================================================
    # EVENTOS
    # =========================================================================

    def _on_click(self, event) -> None:
        """Handler de clique."""
        # Verifica se clicou em algum cluster
        for idx, x1, x2, y1, y2 in self._cluster_positions:
            if x1 <= event.x <= x2 and min(y1, y2) <= event.y <= max(y1, y2):
                self._selected_idx = idx
                if self._on_cluster_click:
                    self._on_cluster_click(idx)
                self.draw()
                return

    def _on_drag(self, event) -> None:
        """Handler de arrastar (pan)."""
        if not hasattr(self, '_drag_start'):
            self._drag_start = (event.x, event.y)
            return

        dx = event.x - self._drag_start[0]
        dy = event.y - self._drag_start[1]

        # Pan horizontal
        if not self._anchor_h and abs(dx) > 5:
            clusters_moved = int(dx * self.config.pan_sens_h)
            if clusters_moved != 0:
                self._view_start = max(0, self._view_start - clusters_moved)
                self._user_scrolled = True
                self._drag_start = (event.x, self._drag_start[1])

        # Pan vertical
        if not self._anchor_v and abs(dy) > 5:
            self._pan_offset_y += dy * self.config.pan_sens_v
            self._drag_start = (self._drag_start[0], event.y)

        self.draw()

    def _on_release(self, event) -> None:
        """Handler de soltar mouse."""
        if hasattr(self, '_drag_start'):
            del self._drag_start

    def _on_mousewheel(self, event) -> None:
        """Handler de scroll (pan horizontal)."""
        if self._anchor_h:
            return

        delta = -1 if event.delta > 0 else 1
        self._view_start = max(0, self._view_start + delta * 3)
        self._user_scrolled = True
        self.draw()

    def _on_ctrl_mousewheel(self, event) -> None:
        """Handler de Ctrl+scroll (zoom vertical)."""
        if self._anchor_v:
            return

        factor = 1.1 if event.delta > 0 else 0.9
        self._zoom_y = max(0.1, min(20.0, self._zoom_y * factor))

        # Recalcula range de precos
        self._fixed_price_range = True
        center_price = (self._price_high + self._price_low) / 2
        half_range = (self._price_high - self._price_low) / 2 / factor
        self._price_high = center_price + half_range
        self._price_low = center_price - half_range

        self.draw()

    def _on_shift_mousewheel(self, event) -> None:
        """Handler de Shift+scroll (zoom horizontal)."""
        factor = 1.1 if event.delta > 0 else 0.9
        self._zoom_x = max(0.1, min(20.0, self._zoom_x * factor))

        # Recalcula view_count
        base = getattr(self, '_base_view_count', 60)
        old_count = self._view_count
        self._view_count = max(5, int(base / self._zoom_x))

        # Recentra
        mid = self._view_start + old_count // 2
        self._view_start = max(0, mid - self._view_count // 2)
        self._user_scrolled = True

        self.draw()

    def _on_motion(self, event) -> None:
        """Handler de movimento do mouse."""
        self._crosshair_x = event.x
        self._crosshair_y = event.y

        if self._crosshair_enabled:
            self.draw()

    def _on_leave(self, event) -> None:
        """Handler de mouse saindo do canvas."""
        if self._crosshair_enabled:
            self.draw()

    def _on_double_click(self, event) -> None:
        """Handler de double click (reset view)."""
        self.reset_view()
