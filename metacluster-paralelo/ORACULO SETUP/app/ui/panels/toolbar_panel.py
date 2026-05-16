# -*- coding: utf-8 -*-
"""
app.ui.panels.toolbar_panel - Barra de ferramentas superior

Responsavel por:
- Selecao de simbolo (par de moeda)
- Botoes de modo de exibicao (BID+ASK, Delta, etc)
- Presets de zoom e cores
- Controles de step/delta
- Campo de busca
"""

import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, Dict, Any, List
from dataclasses import dataclass

from ..base import StyledFrame, StyledLabel, StyledButton, StyledEntry, BaseWidget
from ..theme import get_theme, Theme


@dataclass
class ToolbarConfig:
    """Configuracao da barra de ferramentas."""
    height: int = 40
    padding: int = 4
    button_width: int = 40
    entry_width: int = 12


class ToolbarPanel(StyledFrame):
    """
    Barra de ferramentas superior.

    Contem controles de navegacao, selecao de simbolo,
    modos de exibicao e presets.
    """

    def __init__(
        self,
        parent: tk.Widget,
        config: Optional[ToolbarConfig] = None,
        theme: Optional[Theme] = None,
        on_symbol_change: Optional[Callable[[str], None]] = None,
        on_mode_change: Optional[Callable[[str], None]] = None,
        on_step_change: Optional[Callable[[float], None]] = None,
        on_delta_change: Optional[Callable[[int], None]] = None,
        on_search: Optional[Callable[[str], None]] = None,
        **kwargs
    ):
        """
        Inicializa a barra de ferramentas.

        Args:
            parent: Widget pai
            config: Configuracao
            theme: Tema visual
            on_symbol_change: Callback ao mudar simbolo
            on_mode_change: Callback ao mudar modo de exibicao
            on_step_change: Callback ao mudar step
            on_delta_change: Callback ao mudar delta
            on_search: Callback ao buscar
        """
        theme = theme or get_theme()
        bg = theme.colors.bg_header
        super().__init__(parent, bg=bg, theme=theme, **kwargs)

        self.config_tb = config or ToolbarConfig()
        self._theme = theme

        # Callbacks
        self._on_symbol_change = on_symbol_change
        self._on_mode_change = on_mode_change
        self._on_step_change = on_step_change
        self._on_delta_change = on_delta_change
        self._on_search = on_search

        # Variaveis
        self._symbol_var = tk.StringVar(value='XAUUSDm')
        self._step_var = tk.StringVar(value='0.150')
        self._delta_var = tk.StringVar(value='1500')
        self._search_var = tk.StringVar()

        # Modo atual
        self._display_mode = 'BID+ASK'

        # Cria componentes
        self._create_widgets()

    def _create_widgets(self) -> None:
        """Cria os widgets da toolbar."""
        pad = self.config_tb.padding
        theme = self._theme

        # Frame para o conteudo (permite padding interno)
        content = StyledFrame(
            self,
            bg=theme.colors.bg_header,
            theme=theme
        )
        content.pack(fill='x', padx=pad, pady=pad)

        # =====================================================================
        # SECAO ESQUERDA: Simbolo + Step/Delta
        # =====================================================================
        left_frame = StyledFrame(content, bg=theme.colors.bg_header, theme=theme)
        left_frame.pack(side='left', fill='y')

        # Simbolo
        sym_label = StyledLabel(
            left_frame,
            text="Par:",
            bg=theme.colors.bg_header,
            theme=theme
        )
        sym_label.pack(side='left', padx=(0, 4))

        self._sym_combo = ttk.Combobox(
            left_frame,
            textvariable=self._symbol_var,
            width=12,
            state='normal',
            values=['XAUUSDm', 'EURUSDm', 'BTCUSDm', 'USDJPYm']
        )
        self._sym_combo.pack(side='left', padx=(0, 10))
        self._sym_combo.bind('<<ComboboxSelected>>', self._on_symbol_selected)
        self._sym_combo.bind('<Return>', self._on_symbol_enter)

        # Separador
        sep1 = StyledFrame(left_frame, bg=theme.colors.border, theme=theme)
        sep1.configure(width=1)
        sep1.pack(side='left', fill='y', padx=10)

        # Step
        step_label = StyledLabel(
            left_frame,
            text="Step:",
            bg=theme.colors.bg_header,
            theme=theme
        )
        step_label.pack(side='left', padx=(0, 4))

        self._step_entry = StyledEntry(
            left_frame,
            textvariable=self._step_var,
            width=8,
            theme=theme
        )
        self._step_entry.pack(side='left', padx=(0, 10))
        self._step_entry.bind('<Return>', self._on_step_enter)

        # Delta
        delta_label = StyledLabel(
            left_frame,
            text="Delta:",
            bg=theme.colors.bg_header,
            theme=theme
        )
        delta_label.pack(side='left', padx=(0, 4))

        self._delta_entry = StyledEntry(
            left_frame,
            textvariable=self._delta_var,
            width=8,
            theme=theme
        )
        self._delta_entry.pack(side='left', padx=(0, 10))
        self._delta_entry.bind('<Return>', self._on_delta_enter)

        # Botao Aplicar
        self._btn_apply = StyledButton(
            left_frame,
            text="Aplicar",
            command=self._on_apply_click,
            style='primary',
            theme=theme
        )
        self._btn_apply.pack(side='left', padx=(0, 10))

        # Botao DEF (default)
        self._btn_def = StyledButton(
            left_frame,
            text="DEF",
            command=self._on_def_click,
            style='secondary',
            theme=theme
        )
        self._btn_def.pack(side='left')
        self.add_tooltip(
            self._btn_def,
            "Clique esquerdo: restaura defaults\n"
            "Clique direito: define atuais como default"
        )
        self._btn_def.bind('<Button-3>', self._on_def_right_click)

        # =====================================================================
        # SECAO CENTRAL: Modos de exibicao
        # =====================================================================
        center_frame = StyledFrame(content, bg=theme.colors.bg_header, theme=theme)
        center_frame.pack(side='left', fill='y', padx=20)

        modes_label = StyledLabel(
            center_frame,
            text="Modo:",
            bg=theme.colors.bg_header,
            theme=theme
        )
        modes_label.pack(side='left', padx=(0, 4))

        self._mode_buttons: Dict[str, tk.Button] = {}
        mode_configs = [
            ('Delta', '1'),
            ('D/V', '2'),
            ('B+A', '3'),
            ('A/B', '4'),
        ]

        for mode, key in mode_configs:
            btn = StyledButton(
                center_frame,
                text=f"{mode}",
                command=lambda m=mode: self._set_mode(m),
                style='secondary',
                theme=theme
            )
            btn.configure(width=5)
            btn.pack(side='left', padx=2)
            self._mode_buttons[mode] = btn
            self.add_tooltip(btn, f"Modo {mode} (tecla {key})")

        # Destaca modo atual
        self._update_mode_buttons()

        # =====================================================================
        # SECAO DIREITA: Presets + Busca
        # =====================================================================
        right_frame = StyledFrame(content, bg=theme.colors.bg_header, theme=theme)
        right_frame.pack(side='right', fill='y')

        # Busca
        self._search_entry = StyledEntry(
            right_frame,
            textvariable=self._search_var,
            width=10,
            theme=theme
        )
        self._search_entry.pack(side='right', padx=(4, 0))
        self._search_entry.bind('<Return>', self._on_search_enter)

        search_label = StyledLabel(
            right_frame,
            text="Busca:",
            bg=theme.colors.bg_header,
            theme=theme
        )
        search_label.pack(side='right', padx=(10, 4))

        # Presets de zoom
        zoom_frame = StyledFrame(right_frame, bg=theme.colors.bg_header, theme=theme)
        zoom_frame.pack(side='right', padx=10)

        self._zoom_presets: List[tk.Button] = []
        for i in range(1, 4):
            btn = StyledButton(
                zoom_frame,
                text=f"Z{i}",
                command=lambda n=i: self._on_zoom_preset(n),
                style='secondary',
                theme=theme
            )
            btn.configure(width=3)
            btn.pack(side='left', padx=2)
            self._zoom_presets.append(btn)
            self.add_tooltip(btn, f"Preset de zoom {i}")

        # Presets de cores
        color_frame = StyledFrame(right_frame, bg=theme.colors.bg_header, theme=theme)
        color_frame.pack(side='right', padx=10)

        self._color_presets: List[tk.Button] = []
        for i in range(1, 4):
            btn = StyledButton(
                color_frame,
                text=f"C{i}",
                command=lambda n=i: self._on_color_preset(n),
                style='secondary',
                theme=theme
            )
            btn.configure(width=3)
            btn.pack(side='left', padx=2)
            self._color_presets.append(btn)
            self.add_tooltip(btn, f"Preset de cores {i}")

    # =========================================================================
    # METODOS PUBLICOS
    # =========================================================================

    def get_symbol(self) -> str:
        """Retorna simbolo atual."""
        return self._symbol_var.get()

    def set_symbol(self, symbol: str) -> None:
        """Define simbolo."""
        self._symbol_var.set(symbol)

    def get_step(self) -> float:
        """Retorna step atual."""
        try:
            return float(self._step_var.get())
        except ValueError:
            return 0.150

    def set_step(self, step: float) -> None:
        """Define step."""
        self._step_var.set(f"{step:.3f}")

    def get_delta(self) -> int:
        """Retorna delta atual."""
        try:
            return int(self._delta_var.get())
        except ValueError:
            return 1500

    def set_delta(self, delta: int) -> None:
        """Define delta."""
        self._delta_var.set(str(delta))

    def get_mode(self) -> str:
        """Retorna modo de exibicao atual."""
        return self._display_mode

    def set_mode(self, mode: str) -> None:
        """Define modo de exibicao."""
        mode_map = {
            'Delta': 'Delta',
            'D/V': 'DELTA/VOL',
            'DELTA/VOL': 'DELTA/VOL',
            'B+A': 'BID+ASK',
            'BID+ASK': 'BID+ASK',
            'A/B': 'ASK/BID',
            'ASK/BID': 'ASK/BID',
        }
        self._display_mode = mode_map.get(mode, 'BID+ASK')
        self._update_mode_buttons()

    def set_symbols_list(self, symbols: List[str]) -> None:
        """Define lista de simbolos disponiveis."""
        self._sym_combo['values'] = symbols

    # =========================================================================
    # HANDLERS
    # =========================================================================

    def _set_mode(self, mode: str) -> None:
        """Muda modo de exibicao."""
        mode_map = {
            'Delta': 'Delta',
            'D/V': 'DELTA/VOL',
            'B+A': 'BID+ASK',
            'A/B': 'ASK/BID',
        }
        full_mode = mode_map.get(mode, mode)
        self._display_mode = full_mode
        self._update_mode_buttons()

        if self._on_mode_change:
            self._on_mode_change(full_mode)

    def _update_mode_buttons(self) -> None:
        """Atualiza visual dos botoes de modo."""
        mode_short = {
            'Delta': 'Delta',
            'DELTA/VOL': 'D/V',
            'BID+ASK': 'B+A',
            'ASK/BID': 'A/B',
        }
        current_short = mode_short.get(self._display_mode, 'B+A')

        for mode, btn in self._mode_buttons.items():
            if mode == current_short:
                btn.configure(bg=self._theme.colors.btn_primary_bg)
            else:
                btn.configure(bg=self._theme.colors.btn_secondary_bg)

    def _on_symbol_selected(self, event) -> None:
        """Callback quando simbolo e selecionado no combo."""
        symbol = self._symbol_var.get()
        if self._on_symbol_change:
            self._on_symbol_change(symbol)

    def _on_symbol_enter(self, event) -> None:
        """Callback quando Enter e pressionado no campo de simbolo."""
        symbol = self._symbol_var.get().strip().upper()
        self._symbol_var.set(symbol)
        if self._on_symbol_change:
            self._on_symbol_change(symbol)

    def _on_step_enter(self, event) -> None:
        """Callback quando Enter e pressionado no campo de step."""
        self._on_apply_click()

    def _on_delta_enter(self, event) -> None:
        """Callback quando Enter e pressionado no campo de delta."""
        self._on_apply_click()

    def _on_apply_click(self) -> None:
        """Callback do botao Aplicar."""
        try:
            step = float(self._step_var.get())
            delta = int(self._delta_var.get())

            if self._on_step_change:
                self._on_step_change(step)
            if self._on_delta_change:
                self._on_delta_change(delta)
        except ValueError:
            pass

    def _on_def_click(self) -> None:
        """Callback do clique esquerdo no botao DEF."""
        # Restaura defaults
        self._step_var.set('0.150')
        self._delta_var.set('1500')
        self._on_apply_click()

    def _on_def_right_click(self, event) -> None:
        """Callback do clique direito no botao DEF."""
        # Define atuais como novo default
        # Implementacao seria salvar em config
        pass

    def _on_search_enter(self, event) -> None:
        """Callback quando Enter e pressionado no campo de busca."""
        query = self._search_var.get().strip()
        if query and self._on_search:
            self._on_search(query)

    def _on_zoom_preset(self, n: int) -> None:
        """Callback de preset de zoom."""
        # Implementacao carregaria preset salvo
        pass

    def _on_color_preset(self, n: int) -> None:
        """Callback de preset de cores."""
        # Implementacao carregaria preset salvo
        pass
