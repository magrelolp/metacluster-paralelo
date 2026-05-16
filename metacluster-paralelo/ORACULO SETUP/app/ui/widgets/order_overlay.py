# -*- coding: utf-8 -*-
"""
app.ui.widgets.order_overlay - Overlay de ordens no grafico

Responsavel por desenhar:
- Linhas de entrada (entry)
- Linhas de TP/SL
- Marcadores de WIN/LOSS
- Ordens virtuais e reais
- Ordens de replay (do log)
"""

import tkinter as tk
from typing import Optional, List, Dict, Any, Tuple
from dataclasses import dataclass
from enum import Enum

from ..theme import get_theme, Theme


class OrderDrawStatus(Enum):
    """Status da ordem."""
    OPEN = 'OPEN'
    WIN = 'WIN'
    LOSS = 'LOSS'


class OrderType(Enum):
    """Tipo de ordem."""
    VIRTUAL = 'VIRTUAL'
    REAL = 'REAL'
    REPLAY = 'REPLAY'


@dataclass
class OrderDrawData:
    """Dados de uma ordem para desenho."""
    order_id: str
    direction: str  # 'BUY' ou 'SELL'
    entry_price: float
    tp_price: float
    sl_price: float
    status: OrderDrawStatus
    order_type: OrderType
    opened_idx: int  # indice do cluster de abertura
    closed_idx: Optional[int] = None  # indice do cluster de fechamento
    closed_price: Optional[float] = None
    strategy_name: str = ""


class OrderOverlay:
    """
    Desenha ordens em um canvas.

    Nao e um widget proprio, mas uma classe helper que desenha
    sobre um canvas existente.
    """

    def __init__(
        self,
        canvas: tk.Canvas,
        theme: Optional[Theme] = None,
    ):
        """
        Inicializa o overlay.

        Args:
            canvas: Canvas onde desenhar
            theme: Tema visual
        """
        self._canvas = canvas
        self._theme = theme or get_theme()

        # Tags para limpeza
        self._tag = 'order_overlay'

    def clear(self) -> None:
        """Remove todos os elementos de ordem do canvas."""
        self._canvas.delete(self._tag)

    def draw_order(
        self,
        order: OrderDrawData,
        idx_to_x: callable,
        price_to_y: callable,
        bar_w: float,
        canvas_width: int,
    ) -> None:
        """
        Desenha uma ordem no canvas.

        Args:
            order: Dados da ordem
            idx_to_x: Funcao idx -> x
            price_to_y: Funcao price -> y
            bar_w: Largura de um cluster
            canvas_width: Largura total do canvas
        """
        c = self._canvas
        theme = self._theme

        # Determina cores baseado no tipo
        if order.order_type == OrderType.REPLAY:
            entry_color = '#00ddff'  # ciano
            tp_color = '#44ffaa'
            sl_color = '#ff66aa'
            dash_pattern = (8, 4)
            prefix = 'R'
        elif order.order_type == OrderType.REAL:
            entry_color = '#ff8888'
            tp_color = '#88ff88'
            sl_color = '#ff4444'
            dash_pattern = (4, 2)
            prefix = 'M'  # MT5
        else:  # VIRTUAL
            entry_color = '#ffffff'
            tp_color = '#44ff88'
            sl_color = '#ff4444'
            dash_pattern = (6, 3)
            prefix = ''

        # Posicoes
        x_start = idx_to_x(order.opened_idx)
        y_entry = price_to_y(order.entry_price)
        y_tp = price_to_y(order.tp_price)
        y_sl = price_to_y(order.sl_price)

        # Fim das linhas
        if order.closed_idx is not None:
            x_end = idx_to_x(order.closed_idx)
        elif order.order_type == OrderType.REPLAY:
            # Replay: linhas curtas
            x_end = x_start + max(bar_w * 4, 30)
        else:
            # Ate a borda direita
            x_end = canvas_width

        # Linha de entrada
        c.create_line(
            x_start, y_entry, x_end, y_entry,
            fill=entry_color,
            dash=dash_pattern,
            width=1,
            tags=self._tag
        )

        # Marcador de direcao
        dir_text = f"{prefix}{'B' if order.direction == 'BUY' else 'S'}"
        c.create_text(
            x_start - 15, y_entry,
            text=dir_text,
            font=('Consolas', 8, 'bold'),
            fill=entry_color,
            anchor='e',
            tags=self._tag
        )

        # Texto da estrategia
        if order.strategy_name:
            if order.order_type == OrderType.REPLAY:
                status_prefix = f"REPLAY [{order.status.value}]: "
                if order.status == OrderDrawStatus.WIN:
                    text_color = '#44ff44'
                elif order.status == OrderDrawStatus.LOSS:
                    text_color = '#ff4444'
                else:
                    text_color = '#ffaa00'
            else:
                status_prefix = ""
                text_color = entry_color

            c.create_text(
                x_start + 5, y_entry - 10,
                text=f"{status_prefix}{order.strategy_name}",
                font=('Consolas', 8),
                fill=text_color,
                anchor='w',
                tags=self._tag
            )

        # Linhas TP/SL (apenas se ordem ainda aberta ou para contexto)
        if order.status == OrderDrawStatus.OPEN or order.order_type == OrderType.REPLAY:
            # TP
            c.create_line(
                x_start, y_tp, x_end, y_tp,
                fill=tp_color,
                dash=dash_pattern,
                width=1,
                tags=self._tag
            )
            c.create_text(
                x_end + 5, y_tp,
                text=f"TP {order.tp_price:.3f}",
                font=('Consolas', 7),
                fill=tp_color,
                anchor='w',
                tags=self._tag
            )

            # SL
            c.create_line(
                x_start, y_sl, x_end, y_sl,
                fill=sl_color,
                dash=dash_pattern,
                width=1,
                tags=self._tag
            )
            c.create_text(
                x_end + 5, y_sl,
                text=f"SL {order.sl_price:.3f}",
                font=('Consolas', 7),
                fill=sl_color,
                anchor='w',
                tags=self._tag
            )

        # Marcador de fechamento (WIN/LOSS)
        if order.status != OrderDrawStatus.OPEN and order.closed_price is not None:
            y_closed = price_to_y(order.closed_price)
            x_closed = x_end if order.closed_idx else x_start + 50

            if order.status == OrderDrawStatus.WIN:
                fill_color = theme.colors.accent_success
            else:
                fill_color = theme.colors.accent_danger

            # Contorno para replay
            outline_color = '#00ddff' if order.order_type == OrderType.REPLAY else '#ffffff'

            # Bolinha
            radius = 5
            c.create_oval(
                x_closed - radius, y_closed - radius,
                x_closed + radius, y_closed + radius,
                fill=fill_color,
                outline=outline_color,
                width=2,
                tags=self._tag
            )

    def draw_orders(
        self,
        orders: List[OrderDrawData],
        idx_to_x: callable,
        price_to_y: callable,
        bar_w: float,
        canvas_width: int,
        view_start: int,
        view_count: int,
    ) -> None:
        """
        Desenha multiplas ordens, filtrando por visibilidade.

        Args:
            orders: Lista de ordens
            idx_to_x: Funcao idx -> x
            price_to_y: Funcao price -> y
            bar_w: Largura de um cluster
            canvas_width: Largura total do canvas
            view_start: Indice inicial visivel
            view_count: Quantidade de clusters visiveis
        """
        self.clear()

        view_end = view_start + view_count

        for order in orders:
            # Filtra ordens fora da area visivel
            order_start = order.opened_idx
            order_end = order.closed_idx if order.closed_idx else float('inf')

            # Ordem e visivel se sobrepoe a area de visualizacao
            if order_end < view_start or order_start > view_end:
                continue

            self.draw_order(order, idx_to_x, price_to_y, bar_w, canvas_width)


def create_order_draw_data(
    order_dict: Dict[str, Any],
    order_type: OrderType = OrderType.VIRTUAL,
) -> OrderDrawData:
    """
    Cria OrderDrawData a partir de um dict de ordem.

    Args:
        order_dict: Dict com dados da ordem
        order_type: Tipo da ordem

    Returns:
        OrderDrawData pronto para desenho
    """
    status_map = {
        'OPEN': OrderDrawStatus.OPEN,
        'WIN': OrderDrawStatus.WIN,
        'LOSS': OrderDrawStatus.LOSS,
    }

    return OrderDrawData(
        order_id=order_dict.get('id', ''),
        direction=order_dict.get('direction', 'BUY'),
        entry_price=order_dict.get('entry', 0),
        tp_price=order_dict.get('tp', 0),
        sl_price=order_dict.get('sl', 0),
        status=status_map.get(order_dict.get('status', 'OPEN'), OrderDrawStatus.OPEN),
        order_type=order_type,
        opened_idx=order_dict.get('opened_idx', 0),
        closed_idx=order_dict.get('closed_idx'),
        closed_price=order_dict.get('closed_price'),
        strategy_name=order_dict.get('strategy', ''),
    )
