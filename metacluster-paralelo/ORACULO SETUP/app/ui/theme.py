# -*- coding: utf-8 -*-
"""
app.ui.theme - Definicoes de tema visual

Define cores, fontes e estilos usados em toda a interface.
O tema dark e baseado no design atual do Engine_master.py.
"""

from dataclasses import dataclass, field
from typing import Dict, Any, Optional


@dataclass
class ColorPalette:
    """
    Paleta de cores do tema dark.

    Cores organizadas por categoria para facilitar manutencao.
    """
    # Background geral
    bg_main: str = '#0a0a14'           # Fundo principal
    bg_header: str = '#1a1a2e'         # Fundo de cabecalhos
    bg_panel: str = '#0e0e1c'          # Fundo de paineis
    bg_input: str = '#1a1a2e'          # Fundo de inputs
    bg_tooltip: str = '#2a2a4a'        # Fundo de tooltips

    # Texto
    text_primary: str = '#cccccc'      # Texto principal
    text_secondary: str = '#888888'    # Texto secundario
    text_muted: str = '#666666'        # Texto desabilitado
    text_accent: str = '#88ccff'       # Texto destaque (ciano)
    text_warning: str = '#ffcc44'      # Texto aviso (amarelo)
    text_error: str = '#ff6666'        # Texto erro (vermelho)
    text_success: str = '#44ff88'      # Texto sucesso (verde)

    # Grid e linhas
    grid: str = '#1a1a2e'              # Linhas de grid
    grid_text: str = '#666688'         # Texto do grid (precos)
    border: str = '#3a3a5e'            # Bordas gerais

    # Barra de tempo
    time_bar_bg: str = '#0a0a14'       # Fundo barra de tempo
    time_bar_text: str = '#888888'     # Texto barra de tempo

    # Clusters - BUY (compra)
    cluster_buy_bg: str = '#0a1a1a'           # Fundo cluster compra
    cluster_buy_border: str = '#00aa88'       # Borda cluster compra
    cluster_buy_wick: str = '#00cc99'         # Pavio cluster compra
    level_buy: str = '#3399cc'                # Nivel dominado por compra
    delta_buy: str = '#3399cc'                # Delta compra (modo Delta)
    poc_outline_buy: str = '#00ccff'          # POC em nivel de compra

    # Clusters - SELL (venda)
    cluster_sell_bg: str = '#1a0a0a'          # Fundo cluster venda
    cluster_sell_border: str = '#cc4444'      # Borda cluster venda
    cluster_sell_wick: str = '#ff6666'        # Pavio cluster venda
    level_sell: str = '#cc6688'               # Nivel dominado por venda
    delta_sell: str = '#cc6688'               # Delta venda (modo Delta)
    poc_outline_sell: str = '#ff66cc'         # POC em nivel de venda

    # Barras de volume/delta (area inferior)
    bar_delta_buy: str = '#3399cc'            # Barra delta positivo
    bar_delta_sell: str = '#cc4466'           # Barra delta negativo
    bar_vol_ask: str = '#3399cc'              # Barra volume ASK
    bar_vol_bid: str = '#cc4466'              # Barra volume BID
    bar_delta_bg: str = '#0a0a14'             # Fundo area delta
    bar_vol_bg: str = '#0a0a14'               # Fundo area volume
    bar_gap_bg: str = '#0a0a14'               # Fundo gap entre barras
    bar_text: str = '#ffffff'                 # Texto nas barras

    # Texto dos niveis
    text_numbers: str = '#cccccc'             # Numeros dos niveis
    text_bid: str = '#cc6688'                 # Texto BID
    text_ask: str = '#3399cc'                 # Texto ASK

    # Markers de analise
    marker_ec: str = '#ffcc00'                # Excesso Compra (amarelo)
    marker_ac: str = '#666688'                # Ausencia Compra (cinza)
    marker_ev: str = '#ffcc00'                # Excesso Venda (amarelo)
    marker_av: str = '#666688'                # Ausencia Venda (cinza)
    marker_extopo: str = '#ff8800'            # EX.SAI Topo (laranja)
    marker_exfundo: str = '#00cc66'           # EX.SAI Fundo (verde)
    marker_pc: str = '#00ff88'                # Progressao Compra (verde forte)
    marker_rc: str = '#448866'                # Regressao Compra (verde escuro)
    marker_pv: str = '#ff4466'                # Progressao Venda (vermelho forte)
    marker_rv: str = '#884444'                # Regressao Venda (vermelho escuro)

    # Swings e linhas
    swing_high: str = '#ff4444'               # Swing high (resistencia)
    swing_low: str = '#44ff44'                # Swing low (suporte)
    ultimo_topo: str = '#ff4444'              # Ultimo topo (linha)
    ultimo_fundo: str = '#44ff44'             # Ultimo fundo (linha)

    # Ordens virtuais
    order_entry: str = '#ffffff'              # Linha de entrada
    order_tp: str = '#44ff88'                 # Take Profit (verde)
    order_sl: str = '#ff4466'                 # Stop Loss (vermelho)
    order_replay: str = '#00ddff'             # Replay (ciano)

    # Botoes
    btn_primary_bg: str = '#2a4a6a'           # Botao primario
    btn_primary_fg: str = '#aadcff'           # Texto botao primario
    btn_secondary_bg: str = '#2a2a3e'         # Botao secundario
    btn_secondary_fg: str = '#cccccc'         # Texto botao secundario
    btn_danger_bg: str = '#4a1a1a'            # Botao perigo
    btn_danger_fg: str = '#ff8888'            # Texto botao perigo
    btn_success_bg: str = '#1a4a2a'           # Botao sucesso
    btn_success_fg: str = '#88ff88'           # Texto botao sucesso

    # Headers de secoes (IND/SIM/REAL)
    header_ind_bg: str = '#1a3a5a'            # Header indicadores (azul)
    header_ind_fg: str = '#aadcff'
    header_sim_bg: str = '#2a2416'            # Header simulador (amarelo)
    header_sim_fg: str = '#ffe28a'
    header_real_bg: str = '#2a1010'           # Header real (vermelho)
    header_real_fg: str = '#ff8888'

    def to_dict(self) -> Dict[str, str]:
        """Converte para dicionario de cores."""
        return {
            'bg': self.bg_main,
            'bg_header': self.bg_header,
            'bg_panel': self.bg_panel,
            'grid': self.grid,
            'grid_text': self.grid_text,
            'time_bar_bg': self.time_bar_bg,
            'time_bar_text': self.time_bar_text,
            'border_buy': self.cluster_buy_border,
            'border_sell': self.cluster_sell_border,
            'bg_buy': self.cluster_buy_bg,
            'bg_sell': self.cluster_sell_bg,
            'wick_buy': self.cluster_buy_wick,
            'wick_sell': self.cluster_sell_wick,
            'level_buy': self.level_buy,
            'level_sell': self.level_sell,
            'delta_buy': self.delta_buy,
            'delta_sell': self.delta_sell,
            'poc_outline_buy': self.poc_outline_buy,
            'poc_outline_sell': self.poc_outline_sell,
            'bar_delta_buy': self.bar_delta_buy,
            'bar_delta_sell': self.bar_delta_sell,
            'bar_vol_ask': self.bar_vol_ask,
            'bar_vol_bid': self.bar_vol_bid,
            'bar_delta_bg': self.bar_delta_bg,
            'bar_vol_bg': self.bar_vol_bg,
            'bar_gap_bg': self.bar_gap_bg,
            'bar_text': self.bar_text,
            'text_numbers': self.text_numbers,
            'text_bid': self.text_bid,
            'text_ask': self.text_ask,
            'marker_ec': self.marker_ec,
            'marker_ac': self.marker_ac,
            'marker_ev': self.marker_ev,
            'marker_av': self.marker_av,
            'marker_extopo': self.marker_extopo,
            'marker_exfundo': self.marker_exfundo,
            'marker_pc': self.marker_pc,
            'marker_rc': self.marker_rc,
            'marker_pv': self.marker_pv,
            'marker_rv': self.marker_rv,
        }


@dataclass
class FontConfig:
    """
    Configuracao de fontes.

    Define familias, tamanhos e estilos de fonte.
    """
    # Familias
    family_mono: str = 'Consolas'
    family_ui: str = 'Segoe UI'
    family_emoji: str = 'Arial'  # Arial faz fallback pra emoji corretamente

    # Tamanhos
    size_tiny: int = 7
    size_small: int = 8
    size_normal: int = 9
    size_medium: int = 10
    size_large: int = 11
    size_xlarge: int = 12
    size_title: int = 14
    size_header: int = 16

    def mono(self, size: int = None, bold: bool = False) -> tuple:
        """Retorna tupla de fonte monospacada."""
        sz = size or self.size_normal
        return (self.family_mono, sz, 'bold' if bold else 'normal')

    def ui(self, size: int = None, bold: bool = False) -> tuple:
        """Retorna tupla de fonte de UI."""
        sz = size or self.size_normal
        return (self.family_ui, sz, 'bold' if bold else 'normal')

    def emoji(self, size: int = None, bold: bool = False) -> tuple:
        """Retorna tupla de fonte que suporta emoji."""
        sz = size or self.size_large
        return (self.family_emoji, sz, 'bold' if bold else 'normal')


@dataclass
class Theme:
    """
    Tema completo da aplicacao.

    Combina paleta de cores, fontes e outras configuracoes visuais.
    """
    name: str = 'dark'
    colors: ColorPalette = field(default_factory=ColorPalette)
    fonts: FontConfig = field(default_factory=FontConfig)

    # Espacamentos
    padding_small: int = 2
    padding_normal: int = 4
    padding_large: int = 8
    padding_xlarge: int = 12

    # Bordas
    border_width: int = 1
    border_radius: int = 0  # Tk nao suporta, mas mantemos pra referencia

    # Alphas default (transparencia 0-100)
    default_alphas: Dict[str, int] = field(default_factory=lambda: {
        'level_buy': 100,
        'level_sell': 100,
        'poc_outline_buy': 100,
        'poc_outline_sell': 100,
        'bar_delta_buy': 100,
        'bar_delta_sell': 100,
        'bar_vol_ask': 100,
        'bar_vol_bid': 100,
    })


# Tema padrao (singleton)
_default_theme: Optional[Theme] = None


def get_theme() -> Theme:
    """Retorna o tema padrao (singleton)."""
    global _default_theme
    if _default_theme is None:
        _default_theme = Theme()
    return _default_theme


def set_theme(theme: Theme) -> None:
    """Define o tema padrao."""
    global _default_theme
    _default_theme = theme


def blend_color(color: str, alpha: int, bg: str = '#0a0a14') -> str:
    """
    Blenda uma cor com o fundo usando alpha.

    Args:
        color: Cor hex (#RRGGBB)
        alpha: Transparencia 0-100 (0=invisivel, 100=opaco)
        bg: Cor de fundo para blend

    Returns:
        Cor hex resultante do blend
    """
    if alpha >= 100:
        return color
    if alpha <= 0:
        return bg

    try:
        # Parse cores
        r1 = int(color[1:3], 16)
        g1 = int(color[3:5], 16)
        b1 = int(color[5:7], 16)
        r2 = int(bg[1:3], 16)
        g2 = int(bg[3:5], 16)
        b2 = int(bg[5:7], 16)

        # Blend
        a = alpha / 100.0
        r = int(r1 * a + r2 * (1 - a))
        g = int(g1 * a + g2 * (1 - a))
        b = int(b1 * a + b2 * (1 - a))

        return f'#{r:02x}{g:02x}{b:02x}'
    except (ValueError, IndexError):
        return color
