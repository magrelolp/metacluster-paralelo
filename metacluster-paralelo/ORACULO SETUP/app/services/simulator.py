# -*- coding: utf-8 -*-
"""
Serviço de Simulação de Estratégias.

Avalia estratégias contra clusters e gerencia ordens virtuais.
"""

import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, List, Dict, Any, Callable, Tuple, Union
from enum import Enum, auto

from ..core.models import (
    Cluster, Order, OrderDirection, OrderStatus,
    ExcessAusence, Progression, Swing
)


class EvalMode(Enum):
    """Modo de avaliação de condições."""
    CLOSED = auto()   # Apenas clusters fechados
    FORMING = auto()  # Apenas forming
    BOTH = auto()     # Ambos


@dataclass
class SimulationResult:
    """Resultado de uma simulação de estratégia."""
    triggered: bool
    strategy_name: str = ''
    direction: Optional[OrderDirection] = None
    entry_price: float = 0.0
    tp_price: float = 0.0
    sl_price: float = 0.0
    cluster_idx: int = 0
    blocked_reason: str = ''
    matched_conditions: List[str] = field(default_factory=list)


@dataclass
class VirtualOrder:
    """Ordem virtual para simulação."""
    id: str
    strategy_name: str
    direction: OrderDirection
    entry_price: float
    tp_price: float
    sl_price: float
    status: OrderStatus = OrderStatus.OPEN
    cluster_idx: int = 0
    opened_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    closed_price: float = 0.0
    profit_points: float = 0.0
    is_real: bool = False
    real_ticket: Optional[int] = None
    log_id: Optional[str] = None


@dataclass
class SimulationStats:
    """Estatísticas de simulação."""
    total_orders: int = 0
    wins: int = 0
    losses: int = 0
    open_orders: int = 0
    win_rate: float = 0.0
    total_profit_points: float = 0.0


class SimulatorService:
    """
    Serviço de simulação de estratégias.

    Responsabilidades:
    - Avaliar condições de estratégias
    - Gerenciar ordens virtuais
    - Calcular entry/TP/SL
    - Verificar danger zones
    - Tracking de WIN/LOSS
    """

    def __init__(
        self,
        analyzer=None,
        logger: Optional[Callable] = None
    ):
        """
        Inicializa o serviço de simulação.

        Args:
            analyzer: ClusterAnalyzer para análises
            logger: Função de log
        """
        self._analyzer = analyzer
        self._logger = logger or (lambda msg, tag='info': None)
        self._lock = threading.Lock()

        # Estado
        self._virtual_orders: List[VirtualOrder] = []
        self._replay_orders: List[VirtualOrder] = []  # Ordens do log

        # Tracking de consumo (PV/PC)
        self._used_pv_indices: set = set()
        self._used_pc_indices: set = set()
        self._retracao_pv_fire_counts: Dict[int, int] = {}
        self._retracao_pc_fire_counts: Dict[int, int] = {}

        # Cache de zonas
        self._cached_zones: Optional[Dict] = None
        self._zones_cluster_count: int = 0

        # Callbacks
        self._on_order_open: List[Callable] = []
        self._on_order_close: List[Callable] = []

    def set_analyzer(self, analyzer):
        """Define o analyzer a usar."""
        self._analyzer = analyzer

    def evaluate_strategy(
        self,
        strategy: Dict,
        clusters: List[Cluster],
        target_idx: int,
        forming: Optional[Cluster] = None,
        price_step: float = 0.150
    ) -> SimulationResult:
        """
        Avalia uma estratégia contra o cluster alvo.

        Args:
            strategy: Dicionário da estratégia
            clusters: Lista de clusters fechados
            target_idx: Índice do cluster alvo (C0)
            forming: Cluster em formação (opcional)
            price_step: Passo do preço

        Returns:
            SimulationResult com detalhes da avaliação
        """
        result = SimulationResult(
            triggered=False,
            strategy_name=strategy.get('name', 'Sem nome')
        )

        if not strategy.get('enabled', False):
            result.blocked_reason = 'Estratégia desabilitada'
            return result

        conditions = strategy.get('conditions', [])
        if not conditions:
            result.blocked_reason = 'Sem condições'
            return result

        # Avalia cada condição (AND)
        matched = []
        for cond in conditions:
            if not self._eval_condition(cond, clusters, target_idx, forming, price_step):
                result.blocked_reason = f"Condição falhou: {cond.get('type', '?')}"
                return result
            matched.append(cond.get('type', ''))

        result.matched_conditions = matched

        # Direção
        direction_str = strategy.get('direction', 'BUY')
        result.direction = (OrderDirection.BUY
                          if direction_str == 'BUY'
                          else OrderDirection.SELL)

        # Calcula preços
        entry = self._calc_entry_price(
            strategy, clusters, target_idx, forming, price_step
        )
        if entry is None or entry <= 0:
            result.blocked_reason = 'Entry inválido'
            return result

        tp, sl = self._calc_tp_sl(
            strategy, clusters, target_idx, entry,
            result.direction, forming, price_step
        )

        if tp is None or tp <= 0:
            result.blocked_reason = 'TP inválido'
            return result

        if sl is None or sl <= 0:
            result.blocked_reason = 'SL inválido'
            return result

        # Verifica danger zones
        danger = self._check_danger_zones(
            strategy, clusters, target_idx, tp, result.direction
        )
        if danger:
            result.blocked_reason = f'Danger zone: {danger}'
            return result

        result.triggered = True
        result.entry_price = entry
        result.tp_price = tp
        result.sl_price = sl
        result.cluster_idx = target_idx

        return result

    def _eval_condition(
        self,
        cond: Dict,
        clusters: List[Cluster],
        target_idx: int,
        forming: Optional[Cluster],
        price_step: float
    ) -> bool:
        """Avalia uma condição individual."""
        ctype = cond.get('type', '')
        cluster_num = cond.get('cluster_num', 0)

        # Calcula índice do cluster referenciado
        target = target_idx - cluster_num
        if target < 0 or target >= len(clusters):
            return False

        cl = clusters[target]

        # Tipos básicos de direção
        if ctype == 'Cluster Compra':
            return cl.delta > 0

        if ctype == 'Cluster Venda':
            return cl.delta < 0

        if ctype == 'Cluster Direcao':
            direction = cond.get('direction', 'compra')
            if direction == 'compra':
                return cl.delta > 0
            return cl.delta < 0

        # Excesso/Ausência
        if ctype in ('EC', 'Excesso Compra'):
            return self._check_exc_aus(target, 'EC', cond.get('min_pct', 0))

        if ctype in ('AC', 'Ausencia Compra'):
            return self._check_exc_aus(target, 'AC', cond.get('min_pct', 0))

        if ctype in ('EV', 'Excesso Venda'):
            return self._check_exc_aus(target, 'EV', cond.get('min_pct', 0))

        if ctype in ('AV', 'Ausencia Venda'):
            return self._check_exc_aus(target, 'AV', cond.get('min_pct', 0))

        # Progressão/Regressão
        if ctype in ('PC', 'Progressao Compra'):
            return self._check_progression(target, 'PC')

        if ctype in ('RC', 'Regressao Compra'):
            return self._check_progression(target, 'RC')

        if ctype in ('PV', 'Progressao Venda'):
            return self._check_progression(target, 'PV')

        if ctype in ('RV', 'Regressao Venda'):
            return self._check_progression(target, 'RV')

        # EX.SAI
        if ctype == 'EX.SAI Topo':
            return self._check_exsai_topo(target)

        if ctype == 'EX.SAI Fundo':
            return self._check_exsai_fundo(target)

        # POC Crossing
        if ctype == 'POC Cross UP':
            return self._check_poc_cross(target, 'UP')

        if ctype == 'POC Cross DOWN':
            return self._check_poc_cross(target, 'DOWN')

        # Delta/Volume thresholds
        if ctype == 'Delta >':
            threshold = cond.get('value', 0)
            return abs(cl.delta) > threshold

        if ctype == 'Delta <':
            threshold = cond.get('value', 0)
            return abs(cl.delta) < threshold

        if ctype == 'Volume >':
            threshold = cond.get('value', 0)
            return cl.total_volume > threshold

        if ctype == 'Volume <':
            threshold = cond.get('value', 0)
            return cl.total_volume < threshold

        # =====================================================
        # EXTRA_CONDITION_TYPES - OR combinados (duplos)
        # =====================================================

        # EC ou PC - excesso OU progressão de COMPRA
        if ctype == 'EC ou PC':
            return self._check_or_pair(target, ('EC', 'PC'), cond.get('min_pct', 0))

        # AC ou RC - ausência OU regressão de COMPRA
        if ctype == 'AC ou RC':
            return self._check_or_pair(target, ('AC', 'RC'), cond.get('min_pct', 0))

        # EV ou PV - excesso OU progressão de VENDA
        if ctype == 'EV ou PV':
            return self._check_or_pair(target, ('EV', 'PV'), cond.get('min_pct', 0))

        # AV ou RV - ausência OU regressão de VENDA
        if ctype == 'AV ou RV':
            return self._check_or_pair(target, ('AV', 'RV'), cond.get('min_pct', 0))

        # EC ou EV - qualquer EXCESSO
        if ctype == 'EC ou EV':
            return self._check_or_pair(target, ('EC', 'EV'), cond.get('min_pct', 0))

        # AC ou AV - qualquer AUSÊNCIA
        if ctype == 'AC ou AV':
            return self._check_or_pair(target, ('AC', 'AV'), cond.get('min_pct', 0))

        # PC ou PV - qualquer PROGRESSÃO
        if ctype == 'PC ou PV':
            return self._check_or_pair(target, ('PC', 'PV'), cond.get('min_pct', 0))

        # RC ou RV - qualquer REGRESSÃO
        if ctype == 'RC ou RV':
            return self._check_or_pair(target, ('RC', 'RV'), cond.get('min_pct', 0))

        # =====================================================
        # EXTRA_CONDITION_TYPES - OR combinados (quádruplos)
        # =====================================================

        if ctype == 'AC ou RC ou EC ou PC':
            return self._check_or_quad(target, ('AC', 'RC', 'EC', 'PC'), cond.get('min_pct', 0))

        if ctype == 'AV ou RV ou EV ou PV':
            return self._check_or_quad(target, ('AV', 'RV', 'EV', 'PV'), cond.get('min_pct', 0))

        # =====================================================
        # EXTRA_CONDITION_TYPES - Nível Grande (12 tipos)
        # =====================================================

        if ctype.startswith('Nivel Grande'):
            return self._check_nivel_grande(ctype, cond, clusters, target)

        # =====================================================
        # EXTRA_CONDITION_TYPES - Análise de cluster
        # =====================================================

        if ctype == 'Corpo Grande':
            return self._check_corpo_grande(clusters, target, cond.get('min_pct', 150))

        if ctype == 'POC no Terco Baixo':
            return self._check_poc_terco(cl, 'baixo')

        if ctype == 'POC no Terco Medio':
            return self._check_poc_terco(cl, 'medio')

        if ctype == 'POC no Terco Alto':
            return self._check_poc_terco(cl, 'alto')

        if ctype == 'POC no Terco Medio ou Baixo':
            return self._check_poc_terco(cl, 'baixo') or self._check_poc_terco(cl, 'medio')

        if ctype == 'Maioria Niveis Venda':
            return self._check_maioria_niveis(cl, 'venda', cond.get('min_pct', 60))

        if ctype == 'Maioria Niveis Compra':
            return self._check_maioria_niveis(cl, 'compra', cond.get('min_pct', 60))

        if ctype == 'POC Compra no Terco Medio ou Baixo':
            if not self._check_poc_direction(cl, 'compra'):
                return False
            return self._check_poc_terco(cl, 'baixo') or self._check_poc_terco(cl, 'medio')

        if ctype == 'POC Venda no Terco Medio ou Baixo':
            if not self._check_poc_direction(cl, 'venda'):
                return False
            return self._check_poc_terco(cl, 'baixo') or self._check_poc_terco(cl, 'medio')

        # =====================================================
        # EXTRA_CONDITION_TYPES - Proximidade a zonas
        # =====================================================

        if ctype == 'Perto do Ultimo Topo':
            return self._check_perto_topo_fundo(clusters, target, 'ultimo_topo', cond.get('min_pct', 3), price_step)

        if ctype == 'Perto do Ultimo Fundo':
            return self._check_perto_topo_fundo(clusters, target, 'ultimo_fundo', cond.get('min_pct', 3), price_step)

        if ctype == 'Perto do Proximo Topo':
            return self._check_perto_topo_fundo(clusters, target, 'proximo_topo', cond.get('min_pct', 3), price_step)

        if ctype == 'Perto do Proximo Fundo':
            return self._check_perto_topo_fundo(clusters, target, 'proximo_fundo', cond.get('min_pct', 3), price_step)

        # =====================================================
        # EXTRA_CONDITION_TYPES - Comparação de POCs
        # =====================================================

        if ctype == 'POC Vol >= X% da POC do C#':
            return self._check_poc_vol_pct(clusters, target, cond)

        if ctype == 'POC <= POC do C#':
            return self._check_poc_compare(clusters, target, cond)

        # =====================================================
        # EXTRA_CONDITION_TYPES - Análise de pavio
        # =====================================================

        if ctype == 'Sem Pavio Superior':
            return self._check_sem_pavio(cl, 'superior', price_step)

        if ctype == 'Sem Pavio Inferior':
            return self._check_sem_pavio(cl, 'inferior', price_step)

        if ctype == 'Pavio Superior com N Niveis':
            return self._check_pavio_n_niveis(cl, 'superior', cond.get('min_pct', 1), price_step)

        if ctype == 'Pavio Inferior com N Niveis':
            return self._check_pavio_n_niveis(cl, 'inferior', cond.get('min_pct', 1), price_step)

        if ctype == 'Pavio Superior com Padrao':
            return self._check_pavio_padrao(cl, 'superior', cond.get('wick_pattern', ''), price_step)

        if ctype == 'Pavio Inferior com Padrao':
            return self._check_pavio_padrao(cl, 'inferior', cond.get('wick_pattern', ''), price_step)

        # =====================================================
        # EXTRA_CONDITION_TYPES - PV/PC (Retrações e Quebras)
        # =====================================================

        if ctype == 'Retracao POC PV':
            return self._check_retracao_poc(cond, clusters, target, 'PV', price_step)

        if ctype == 'Retracao POC PC':
            return self._check_retracao_poc(cond, clusters, target, 'PC', price_step)

        if ctype == 'Quebra Liq PV':
            return self._check_quebra_liq_pv(cond, clusters, target, price_step)

        if ctype == 'Ausencia Compra na PV':
            return self._check_ausencia_compra_pv(clusters, target)

        if ctype == 'Forming Toca Topo':
            return self._check_forming_toca(clusters, target, forming, 'topo', price_step)

        if ctype == 'Forming Toca Fundo':
            return self._check_forming_toca(clusters, target, forming, 'fundo', price_step)

        # Condição não reconhecida - passa
        self._log(f"Condição desconhecida: {ctype}", 'warn')
        return True

    def _check_exc_aus(self, target: int, exc_type: str, min_pct: float) -> bool:
        """Verifica excesso/ausência no analyzer."""
        if self._analyzer is None:
            return False

        for idx, tp, pct in self._analyzer.exc_aus:
            if idx == target and tp == exc_type:
                if min_pct > 0:
                    return round(abs(pct)) >= min_pct
                return True
        return False

    def _check_progression(self, target: int, prog_type: str) -> bool:
        """Verifica progressão/regressão no analyzer."""
        if self._analyzer is None:
            return False

        for idx, tp in self._analyzer.progressions:
            if idx == target and tp == prog_type:
                return True
        return False

    def _check_exsai_topo(self, target: int) -> bool:
        """Verifica EX.SAI Topo."""
        if self._analyzer is None:
            return False

        for ex_idx, peak_idx, _ in self._analyzer.excess_top:
            if peak_idx == target:  # Match no PICO
                return True
        return False

    def _check_exsai_fundo(self, target: int) -> bool:
        """Verifica EX.SAI Fundo."""
        if self._analyzer is None:
            return False

        for ex_idx, valley_idx, _ in self._analyzer.excess_bottom:
            if valley_idx == target:  # Match no VALE
                return True
        return False

    def _check_poc_cross(self, target: int, direction: str) -> bool:
        """Verifica POC crossing."""
        if self._analyzer is None:
            return False

        for idx, dir_, _ in self._analyzer.poc_crossings:
            if idx == target and dir_ == direction:
                return True
        return False

    def _calc_entry_price(
        self,
        strategy: Dict,
        clusters: List[Cluster],
        target_idx: int,
        forming: Optional[Cluster],
        price_step: float
    ) -> Optional[float]:
        """Calcula preço de entrada."""
        entry_config = strategy.get('entry', {})
        entry_type = entry_config.get('type', 'Fechamento do Cluster N')
        entry_cluster = entry_config.get('cluster_num', 0)
        entry_offset = entry_config.get('offset', 0)

        idx = target_idx - entry_cluster
        if idx < 0 or idx >= len(clusters):
            return None

        cl = clusters[idx]

        if entry_type == 'Fechamento do Cluster N':
            return cl.close + (entry_offset * price_step)

        if entry_type == 'Abertura do Cluster N':
            return cl.open + (entry_offset * price_step)

        if entry_type == 'High do Cluster N':
            return cl.high + (entry_offset * price_step)

        if entry_type == 'Low do Cluster N':
            return cl.low + (entry_offset * price_step)

        if entry_type == 'POC do Cluster N':
            return cl.poc + (entry_offset * price_step)

        if entry_type == 'Pips fixos':
            base = cl.close if forming is None else forming.close
            return base + (entry_offset * price_step)

        # Default
        return cl.close

    def _calc_tp_sl(
        self,
        strategy: Dict,
        clusters: List[Cluster],
        target_idx: int,
        entry: float,
        direction: OrderDirection,
        forming: Optional[Cluster],
        price_step: float
    ) -> Tuple[Optional[float], Optional[float]]:
        """Calcula TP e SL."""
        tp_configs = strategy.get('tp', [])
        sl_configs = strategy.get('sl', [])

        if not tp_configs:
            tp_configs = [strategy.get('tp', {})]
        if not sl_configs:
            sl_configs = [strategy.get('sl', {})]

        is_buy = direction == OrderDirection.BUY

        # Calcula múltiplos TPs e pega o mais conservador
        tps = []
        for tp_cfg in tp_configs:
            tp = self._calc_single_price(
                tp_cfg, clusters, target_idx, entry, is_buy, True, price_step
            )
            if tp and tp > 0:
                tps.append(tp)

        if not tps:
            return None, None

        # BUY: menor TP, SELL: maior TP
        final_tp = min(tps) if is_buy else max(tps)

        # Calcula múltiplos SLs e pega o mais conservador
        sls = []
        for sl_cfg in sl_configs:
            sl = self._calc_single_price(
                sl_cfg, clusters, target_idx, entry, is_buy, False, price_step
            )
            if sl and sl > 0:
                sls.append(sl)

        if not sls:
            return final_tp, None

        # BUY: maior SL, SELL: menor SL
        final_sl = max(sls) if is_buy else min(sls)

        return final_tp, final_sl

    def _calc_single_price(
        self,
        config: Dict,
        clusters: List[Cluster],
        target_idx: int,
        entry: float,
        is_buy: bool,
        is_tp: bool,
        price_step: float
    ) -> Optional[float]:
        """Calcula um preço de TP ou SL."""
        price_type = config.get('type', 'Pips fixos')
        value = config.get('value', 0)
        cluster_num = config.get('cluster_num', 0)

        if price_type == 'Pips fixos':
            pts = value * price_step
            if is_tp:
                return entry + pts if is_buy else entry - pts
            else:
                return entry - pts if is_buy else entry + pts

        idx = target_idx - cluster_num
        if idx < 0 or idx >= len(clusters):
            return None

        cl = clusters[idx]

        if 'High' in price_type:
            return cl.high

        if 'Low' in price_type:
            return cl.low

        if 'Close' in price_type or 'Fechamento' in price_type:
            return cl.close

        if 'Open' in price_type or 'Abertura' in price_type:
            return cl.open

        if 'POC' in price_type:
            return cl.poc

        return None

    def _check_danger_zones(
        self,
        strategy: Dict,
        clusters: List[Cluster],
        target_idx: int,
        tp: float,
        direction: OrderDirection
    ) -> Optional[str]:
        """
        Verifica se TP cai em danger zone.

        Returns:
            String com descrição da zona bloqueada, ou None se OK
        """
        order_conditions = strategy.get('order_conditions', [])

        for cond in order_conditions:
            cond_type = cond.get('type', '')

            zone = self._get_danger_zone(
                cond_type, clusters, target_idx, direction
            )

            if zone is not None:
                z_low, z_high = zone
                if z_low <= tp <= z_high:
                    return f"{cond_type} ({z_low:.3f}-{z_high:.3f})"

        return None

    def _get_danger_zone(
        self,
        zone_type: str,
        clusters: List[Cluster],
        target_idx: int,
        direction: OrderDirection
    ) -> Optional[Tuple[float, float]]:
        """Retorna zona de perigo (low, high) ou None."""
        if self._analyzer is None:
            return None

        is_buy = direction == OrderDirection.BUY

        if zone_type == 'Excesso que Sai no Topo' and not is_buy:
            for ex_idx, peak_idx, _ in self._analyzer.excess_top:
                if peak_idx <= target_idx:
                    # Verifica invalidação
                    if not self._is_exsai_topo_valid(clusters, peak_idx, target_idx):
                        continue

                    if peak_idx < len(clusters):
                        cl = clusters[peak_idx]
                        return (cl.low, cl.high)

        if zone_type == 'Excesso que Sai no Fundo' and is_buy:
            for ex_idx, valley_idx, _ in self._analyzer.excess_bottom:
                if valley_idx <= target_idx:
                    if not self._is_exsai_fundo_valid(clusters, valley_idx, target_idx):
                        continue

                    if valley_idx < len(clusters):
                        cl = clusters[valley_idx]
                        return (cl.low, cl.high)

        if zone_type == 'Excesso de Compra' and not is_buy:
            for idx, tp, _ in self._analyzer.exc_aus:
                if tp == 'EC' and idx <= target_idx:
                    if idx < len(clusters):
                        cl = clusters[idx]
                        return (cl.low, cl.high)

        if zone_type == 'Excesso de Oferta' and is_buy:
            for idx, tp, _ in self._analyzer.exc_aus:
                if tp == 'EV' and idx <= target_idx:
                    if idx < len(clusters):
                        cl = clusters[idx]
                        return (cl.low, cl.high)

        return None

    def _is_exsai_topo_valid(
        self,
        clusters: List[Cluster],
        peak_idx: int,
        current_idx: int
    ) -> bool:
        """Verifica se EX.SAI Topo ainda é válido (não invalidado)."""
        if peak_idx >= len(clusters):
            return False

        peak = clusters[peak_idx]

        for j in range(peak_idx + 1, min(current_idx + 1, len(clusters))):
            cl = clusters[j]
            if cl.delta > 0:  # Cluster de compra
                # Invalidado se POC > peak.POC ou close > peak.close
                if cl.poc > peak.poc or cl.close > peak.close:
                    return False

        return True

    def _is_exsai_fundo_valid(
        self,
        clusters: List[Cluster],
        valley_idx: int,
        current_idx: int
    ) -> bool:
        """Verifica se EX.SAI Fundo ainda é válido."""
        if valley_idx >= len(clusters):
            return False

        valley = clusters[valley_idx]

        for j in range(valley_idx + 1, min(current_idx + 1, len(clusters))):
            cl = clusters[j]
            if cl.delta < 0:  # Cluster de venda
                if cl.poc < valley.poc or cl.close < valley.close:
                    return False

        return True

    # Gerenciamento de ordens virtuais

    def open_order(self, result: SimulationResult, is_real: bool = False) -> VirtualOrder:
        """Abre uma ordem virtual baseada no resultado da simulação."""
        order_id = f"{int(time.time() * 1000)}_{result.cluster_idx}"

        order = VirtualOrder(
            id=order_id,
            strategy_name=result.strategy_name,
            direction=result.direction,
            entry_price=result.entry_price,
            tp_price=result.tp_price,
            sl_price=result.sl_price,
            status=OrderStatus.OPEN,
            cluster_idx=result.cluster_idx,
            opened_at=datetime.now(),
            is_real=is_real,
        )

        with self._lock:
            self._virtual_orders.append(order)

        self._notify_order_open(order)
        return order

    def check_orders_hit(self, high: float, low: float):
        """
        Verifica se alguma ordem virtual atingiu TP ou SL.

        Args:
            high: Preço máximo a verificar
            low: Preço mínimo a verificar
        """
        with self._lock:
            orders = [o for o in self._virtual_orders if o.status == OrderStatus.OPEN]

        for order in orders:
            result = self._check_single_order_hit(order, high, low)

            if result is not None:
                with self._lock:
                    order.status = result
                    order.closed_at = datetime.now()

                    if result == OrderStatus.WIN:
                        order.closed_price = order.tp_price
                    else:
                        order.closed_price = order.sl_price

                    # Calcula lucro em pontos
                    if order.direction == OrderDirection.BUY:
                        order.profit_points = order.closed_price - order.entry_price
                    else:
                        order.profit_points = order.entry_price - order.closed_price

                self._notify_order_close(order)

    def _check_single_order_hit(
        self,
        order: VirtualOrder,
        high: float,
        low: float
    ) -> Optional[OrderStatus]:
        """Verifica hit de uma ordem."""
        if order.direction == OrderDirection.BUY:
            if high >= order.tp_price:
                return OrderStatus.WIN
            if low <= order.sl_price:
                return OrderStatus.LOSS
        else:
            if low <= order.tp_price:
                return OrderStatus.WIN
            if high >= order.sl_price:
                return OrderStatus.LOSS
        return None

    def has_open_order(self) -> bool:
        """Verifica se há ordem aberta."""
        with self._lock:
            return any(o.status == OrderStatus.OPEN for o in self._virtual_orders)

    def get_open_orders(self) -> List[VirtualOrder]:
        """Retorna ordens abertas."""
        with self._lock:
            return [o for o in self._virtual_orders if o.status == OrderStatus.OPEN]

    def get_all_orders(self) -> List[VirtualOrder]:
        """Retorna todas as ordens."""
        with self._lock:
            return list(self._virtual_orders)

    def clear_orders(self):
        """Limpa todas as ordens virtuais."""
        with self._lock:
            self._virtual_orders.clear()

    def get_stats(self) -> SimulationStats:
        """Retorna estatísticas das ordens."""
        with self._lock:
            orders = list(self._virtual_orders)

        stats = SimulationStats()
        stats.total_orders = len(orders)
        stats.wins = sum(1 for o in orders if o.status == OrderStatus.WIN)
        stats.losses = sum(1 for o in orders if o.status == OrderStatus.LOSS)
        stats.open_orders = sum(1 for o in orders if o.status == OrderStatus.OPEN)

        closed = stats.wins + stats.losses
        if closed > 0:
            stats.win_rate = (stats.wins / closed) * 100

        stats.total_profit_points = sum(o.profit_points for o in orders
                                        if o.status in (OrderStatus.WIN, OrderStatus.LOSS))

        return stats

    # Callbacks

    def on_order_open(self, callback: Callable):
        """Registra callback para abertura de ordem."""
        self._on_order_open.append(callback)

    def on_order_close(self, callback: Callable):
        """Registra callback para fechamento de ordem."""
        self._on_order_close.append(callback)

    def _notify_order_open(self, order: VirtualOrder):
        """Notifica callbacks de abertura."""
        for callback in self._on_order_open:
            try:
                callback(order)
            except Exception as e:
                self._log(f"Erro em callback de open: {e}", 'warn')

    def _notify_order_close(self, order: VirtualOrder):
        """Notifica callbacks de fechamento."""
        for callback in self._on_order_close:
            try:
                callback(order)
            except Exception as e:
                self._log(f"Erro em callback de close: {e}", 'warn')

    def _log(self, msg: str, tag: str = 'info'):
        """Log interno."""
        self._logger(f"[Simulator] {msg}", tag)

    # =========================================================================
    # HELPERS PARA EXTRA_CONDITION_TYPES
    # =========================================================================

    def _check_or_pair(
        self,
        target: int,
        pair: Tuple[str, str],
        min_pct: float
    ) -> bool:
        """
        Verifica condições OR de pares (EC ou PC, AC ou RC, etc).

        Args:
            target: Índice do cluster alvo
            pair: Tupla com os dois tipos (ex: ('EC', 'PC'))
            min_pct: Porcentagem mínima (pode ser string 'X/Y')

        Returns:
            True se qualquer um dos tipos bater
        """
        if self._analyzer is None:
            return False

        # Parse min_pct (pode ser 'X/Y' para thresholds individuais)
        thresholds = self._parse_min_pct(min_pct, 2)

        # Tipos que usam exc_aus (EC, AC, EV, AV)
        exc_aus_types = {'EC', 'AC', 'EV', 'AV'}
        # Tipos que usam progressions (PC, RC, PV, RV)
        prog_types = {'PC', 'RC', 'PV', 'RV'}

        for i, tp in enumerate(pair):
            thr = thresholds[i] if i < len(thresholds) else 0

            if tp in exc_aus_types:
                # Checa em exc_aus com threshold
                for idx, tipo, pct in self._analyzer.exc_aus:
                    if idx == target and tipo == tp:
                        if thr > 0:
                            if round(abs(pct)) >= thr:
                                return True
                        else:
                            return True

            elif tp in prog_types:
                # Checa em progressions (sem threshold)
                for idx, tipo in self._analyzer.progressions:
                    if idx == target and tipo == tp:
                        return True

        return False

    def _check_or_quad(
        self,
        target: int,
        quad: Tuple[str, str, str, str],
        min_pct: float
    ) -> bool:
        """
        Verifica condições OR quádruplas (AC ou RC ou EC ou PC, etc).

        Args:
            target: Índice do cluster alvo
            quad: Tupla com os 4 tipos
            min_pct: Porcentagem mínima (pode ser string 'a/b/c/d')

        Returns:
            True se qualquer um dos tipos bater
        """
        if self._analyzer is None:
            return False

        # Parse min_pct para 4 thresholds
        thresholds = self._parse_min_pct(min_pct, 4)

        exc_aus_types = {'EC', 'AC', 'EV', 'AV'}
        prog_types = {'PC', 'RC', 'PV', 'RV'}

        for i, tp in enumerate(quad):
            thr = thresholds[i] if i < len(thresholds) else 0

            if tp in exc_aus_types:
                for idx, tipo, pct in self._analyzer.exc_aus:
                    if idx == target and tipo == tp:
                        if thr > 0:
                            if round(abs(pct)) >= thr:
                                return True
                        else:
                            return True

            elif tp in prog_types:
                for idx, tipo in self._analyzer.progressions:
                    if idx == target and tipo == tp:
                        return True

        return False

    def _parse_min_pct(self, min_pct, n: int) -> List[float]:
        """Parse min_pct string 'X/Y' ou 'a/b/c/d' para lista de thresholds."""
        if min_pct is None:
            return [0.0] * n

        s = str(min_pct).strip()
        if '/' in s:
            parts = s.split('/')
            return [float(p) if p else 0.0 for p in parts]
        else:
            v = float(s) if s else 0.0
            return [v] * n

    def _check_nivel_grande(
        self,
        ctype: str,
        cond: Dict,
        clusters: List[Cluster],
        target: int
    ) -> bool:
        """
        Verifica condições 'Nivel Grande' (12 tipos).

        Analisa níveis dentro do cluster procurando barrinhas grandes
        em relação à POC de um cluster de referência.
        """
        if target < 0 or target >= len(clusters):
            return False

        cl = clusters[target]
        min_pct = cond.get('min_pct', 50)
        poc_ref_cluster = cond.get('poc_ref_cluster', 0)

        # POC de referência
        ref_idx = target - poc_ref_cluster
        if ref_idx < 0 or ref_idx >= len(clusters):
            return False

        ref_poc = clusters[ref_idx].poc
        if ref_poc <= 0:
            return False

        # Determina se é Acima ou Abaixo
        above = 'Acima' in ctype

        # Determina direção (Compra, Venda, ou qualquer)
        if 'Compra' in ctype:
            dir_filter = 'compra'
        elif 'Venda' in ctype:
            dir_filter = 'venda'
        else:
            dir_filter = None

        # Verifica se é variante "OU POC"
        is_ou_poc = 'OU POC' in ctype

        # Se é variante OU POC, primeiro checa se a própria POC está na posição
        if is_ou_poc:
            own_poc = cl.poc
            if above and own_poc > ref_poc:
                return True
            if not above and own_poc < ref_poc:
                return True

        # Checa níveis grandes
        levels = getattr(cl, 'level_data', None) or cl.levels if hasattr(cl, 'levels') else []
        if not levels:
            return False

        # Calcula volume máximo do cluster
        max_vol = 0
        for lv in levels:
            ask_v = lv.get('ask', lv.get('ask_vol', 0))
            bid_v = lv.get('bid', lv.get('bid_vol', 0))
            total = ask_v + bid_v
            if total > max_vol:
                max_vol = total

        if max_vol <= 0:
            return False

        # Procura nível que satisfaça as condições
        for lv in levels:
            lv_price = lv.get('price', lv.get('p', 0))
            ask_v = lv.get('ask', lv.get('ask_vol', 0))
            bid_v = lv.get('bid', lv.get('bid_vol', 0))
            total = ask_v + bid_v

            # Verifica largura mínima (% do max_vol)
            width_pct = (total / max_vol) * 100 if max_vol > 0 else 0
            if width_pct < min_pct:
                continue

            # Verifica direção do nível
            if dir_filter == 'compra' and ask_v <= bid_v:
                continue
            if dir_filter == 'venda' and bid_v <= ask_v:
                continue

            # Verifica posição vs POC de referência
            if above and lv_price > ref_poc:
                return True
            if not above and lv_price < ref_poc:
                return True

        return False

    def _check_corpo_grande(
        self,
        clusters: List[Cluster],
        target: int,
        min_pct: float
    ) -> bool:
        """
        Verifica se o cluster tem corpo grande (% do range médio).

        min_pct: porcentagem mínima em relação à média dos últimos 5 clusters
        """
        if target < 1:
            return False

        cl = clusters[target]
        body = abs(cl.close - cl.open)

        # Calcula média dos últimos 5 corpos
        bodies = []
        for i in range(max(0, target - 5), target):
            c = clusters[i]
            bodies.append(abs(c.close - c.open))

        if not bodies:
            return True  # Sem referência, passa

        avg_body = sum(bodies) / len(bodies)
        if avg_body <= 0:
            return True

        pct = (body / avg_body) * 100
        return pct >= min_pct

    def _check_poc_terco(self, cl: Cluster, terco: str) -> bool:
        """
        Verifica se POC está no terço baixo, médio ou alto do cluster.
        """
        if cl.high <= cl.low:
            return False

        range_h = cl.high - cl.low
        poc_pos = (cl.poc - cl.low) / range_h  # 0.0 a 1.0

        if terco == 'baixo':
            return poc_pos <= 0.33
        elif terco == 'medio':
            return 0.33 < poc_pos <= 0.66
        elif terco == 'alto':
            return poc_pos > 0.66

        return False

    def _check_maioria_niveis(
        self,
        cl: Cluster,
        direcao: str,
        min_pct: float
    ) -> bool:
        """
        Verifica se a maioria dos níveis tem a direção especificada.

        min_pct: % mínimo de níveis na direção (ex: 60 = 60% dos níveis)
        """
        levels = getattr(cl, 'level_data', None) or getattr(cl, 'levels', [])
        if not levels:
            return False

        count_dir = 0
        total = len(levels)

        for lv in levels:
            ask_v = lv.get('ask', lv.get('ask_vol', 0))
            bid_v = lv.get('bid', lv.get('bid_vol', 0))

            if direcao == 'compra' and ask_v > bid_v:
                count_dir += 1
            elif direcao == 'venda' and bid_v > ask_v:
                count_dir += 1

        if total <= 0:
            return False

        pct = (count_dir / total) * 100
        return pct >= min_pct

    def _check_poc_direction(self, cl: Cluster, direcao: str) -> bool:
        """
        Verifica se o nível da POC tem a direção especificada.
        """
        levels = getattr(cl, 'level_data', None) or getattr(cl, 'levels', [])
        if not levels:
            return False

        # Encontra o nível da POC
        poc_lv = None
        for lv in levels:
            lv_price = lv.get('price', lv.get('p', 0))
            if abs(lv_price - cl.poc) < 0.001:  # Tolerância pequena
                poc_lv = lv
                break

        if poc_lv is None:
            return False

        ask_v = poc_lv.get('ask', poc_lv.get('ask_vol', 0))
        bid_v = poc_lv.get('bid', poc_lv.get('bid_vol', 0))

        if direcao == 'compra':
            return ask_v > bid_v
        elif direcao == 'venda':
            return bid_v > ask_v

        return False

    def _check_perto_topo_fundo(
        self,
        clusters: List[Cluster],
        target: int,
        zone_type: str,
        min_pct: float,
        price_step: float
    ) -> bool:
        """
        Verifica proximidade a topo/fundo.

        zone_type: 'ultimo_topo', 'ultimo_fundo', 'proximo_topo', 'proximo_fundo'
        min_pct: distância máxima em passos de preço
        """
        if self._analyzer is None:
            return False

        cl = clusters[target]

        # Obtém topos e fundos do analyzer
        if 'topo' in zone_type:
            segments = self._analyzer.get_top_segments() if hasattr(self._analyzer, 'get_top_segments') else []
            ref_price = cl.high
        else:
            segments = self._analyzer.get_bottom_segments() if hasattr(self._analyzer, 'get_bottom_segments') else []
            ref_price = cl.low

        if not segments:
            return False

        # Encontra o segmento relevante
        zone_price = None
        if 'ultimo' in zone_type:
            # Último ativo (mais recente válido)
            for seg in reversed(segments):
                if seg[0] <= target:  # seg[0] = início do segmento
                    zone_price = seg[1]  # seg[1] = preço
                    break
        else:
            # Próximo (primeiro após o cluster atual)
            for seg in segments:
                if seg[0] > target:
                    zone_price = seg[1]
                    break

        if zone_price is None:
            return False

        # Calcula distância em passos
        dist = abs(ref_price - zone_price) / price_step if price_step > 0 else 0
        return dist <= min_pct

    def _check_poc_vol_pct(
        self,
        clusters: List[Cluster],
        target: int,
        cond: Dict
    ) -> bool:
        """
        Verifica se volume da POC é >= X% da POC de outro cluster.
        """
        min_pct = cond.get('min_pct', 50)
        ref_cluster = cond.get('poc_ref_cluster', 1)

        ref_idx = target - ref_cluster
        if ref_idx < 0 or ref_idx >= len(clusters):
            return False

        cl = clusters[target]
        ref_cl = clusters[ref_idx]

        # Volume da POC do cluster atual
        poc_vol = self._get_poc_volume(cl)
        # Volume da POC do cluster de referência
        ref_poc_vol = self._get_poc_volume(ref_cl)

        if ref_poc_vol <= 0:
            return True

        pct = (poc_vol / ref_poc_vol) * 100
        return pct >= min_pct

    def _get_poc_volume(self, cl: Cluster) -> float:
        """Obtém volume total do nível da POC."""
        levels = getattr(cl, 'level_data', None) or getattr(cl, 'levels', [])
        for lv in levels:
            lv_price = lv.get('price', lv.get('p', 0))
            if abs(lv_price - cl.poc) < 0.001:
                ask_v = lv.get('ask', lv.get('ask_vol', 0))
                bid_v = lv.get('bid', lv.get('bid_vol', 0))
                return ask_v + bid_v
        return 0

    def _check_poc_compare(
        self,
        clusters: List[Cluster],
        target: int,
        cond: Dict
    ) -> bool:
        """
        Verifica se POC <= POC do cluster de referência.
        """
        ref_cluster = cond.get('poc_ref_cluster', 1)

        ref_idx = target - ref_cluster
        if ref_idx < 0 or ref_idx >= len(clusters):
            return False

        cl = clusters[target]
        ref_cl = clusters[ref_idx]

        return cl.poc <= ref_cl.poc

    def _check_sem_pavio(
        self,
        cl: Cluster,
        lado: str,
        price_step: float
    ) -> bool:
        """
        Verifica se cluster não tem pavio superior ou inferior.

        lado: 'superior' ou 'inferior'
        """
        body_top = max(cl.open, cl.close)
        body_bot = min(cl.open, cl.close)

        tolerance = price_step * 0.5

        if lado == 'superior':
            # Pavio superior = high - body_top
            wick = cl.high - body_top
            return wick <= tolerance
        else:
            # Pavio inferior = body_bot - low
            wick = body_bot - cl.low
            return wick <= tolerance

    def _check_pavio_n_niveis(
        self,
        cl: Cluster,
        lado: str,
        n_levels: int,
        price_step: float
    ) -> bool:
        """
        Verifica se pavio tem pelo menos N níveis.
        """
        body_top = max(cl.open, cl.close)
        body_bot = min(cl.open, cl.close)

        if lado == 'superior':
            wick = cl.high - body_top
        else:
            wick = body_bot - cl.low

        if price_step <= 0:
            return False

        wick_levels = wick / price_step
        return wick_levels >= n_levels

    def _check_pavio_padrao(
        self,
        cl: Cluster,
        lado: str,
        pattern: str,
        price_step: float
    ) -> bool:
        """
        Verifica se pavio segue um padrão específico.

        pattern: ex. 'crescente', 'decrescente', 'uniforme'
        """
        # Obtém níveis do pavio
        levels = getattr(cl, 'level_data', None) or getattr(cl, 'levels', [])
        if not levels:
            return False

        body_top = max(cl.open, cl.close)
        body_bot = min(cl.open, cl.close)

        # Filtra níveis do pavio
        wick_levels = []
        for lv in levels:
            lv_price = lv.get('price', lv.get('p', 0))
            if lado == 'superior' and lv_price > body_top:
                wick_levels.append(lv)
            elif lado == 'inferior' and lv_price < body_bot:
                wick_levels.append(lv)

        if len(wick_levels) < 2:
            return pattern == 'uniforme'

        # Ordena por preço
        wick_levels.sort(key=lambda x: x.get('price', x.get('p', 0)),
                        reverse=(lado == 'superior'))

        # Calcula volumes
        volumes = []
        for lv in wick_levels:
            ask_v = lv.get('ask', lv.get('ask_vol', 0))
            bid_v = lv.get('bid', lv.get('bid_vol', 0))
            volumes.append(ask_v + bid_v)

        if not volumes:
            return False

        # Verifica padrão
        if pattern == 'crescente':
            return all(volumes[i] <= volumes[i+1] for i in range(len(volumes)-1))
        elif pattern == 'decrescente':
            return all(volumes[i] >= volumes[i+1] for i in range(len(volumes)-1))
        elif pattern == 'uniforme':
            if len(volumes) < 2:
                return True
            avg = sum(volumes) / len(volumes)
            tolerance = avg * 0.3  # 30% de variação
            return all(abs(v - avg) <= tolerance for v in volumes)

        return False

    def _check_retracao_poc(
        self,
        cond: Dict,
        clusters: List[Cluster],
        target: int,
        prog_type: str,  # 'PV' ou 'PC'
        price_step: float
    ) -> bool:
        """
        Verifica Retração POC PV ou PC.

        prog_type: 'PV' (resistência) ou 'PC' (suporte)
        """
        if self._analyzer is None:
            return False

        MAX_PROG_DIST = 80
        n_cl = len(clusters)

        # Parâmetros da condição
        mode_aproximar = cond.get('mode_aproximar', True)
        aproximar_levels = cond.get('aproximar_levels', 3)
        mode_tocar = cond.get('mode_tocar', True)
        mode_romper = cond.get('mode_romper', False)
        romper_levels = cond.get('romper_levels', 1)
        min_levels = cond.get('min_pct', 1)
        c0_dir = cond.get('c0_dir', 'compra' if prog_type == 'PV' else 'venda')

        cl = clusters[target]

        # Verifica direção do C0
        if c0_dir == 'compra' and cl.delta <= 0:
            return False
        if c0_dir == 'venda' and cl.delta >= 0:
            return False

        # Determina set de usados e fire_counts
        if prog_type == 'PV':
            used_indices = self._used_pv_indices
            fire_counts = self._retracao_pv_fire_counts
        else:
            used_indices = self._used_pc_indices
            fire_counts = self._retracao_pc_fire_counts

        max_triggers = cond.get('max_triggers', 1)
        half = 0.5 * price_step

        # Procura progressões válidas
        for idx, tp in self._analyzer.progressions:
            if tp != prog_type:
                continue
            if idx in used_indices:
                continue
            if n_cl - idx > MAX_PROG_DIST:
                continue
            if fire_counts.get(idx, 0) >= max_triggers:
                continue
            if idx >= len(clusters):
                continue

            prog_cl = clusters[idx]
            prog_poc = prog_cl.poc

            # Regra de invalidação (espelhada por tipo)
            invalidated = False
            for j in range(idx + 1, min(target + 1, n_cl)):
                if prog_type == 'PV' and clusters[j].close > prog_poc:
                    invalidated = True
                    break
                if prog_type == 'PC' and clusters[j].close < prog_poc:
                    invalidated = True
                    break
            if invalidated:
                continue

            # Verifica match
            if prog_type == 'PV':
                ref = cl.high  # BUY aproximando resistência
                matched = False
                if mode_aproximar:
                    if prog_poc - (aproximar_levels + 0.5) * price_step <= ref < prog_poc - half:
                        matched = True
                if mode_tocar:
                    if prog_poc - half <= ref <= prog_poc + half:
                        matched = True
                if mode_romper:
                    if ref >= prog_poc + (romper_levels - 0.5) * price_step:
                        matched = True
            else:  # PC
                ref = cl.low  # SELL aproximando suporte
                matched = False
                if mode_aproximar:
                    if prog_poc + (aproximar_levels + 0.5) * price_step >= ref > prog_poc + half:
                        matched = True
                if mode_tocar:
                    if prog_poc - half <= ref <= prog_poc + half:
                        matched = True
                if mode_romper:
                    if ref <= prog_poc - (romper_levels - 0.5) * price_step:
                        matched = True

            if matched:
                # Conta níveis do C0 próximos à POC
                levels = getattr(cl, 'level_data', None) or getattr(cl, 'levels', [])
                cnt = 0
                for lv in levels:
                    lv_price = lv.get('price', lv.get('p', 0))
                    if prog_type == 'PV':
                        if lv_price >= prog_poc - (aproximar_levels + 0.5) * price_step:
                            cnt += 1
                    else:
                        if lv_price <= prog_poc + (aproximar_levels + 0.5) * price_step:
                            cnt += 1

                if cnt >= min_levels:
                    return True

        return False

    def _check_quebra_liq_pv(
        self,
        cond: Dict,
        clusters: List[Cluster],
        target: int,
        price_step: float
    ) -> bool:
        """
        Verifica Quebra de Liquidez PV.

        Diferente da Retração, a quebra da POC é o GATILHO, não a invalidação.
        """
        if self._analyzer is None:
            return False

        MAX_PV_DIST = 80
        n_cl = len(clusters)
        cl = clusters[target]

        # C0 deve ser BUY
        if cl.delta <= 0:
            return False

        pv_ref_point = cond.get('pv_ref_point', 'abertura')
        pv_offset_steps = cond.get('pv_offset_steps', 0)

        # Procura PV válida
        for idx, tp in self._analyzer.progressions:
            if tp != 'PV':
                continue
            if idx in self._used_pv_indices:
                continue
            if n_cl - idx > MAX_PV_DIST:
                continue
            if idx >= len(clusters):
                continue

            pv_cl = clusters[idx]

            # Determina referência da PV
            if pv_ref_point == 'pavio':
                ref_price = pv_cl.high
            else:
                ref_price = pv_cl.open

            required_open = ref_price + pv_offset_steps * price_step

            # C0 abre acima da referência
            if cl.open >= required_open:
                # POC no terço médio ou superior
                if cl.high > cl.low:
                    poc_pos = (cl.poc - cl.low) / (cl.high - cl.low)
                    if poc_pos >= 0.33:
                        return True

        return False

    def _check_ausencia_compra_pv(
        self,
        clusters: List[Cluster],
        target: int
    ) -> bool:
        """
        Verifica Ausência de Compra na PV.

        Cluster de venda (AC) após cluster que estava próximo de uma PV.
        """
        if self._analyzer is None:
            return False

        cl = clusters[target]

        # Cluster deve ser de compra mas com características de ausência
        if cl.delta <= 0:
            return False

        # Verifica se é AC (Ausência de Compra)
        for idx, tp, pct in self._analyzer.exc_aus:
            if idx == target and tp == 'AC':
                return True

        return False

    def _check_forming_toca(
        self,
        clusters: List[Cluster],
        target: int,
        forming: Optional[Cluster],
        zone: str,  # 'topo' ou 'fundo'
        price_step: float
    ) -> bool:
        """
        Verifica se o forming toca topo ou fundo.
        """
        if forming is None:
            return False

        if self._analyzer is None:
            return False

        # Obtém zonas do analyzer
        if zone == 'topo':
            segments = self._analyzer.get_top_segments() if hasattr(self._analyzer, 'get_top_segments') else []
            ref = forming.high
        else:
            segments = self._analyzer.get_bottom_segments() if hasattr(self._analyzer, 'get_bottom_segments') else []
            ref = forming.low

        if not segments:
            return False

        # Último segmento ativo
        zone_price = None
        for seg in reversed(segments):
            zone_price = seg[1]  # preço do segmento
            break

        if zone_price is None:
            return False

        # Tolerância de meio passo
        tolerance = price_step * 0.5

        if zone == 'topo':
            return ref >= zone_price - tolerance
        else:
            return ref <= zone_price + tolerance
