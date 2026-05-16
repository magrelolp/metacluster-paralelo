# -*- coding: utf-8 -*-
"""
app.ui.base - Classes base para widgets

Fornece classes base para widgets customizados do MetaCluster.
Abstrai detalhes do Tkinter para facilitar manutencao e portabilidade.
"""

import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, Dict, Any, List, Tuple
from dataclasses import dataclass

from .theme import get_theme, Theme, blend_color


class BaseWidget:
    """
    Classe base para widgets customizados.

    Fornece metodos comuns para configuracao de estilo,
    tooltips e gerenciamento de estado.
    """

    def __init__(self, parent: tk.Widget, theme: Optional[Theme] = None):
        self.parent = parent
        self.theme = theme or get_theme()
        self._tooltip_window: Optional[tk.Toplevel] = None
        self._tooltip_text: str = ''
        self._is_destroyed: bool = False

    def add_tooltip(self, widget: tk.Widget, text: str, delay: int = 500) -> None:
        """
        Adiciona tooltip a um widget.

        Args:
            widget: Widget alvo
            text: Texto do tooltip
            delay: Delay em ms antes de mostrar
        """
        def show_tooltip(event):
            if self._is_destroyed:
                return
            self._tooltip_text = text
            self._schedule_tooltip(widget, delay)

        def hide_tooltip(event):
            self._hide_tooltip()

        widget.bind('<Enter>', show_tooltip, add='+')
        widget.bind('<Leave>', hide_tooltip, add='+')
        widget.bind('<Button-1>', hide_tooltip, add='+')

    def _schedule_tooltip(self, widget: tk.Widget, delay: int) -> None:
        """Agenda exibicao do tooltip."""
        if hasattr(self, '_tooltip_job'):
            widget.after_cancel(self._tooltip_job)
        self._tooltip_job = widget.after(delay, lambda: self._show_tooltip(widget))

    def _show_tooltip(self, widget: tk.Widget) -> None:
        """Exibe o tooltip."""
        if self._is_destroyed or not self._tooltip_text:
            return

        self._hide_tooltip()

        try:
            x = widget.winfo_rootx() + 10
            y = widget.winfo_rooty() + widget.winfo_height() + 5

            self._tooltip_window = tk.Toplevel(widget)
            self._tooltip_window.wm_overrideredirect(True)
            self._tooltip_window.wm_geometry(f'+{x}+{y}')
            self._tooltip_window.attributes('-topmost', True)

            label = tk.Label(
                self._tooltip_window,
                text=self._tooltip_text,
                justify='left',
                background=self.theme.colors.bg_tooltip,
                foreground=self.theme.colors.text_primary,
                relief='solid',
                borderwidth=1,
                font=self.theme.fonts.ui(self.theme.fonts.size_small),
                padx=6,
                pady=3,
                wraplength=300,
            )
            label.pack()
        except tk.TclError:
            pass

    def _hide_tooltip(self) -> None:
        """Esconde o tooltip."""
        if self._tooltip_window:
            try:
                self._tooltip_window.destroy()
            except tk.TclError:
                pass
            self._tooltip_window = None

    def destroy(self) -> None:
        """Destroi o widget e limpa recursos."""
        self._is_destroyed = True
        self._hide_tooltip()


class StyledFrame(tk.Frame, BaseWidget):
    """
    Frame com estilo dark padrao.

    Herda de tk.Frame e adiciona estilizacao automatica.
    """

    def __init__(
        self,
        parent: tk.Widget,
        bg: Optional[str] = None,
        theme: Optional[Theme] = None,
        **kwargs
    ):
        theme = theme or get_theme()
        bg = bg or theme.colors.bg_main

        tk.Frame.__init__(self, parent, bg=bg, **kwargs)
        BaseWidget.__init__(self, parent, theme)


class StyledLabel(tk.Label, BaseWidget):
    """
    Label com estilo dark padrao.
    """

    def __init__(
        self,
        parent: tk.Widget,
        text: str = '',
        fg: Optional[str] = None,
        bg: Optional[str] = None,
        font: Optional[tuple] = None,
        theme: Optional[Theme] = None,
        **kwargs
    ):
        theme = theme or get_theme()
        fg = fg or theme.colors.text_primary
        bg = bg or theme.colors.bg_main
        font = font or theme.fonts.ui()

        tk.Label.__init__(
            self, parent,
            text=text, fg=fg, bg=bg, font=font,
            **kwargs
        )
        BaseWidget.__init__(self, parent, theme)


class StyledButton(tk.Button, BaseWidget):
    """
    Botao com estilo dark padrao e efeitos de hover.
    """

    def __init__(
        self,
        parent: tk.Widget,
        text: str = '',
        command: Optional[Callable] = None,
        style: str = 'secondary',  # primary, secondary, danger, success
        theme: Optional[Theme] = None,
        **kwargs
    ):
        theme = theme or get_theme()

        # Cores baseadas no estilo
        if style == 'primary':
            bg = theme.colors.btn_primary_bg
            fg = theme.colors.btn_primary_fg
        elif style == 'danger':
            bg = theme.colors.btn_danger_bg
            fg = theme.colors.btn_danger_fg
        elif style == 'success':
            bg = theme.colors.btn_success_bg
            fg = theme.colors.btn_success_fg
        else:  # secondary
            bg = theme.colors.btn_secondary_bg
            fg = theme.colors.btn_secondary_fg

        self._bg_normal = bg
        self._bg_hover = self._lighten_color(bg, 20)
        self._bg_active = self._darken_color(bg, 10)

        tk.Button.__init__(
            self, parent,
            text=text,
            command=command,
            bg=bg,
            fg=fg,
            activebackground=self._bg_active,
            activeforeground=fg,
            relief='flat',
            borderwidth=0,
            font=theme.fonts.ui(bold=True),
            cursor='hand2',
            padx=theme.padding_normal,
            pady=theme.padding_small,
            **kwargs
        )
        BaseWidget.__init__(self, parent, theme)

        # Bind hover effects
        self.bind('<Enter>', self._on_enter)
        self.bind('<Leave>', self._on_leave)

    def _on_enter(self, event) -> None:
        """Efeito de hover."""
        self.configure(bg=self._bg_hover)

    def _on_leave(self, event) -> None:
        """Remove efeito de hover."""
        self.configure(bg=self._bg_normal)

    @staticmethod
    def _lighten_color(color: str, percent: int) -> str:
        """Clareia uma cor."""
        try:
            r = min(255, int(color[1:3], 16) + percent)
            g = min(255, int(color[3:5], 16) + percent)
            b = min(255, int(color[5:7], 16) + percent)
            return f'#{r:02x}{g:02x}{b:02x}'
        except (ValueError, IndexError):
            return color

    @staticmethod
    def _darken_color(color: str, percent: int) -> str:
        """Escurece uma cor."""
        try:
            r = max(0, int(color[1:3], 16) - percent)
            g = max(0, int(color[3:5], 16) - percent)
            b = max(0, int(color[5:7], 16) - percent)
            return f'#{r:02x}{g:02x}{b:02x}'
        except (ValueError, IndexError):
            return color


class StyledEntry(tk.Entry, BaseWidget):
    """
    Entry (campo de texto) com estilo dark padrao.
    """

    def __init__(
        self,
        parent: tk.Widget,
        textvariable: Optional[tk.StringVar] = None,
        width: int = 20,
        theme: Optional[Theme] = None,
        **kwargs
    ):
        theme = theme or get_theme()

        tk.Entry.__init__(
            self, parent,
            textvariable=textvariable,
            width=width,
            bg=theme.colors.bg_input,
            fg=theme.colors.text_primary,
            insertbackground=theme.colors.text_primary,
            relief='flat',
            font=theme.fonts.mono(),
            highlightthickness=1,
            highlightcolor=theme.colors.border,
            highlightbackground=theme.colors.bg_header,
            **kwargs
        )
        BaseWidget.__init__(self, parent, theme)


class StyledCheckbutton(tk.Checkbutton, BaseWidget):
    """
    Checkbutton com estilo dark padrao.
    """

    def __init__(
        self,
        parent: tk.Widget,
        text: str = '',
        variable: Optional[tk.BooleanVar] = None,
        command: Optional[Callable] = None,
        theme: Optional[Theme] = None,
        **kwargs
    ):
        theme = theme or get_theme()

        tk.Checkbutton.__init__(
            self, parent,
            text=text,
            variable=variable,
            command=command,
            bg=theme.colors.bg_main,
            fg=theme.colors.text_primary,
            activebackground=theme.colors.bg_main,
            activeforeground=theme.colors.text_accent,
            selectcolor=theme.colors.bg_input,
            font=theme.fonts.ui(),
            relief='flat',
            **kwargs
        )
        BaseWidget.__init__(self, parent, theme)


class StyledCanvas(tk.Canvas, BaseWidget):
    """
    Canvas com estilo dark padrao.

    Usado para desenho do grafico de clusters.
    """

    def __init__(
        self,
        parent: tk.Widget,
        width: int = 800,
        height: int = 600,
        theme: Optional[Theme] = None,
        **kwargs
    ):
        theme = theme or get_theme()

        tk.Canvas.__init__(
            self, parent,
            width=width,
            height=height,
            bg=theme.colors.bg_main,
            highlightthickness=0,
            **kwargs
        )
        BaseWidget.__init__(self, parent, theme)


class ScrollableFrame(StyledFrame):
    """
    Frame com scroll vertical.

    Util para listas longas de controles.
    """

    def __init__(
        self,
        parent: tk.Widget,
        theme: Optional[Theme] = None,
        **kwargs
    ):
        theme = theme or get_theme()
        super().__init__(parent, theme=theme, **kwargs)

        # Canvas para scroll
        self._canvas = tk.Canvas(
            self,
            bg=theme.colors.bg_main,
            highlightthickness=0,
        )

        # Scrollbar
        self._scrollbar = ttk.Scrollbar(
            self,
            orient='vertical',
            command=self._canvas.yview,
        )

        # Frame interno
        self.inner = StyledFrame(self._canvas, theme=theme)

        # Configura scroll
        self._canvas.configure(yscrollcommand=self._scrollbar.set)
        self._canvas_window = self._canvas.create_window(
            (0, 0),
            window=self.inner,
            anchor='nw',
        )

        # Layout
        self._scrollbar.pack(side='right', fill='y')
        self._canvas.pack(side='left', fill='both', expand=True)

        # Bindings
        self.inner.bind('<Configure>', self._on_frame_configure)
        self._canvas.bind('<Configure>', self._on_canvas_configure)
        self._canvas.bind_all('<MouseWheel>', self._on_mousewheel)

    def _on_frame_configure(self, event) -> None:
        """Atualiza regiao de scroll."""
        self._canvas.configure(scrollregion=self._canvas.bbox('all'))

    def _on_canvas_configure(self, event) -> None:
        """Ajusta largura do frame interno."""
        self._canvas.itemconfig(self._canvas_window, width=event.width)

    def _on_mousewheel(self, event) -> None:
        """Scroll com roda do mouse."""
        self._canvas.yview_scroll(int(-1 * (event.delta / 120)), 'units')


@dataclass
class MenuItem:
    """Item de menu (para menus dropdown)."""
    label: str
    command: Optional[Callable] = None
    separator: bool = False
    submenu: Optional[List['MenuItem']] = None


class DropdownMenu:
    """
    Menu dropdown customizado com estilo dark.

    Alternativa ao tk.Menu padrao com melhor aparencia.
    """

    def __init__(
        self,
        parent: tk.Widget,
        items: List[MenuItem],
        theme: Optional[Theme] = None,
    ):
        self.parent = parent
        self.items = items
        self.theme = theme or get_theme()
        self._window: Optional[tk.Toplevel] = None

    def show(self, x: int, y: int) -> None:
        """Exibe o menu na posicao especificada."""
        self.hide()

        self._window = tk.Toplevel(self.parent)
        self._window.wm_overrideredirect(True)
        self._window.wm_geometry(f'+{x}+{y}')
        self._window.attributes('-topmost', True)

        frame = tk.Frame(
            self._window,
            bg=self.theme.colors.bg_panel,
            relief='solid',
            borderwidth=1,
        )
        frame.pack()

        for item in self.items:
            if item.separator:
                sep = tk.Frame(frame, height=1, bg=self.theme.colors.border)
                sep.pack(fill='x', padx=4, pady=2)
            else:
                btn = tk.Label(
                    frame,
                    text=item.label,
                    bg=self.theme.colors.bg_panel,
                    fg=self.theme.colors.text_primary,
                    font=self.theme.fonts.ui(),
                    anchor='w',
                    padx=12,
                    pady=4,
                    cursor='hand2',
                )
                btn.pack(fill='x')

                # Bind hover
                btn.bind('<Enter>', lambda e, b=btn: b.configure(
                    bg=self.theme.colors.bg_header))
                btn.bind('<Leave>', lambda e, b=btn: b.configure(
                    bg=self.theme.colors.bg_panel))

                # Bind click
                if item.command:
                    btn.bind('<Button-1>', lambda e, cmd=item.command: (
                        self.hide(), cmd()))

        # Fecha ao clicar fora
        self._window.bind('<FocusOut>', lambda e: self.hide())

    def hide(self) -> None:
        """Esconde o menu."""
        if self._window:
            try:
                self._window.destroy()
            except tk.TclError:
                pass
            self._window = None
