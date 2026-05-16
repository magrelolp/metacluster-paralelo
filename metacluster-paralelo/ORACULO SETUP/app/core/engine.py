# -*- coding: utf-8 -*-
"""
ClusterEngine - Motor de criação de clusters.

Lógica fiel ao CClusters::AddTick do indicador C++:
- Usa last price (ou fallback bid/ask) e tick volume
- Determina deal direction por tick flags (TICK_FLAG_BUY/SELL)
- Tracks ask/bid volumes por nível de preço
- Delta = sum_ask - sum_bid
- Suporta múltiplos tipos de cluster

REGRA CRÍTICA (ver integridade-clusters.md):
A fórmula de volume "faculdade" e a lógica de fechamento são PROTEGIDAS.
Qualquer alteração requer aprovação explícita do usuário.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Dict, Optional, Any, Callable
from enum import IntEnum
import math

from .models import Level, Cluster, ClusterSide


class ClusterType(IntEnum):
    """Tipos de critério para fechamento de cluster."""
    TIMESLOT = 0   # Fecha por intervalo de tempo
    DELTA = 1      # Fecha quando |delta| >= critério
    VOLUMES = 2    # Fecha quando volume total (ask+bid) >= critério
    PRICE = 3      # Fecha quando range de preço >= critério (em ticks)
    COUNT = 4      # Fecha quando número de ticks >= critério
    DEAL = 5       # Fecha quando muda a direção do deal
    REVERSAL = 6   # Fecha em reversão >= critério (em ticks)
    OPEN = 7       # Fecha quando |last - open| > critério (em ticks)


class VolumeLevel:
    """
    Volume ask/bid em um nível de preço dentro do cluster.

    Usa __slots__ para otimização de memória e performance.
    """
    __slots__ = ('ask', 'bid', 'nask', 'nbid')

    def __init__(self):
        self.ask = 0
        self.bid = 0
        self.nask = 0
        self.nbid = 0


@dataclass
class ClusterData:
    """
    Dados de um cluster individual (equivalente a Data[i] no C++).

    Armazena estado durante a formação do cluster.
    """
    time_msc: int = 0
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    close: float = 0.0
    closetime_msc: int = 0
    delta: int = 0          # sum.ask - sum.bid
    maxdelta: int = 0       # máximo delta durante o cluster
    mindelta: int = 0       # mínimo delta durante o cluster
    count: int = 0          # número de ticks
    volumes: List[VolumeLevel] = field(default_factory=list)
    size: int = 0           # número de níveis de preço
    sum_ask: int = 0        # total ask volume
    sum_bid: int = 0        # total bid volume
    sum_nask: int = 0       # total ask trades count
    sum_nbid: int = 0       # total bid trades count
    maxask: int = 0         # máximo volume ask em um nível
    maxbid: int = 0         # máximo volume bid em um nível
    imaxask: int = 0        # índice do nível com max ask
    imaxbid: int = 0        # índice do nível com max bid
    max_total: int = 0      # máximo volume total (ask+bid) em um nível
    imax: int = 0           # índice do nível com max total
    maxdeltalevel: int = 0  # máximo |delta| em um nível
    indextick: int = 0
    iday: int = 0
    itz: int = 0

    def free(self):
        """Reseta todos os valores para o estado inicial."""
        self.time_msc = 0
        self.open = 0.0
        self.high = 0.0
        self.low = 0.0
        self.close = 0.0
        self.closetime_msc = 0
        self.delta = 0
        self.maxdelta = 0
        self.mindelta = 0
        self.count = 0
        self.volumes = []
        self.size = 0
        self.sum_ask = 0
        self.sum_bid = 0
        self.sum_nask = 0
        self.sum_nbid = 0
        self.maxask = 0
        self.maxbid = 0
        self.imaxask = 0
        self.imaxbid = 0
        self.max_total = 0
        self.imax = 0
        self.maxdeltalevel = 0
        self.indextick = 0
        self.iday = 0
        self.itz = 0


@dataclass
class MaxStats:
    """Estatísticas máximas (equivalente a max/maxdays/maxtimezones)."""
    ask: int = 0
    bid: int = 0
    sum: int = 0
    delta: int = 0
    low: float = field(default_factory=lambda: float('inf'))
    high: float = field(default_factory=lambda: float('-inf'))
    start: int = 0
    end: int = 0


class ClusterEngine:
    """
    Motor de criação de clusters a partir de ticks.

    Lógica fiel ao CClusters::AddTick do indicador C++:
    - Usa last price (ou fallback bid/ask) e tick volume
    - Determina deal direction por tick flags (TICK_FLAG_BUY/SELL)
    - Tracks ask/bid volumes por nível de preço
    - Delta = sum_ask - sum_bid
    - Suporta múltiplos tipos de cluster (delta, volumes, price, count, etc.)
    - Novo cluster em mudança de dia/timezone

    REGRAS CRÍTICAS (PROTEGIDAS - ver integridade-clusters.md):

    1. Fórmula de volume CFD ("faculdade"):
       d_ask = ask - prev_ask
       d_bid = prev_bid - bid
       va = int(d_ask / tick_size)   # trunc
       vb = int(d_bid / tick_size)   # trunc
       volume = max(1, max(abs(va), abs(vb)))

    2. NPS (Normalize Price Step):
       Aritmética inteira para evitar erros de float.

    3. POC recalculada por completo no _finalize_cluster.

    4. Transição histórico->RT: NUNCA resetar _prev_price_cfd,
       _prev_ask_cfd, _prev_bid_cfd.
    """

    def __init__(
        self,
        tick_size: float,
        point: float,
        price_step: Optional[float] = None,
        cluster_type: ClusterType = ClusterType.DELTA,
        cluster_criterion: int = 1500,
        timeslot_seconds: int = 300,
        flag_day: bool = True,
        flag_timezone: bool = False,
        timezone_starts: Optional[List[int]] = None,
    ):
        """
        Inicializa o motor de clusters.

        Args:
            tick_size: Tamanho do tick (trade_tick_size) para cálculo de volume
            point: Point do símbolo
            price_step: Step de normalização de preços (MtickSize). Se None, usa tick_size
            cluster_type: Tipo de critério para fechamento
            cluster_criterion: Critério para fechar o cluster (depende do tipo)
            timeslot_seconds: Para TYPE_CLUSTER_TIMESLOT: intervalo em segundos
            flag_day: Novo cluster na mudança de dia
            flag_timezone: Novo cluster na mudança de timezone
            timezone_starts: Lista de offsets em minutos desde meia-noite
        """
        self.tick_size = tick_size
        self.point = point
        self.price_step = price_step if price_step and price_step > 0 else tick_size
        self.cluster_type = cluster_type
        self.cluster_criterion = cluster_criterion
        self.timeslot = timeslot_seconds
        self.flag_day = flag_day
        self.flag_timezone = flag_timezone
        self.timezone_starts = timezone_starts or []

        self.ready = True

        # Estado global
        self.clusters: List[Dict[str, Any]] = []  # lista de clusters finalizados
        self.current = ClusterData()  # cluster em formação
        self.currpos = 0
        self.count = 0              # total clusters fechados
        self.reversal = 0           # -1 = último update foi low; 1 = high
        self.indextick = 0
        self.lasttickmsc = 0
        self.typelastdeal = -1      # último tipo de deal
        self._prev_bid = 0.0        # para inferir deal direction
        self._prev_infer = 0.0
        self._last_deal = 0

        # Máximos globais
        self.gmax = MaxStats()

        # Dia
        self.nextday = 0            # timestamp do próximo dia (segundos)
        self.cday = 0
        self.maxdays = [MaxStats()]

        # Timezones
        self.nextperiod = [0] * max(len(self.timezone_starts), 1)
        self.ctimezone = 0
        self.maxtimezones = [MaxStats()]
        self.timezones: List[int] = []

        # Timeslot
        self.nexttime = 0

        # Remainder (quanto falta para fechar)
        self.remainder = cluster_criterion

        # Primeira inicialização
        self._first_tick = True

        # Estado persistente CFD (PROTEGIDO - nunca resetar na transição hist->RT)
        self._prev_price_cfd = 0.0
        self._prev_ask_cfd = 0.0
        self._prev_bid_cfd = 0.0
        self._frac_remainder = 0.0  # acumulador fracional (pode ser resetado)

        # Debug/diagnóstico
        self.total_ticks_recebidos = 0
        self.total_ticks_pulados = 0
        self.total_ticks_processados = 0

        # Estado do classificador de agressor
        self._prev_mid = 0.0

        # Contadores de debug
        self._dbg_flag_bid = 0
        self._dbg_flag_ask = 0
        self._dbg_flag_last = 0
        self._dbg_flag_buy = 0
        self._dbg_flag_sell = 0
        self._dbg_vol_sum = 0
        self._dbg_vol_zero_ticks = 0
        self._dbg_va_nonzero = 0
        self._dbg_vb_nonzero = 0

        # Modos especiais
        self._count_only_volume = False
        self._trades_only_mode = False

    def _normalize_price(self, price: float) -> float:
        """
        NPS - Normaliza preço para o price_step (MtickSize).

        Aritmética inteira para evitar erros de float em 0.5.
        """
        if self.price_step <= 0:
            return price
        return round(round(price / self.price_step) * self.price_step, 10)

    def _price_index(self, price: float, low: float) -> int:
        """MINDEX - Calcula índice do preço relativo ao low do cluster."""
        if self.price_step <= 0:
            return 0
        return int(round((price - low) / self.price_step))

    def _add_levels_low(self, cluster: ClusterData, new_low: float):
        """Expande o array de volumes para baixo (novo low)."""
        if cluster.size == 0:
            cluster.volumes = [VolumeLevel()]
            cluster.size = 1
            return

        n_new = int(round((cluster.low - new_low) / self.price_step))
        if n_new <= 0:
            return
        new_vols = [VolumeLevel() for _ in range(n_new)]
        cluster.volumes = new_vols + cluster.volumes
        cluster.size += n_new

    def _add_levels_high(self, cluster: ClusterData, new_high: float):
        """Expande o array de volumes para cima (novo high)."""
        if cluster.size == 0:
            cluster.volumes = [VolumeLevel()]
            cluster.size = 1
            return

        n_new = int(round((new_high - cluster.high) / self.price_step))
        if n_new <= 0:
            return
        cluster.volumes.extend(VolumeLevel() for _ in range(n_new))
        cluster.size += n_new

    def _init_cluster(self, price: float, time_msc: int, nt: int = 0):
        """Inicializa novo cluster com valores iniciais."""
        c = self.current
        c.free()
        c.time_msc = nt * 1000 if nt != 0 else time_msc
        c.low = price
        c.high = price
        c.open = price
        c.close = price
        c.volumes = [VolumeLevel()]
        c.size = 1
        c.iday = self.cday
        c.itz = self.ctimezone

    def _finalize_cluster(self) -> Dict[str, Any]:
        """
        Finaliza cluster atual e retorna dicionário.

        REGRA CRÍTICA: POC SEMPRE recalculada por completo (loop por TODOS os níveis).
        NÃO usar imax incremental para POC final.
        """
        c = self.current

        # Calcula maxdeltalevel final
        c.maxdeltalevel = 0
        for vl in c.volumes:
            v = abs(vl.ask - vl.bid)
            if v > c.maxdeltalevel:
                c.maxdeltalevel = v

        if c.maxdeltalevel > self.gmax.delta:
            self.gmax.delta = c.maxdeltalevel
        if self.cday < len(self.maxdays) and c.maxdeltalevel > self.maxdays[c.iday].delta:
            self.maxdays[c.iday].delta = c.maxdeltalevel

        # Side
        side = "BUY" if c.delta > 0 else "SELL"

        # POC = nível com maior volume total (ask+bid) - RECALCULAR COMPLETO
        poc_price = c.low
        poc_idx = 0
        max_vol = 0
        for i in range(c.size):
            total = c.volumes[i].ask + c.volumes[i].bid
            if total > max_vol:
                max_vol = total
                poc_idx = i
        poc_price = c.low + poc_idx * self.price_step

        # Extrair níveis
        level_data = []
        for i in range(c.size):
            lv = c.volumes[i]
            total = lv.ask + lv.bid
            if total > 0 or i == 0 or i == c.size - 1:
                level_data.append({
                    'price': round(c.low + i * self.price_step, 10),
                    'ask': lv.ask,
                    'bid': lv.bid,
                    'nask': lv.nask,
                    'nbid': lv.nbid,
                })

        result = {
            "t_close": datetime.fromtimestamp(c.closetime_msc / 1000.0, tz=timezone.utc),
            "t_open": datetime.fromtimestamp(c.time_msc / 1000.0, tz=timezone.utc),
            "side": side,
            "ask_total": c.sum_ask,
            "bid_total": c.sum_bid,
            "delta": c.delta,
            "maxdelta": c.maxdelta,
            "mindelta": c.mindelta,
            "open": c.open,
            "high": c.high,
            "low": c.low,
            "close": c.close,
            "poc": poc_price,
            "count": c.count,
            "levels": c.size,
            "level_data": level_data,
            "max_vol_level": c.max_total,
            "maxdeltalevel": c.maxdeltalevel,
        }

        self.clusters.append(result)
        self.count += 1
        return result

    def _check_new_cluster(self, last: float, time_sec: int, deal: int) -> tuple:
        """
        Verifica todas as condições para criar novo cluster.

        Returns:
            Tupla (newcluster: bool, nt: int)
        """
        newcluster = False
        nt = 0
        c = self.current

        # Verificação de dia
        if time_sec >= self.nextday and self.nextday > 0:
            self.cday += 1
            if self.cday >= len(self.maxdays):
                self.maxdays.extend(MaxStats() for _ in range(6))
            if self.flag_day:
                newcluster = True
                if self.cluster_type == ClusterType.TIMESLOT:
                    nt = int(time_sec // self.timeslot) * self.timeslot
                    self.nexttime = nt + self.timeslot
                elif self.cluster_type == ClusterType.REVERSAL:
                    self.reversal = 0

            # Atualizar início dos períodos
            day_start = int(time_sec // 86400) * 86400
            for i in range(len(self.timezone_starts)):
                self.nextperiod[i] = day_start + self.timezone_starts[i] * 60
            self.nextday = day_start + 86400

        # Verificação de timezone
        if len(self.timezone_starts) > 0:
            nz = -1
            for i in range(len(self.timezone_starts)):
                if time_sec >= self.nextperiod[i]:
                    if self.flag_timezone and not newcluster:
                        newcluster = True
                        if self.cluster_type == ClusterType.TIMESLOT:
                            nt = int(time_sec // self.timeslot) * self.timeslot
                            self.nexttime = nt + self.timeslot
                        elif self.cluster_type == ClusterType.REVERSAL:
                            self.reversal = 0
                    day_start = int(time_sec // 86400) * 86400
                    self.nextperiod[i] = day_start + 86400 + self.timezone_starts[i] * 60
                    nz = i

            if nz >= 0:
                self.ctimezone += 1
                if self.ctimezone >= len(self.maxtimezones):
                    self.maxtimezones.extend(MaxStats() for _ in range(10))
                    self.timezones.extend(0 for _ in range(10))
                if self.ctimezone < len(self.timezones):
                    self.timezones[self.ctimezone] = nz

        # Verificar condição do tipo de cluster
        if not newcluster and c.count > 0:
            if self.cluster_type == ClusterType.TIMESLOT:
                if time_sec >= self.nexttime:
                    nt = int(time_sec // self.timeslot) * self.timeslot
                    self.nexttime = nt + self.timeslot
                    newcluster = True

            elif self.cluster_type == ClusterType.DELTA:
                if abs(c.delta) >= self.cluster_criterion:
                    newcluster = True
                else:
                    self.remainder = self.cluster_criterion - abs(c.delta)

            elif self.cluster_type == ClusterType.VOLUMES:
                v = c.sum_ask + c.sum_bid
                if v >= self.cluster_criterion:
                    newcluster = True
                else:
                    self.remainder = self.cluster_criterion - v

            elif self.cluster_type == ClusterType.PRICE:
                ts = self.price_step
                if (abs(last - c.low) > (self.cluster_criterion - 1) * ts + 1e-7 or
                        abs(last - c.high) > (self.cluster_criterion - 1) * ts + 1e-7):
                    newcluster = True
                else:
                    rng = int(round((c.high - c.low) / ts)) if ts > 0 else 0
                    self.remainder = self.cluster_criterion - rng

            elif self.cluster_type == ClusterType.COUNT:
                if c.count >= self.cluster_criterion:
                    newcluster = True
                else:
                    self.remainder = self.cluster_criterion - c.count

            elif self.cluster_type == ClusterType.DEAL:
                if self.typelastdeal >= 0 and self.typelastdeal != deal:
                    newcluster = True

            elif self.cluster_type == ClusterType.REVERSAL:
                ts = self.price_step
                if self.reversal > 0:
                    if c.high - last >= self.cluster_criterion * ts - 1e-7:
                        newcluster = True
                        self.reversal = 0
                    else:
                        self.remainder = self.cluster_criterion - int((c.high - last) / ts) if ts > 0 else 0
                elif self.reversal < 0:
                    if last - c.low >= self.cluster_criterion * ts - 1e-7:
                        newcluster = True
                        self.reversal = 0
                    else:
                        self.remainder = self.cluster_criterion - int((last - c.low) / ts) if ts > 0 else 0

            elif self.cluster_type == ClusterType.OPEN:
                ts = self.price_step
                if abs(last - c.open) > (self.cluster_criterion - 1) * ts + 1e-7:
                    newcluster = True

        return newcluster, nt

    def add_tick(
        self,
        last: float,
        volume: int,
        time_sec: int,
        time_msc: int,
        deal: int,
    ) -> Optional[Dict[str, Any]]:
        """
        Processa um tick (equivalente a CClusters::AddTick).

        Args:
            last: preço normalizado
            volume: volume do tick
            time_sec: timestamp em segundos
            time_msc: timestamp em milissegundos
            deal: 0 = sell (bid), 1 = buy (ask)

        Returns:
            Dicionário do cluster fechado, ou None se ainda formando
        """
        if not self.ready:
            return None

        self.total_ticks_recebidos += 1
        c = self.current
        closed_cluster = None

        # Normaliza preço
        last = self._normalize_price(last)

        # Primeira inicialização
        if self._first_tick:
            self._first_tick = False
            day_start = int(time_sec // 86400) * 86400
            self.nextday = day_start + 86400
            for i in range(len(self.timezone_starts)):
                self.nextperiod[i] = day_start + self.timezone_starts[i] * 60
            if self.cluster_type == ClusterType.TIMESLOT:
                nt = int(time_sec // self.timeslot) * self.timeslot
                self.nexttime = nt + self.timeslot
            self._init_cluster(last, time_msc)
            self.gmax.low = last
            self.gmax.high = last
            if self.cday < len(self.maxdays):
                self.maxdays[self.cday].low = last
                self.maxdays[self.cday].high = last
                self.maxdays[self.cday].start = 0

        # Verificar condições para novo cluster
        newcluster, nt = self._check_new_cluster(last, time_sec, deal)

        # Criar novo cluster (tick que triggerou vai para o NOVO cluster)
        if newcluster and c.count > 0:
            self.remainder = self.cluster_criterion
            self._frac_remainder = 0.0
            closed_cluster = self._finalize_cluster()

            # Atualizar maxdays
            if c.iday < len(self.maxdays):
                self.maxdays[c.iday].end = self.count - 1

            self.currpos += 1
            self.gmax.end = self.currpos

            # Iniciar novo cluster
            self._init_cluster(last, time_msc, nt)
            c = self.current

            # Primeiro volume do novo cluster
            if deal > 0:
                c.delta = volume
            else:
                c.delta = -volume
            c.maxdelta = c.delta
            c.mindelta = c.delta

            # Atualizar maxdays para novo dia
            if self.cday < len(self.maxdays):
                md = self.maxdays[self.cday]
                if closed_cluster and self.cday > 0:
                    if md.start == 0 and md.end == 0 and md.low == float('inf'):
                        md.start = self.currpos
                        md.low = last
                        md.high = last
                md.end = self.currpos
        else:
            # Mesmo cluster, atualizar indextick
            if self.lasttickmsc == time_msc:
                self.indextick += 1
            else:
                self.indextick = 0
            self.lasttickmsc = time_msc

        # Salvar última preço
        c.close = last
        c.closetime_msc = time_msc
        c.count += 1
        self.typelastdeal = deal
        self.total_ticks_processados += 1

        # Determinar índice de preço no cluster
        low = c.low
        high = c.high

        if last < low - 1e-7:
            # Expandir para baixo
            self._add_levels_low(c, last)
            c.low = last
            self.reversal = -1
            ix = 0
            if last < self.gmax.low:
                self.gmax.low = last
            if self.cday < len(self.maxdays) and last < self.maxdays[self.cday].low:
                self.maxdays[self.cday].low = last
        elif last > high + 1e-7:
            # Expandir para cima
            self._add_levels_high(c, last)
            c.high = last
            self.reversal = 1
            ix = c.size - 1
            if last > self.gmax.high:
                self.gmax.high = last
            if self.cday < len(self.maxdays) and last > self.maxdays[self.cday].high:
                self.maxdays[self.cday].high = last
        else:
            ix = self._price_index(last, c.low)

        # Adicionar volume ao nível
        if 0 <= ix < c.size:
            vl = c.volumes[ix]
            if deal > 0:
                vl.ask += volume
                vl.nask += 1
                c.sum_ask += volume
                c.sum_nask += 1
                if vl.ask > c.maxask:
                    c.maxask = vl.ask
                    c.imaxask = ix
                    if vl.ask > self.gmax.ask:
                        self.gmax.ask = vl.ask
            else:
                vl.bid += volume
                vl.nbid += 1
                c.sum_bid += volume
                c.sum_nbid += 1
                if vl.bid > c.maxbid:
                    c.maxbid = vl.bid
                    c.imaxbid = ix
                    if vl.bid > self.gmax.bid:
                        self.gmax.bid = vl.bid

            # Atualizar maxdeltalevel incrementalmente
            d = abs(vl.ask - vl.bid)
            if d > c.maxdeltalevel:
                c.maxdeltalevel = d

            c.delta = c.sum_ask - c.sum_bid
            if c.delta > c.maxdelta:
                c.maxdelta = c.delta
            elif c.delta < c.mindelta:
                c.mindelta = c.delta

            total = vl.ask + vl.bid
            if total > c.max_total:
                c.max_total = total
                c.imax = ix
                if total > self.gmax.sum:
                    self.gmax.sum = total

        return closed_cluster

    def feed(
        self,
        ticks,
        on_update: Optional[Callable] = None,
        price_fallback: str = "bid",
        volume_formula: str = "faculdade",
    ) -> List[Dict[str, Any]]:
        """
        Processa array de ticks MT5 e retorna lista de clusters fechados.

        Suporta dois modos:
        - Trade ticks (last > 0, flags com BUY/SELL): usa last price + tick volume
        - Info ticks (CFD, last=0): usa bid price, volume = |variação em ticks|

        Pre-processa com numpy para performance.

        REGRA CRÍTICA (PROTEGIDA):
        A fórmula de volume "faculdade" NÃO pode ser alterada sem aprovação.

        Args:
            ticks: Array numpy de ticks MT5
            on_update: Callback opcional chamado a cada atualização
            price_fallback: "bid" | "ask" | "mid" para modo CFD
            volume_formula: "faculdade" | "hash_bit3"

        Returns:
            Lista de dicionários de clusters fechados
        """
        if ticks is None or len(ticks) == 0:
            return []

        import numpy as np

        names = ticks.dtype.names
        has_last = "last" in names
        has_flags = "flags" in names
        closed = []

        # Detectar modo: checar se primeiro tick com last > 0 existe
        use_trade_ticks = False
        if has_last:
            lasts = ticks["last"][:min(100, len(ticks))]
            if np.any(lasts > 0):
                use_trade_ticks = True

        if use_trade_ticks:
            # === MODO TRADE (futuros/exchange) ===
            prices = ticks["last"].astype(np.float64)
            volumes = ticks["volume"].astype(np.int64)

            if self._count_only_volume:
                volumes[:] = 1
            else:
                volumes[volumes <= 0] = 1
            flags = ticks["flags"].astype(np.int32) if has_flags else None

            for i in range(len(ticks)):
                price = prices[i]
                if price <= 0:
                    self.total_ticks_pulados += 1
                    continue

                # Diagnose
                if flags is not None:
                    f_bits = int(flags[i])
                    if f_bits & 2: self._dbg_flag_bid += 1
                    if f_bits & 4: self._dbg_flag_ask += 1
                    if f_bits & 8: self._dbg_flag_last += 1
                    if f_bits & 32: self._dbg_flag_buy += 1
                    if f_bits & 64: self._dbg_flag_sell += 1
                else:
                    f_bits = 0

                try:
                    _vol = int(volumes[i])
                    self._dbg_vol_sum += max(0, _vol)
                    if _vol <= 0: self._dbg_vol_zero_ticks += 1
                except (KeyError, ValueError, TypeError):
                    pass

                # trades_only_mode
                if self._trades_only_mode and flags is not None:
                    if (f_bits & 8) == 0 and (f_bits & (2 | 4)) != 0:
                        self.total_ticks_pulados += 1
                        continue

                if flags is not None:
                    f = flags[i]
                    if f & 32:       # TICK_FLAG_BUY
                        deal = 1
                    elif f & 64:     # TICK_FLAG_SELL
                        deal = 0
                    else:
                        # Classifica pelo MID
                        try:
                            tick_ask = float(ticks["ask"][i])
                            tick_bid = float(ticks["bid"][i])
                            mid = (tick_ask + tick_bid) / 2.0
                        except (KeyError, ValueError, TypeError):
                            mid = price
                        if self._prev_mid <= 0:
                            self._prev_mid = mid
                            deal = self._last_deal
                        elif mid > self._prev_mid:
                            deal = 1
                        elif mid < self._prev_mid:
                            deal = 0
                        else:
                            if price > self._prev_infer:
                                deal = 1
                            elif price < self._prev_infer:
                                deal = 0
                            else:
                                deal = self._last_deal
                        self._prev_mid = mid
                        self._last_deal = deal
                        self._prev_infer = price
                else:
                    deal = 1 if price > self._prev_infer else 0
                    self._prev_infer = price

                result = self.add_tick(
                    price, int(volumes[i]),
                    int(ticks[i]["time"]), int(ticks[i]["time_msc"]), deal
                )
                if result is not None:
                    closed.append(result)
        else:
            # === MODO CFD/INFO ===
            # Fórmula "faculdade" PROTEGIDA - não alterar
            for i in range(len(ticks)):
                ask = float(ticks["ask"][i])
                bid = float(ticks["bid"][i])

                if price_fallback == "ask":
                    price = ask
                elif price_fallback == "mid":
                    price = (bid + ask) / 2.0
                else:
                    price = bid

                if price <= 0:
                    self.total_ticks_pulados += 1
                    continue

                # Primeiro tick: apenas armazena referência (MQL5 compat)
                # NÃO chama add_tick - igual ao MQL5 que só faz return após setar prev
                if self._prev_price_cfd == 0:
                    self._prev_price_cfd = price
                    self._prev_ask_cfd = ask
                    self._prev_bid_cfd = bid
                    continue

                if volume_formula == "faculdade":
                    # FÓRMULA PROTEGIDA - Faculdade Trader
                    # trunc(max(|ask_diff|, |bid_diff|)) com piso 1
                    flags_val = int(ticks[i]["flags"])

                    # Debug
                    if flags_val & 2: self._dbg_flag_bid += 1
                    if flags_val & 4: self._dbg_flag_ask += 1
                    if flags_val & 8: self._dbg_flag_last += 1
                    if flags_val & 32: self._dbg_flag_buy += 1
                    if flags_val & 64: self._dbg_flag_sell += 1
                    try:
                        _real_vol_dbg = int(ticks["volume"][i]) if 'volume' in ticks.dtype.names else 0
                    except (KeyError, ValueError, TypeError):
                        _real_vol_dbg = 0
                    self._dbg_vol_sum += max(0, _real_vol_dbg)
                    if _real_vol_dbg <= 0:
                        self._dbg_vol_zero_ticks += 1

                    d_ask = ask - self._prev_ask_cfd
                    d_bid = self._prev_bid_cfd - bid
                    va = int(d_ask / self.tick_size)  # trunc via int()
                    vb = int(d_bid / self.tick_size)
                    if va != 0: self._dbg_va_nonzero += 1
                    if vb != 0: self._dbg_vb_nonzero += 1

                    # Volume SEMPRE >= 1, nunca pula tick (MQL5 compat)
                    volume = max(1, max(abs(va), abs(vb)))

                    # Deal: TICK_FLAG_BUY=32, TICK_FLAG_SELL=64
                    if flags_val & 32:
                        deal = 1
                    elif flags_val & 64:
                        deal = 0
                    else:
                        d_ask_raw = ask - self._prev_ask_cfd
                        d_bid_raw = bid - self._prev_bid_cfd
                        if abs(d_ask_raw) >= abs(d_bid_raw):
                            deal = 1 if d_ask_raw >= 0 else 0
                        else:
                            deal = 1 if d_bid_raw >= 0 else 0

                    self._prev_price_cfd = price
                    self._prev_ask_cfd = ask
                    self._prev_bid_cfd = bid

                else:
                    # Hash prev bit 3 (fórmula alternativa)
                    import struct as _struct
                    raw = (price - self._prev_price_cfd) / self.tick_size
                    r = round(raw)
                    t = math.trunc(raw)
                    if r == t:
                        diff = r
                    else:
                        n = int.from_bytes(_struct.pack('d', self._prev_price_cfd), 'little')
                        diff = r if (n >> 3) & 1 else t
                    self._prev_price_cfd = price
                    self._prev_ask_cfd = ask
                    self._prev_bid_cfd = bid
                    if diff == 0:
                        self.total_ticks_pulados += 1
                        continue
                    volume = abs(diff)
                    deal = 1 if diff > 0 else 0

                result = self.add_tick(
                    price, volume,
                    int(ticks[i]["time"]), int(ticks[i]["time_msc"]), deal
                )

                if on_update or result is not None:
                    if on_update:
                        t_utc = datetime.fromtimestamp(int(ticks[i]["time"]), tz=timezone.utc)
                        try:
                            on_update(self, t_utc)
                        except Exception:
                            pass
                    if result is not None:
                        closed.append(result)

        return closed

    def make_forming(self) -> Optional[Dict[str, Any]]:
        """
        Cria dicionário do cluster em formação (forming).

        Returns:
            Dicionário com dados do forming cluster, ou None se vazio
        """
        c = self.current
        if c.count == 0:
            return None

        # POC do forming - recalcular completo
        poc_idx = 0
        max_vol = 0
        for i in range(c.size):
            total = c.volumes[i].ask + c.volumes[i].bid
            if total > max_vol:
                max_vol = total
                poc_idx = i
        poc_price = c.low + poc_idx * self.price_step

        # Level data
        level_data = []
        for i in range(c.size):
            vl = c.volumes[i]
            total = vl.ask + vl.bid
            if total > 0 or i == 0 or i == c.size - 1:
                level_data.append({
                    'price': round(c.low + i * self.price_step, 10),
                    'ask': vl.ask,
                    'bid': vl.bid,
                    'nask': vl.nask,
                    'nbid': vl.nbid,
                })

        return {
            '_forming': True,
            't_open': datetime.fromtimestamp(c.time_msc / 1000.0, tz=timezone.utc),
            'open': c.open,
            'high': c.high,
            'low': c.low,
            'close': c.close,
            'delta': c.delta,
            'ask_total': c.sum_ask,
            'bid_total': c.sum_bid,
            'count': c.count,
            'poc': poc_price,
            'levels': c.size,
            'level_data': level_data,
            'remainder': self.remainder,
            'maxdelta': c.maxdelta,
            'mindelta': c.mindelta,
        }

    def reset(self):
        """Reseta o engine para estado inicial (mantém configurações)."""
        self.clusters = []
        self.current = ClusterData()
        self.currpos = 0
        self.count = 0
        self.reversal = 0
        self.indextick = 0
        self.lasttickmsc = 0
        self.typelastdeal = -1
        self._prev_bid = 0.0
        self._prev_infer = 0.0
        self._last_deal = 0
        self.gmax = MaxStats()
        self.nextday = 0
        self.cday = 0
        self.maxdays = [MaxStats()]
        self.nextperiod = [0] * max(len(self.timezone_starts), 1)
        self.ctimezone = 0
        self.maxtimezones = [MaxStats()]
        self.timezones = []
        self.nexttime = 0
        self.remainder = self.cluster_criterion
        self._first_tick = True
        self._prev_price_cfd = 0.0
        self._prev_ask_cfd = 0.0
        self._prev_bid_cfd = 0.0
        self._frac_remainder = 0.0
        self.total_ticks_recebidos = 0
        self.total_ticks_pulados = 0
        self.total_ticks_processados = 0
        self._prev_mid = 0.0
