# -*- coding: utf-8 -*-
"""
app.ui.widgets.status_bar - Barra de status inferior

Exibe informacoes em tempo real:
- Spread atual
- Velocidade do mercado
- Metricas do simulador
- Indicador de conexao MT5
"""

import tkinter as tk
from typing import Optional, Dict, Any
from dataclasses import dataclass

from ..base import StyledFrame, StyledLabel
from ..theme import get_theme, Theme


@dataclass
class StatusBarConfig:
    """Configuracao da barra de status."""
    height: int = 24
    padding: int = 4


class StatusBar(StyledFrame):
    """
    Barra de status na parte inferior da janela.

    Exibe metricas em tempo real organizadas em secoes.
    """

    def __init__(
        self,
        parent: tk.Widget,
        config: Optional[StatusBarConfig] = None,
        theme: Optional[Theme] = None,
        **kwargs
    ):
        """
        Inicializa a barra de status.

        Args:
            parent: Widget pai
            config: Configuracao
            theme: Tema visual
        """
        theme = theme or get_theme()
        bg = theme.colors.bg_header
        super().__init__(parent, bg=bg, theme=theme, **kwargs)

        self._config = config or StatusBarConfig()
        self._theme = theme

        # Variaveis para os labels
        self._labels: Dict[str, tk.Label] = {}

        # Cria componentes
        self._create_widgets()

    def _create_widgets(self) -> None:
        """Cria os widgets da barra de status."""
        theme = self._theme
        pad = self._config.padding

        # Frame de conteudo com height fixo
        content = StyledFrame(
            self,
            bg=theme.colors.bg_header,
            theme=theme,
        )
        content.pack(fill='x', padx=pad, pady=pad)

        # =====================================================================
        # SECAO ESQUERDA: Conexao + Spread
        # =====================================================================
        left_frame = StyledFrame(content, bg=theme.colors.bg_header, theme=theme)
        left_frame.pack(side='left', fill='y')

        # Indicador de conexao MT5
        self._lbl_connection = StyledLabel(
            left_frame,
            text="● MT5",
            font=theme.fonts.small_bold,
            bg=theme.colors.bg_header,
            fg=theme.colors.accent_success,
            theme=theme
        )
        self._lbl_connection.pack(side='left', padx=(0, 10))

        # Spread
        self._lbl_spread = StyledLabel(
            left_frame,
            text="Spread: --",
            font=theme.fonts.small,
            bg=theme.colors.bg_header,
            fg=theme.colors.text_secondary,
            theme=theme
        )
        self._lbl_spread.pack(side='left', padx=(0, 10))

        # Ratio S/P
        self._lbl_sp_ratio = StyledLabel(
            left_frame,
            text="S/P: --",
            font=theme.fonts.small,
            bg=theme.colors.bg_header,
            fg=theme.colors.text_secondary,
            theme=theme
        )
        self._lbl_sp_ratio.pack(side='left', padx=(0, 10))

        # Separador
        sep1 = StyledFrame(left_frame, bg=theme.colors.border, theme=theme)
        sep1.configure(width=1)
        sep1.pack(side='left', fill='y', padx=10)

        # =====================================================================
        # SECAO CENTRAL: Velocidade + Metricas
        # =====================================================================
        center_frame = StyledFrame(content, bg=theme.colors.bg_header, theme=theme)
        center_frame.pack(side='left', fill='y')

        # Velocidade
        self._lbl_speed = StyledLabel(
            center_frame,
            text="Vel: --s",
            font=theme.fonts.small,
            bg=theme.colors.bg_header,
            fg=theme.colors.text_secondary,
            theme=theme
        )
        self._lbl_speed.pack(side='left', padx=(0, 10))

        # Delta por minuto
        self._lbl_delta_min = StyledLabel(
            center_frame,
            text="D/m: --",
            font=theme.fonts.small,
            bg=theme.colors.bg_header,
            fg=theme.colors.text_secondary,
            theme=theme
        )
        self._lbl_delta_min.pack(side='left', padx=(0, 10))

        # Retrace safety margin
        self._lbl_retrace = StyledLabel(
            center_frame,
            text="Ret: --",
            font=theme.fonts.small,
            bg=theme.colors.bg_header,
            fg=theme.colors.text_secondary,
            theme=theme
        )
        self._lbl_retrace.pack(side='left', padx=(0, 10))

        # =====================================================================
        # SECAO DIREITA: Simulador + Day Count
        # =====================================================================
        right_frame = StyledFrame(content, bg=theme.colors.bg_header, theme=theme)
        right_frame.pack(side='right', fill='y')

        # Contador de clusters do dia
        self._lbl_day_count = StyledLabel(
            right_frame,
            text="Clusters: --",
            font=theme.fonts.small,
            bg=theme.colors.bg_header,
            fg=theme.colors.text_secondary,
            theme=theme
        )
        self._lbl_day_count.pack(side='right', padx=(10, 0))

        # Separador
        sep2 = StyledFrame(right_frame, bg=theme.colors.border, theme=theme)
        sep2.configure(width=1)
        sep2.pack(side='right', fill='y', padx=10)

        # Stats do simulador
        self._lbl_sim_stats = StyledLabel(
            right_frame,
            text="SIM: --",
            font=theme.fonts.small,
            bg=theme.colors.bg_header,
            fg=theme.colors.text_secondary,
            theme=theme
        )
        self._lbl_sim_stats.pack(side='right', padx=(10, 0))

    # =========================================================================
    # METODOS PUBLICOS
    # =========================================================================

    def set_connection_status(self, connected: bool) -> None:
        """Define status de conexao MT5."""
        if connected:
            self._lbl_connection.configure(
                text="● MT5",
                fg=self._theme.colors.accent_success
            )
        else:
            self._lbl_connection.configure(
                text="○ MT5",
                fg=self._theme.colors.accent_danger
            )

    def set_spread(self, spread: float) -> None:
        """Define spread atual."""
        self._lbl_spread.configure(text=f"Spread: {spread:.3f}")

    def set_sp_ratio(self, ratio: float, color: Optional[str] = None) -> None:
        """Define ratio spread/step."""
        if color is None:
            if ratio < 0.5:
                color = self._theme.colors.accent_success
            elif ratio < 1.2:
                color = self._theme.colors.accent_warning
            else:
                color = self._theme.colors.accent_danger
        self._lbl_sp_ratio.configure(text=f"S/P: {ratio:.2f}", fg=color)

    def set_speed(self, speed_sec: float, color: Optional[str] = None) -> None:
        """Define velocidade em segundos por cluster."""
        if color is None:
            if speed_sec > 60:
                color = self._theme.colors.accent_success
            elif speed_sec > 15:
                color = self._theme.colors.accent_info
            elif speed_sec > 5:
                color = self._theme.colors.accent_warning
            else:
                color = self._theme.colors.accent_danger
        self._lbl_speed.configure(text=f"Vel: {speed_sec:.1f}s", fg=color)

    def set_delta_per_min(self, delta_min: float, color: Optional[str] = None) -> None:
        """Define delta por minuto."""
        if color is None:
            if delta_min < 3000:
                color = self._theme.colors.accent_success
            elif delta_min < 8000:
                color = self._theme.colors.accent_info
            elif delta_min < 15000:
                color = self._theme.colors.accent_warning
            else:
                color = self._theme.colors.accent_danger

        if delta_min >= 1000:
            text = f"D/m: {delta_min/1000:.1f}K"
        else:
            text = f"D/m: {delta_min:.0f}"
        self._lbl_delta_min.configure(text=text, fg=color)

    def set_retrace_margin(self, margin: float, color: Optional[str] = None) -> None:
        """Define margem de seguranca do retrace."""
        if color is None:
            if margin >= 3.0:
                color = self._theme.colors.accent_success
            elif margin >= 1.5:
                color = self._theme.colors.accent_warning
            elif margin >= 1.0:
                color = '#ff8800'  # laranja
            else:
                color = self._theme.colors.accent_danger
        self._lbl_retrace.configure(text=f"Ret: {margin:.1f}x", fg=color)

    def set_day_cluster_count(self, count: int, date_str: str = "") -> None:
        """Define contador de clusters do dia."""
        if date_str:
            self._lbl_day_count.configure(text=f"Clusters ({date_str}): {count}")
        else:
            self._lbl_day_count.configure(text=f"Clusters: {count}")

    def set_sim_stats(
        self,
        open_count: int = 0,
        wins: int = 0,
        losses: int = 0,
        win_rate: Optional[float] = None
    ) -> None:
        """Define estatisticas do simulador."""
        if win_rate is not None:
            text = f"OP:{open_count} W:{wins} L:{losses} ({win_rate:.0f}%)"
        else:
            total = wins + losses
            if total > 0:
                wr = wins / total * 100
                text = f"OP:{open_count} W:{wins} L:{losses} ({wr:.0f}%)"
            else:
                text = f"OP:{open_count} W:{wins} L:{losses}"

        # Cor baseada no win rate
        if wins > losses:
            fg = self._theme.colors.accent_success
        elif losses > wins:
            fg = self._theme.colors.accent_danger
        else:
            fg = self._theme.colors.text_secondary

        self._lbl_sim_stats.configure(text=text, fg=fg)

    def set_paused_warning(self, message: str) -> None:
        """Exibe aviso de pausado (substitui metricas)."""
        self._lbl_speed.configure(
            text=message,
            fg=self._theme.colors.accent_warning
        )
