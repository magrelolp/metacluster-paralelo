# -*- coding: utf-8 -*-
"""
app.ui.widgets.cluster_info - Popup de informacoes do cluster

Exibe detalhes de um cluster quando clicado:
- OHLC
- Volume ASK/BID
- Delta
- POC
- Contagem de niveis
- Horario de abertura/fechamento
"""

import tkinter as tk
from tkinter import ttk
from typing import Optional, Dict, Any
from dataclasses import dataclass
from datetime import datetime

from ..theme import get_theme, Theme


@dataclass
class ClusterInfo:
    """Dados de um cluster para exibicao."""
    idx: int
    day_id: Optional[int]
    t_open: datetime
    t_close: Optional[datetime]
    open_price: float
    high_price: float
    low_price: float
    close_price: float
    ask_vol: int
    bid_vol: int
    delta: int
    poc: float
    count: int
    is_forming: bool = False


class ClusterInfoPopup:
    """
    Popup modal que exibe informacoes detalhadas de um cluster.
    """

    def __init__(
        self,
        parent: tk.Widget,
        cluster_info: ClusterInfo,
        theme: Optional[Theme] = None,
        on_close: Optional[callable] = None,
    ):
        """
        Inicializa o popup de informacoes.

        Args:
            parent: Widget pai
            cluster_info: Dados do cluster
            theme: Tema visual
            on_close: Callback ao fechar
        """
        self._theme = theme or get_theme()
        self._on_close = on_close

        # Cria janela toplevel
        self.popup = tk.Toplevel(parent)
        self.popup.title(f"Cluster #{cluster_info.idx}")
        self.popup.configure(bg=self._theme.colors.bg_primary)
        self.popup.resizable(True, True)

        # Posiciona no centro da janela pai
        self._center_on_parent(parent)

        # Cria conteudo
        self._create_content(cluster_info)

        # Bindings
        self.popup.bind('<Escape>', lambda e: self.close())
        self.popup.protocol("WM_DELETE_WINDOW", self.close)

        # Torna modal
        self.popup.transient(parent)
        self.popup.grab_set()

    def _center_on_parent(self, parent: tk.Widget) -> None:
        """Centraliza popup na janela pai."""
        self.popup.update_idletasks()
        pw = 240
        ph = 360
        parent_x = parent.winfo_rootx()
        parent_y = parent.winfo_rooty()
        parent_w = parent.winfo_width()
        x = parent_x + (parent_w // 2) - (pw // 2)
        y = parent_y + 100
        self.popup.geometry(f"{pw}x{ph}+{x}+{y}")

    def _create_content(self, info: ClusterInfo) -> None:
        """Cria o conteudo do popup."""
        theme = self._theme
        bg = theme.colors.bg_primary
        fg = theme.colors.text_primary
        fg_muted = theme.colors.text_secondary
        accent = theme.colors.accent_primary

        # Frame principal com padding
        main = tk.Frame(self.popup, bg=bg)
        main.pack(fill='both', expand=True, padx=10, pady=10)

        # Header
        header_frame = tk.Frame(main, bg=theme.colors.bg_header)
        header_frame.pack(fill='x', pady=(0, 10))

        if info.is_forming:
            title = "FORMING"
            title_color = accent
        else:
            title = f"Cluster #{info.idx}"
            title_color = fg

        tk.Label(
            header_frame,
            text=title,
            font=theme.fonts.title,
            bg=theme.colors.bg_header,
            fg=title_color
        ).pack(pady=8)

        # Day ID
        if info.day_id is not None:
            id_frame = tk.Frame(main, bg=bg)
            id_frame.pack(fill='x', pady=2)
            tk.Label(id_frame, text="ID:", font=theme.fonts.small,
                     bg=bg, fg=fg_muted, width=12, anchor='e').pack(side='left')
            tk.Label(id_frame, text=str(info.day_id), font=theme.fonts.small_bold,
                     bg=bg, fg='#ffcc66').pack(side='left', padx=(4, 0))

        # Horarios
        time_frame = tk.Frame(main, bg=bg)
        time_frame.pack(fill='x', pady=2)
        tk.Label(time_frame, text="Abertura:", font=theme.fonts.small,
                 bg=bg, fg=fg_muted, width=12, anchor='e').pack(side='left')
        tk.Label(time_frame, text=info.t_open.strftime('%H:%M:%S'),
                 font=theme.fonts.small, bg=bg, fg=fg).pack(side='left', padx=(4, 0))

        if info.t_close and not info.is_forming:
            close_frame = tk.Frame(main, bg=bg)
            close_frame.pack(fill='x', pady=2)
            tk.Label(close_frame, text="Fechamento:", font=theme.fonts.small,
                     bg=bg, fg=fg_muted, width=12, anchor='e').pack(side='left')
            tk.Label(close_frame, text=info.t_close.strftime('%H:%M:%S'),
                     font=theme.fonts.small, bg=bg, fg=fg).pack(side='left', padx=(4, 0))

        # Separador
        tk.Frame(main, bg=theme.colors.border, height=1).pack(fill='x', pady=8)

        # OHLC
        ohlc_data = [
            ("Abertura:", f"{info.open_price:.3f}"),
            ("Maxima:", f"{info.high_price:.3f}"),
            ("Minima:", f"{info.low_price:.3f}"),
            ("Fechamento:", f"{info.close_price:.3f}"),
        ]

        for label, value in ohlc_data:
            row = tk.Frame(main, bg=bg)
            row.pack(fill='x', pady=1)
            tk.Label(row, text=label, font=theme.fonts.small,
                     bg=bg, fg=fg_muted, width=12, anchor='e').pack(side='left')
            tk.Label(row, text=value, font=theme.fonts.small,
                     bg=bg, fg=fg).pack(side='left', padx=(4, 0))

        # Separador
        tk.Frame(main, bg=theme.colors.border, height=1).pack(fill='x', pady=8)

        # Volumes
        vol_frame = tk.Frame(main, bg=bg)
        vol_frame.pack(fill='x', pady=2)
        tk.Label(vol_frame, text="ASK:", font=theme.fonts.small,
                 bg=bg, fg=fg_muted, width=12, anchor='e').pack(side='left')
        tk.Label(vol_frame, text=self._format_volume(info.ask_vol),
                 font=theme.fonts.small_bold, bg=bg, fg=theme.colors.accent_info).pack(side='left', padx=(4, 0))

        bid_frame = tk.Frame(main, bg=bg)
        bid_frame.pack(fill='x', pady=2)
        tk.Label(bid_frame, text="BID:", font=theme.fonts.small,
                 bg=bg, fg=fg_muted, width=12, anchor='e').pack(side='left')
        tk.Label(bid_frame, text=self._format_volume(info.bid_vol),
                 font=theme.fonts.small_bold, bg=bg, fg=theme.colors.accent_danger).pack(side='left', padx=(4, 0))

        delta_frame = tk.Frame(main, bg=bg)
        delta_frame.pack(fill='x', pady=2)
        tk.Label(delta_frame, text="Delta:", font=theme.fonts.small,
                 bg=bg, fg=fg_muted, width=12, anchor='e').pack(side='left')
        delta_color = theme.colors.accent_info if info.delta > 0 else theme.colors.accent_danger
        delta_text = f"+{info.delta}" if info.delta > 0 else str(info.delta)
        tk.Label(delta_frame, text=delta_text,
                 font=theme.fonts.small_bold, bg=bg, fg=delta_color).pack(side='left', padx=(4, 0))

        # POC
        poc_frame = tk.Frame(main, bg=bg)
        poc_frame.pack(fill='x', pady=2)
        tk.Label(poc_frame, text="POC:", font=theme.fonts.small,
                 bg=bg, fg=fg_muted, width=12, anchor='e').pack(side='left')
        tk.Label(poc_frame, text=f"{info.poc:.3f}",
                 font=theme.fonts.small_bold, bg=bg, fg='#ffcc00').pack(side='left', padx=(4, 0))

        # Count
        count_frame = tk.Frame(main, bg=bg)
        count_frame.pack(fill='x', pady=2)
        tk.Label(count_frame, text="Ticks:", font=theme.fonts.small,
                 bg=bg, fg=fg_muted, width=12, anchor='e').pack(side='left')
        tk.Label(count_frame, text=str(info.count),
                 font=theme.fonts.small, bg=bg, fg=fg).pack(side='left', padx=(4, 0))

        # Botao fechar
        tk.Button(
            main,
            text="Fechar",
            command=self.close,
            font=theme.fonts.button,
            bg=theme.colors.btn_secondary_bg,
            fg=theme.colors.btn_secondary_fg,
            activebackground=theme.colors.btn_secondary_hover,
            activeforeground=theme.colors.btn_secondary_fg,
            relief='flat',
            cursor='hand2'
        ).pack(pady=(16, 0))

    def _format_volume(self, vol: int) -> str:
        """Formata volume com K para milhares."""
        if vol >= 1000:
            return f"{vol/1000:.1f}K"
        return str(vol)

    def close(self) -> None:
        """Fecha o popup."""
        self.popup.grab_release()
        self.popup.destroy()
        if self._on_close:
            self._on_close()


def show_cluster_info(
    parent: tk.Widget,
    cluster: Dict[str, Any],
    day_id: Optional[int] = None,
    theme: Optional[Theme] = None,
) -> ClusterInfoPopup:
    """
    Funcao utilitaria para exibir popup de cluster.

    Args:
        parent: Widget pai
        cluster: Dict com dados do cluster (formato adapt_clusters)
        day_id: ID do dia do cluster
        theme: Tema visual

    Returns:
        Instancia do popup
    """
    info = ClusterInfo(
        idx=cluster.get('idx', 0),
        day_id=day_id,
        t_open=cluster.get('t_open', datetime.now()),
        t_close=cluster.get('t_close'),
        open_price=cluster.get('open', 0),
        high_price=cluster.get('high', 0),
        low_price=cluster.get('low', 0),
        close_price=cluster.get('close', 0),
        ask_vol=cluster.get('ask_vol', cluster.get('ask', 0)),
        bid_vol=cluster.get('bid_vol', cluster.get('bid', 0)),
        delta=cluster.get('delta', 0),
        poc=cluster.get('poc', 0),
        count=cluster.get('count', 0),
        is_forming=cluster.get('_forming', False),
    )
    return ClusterInfoPopup(parent, info, theme)
