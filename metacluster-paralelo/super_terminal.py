
# pip install MetaTrader5
import MetaTrader5 as mt5
from datetime import datetime, timezone, timedelta
import time, os, subprocess, sys, math
import numpy as np

# ================== CONFIG ==================
# Caminho do MT5. None = auto-detecta. Se nao encontrar, pede ao usuario.
# Exemplos:
#   r"C:\Program Files\MetaTrader 5 EXNESS\terminal64.exe"
#   r"C:\Program Files\Pepperstone MetaTrader 5\terminal64.exe"
#   r"C:\Program Files\MetaTrader 5\terminal64.exe"
MT5_PATH           = None
SYMBOL_CANDIDATES  = ["XAUUSDm", "XAUUSD", "GOLD", "GOLDm"]

PRINT_HISTORY = True
HISTORY_DAYS  = 1
POLL_SEC      = 0.10

# --------- Tipo e critério do cluster (lógica do indicador C++) ---------
# Tipos disponíveis:
TYPE_CLUSTER_TIMESLOT = 0   # Fecha por intervalo de tempo
TYPE_CLUSTER_DELTA    = 1   # Fecha quando |delta| >= critério
TYPE_CLUSTER_VOLUMES  = 2   # Fecha quando volume total (ask+bid) >= critério
TYPE_CLUSTER_PRICE    = 3   # Fecha quando range de preço >= critério (em ticks)
TYPE_CLUSTER_COUNT    = 4   # Fecha quando número de ticks >= critério
TYPE_CLUSTER_DEAL     = 5   # Fecha quando muda a direção do deal
TYPE_CLUSTER_REVERSAL = 6   # Fecha em reversão >= critério (em ticks)
TYPE_CLUSTER_OPEN     = 7   # Fecha quando |last - open| > critério (em ticks)

CLUSTER_TYPE      = TYPE_CLUSTER_DELTA
CLUSTER_CRITERION = 1500    # Critério para fechar o cluster (depende do tipo)
TIMESLOT_SECONDS  = 300     # Para TYPE_CLUSTER_TIMESLOT: intervalo em segundos

# --------- Flags de controle ---------
CLUSTER_FLAG_DAY      = True   # Novo cluster na mudança de dia
CLUSTER_FLAG_TIMEZONE = False  # Novo cluster na mudança de timezone
CLUSTER_FLAG_DIRECT_TRADE = False  # Aceitar trades diretos (deal > 1)

# --------- Preço de referência (fallback se 'last' = 0) ---------
PRICE_FALLBACK = "bid"   # "bid" | "ask" | "mid"

# --------- Formula de volume para CFD ---------
# "hash_bit3"     = round/trunc decidido pelo bit 3 do prev price (~99.7%)
# "faculdade"     = trunc(max(|ask_diff|, |bid_diff|)) com piso 1 (Faculdade Trader)
VOLUME_FORMULA = "faculdade"

# --------- Price Step (MtickSize do indicador C++) ---------
# Step de normalizacao de precos para niveis do cluster
# Deve ser igual ao MtickSize configurado no indicador de referencia
# None = usar tick_size do simbolo (symbol.trade_tick_size)
PRICE_STEP = 0.150

# --------- Progresso inline ---------
SHOW_PROGRESS_REALTIME = True
SHOW_PROGRESS_HISTORY  = False

# --- Hora do broker ---
# MT5 retorna timestamps em broker timezone (nao UTC real)
# Portanto offset = 0 (os dados ja vem em broker time)
BROKER_TZ_OFFSET_HOURS = 0

# --- Timezones (lista de offsets em minutos desde meia-noite) ---
TIMEZONE_STARTS = []  # ex: [540, 960] para 09:00 e 16:00

# --- Data/hora para carregar histórico (None = hoje) ---
# Formato: "YYYY-MM-DD" ou "YYYY-MM-DD HH:MM:SS"
# Exemplos: HISTORY_START = "2026-03-20"
#           HISTORY_START = "2026-03-20 20:50:00"
#           HISTORY_END   = "2026-03-20 21:00:00"
HISTORY_START = "2026-04-02"  # None = hoje
HISTORY_END   = None  # None = agora


# ================== BOILERPLATE MT5 ==================
def find_all_mt5_installations():
    """Detecta todos os MT5 instalados. Retorna lista de (nome_amigavel, path)."""
    found = []
    seen = set()
    for root_dir in [r"C:\Program Files", r"C:\Program Files (x86)"]:
        if not os.path.isdir(root_dir):
            continue
        for d in os.listdir(root_dir):
            candidate = os.path.join(root_dir, d, "terminal64.exe")
            if os.path.isfile(candidate) and candidate not in seen:
                seen.add(candidate)
                found.append((d, candidate))
    return found


def _find_mt5_path():
    """Tenta encontrar terminal64.exe. Se nao achar, pede ao usuario."""
    global MT5_PATH
    if MT5_PATH and os.path.isfile(MT5_PATH):
        return MT5_PATH
    # Busca em locais comuns
    search = [
        r"C:\Program Files\MetaTrader 5 EXNESS\terminal64.exe",
        r"C:\Program Files\MetaTrader 5\terminal64.exe",
        r"C:\Program Files (x86)\MetaTrader 5\terminal64.exe",
        r"C:\Program Files\Pepperstone MetaTrader 5\terminal64.exe",
    ]
    for p in search:
        if os.path.isfile(p):
            MT5_PATH = p
            return p
    # Busca recursiva em Program Files
    for root_dir in [r"C:\Program Files", r"C:\Program Files (x86)"]:
        if os.path.isdir(root_dir):
            for d in os.listdir(root_dir):
                candidate = os.path.join(root_dir, d, "terminal64.exe")
                if os.path.isfile(candidate):
                    MT5_PATH = candidate
                    return candidate
    # Nao encontrou — pede ao usuario
    try:
        import tkinter as _tk
        from tkinter import filedialog
        _r = _tk.Tk()
        _r.withdraw()
        path = filedialog.askopenfilename(
            title="Selecione o terminal64.exe do MetaTrader 5",
            filetypes=[("MetaTrader 5", "terminal64.exe"), ("Todos", "*.*")],
            initialdir=r"C:\Program Files")
        _r.destroy()
        if path and os.path.isfile(path):
            MT5_PATH = path
            # Salva pra nao pedir de novo
            cfg_path = os.path.join(os.path.dirname(__file__), '.mt5_path')
            with open(cfg_path, 'w', encoding='utf-8') as f:
                f.write(path)
            return path
    except Exception:
        pass
    return None


def init_mt5():
    global MT5_PATH
    try:
        mt5.shutdown()
    except Exception:
        pass

    # Carrega path salvo anteriormente
    cfg_path = os.path.join(os.path.dirname(__file__), '.mt5_path')
    if MT5_PATH is None and os.path.exists(cfg_path):
        try:
            with open(cfg_path, 'r', encoding='utf-8') as f:
                saved = f.read().strip()
                if os.path.isfile(saved):
                    MT5_PATH = saved
                    print(f"MT5 path carregado: {saved}")
        except Exception:
            pass

    # Tentativa 1: path configurado ou salvo
    if MT5_PATH:
        print(f"Tentando MT5: {MT5_PATH}")
        ok = mt5.initialize(path=MT5_PATH)
        if ok:
            print("MT5 conectado (path configurado)")
            return
        print(f"  Falhou: {mt5.last_error()}")

    # Tentativa 2: auto-detect (sem path)
    print("Tentando auto-detect MT5...")
    ok = mt5.initialize()
    if ok:
        print("MT5 conectado (auto-detect)")
        return
    print(f"  Auto-detect falhou: {mt5.last_error()}")

    # Tentativa 3: busca automatica + file picker
    print("Buscando terminal64.exe...")
    found = _find_mt5_path()
    if found:
        print(f"Encontrado: {found}")
        # Tenta abrir o MT5 se nao estiver rodando
        try:
            subprocess.Popen([found], shell=False)
            print("MT5 iniciado, aguardando 4s...")
            time.sleep(4)
        except Exception as e:
            print(f"  Erro ao iniciar: {e}")
        ok = mt5.initialize(path=found)
        if ok:
            print("MT5 conectado!")
            # Salva para proxima vez
            try:
                with open(cfg_path, 'w', encoding='utf-8') as f:
                    f.write(found)
            except Exception:
                pass
            return
        print(f"  Falhou apos iniciar: {mt5.last_error()}")

    raise RuntimeError(
        f"Falha ao conectar ao MT5. last_error={mt5.last_error()}\n"
        f"Verifique:\n"
        f"  1. MetaTrader 5 esta instalado?\n"
        f"  2. MetaTrader 5 esta ABERTO e logado?\n"
        f"  3. Tente abrir o MT5 manualmente antes do Oraculo")
    acct = mt5.account_info()
    srv = getattr(acct, "server", "") or ""
    login = getattr(acct, "login", "") or ""
    print(f"Conectado: #{login} @ {srv}")


def get_mt5_visible_symbols():
    """Retorna lista de simbolos visiveis no Market Watch do MT5 conectado."""
    syms = mt5.symbols_get()
    if not syms:
        return []
    return [s.name for s in syms if s.visible]


def autodetect_symbol():
    syms = mt5.symbols_get()
    if not syms:
        return None
    names = [s.name for s in syms]
    for c in SYMBOL_CANDIDATES:
        if c in names:
            return c
    return None


def ensure_symbol(sym: str):
    si = mt5.symbol_info(sym)
    if not si:
        raise RuntimeError(f"Símbolo '{sym}' não existe.")
    if not si.visible:
        mt5.symbol_select(sym, True)
        si = mt5.symbol_info(sym)
    return si


def day_start_utc():
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def _as_broker_time(t_utc: datetime) -> str:
    return (t_utc + timedelta(hours=BROKER_TZ_OFFSET_HOURS)).strftime("%H:%M:%S")


# ================== VOLUME LEVEL ==================
class VolumeLevel:
    """Volume ask/bid em um nível de preço dentro do cluster."""
    __slots__ = ('ask', 'bid', 'nask', 'nbid')

    def __init__(self):
        self.ask = 0
        self.bid = 0
        self.nask = 0
        self.nbid = 0


# ================== CLUSTER DATA ==================
class ClusterData:
    """Dados de um cluster individual (equivalente a Data[i] no C++)."""

    def __init__(self):
        self.time_msc = 0
        self.open = 0.0
        self.high = 0.0
        self.low = 0.0
        self.close = 0.0
        self.closetime_msc = 0
        self.delta = 0          # sum.ask - sum.bid
        self.maxdelta = 0       # máximo delta durante o cluster
        self.mindelta = 0       # mínimo delta durante o cluster
        self.count = 0          # número de ticks
        self.volumes = []       # lista de VolumeLevel por nível de preço
        self.size = 0           # número de níveis de preço
        self.sum_ask = 0        # total ask volume
        self.sum_bid = 0        # total bid volume
        self.sum_nask = 0       # total ask trades count
        self.sum_nbid = 0       # total bid trades count
        self.maxask = 0         # máximo volume ask em um nível
        self.maxbid = 0         # máximo volume bid em um nível
        self.imaxask = 0        # índice do nível com max ask
        self.imaxbid = 0        # índice do nível com max bid
        self.max_total = 0      # máximo volume total (ask+bid) em um nível
        self.imax = 0           # índice do nível com max total
        self.maxdeltalevel = 0  # máximo |delta| em um nível
        self.indextick = 0
        self.iday = 0
        self.itz = 0

    def free(self):
        self.__init__()


# ================== MAX STATS ==================
class MaxStats:
    """Estatísticas máximas (equivalente a max/maxdays/maxtimezones)."""

    def __init__(self):
        self.ask = 0
        self.bid = 0
        self.sum = 0
        self.delta = 0
        self.low = float('inf')
        self.high = float('-inf')
        self.start = 0
        self.end = 0


# ================== ENGINE (lógica C++ AddTick) ==================
class ClusterEngine:
    """
    Lógica fiel ao CClusters::AddTick do indicador C++:
    - Usa last price (ou fallback bid/ask) e tick volume
    - Determina deal direction por tick flags (TICK_FLAG_BUY/SELL)
    - Tracks ask/bid volumes por nível de preço
    - Delta = sum_ask - sum_bid
    - Suporta múltiplos tipos de cluster (delta, volumes, price, count, reversal, etc.)
    - Novo cluster em mudança de dia/timezone
    """

    def __init__(self, tick_size: float, point: float, price_step: float = None):
        self.tick_size = tick_size   # tamanho do tick (trade_tick_size) - para calculo de volume
        self.point = point
        # price_step (MtickSize) - para normalizacao de precos e niveis
        self.price_step = price_step if price_step and price_step > 0 else tick_size
        self.ready = True

        # Estado global
        self.clusters = []          # lista de ClusterData finalizados
        self.current = ClusterData()  # cluster em formação
        self.currpos = 0
        self.count = 0              # total clusters fechados
        self.reversal = 0           # -1 = último update foi low; 1 = último update foi high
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
        self.nextperiod = [0] * max(len(TIMEZONE_STARTS), 1)
        self.ctimezone = 0
        self.maxtimezones = [MaxStats()]
        self.timezones = []

        # Timeslot
        self.nexttime = 0
        self.timeslot = TIMESLOT_SECONDS

        # Remainder (quanto falta para fechar)
        self.remainder = CLUSTER_CRITERION

        # Primeira inicialização
        self._first_tick = True
        self._prev_price_cfd = 0.0  # prev price para modo CFD (persistente entre batches)
        self._prev_ask_cfd = 0.0    # prev ask (formula faculdade)
        self._prev_bid_cfd = 0.0    # prev bid (formula faculdade)
        self._frac_remainder = 0.0  # acumulador fracional (Frac Trunc + reset)

        # Debug
        self.total_ticks_recebidos = 0
        self.total_ticks_pulados = 0
        self.total_ticks_processados = 0

    def _normalize_price(self, price: float) -> float:
        """NPS - Normaliza preco para o price_step (MtickSize)."""
        if self.price_step <= 0:
            return price
        return round(round(price / self.price_step) * self.price_step, 10)

    def _price_index(self, price: float, low: float) -> int:
        """MINDEX - Calcula indice do preco relativo ao low do cluster."""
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

    def _finalize_cluster(self) -> dict:
        """Finaliza cluster atual e retorna dicionário para impressão."""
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

        # POC = nivel com maior volume total (ask+bid) - recalcular completo
        poc_price = c.low
        poc_idx = 0
        max_vol = 0
        for i in range(c.size):
            total = c.volumes[i].ask + c.volumes[i].bid
            if total > max_vol:
                max_vol = total
                poc_idx = i
        poc_price = c.low + poc_idx * self.price_step

        # Extrair niveis
        level_data = []
        for i in range(c.size):
            lv = c.volumes[i]
            total = lv.ask + lv.bid
            if total > 0 or i == 0 or i == c.size - 1:
                level_data.append({
                    'price': round(c.low + i * self.price_step, 10),
                    'ask': lv.ask, 'bid': lv.bid,
                    'nask': lv.nask, 'nbid': lv.nbid,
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

    def _check_new_cluster(self, last: float, time_sec: int, deal: int):
        """Verifica todas as condições para criar novo cluster. Retorna (newcluster, nt)."""
        newcluster = False
        nt = 0
        c = self.current

        # Verificação de dia
        if time_sec >= self.nextday and self.nextday > 0:
            self.cday += 1
            if self.cday >= len(self.maxdays):
                self.maxdays.extend(MaxStats() for _ in range(6))
            if CLUSTER_FLAG_DAY:
                newcluster = True
                if CLUSTER_TYPE == TYPE_CLUSTER_TIMESLOT:
                    nt = int(time_sec // self.timeslot) * self.timeslot
                    self.nexttime = nt + self.timeslot
                elif CLUSTER_TYPE == TYPE_CLUSTER_REVERSAL:
                    self.reversal = 0

            # Atualizar início dos períodos
            day_start = int(time_sec // 86400) * 86400
            for i in range(len(TIMEZONE_STARTS)):
                self.nextperiod[i] = day_start + TIMEZONE_STARTS[i] * 60
            self.nextday = day_start + 86400

        # Verificação de timezone
        if len(TIMEZONE_STARTS) > 0:
            nz = -1
            for i in range(len(TIMEZONE_STARTS)):
                if time_sec >= self.nextperiod[i]:
                    if CLUSTER_FLAG_TIMEZONE and not newcluster:
                        newcluster = True
                        if CLUSTER_TYPE == TYPE_CLUSTER_TIMESLOT:
                            nt = int(time_sec // self.timeslot) * self.timeslot
                            self.nexttime = nt + self.timeslot
                        elif CLUSTER_TYPE == TYPE_CLUSTER_REVERSAL:
                            self.reversal = 0
                    day_start = int(time_sec // 86400) * 86400
                    self.nextperiod[i] = day_start + 86400 + TIMEZONE_STARTS[i] * 60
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
            if CLUSTER_TYPE == TYPE_CLUSTER_TIMESLOT:
                if time_sec >= self.nexttime:
                    nt = int(time_sec // self.timeslot) * self.timeslot
                    self.nexttime = nt + self.timeslot
                    newcluster = True

            elif CLUSTER_TYPE == TYPE_CLUSTER_DELTA:
                if abs(c.delta) >= CLUSTER_CRITERION:
                    newcluster = True
                else:
                    self.remainder = CLUSTER_CRITERION - abs(c.delta)

            elif CLUSTER_TYPE == TYPE_CLUSTER_VOLUMES:
                v = c.sum_ask + c.sum_bid
                if v >= CLUSTER_CRITERION:
                    newcluster = True
                else:
                    self.remainder = CLUSTER_CRITERION - v

            elif CLUSTER_TYPE == TYPE_CLUSTER_PRICE:
                ts = self.price_step
                if (abs(last - c.low) > (CLUSTER_CRITERION - 1) * ts + 1e-7 or
                        abs(last - c.high) > (CLUSTER_CRITERION - 1) * ts + 1e-7):
                    newcluster = True
                else:
                    rng = int(round((c.high - c.low) / ts)) if ts > 0 else 0
                    self.remainder = CLUSTER_CRITERION - rng

            elif CLUSTER_TYPE == TYPE_CLUSTER_COUNT:
                if c.count >= CLUSTER_CRITERION:
                    newcluster = True
                else:
                    self.remainder = CLUSTER_CRITERION - c.count

            elif CLUSTER_TYPE == TYPE_CLUSTER_DEAL:
                if self.typelastdeal >= 0 and self.typelastdeal != deal:
                    newcluster = True

            elif CLUSTER_TYPE == TYPE_CLUSTER_REVERSAL:
                ts = self.price_step
                if self.reversal > 0:
                    if c.high - last >= CLUSTER_CRITERION * ts - 1e-7:
                        newcluster = True
                        self.reversal = 0
                    else:
                        self.remainder = CLUSTER_CRITERION - int((c.high - last) / ts) if ts > 0 else 0
                elif self.reversal < 0:
                    if last - c.low >= CLUSTER_CRITERION * ts - 1e-7:
                        newcluster = True
                        self.reversal = 0
                    else:
                        self.remainder = CLUSTER_CRITERION - int((last - c.low) / ts) if ts > 0 else 0

            elif CLUSTER_TYPE == TYPE_CLUSTER_OPEN:
                ts = self.price_step
                if abs(last - c.open) > (CLUSTER_CRITERION - 1) * ts + 1e-7:
                    newcluster = True

        return newcluster, nt

    def add_tick(self, last: float, volume: int, time_sec: int, time_msc: int, deal: int):
        """
        Processa um tick (equivalente a CClusters::AddTick).

        Args:
            last: preço normalizado
            volume: volume do tick
            time_sec: timestamp em segundos
            time_msc: timestamp em milissegundos
            deal: 0 = sell (bid), 1 = buy (ask)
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
            for i in range(len(TIMEZONE_STARTS)):
                self.nextperiod[i] = day_start + TIMEZONE_STARTS[i] * 60
            if CLUSTER_TYPE == TYPE_CLUSTER_TIMESLOT:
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

        # Criar novo cluster
        if newcluster and c.count > 0:
            self.remainder = CLUSTER_CRITERION
            self._frac_remainder = 0.0  # reset acumulador fracional por cluster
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
                    # Novo dia pode precisar inicializar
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

            # Atualizar maxdeltalevel incrementalmente (só checa nível atual)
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

    def feed(self, ticks, on_update=None):
        """
        Processa array de ticks MT5 e retorna lista de clusters fechados.
        Suporta dois modos:
        - Trade ticks (last > 0, flags com BUY/SELL): usa last price + tick volume
        - Info ticks (CFD, last=0): usa bid price, volume = |variacao em ticks|
        Pre-processa com numpy para performance.
        """
        if ticks is None or len(ticks) == 0:
            return []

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
            volumes[volumes <= 0] = 1
            flags = ticks["flags"].astype(np.int32) if has_flags else None

            for i in range(len(ticks)):
                price = prices[i]
                if price <= 0:
                    self.total_ticks_pulados += 1
                    continue

                if flags is not None:
                    f = flags[i]
                    if f & 32:       # TICK_FLAG_BUY = 32
                        deal = 1
                    elif f & 64:     # TICK_FLAG_SELL = 64
                        deal = 0
                    else:
                        self.total_ticks_pulados += 1
                        continue
                else:
                    deal = 1 if price > self._prev_infer else 0
                    self._prev_infer = price

                result = self.add_tick(price, int(volumes[i]),
                                       int(ticks[i]["time"]), int(ticks[i]["time_msc"]), deal)
                if result is not None:
                    closed.append(result)
        else:
            # === MODO CFD/INFO ===
            # Processa tick-a-tick usando _prev_price_cfd persistente
            # entre batches (corrige perda de diff na transicao hist→live)
            for i in range(len(ticks)):
                ask = float(ticks["ask"][i])
                bid = float(ticks["bid"][i])
                if PRICE_FALLBACK == "ask":
                    price = ask
                elif PRICE_FALLBACK == "mid":
                    price = (bid + ask) / 2.0
                else:
                    price = bid

                if price <= 0:
                    self.total_ticks_pulados += 1
                    continue

                # Primeiro tick: incluir com vol=0 (incl1st)
                if self._prev_price_cfd == 0:
                    self._prev_price_cfd = price
                    self._prev_ask_cfd = ask
                    self._prev_bid_cfd = bid
                    if self._first_tick:
                        self.add_tick(price, 0,
                                      int(ticks[i]["time"]), int(ticks[i]["time_msc"]), 0)
                    continue

                if VOLUME_FORMULA == "faculdade":
                    # Faculdade Trader: trunc(max(|ask_diff|, |bid_diff|)) com piso 1
                    flags = int(ticks[i]["flags"])
                    d_ask = ask - self._prev_ask_cfd
                    d_bid = self._prev_bid_cfd - bid
                    va = int(d_ask / self.tick_size)  # trunc via int()
                    vb = int(d_bid / self.tick_size)
                    volume = max(1, max(abs(va), abs(vb)))
                    # Deal: TICK_FLAG_BUY=32, TICK_FLAG_SELL=64
                    if flags & 32:
                        deal = 1
                    elif flags & 64:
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
                    diff_nonzero = (va != 0 or vb != 0)
                else:
                    # Hash prev bit 3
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
                    diff_nonzero = True

                if not diff_nonzero:
                    self.total_ticks_pulados += 1
                    continue

                result = self.add_tick(price, volume,
                                       int(ticks[i]["time"]), int(ticks[i]["time_msc"]), deal)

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


# ================== CORES ANSI ==================
# Habilitar ANSI no Windows 10+
if sys.platform == "win32":
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
    except Exception:
        pass

# Cores
GREEN  = "\033[92m"   # verde claro (BUY)
RED    = "\033[91m"   # vermelho claro (SELL)
YELLOW = "\033[93m"   # amarelo (neutro/forming)
CYAN   = "\033[96m"   # ciano (info)
DIM    = "\033[2m"    # dim (separador)
BOLD   = "\033[1m"    # negrito
RESET  = "\033[0m"    # reset

_cluster_counter = 0  # contador global para numeracao


# ================== IMPRESSÃO ==================
class ProgressPrinter:
    def __init__(self):
        self._last_len = 0

    def print_inline(self, msg: str):
        pad = max(0, self._last_len - len(msg))
        sys.stdout.write("\r" + msg + (" " * pad))
        sys.stdout.flush()
        self._last_len = len(msg)

    def end_line(self):
        sys.stdout.write("\n")
        sys.stdout.flush()
        self._last_len = 0


def fmt_progress(engine: ClusterEngine, t_utc: datetime):
    c = engine.current
    side = "BUY" if c.delta > 0 else ("SELL" if c.delta < 0 else "-")
    color = GREEN if c.delta > 0 else (RED if c.delta < 0 else YELLOW)
    t = _as_broker_time(t_utc)
    return (f"{color}{t} | forming | ASK={c.sum_ask}  BID={c.sum_bid}  "
            f"D={c.delta:+d}  ({side})  lvls={c.size}  count={c.count}  "
            f"rem={engine.remainder}  {c.low:.3f}-{c.high:.3f}{RESET}")


def print_cluster(c):
    global _cluster_counter
    _cluster_counter += 1

    t_open = c["t_open"]
    t_close = c["t_close"]
    t_broker_open = t_open + timedelta(hours=BROKER_TZ_OFFSET_HOURS)
    t_broker_close = t_close + timedelta(hours=BROKER_TZ_OFFSET_HOURS)
    date_str = t_broker_open.strftime("%Y.%m.%d")
    time_open = t_broker_open.strftime("%H:%M:%S")
    time_close = t_broker_close.strftime("%H:%M:%S")
    ask = c["ask_total"]
    bid = c["bid_total"]
    d = c["delta"]
    side = "BUY" if d > 0 else "SELL"
    color = GREEN if d > 0 else RED
    bar_char = "+" if d > 0 else "-"

    # Separador visual entre clusters
    print(f"{DIM}  {'=' * 72}{RESET}")

    # Header: numero + side + horario
    print(f"{color}{BOLD}  #{_cluster_counter:<4} {side:<4}  "
          f"{date_str}  {time_open} → {time_close}{RESET}")

    # Dados OHLC
    print(f"{color}        O={c['open']:.3f}  C={c['close']:.3f}  "
          f"H={c['high']:.3f}  L={c['low']:.3f}{RESET}")

    # Volumes + Delta + Count
    print(f"{color}        ASK={ask:<6}  BID={bid:<6}  "
          f"Delta={d:+d}  Count={c['count']}  Lvls={c['levels']}{RESET}")


# ================== MAIN ==================
def main():
    init_mt5()
    sym = autodetect_symbol()
    if not sym:
        raise RuntimeError("Não encontrei símbolo XAU/GOLD.")
    si = ensure_symbol(sym)

    # tick_size: usar trade_tick_size se disponível, senão point
    tick_size = getattr(si, 'trade_tick_size', 0)
    if tick_size <= 0:
        tick_size = si.point

    type_names = {
        0: "TIMESLOT", 1: "DELTA", 2: "VOLUMES", 3: "PRICE",
        4: "COUNT", 5: "DEAL", 6: "REVERSAL", 7: "OPEN"
    }

    print(f"[info] Símbolo: {sym} | point={si.point} | tick_size={tick_size} | digits={si.digits}")
    ps = PRICE_STEP if PRICE_STEP else tick_size
    print(f"[cfg] CLUSTER_TYPE={type_names.get(CLUSTER_TYPE, '?')}  "
          f"CRITERION={CLUSTER_CRITERION}  PRICE_FALLBACK={PRICE_FALLBACK}  "
          f"PRICE_STEP={ps}")
    print(f"[cfg] FLAG_DAY={CLUSTER_FLAG_DAY}  FLAG_TZ={CLUSTER_FLAG_TIMEZONE}")

    pp = ProgressPrinter()

    # Cria engine com tick_size e point
    eng = ClusterEngine(tick_size, si.point, PRICE_STEP)

    # ---------- CARREGAR HISTÓRICO ----------
    if HISTORY_START:
        try:
            start = datetime.strptime(HISTORY_START, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        except ValueError:
            start = datetime.strptime(HISTORY_START, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    else:
        start = day_start_utc()

    if HISTORY_END:
        try:
            end = datetime.strptime(HISTORY_END, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        except ValueError:
            end = datetime.strptime(HISTORY_END, "%Y-%m-%d").replace(tzinfo=timezone.utc) + timedelta(days=1)
    else:
        end = datetime.now(timezone.utc)

    print(f"\n=== Carregando historico ({start.strftime('%Y-%m-%d %H:%M:%S')} -> {end.strftime('%Y-%m-%d %H:%M:%S')}) ===")
    # Usa COPY_TICKS_ALL para obter flags de trade (buy/sell)
    arr = mt5.copy_ticks_range(sym, start, end, mt5.COPY_TICKS_ALL)

    if arr is None or len(arr) == 0:
        err = mt5.last_error() if arr is None else None
        print(f"Sem ticks no historico.{f' last_error={err}' if err else ''}")
        last_msc = int(datetime.now(timezone.utc).timestamp() * 1000)
    else:
        # Ignorar o primeiro tick do historico (apenas referencia de preco inicial).
        # O segundo tick em diante e que gera volume/delta real.
        # Usa time_msc (ms) para identificacao — time (seg) causa falsos duplicados.
        if len(arr) > 1:
            first_msc = int(arr[0]["time_msc"])
            print(f"[debug] Ignorando 1o tick: time_msc={first_msc}, "
                  f"bid={arr[0]['bid']:.3f}, ask={arr[0]['ask']:.3f}")
            arr = arr[1:]
        print(f"[debug] Processando {len(arr)} ticks do historico...")
        # print(f"[debug] Campos: {arr.dtype.names}")

        closed = eng.feed(arr, on_update=None)
        last_msc = int(arr[-1]["time_msc"])

        if PRINT_HISTORY and closed:
            print(f"Total histórico: {len(closed)} clusters")
            for c in closed:
                print_cluster(c)
        else:
            print(f"[debug] {len(closed)} clusters no histórico (ocultos)")

        c = eng.current
        print(f"[debug] Engine sincronizado. delta_parcial={c.delta}, levels={c.size}, count={c.count}")
        print(f"[debug] Ticks: recebidos={eng.total_ticks_recebidos}, "
              f"pulados={eng.total_ticks_pulados}, processados={eng.total_ticks_processados}")

    # ---------- TEMPO REAL ----------
    # NAO resetar _prev_*_cfd: isso causa perda do diff do primeiro tick live
    # (cai no branch "primeiro tick" que pula sem computar volume).
    # Mantemos os valores persistentes do ultimo tick historico - o primeiro
    # tick live computa o diff corretamente.
    eng._frac_remainder = 0.0  # reset acumulador fracional
    print("\n=== Tempo Real ===")

    # Set de chaves unicas dos ticks no ultimo time_msc processado (para evitar
    # duplicatas quando multiplos ticks compartilham o mesmo time_msc mas tem
    # precos diferentes).
    # Chave: (time_msc, bid, ask, last, flags) — identifica unicamente cada tick
    # Inclui last+flags para cobrir modo trade (futuros) onde bid/ask sao iguais
    # mas last/volume diferem entre trades distintos no mesmo ms
    seen_keys = set()

    def _tick_key(t):
        """Chave composta que identifica unicamente um tick."""
        return (int(t["time_msc"]), float(t["bid"]), float(t["ask"]),
                float(t["last"]), int(t["flags"]))

    # Guardar as chaves de TODOS os ticks que compartilham last_msc
    # (nao apenas os ultimos N — podem existir dezenas no mesmo ms)
    if arr is not None and len(arr) > 0:
        for t in arr:
            if int(t["time_msc"]) == last_msc:
                seen_keys.add(_tick_key(t))

    while True:
        try:
            # Usar copy_ticks_from com time_msc (mais confiavel que copy_ticks_range)
            arr = mt5.copy_ticks_from(sym,
                                       datetime.fromtimestamp(last_msc / 1000.0, tz=timezone.utc),
                                       1000, mt5.COPY_TICKS_ALL)

            if arr is not None and len(arr) > 0:
                # Filtrar: apenas ticks com time_msc > last_msc
                # OU ticks com time_msc == last_msc que NAO foram vistos antes
                new_ticks = []
                for t in arr:
                    tmsc = int(t["time_msc"])
                    if tmsc > last_msc:
                        new_ticks.append(t)
                    elif tmsc == last_msc:
                        # Para ticks no mesmo time_msc, usar chave composta para dedup
                        if _tick_key(t) not in seen_keys:
                            new_ticks.append(t)

                if new_ticks:
                    # Converter para structured array para feed()
                    new_arr = np.array(new_ticks, dtype=arr.dtype)
                    new_last_msc = int(new_arr[-1]["time_msc"])

                    on_update = (lambda e, t: pp.print_inline(fmt_progress(e, t))) if SHOW_PROGRESS_REALTIME else None
                    closed = eng.feed(new_arr, on_update=on_update)

                    # Atualizar seen_keys e last_msc APOS feed() para evitar perda
                    # de ticks se feed() levantar excecao no meio do batch
                    if new_last_msc > last_msc:
                        # Novo time_msc: resetar seen com apenas as chaves deste time_msc
                        seen_keys = set()
                        for t in new_arr:
                            if int(t["time_msc"]) == new_last_msc:
                                seen_keys.add(_tick_key(t))
                    else:
                        # Mesmo time_msc: adicionar novas chaves ao seen
                        for t in new_arr:
                            seen_keys.add(_tick_key(t))

                    last_msc = new_last_msc

                    if SHOW_PROGRESS_REALTIME and closed:
                        pp.end_line()

                    for c in closed:
                        print_cluster(c)

            time.sleep(POLL_SEC)

        except KeyboardInterrupt:
            print("\nInterrompido.")
            break
        except Exception as e:
            if SHOW_PROGRESS_REALTIME:
                pp.end_line()
            print(f"[warn] {e}")
            time.sleep(0.5)


if __name__ == "__main__":
    main()
