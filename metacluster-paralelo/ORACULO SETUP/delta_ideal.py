"""
Delta Ideal (ATR) + Gamma Lines
Modulo isolado — portado de EXPERIMENTAL.mq5 v31 (GammaDelta Advisor)
Calcula delta e step ideais baseados em ATR M1/M30,
e baixa niveis Gamma do servidor faculdadetrader.com.br.
"""

import numpy as np
import json
import os
from datetime import datetime, timezone, date as date_type

# ============================================================
# CONSTANTES (extraidas do EXPERIMENTAL.mq5)
# ============================================================

ATR_PERIOD = 14
SCALP_DIVISOR = 6.0
CORRECTION_FACTOR = 1850.0 / 2000.0   # 0.925
BTC_SCALP_MULTIPLIER = 1.5
AUTO_UPDATE_THRESHOLD = 0.15           # 15%

GAMMA_URLS = {
    'NASDAQ': 'https://faculdadetrader.com.br/gamma/niveisNASDAQ.txt',
    'XAUUSD': 'https://faculdadetrader.com.br/gamma/niveisXAU.txt',
}

GAMMA_COLORS = {
    'CALL':    '#FF0000',     # clrRed
    'PUT':     '#008000',     # clrGreen
    'KEY':     '#FFFFFF',     # clrWhite
    'HVL':     '#FFFFFF',     # clrWhite
    'MIN':     '#FFA500',     # clrOrange
    'MAX':     '#FFA500',     # clrOrange
    'FLIP':    '#800000',     # clrMaroon
    'GAMMA':   '#1E90FF',     # clrDodgerBlue
    'GEX':     '#1E90FF',     # clrDodgerBlue
    'DEFAULT': '#FFFF00',     # clrYellow
}

# Modos: (nome_exibicao, grupo, modo)
CALC_MODES = [
    ('C1 Scalp',          'C1',     'scalp'),
    ('C1 Scalp Ansioso',  'C1',     'ansioso'),
    ('C1 Micro Scalp',    'C1',     'micro'),
    ('C1 Day Trade',      'C1',     'day'),
    ('Padrao Scalp',      'padrao', 'scalp'),
    ('Padrao Scalp Ansioso','padrao','ansioso'),
    ('Padrao Micro Scalp','padrao', 'micro'),
    ('Padrao Day Trade',  'padrao', 'day'),
    ('C3 Scalp',          'C3',     'scalp'),
    ('C3 Scalp Ansioso',  'C3',     'ansioso'),
    ('C3 Micro Scalp',    'C3',     'micro'),
    ('C3 Day Trade',      'C3',     'day'),
]

CALC_MODE_NAMES = [m[0] for m in CALC_MODES]

GROUP_FACTORS = {
    'C1':     1.5,
    'padrao': 1.0,
    'C3':     2.0 / 3.0,
}

MODE_MULTIPLIERS = {
    'scalp':   1.0,
    'ansioso': 3.0,
    'micro':   1.0 / 3.0,
    'day':     None,  # usa ATR M30 como base em vez de M1
}

# Defaults hardcoded para simbolos comuns (point, digits)
SYMBOL_DEFAULTS = {
    'XAUUSD':  {'point': 0.001, 'digits': 3},
    'XAUUSDm': {'point': 0.001, 'digits': 3},
    'USTEC':   {'point': 0.01,  'digits': 2},
    'NQ':      {'point': 0.01,  'digits': 2},
    'BTCUSD':  {'point': 0.01,  'digits': 2},
    'BTCUSDm': {'point': 0.01,  'digits': 2},
}


# ============================================================
# ATR
# ============================================================

def calc_atr(highs, lows, closes, period=ATR_PERIOD):
    """Calcula ATR a partir de arrays numpy.
    Retorna o ultimo valor do ATR (float).
    highs, lows, closes: arrays de mesmo tamanho (candles OHLC).
    """
    n = len(highs)
    if n < 2:
        return 0.0

    tr = np.empty(n)
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        hl = highs[i] - lows[i]
        hc = abs(highs[i] - closes[i - 1])
        lc = abs(lows[i] - closes[i - 1])
        tr[i] = max(hl, hc, lc)

    if n <= period:
        return float(np.mean(tr))

    atr = np.mean(tr[:period])
    for i in range(period, n):
        atr = (atr * (period - 1) + tr[i]) / period
    return float(atr)


def fetch_atr_mt5(symbol, timeframe, period=ATR_PERIOD):
    """Busca candles do MT5 e calcula ATR.
    timeframe: mt5.TIMEFRAME_M1 ou mt5.TIMEFRAME_M30.
    Retorna float (valor bruto do ATR) ou 0.0 em caso de erro.
    """
    try:
        import MetaTrader5 as mt5
    except ImportError:
        return 0.0

    count = period + 1
    rates = mt5.copy_rates_from(symbol, timeframe, datetime.now(timezone.utc), count)
    if rates is None or len(rates) < 2:
        return 0.0

    highs = rates['high'].astype(np.float64)
    lows = rates['low'].astype(np.float64)
    closes = rates['close'].astype(np.float64)
    return calc_atr(highs, lows, closes, period)


# ============================================================
# CANDLES A PARTIR DE TICKS (para Morpheus)
# ============================================================

def build_candles_from_ticks(ticks, timeframe_seconds):
    """Reconstroi candles OHLC a partir de ticks numpy (formato Morpheus).
    ticks: numpy structured array com campos time_msc, bid, ask.
    timeframe_seconds: 60 para M1, 1800 para M30.
    Retorna numpy structured array com campos time, open, high, low, close.
    """
    if ticks is None or len(ticks) == 0:
        return np.array([], dtype=[
            ('time', np.int64), ('open', np.float64),
            ('high', np.float64), ('low', np.float64), ('close', np.float64),
        ])

    prices = ticks['bid'].astype(np.float64)
    times_sec = (ticks['time_msc'] // 1000).astype(np.int64)

    tf = int(timeframe_seconds)
    bar_indices = times_sec // tf

    candles = []
    prev_bar = bar_indices[0]
    o = h = l = c = prices[0]
    bar_time = prev_bar * tf

    for i in range(1, len(prices)):
        cur_bar = bar_indices[i]
        p = prices[i]

        if cur_bar != prev_bar:
            candles.append((bar_time, o, h, l, c))
            prev_bar = cur_bar
            bar_time = cur_bar * tf
            o = h = l = c = p
        else:
            h = max(h, p)
            l = min(l, p)
            c = p

    candles.append((bar_time, o, h, l, c))

    dtype = np.dtype([
        ('time', np.int64), ('open', np.float64),
        ('high', np.float64), ('low', np.float64), ('close', np.float64),
    ])
    return np.array(candles, dtype=dtype)


# ============================================================
# DETECCAO DE ATIVO
# ============================================================

def detect_asset_type(symbol):
    """Retorna 'NASDAQ', 'XAUUSD', 'BTCUSD' ou 'UNKNOWN'."""
    s = symbol.upper()
    if any(k in s for k in ('USTEC', 'NQ', 'NASDAQ')):
        return 'NASDAQ'
    if any(k in s for k in ('XAU', 'GOLD')):
        return 'XAUUSD'
    if any(k in s for k in ('BTC', 'BITCOIN', 'XBT')):
        return 'BTCUSD'
    return 'UNKNOWN'


def get_symbol_info(symbol):
    """Retorna dict com {point, digits, pSize, mult}.
    Tenta MT5 primeiro, fallback para defaults hardcoded.
    """
    try:
        import MetaTrader5 as mt5
        info = mt5.symbol_info(symbol)
        if info is not None:
            pt = info.point
            dg = info.digits
            pSize = 10 * pt if dg in (3, 5) else pt
            mult = 10.0 if dg in (3, 5) else 1.0
            return {'point': pt, 'digits': dg, 'pSize': pSize, 'mult': mult}
    except (ImportError, Exception):
        pass

    for key, defaults in SYMBOL_DEFAULTS.items():
        if key.upper() in symbol.upper() or symbol.upper() in key.upper():
            pt = defaults['point']
            dg = defaults['digits']
            pSize = 10 * pt if dg in (3, 5) else pt
            mult = 10.0 if dg in (3, 5) else 1.0
            return {'point': pt, 'digits': dg, 'pSize': pSize, 'mult': mult}

    return {'point': 0.01, 'digits': 2, 'pSize': 0.01, 'mult': 1.0}


# ============================================================
# CALCULO DO DELTA IDEAL
# ============================================================

def calc_delta_ideal(atr_m1, atr_m30, symbol_info, mode_name, symbol=''):
    """Calcula delta e step ideais.

    atr_m1: valor bruto do ATR M1.
    atr_m30: valor bruto do ATR M30.
    symbol_info: dict de get_symbol_info().
    mode_name: string de CALC_MODE_NAMES (ex: 'Padrao Scalp').
    symbol: nome do simbolo (para detectar BTC e aplicar multiplicador).

    Retorna (delta_int, step_float) ou (0, 0.0) se invalido.
    """
    if atr_m1 <= 0 and atr_m30 <= 0:
        return (0, 0.0)

    pSize = symbol_info['pSize']
    mult = symbol_info['mult']
    point = symbol_info['point']

    if pSize <= 0:
        return (0, 0.0)

    raw_scalp = (atr_m1 / pSize) * mult
    raw_day = (atr_m30 / pSize) * mult

    scalp_delta = raw_scalp * CORRECTION_FACTOR
    day_delta = raw_day * CORRECTION_FACTOR

    # MQ5 linha 201: BTC recebe multiplicador 1.5x no scalp
    if detect_asset_type(symbol) == 'BTCUSD':
        scalp_delta *= BTC_SCALP_MULTIPLIER

    mode_entry = None
    for entry in CALC_MODES:
        if entry[0] == mode_name:
            mode_entry = entry
            break
    if mode_entry is None:
        return (0, 0.0)

    _, group, mode = mode_entry
    group_factor = GROUP_FACTORS[group]
    mode_mult = MODE_MULTIPLIERS[mode]

    if mode == 'day':
        base = day_delta
    else:
        base = scalp_delta

    if mode_mult is not None:
        base = base * mode_mult

    delta = base * group_factor
    delta_int = max(1, int(round(delta)))
    step_float = round((delta_int / SCALP_DIVISOR) * point, 6)

    return (delta_int, step_float)


def should_auto_update(new_delta, stable_delta, threshold=AUTO_UPDATE_THRESHOLD):
    """Retorna True se a variacao justifica atualizacao."""
    if stable_delta <= 0:
        return True
    return abs(new_delta - stable_delta) > (stable_delta * threshold)


# ============================================================
# GAMMA LINES
# ============================================================

def _get_gamma_color(name):
    """Retorna cor hex baseado no tipo do nivel (keyword no nome)."""
    u = name.upper()
    for keyword, color in GAMMA_COLORS.items():
        if keyword == 'DEFAULT':
            continue
        if keyword in u:
            return color
    return GAMMA_COLORS['DEFAULT']


# Tipos de linha gamma suportados por condicoes de estrategia.
# Ordem importa: os mais especificos primeiro (ex: "Call Wall" antes de "Wall").
GAMMA_LINE_TYPES = [
    'Call Wall',
    'Put Wall',
    'Gamma Flip',
    'HVL',
    'Key Level',
    'Max Gamma',
    'Min Gamma',
    'Max Implied Move',
    'Min Implied Move',
    'Gamma 1',
    'Gamma 2',
    'Gamma 3',
    'Gamma 4',
]

# Variantes (subtipos) que filtram por subjacente ou timeframe da linha
GAMMA_LINE_VARIANTS = ['qualquer', 'GC', 'GLD', '0DTE']


def classify_gamma_line_part(name_part):
    """Recebe UMA parte de nome de linha gamma (sem '&') e retorna
    (line_type, variant) onde line_type e um de GAMMA_LINE_TYPES ou None,
    e variant e um de ('GC', 'GLD', '0DTE', 'qualquer')."""
    u = name_part.upper()
    # Variante: 0DTE tem prioridade sobre GC/GLD (pode conter ambos)
    if '0DTE' in u:
        variant = '0DTE'
    elif 'GLD' in u:
        variant = 'GLD'
    elif 'GC' in u:
        variant = 'GC'
    else:
        variant = 'qualquer'
    # Tipo: verifica em ordem especifica (matches mais longos/especificos primeiro)
    line_type = None
    if 'CALL WALL' in u:
        line_type = 'Call Wall'
    elif 'PUT WALL' in u:
        line_type = 'Put Wall'
    elif 'GAMMA FLIP' in u:
        line_type = 'Gamma Flip'
    elif 'HVL' in u:
        line_type = 'HVL'
    elif 'KEY LEVEL' in u:
        line_type = 'Key Level'
    elif 'MAX GAMMA' in u:
        line_type = 'Max Gamma'
    elif 'MIN GAMMA' in u:
        line_type = 'Min Gamma'
    elif 'MAX IMPLIED' in u:
        line_type = 'Max Implied Move'
    elif 'MIN IMPLIED' in u:
        line_type = 'Min Implied Move'
    elif 'GAMMA 1' in u:
        line_type = 'Gamma 1'
    elif 'GAMMA 2' in u:
        line_type = 'Gamma 2'
    elif 'GAMMA 3' in u:
        line_type = 'Gamma 3'
    elif 'GAMMA 4' in u:
        line_type = 'Gamma 4'
    return (line_type, variant)


def find_matching_gamma_lines(gamma_levels, line_type, variant='qualquer'):
    """Filtra uma lista de dicts {name, price, color} retornando apenas os
    que batem com line_type + variant. Nomes mesclados (com ' & ') casam
    se PELO MENOS UMA das partes bater."""
    matches = []
    if not gamma_levels or not line_type:
        return matches
    for lv in gamma_levels:
        name = lv.get('name', '')
        if not name:
            continue
        parts = name.split(' & ') if ' & ' in name else [name]
        matched = False
        for part in parts:
            part_type, part_variant = classify_gamma_line_part(part)
            if part_type != line_type:
                continue
            if variant != 'qualquer' and part_variant != variant:
                continue
            matched = True
            break
        if matched:
            matches.append(lv)
    return matches


def parse_gamma_text(raw_text, merge_threshold=1.0, point=0.001):
    """Parseia texto TXT de niveis Gamma.
    Retorna (extraction_time, levels) onde levels e lista de dicts:
    [{name, price, color}].
    """
    if not raw_text or len(raw_text) < 5:
        return ('', [])

    raw_text = raw_text.replace('\r\n', '\n').replace('\r', '\n')
    lines = raw_text.split('\n')
    if not lines:
        return ('', [])

    extraction_time = ''
    start_idx = 0

    if 'HORARIO_EXTRACAO_LOCAL' in lines[0]:
        pos = lines[0].find(':')
        if pos >= 0:
            extraction_time = lines[0][pos + 1:].strip()
        start_idx = 1
        if len(lines) > 1 and '---' in lines[1]:
            start_idx = 2

    levels = []
    for i in range(start_idx, len(lines)):
        line = lines[i].strip()
        if not line:
            continue

        colon_pos = line.rfind(':')
        if colon_pos < 0:
            continue

        name = line[:colon_pos].strip()
        price_str = line[colon_pos + 1:].strip()

        try:
            price = float(price_str)
        except ValueError:
            continue

        if price <= 0:
            continue

        levels.append({
            'name': name,
            'price': price,
            'color': _get_gamma_color(name),
        })

    if merge_threshold > 0 and point > 0:
        threshold_price = merge_threshold * point
        processed = [False] * len(levels)
        merged = []
        for i in range(len(levels)):
            if processed[i]:
                continue
            merged_name = levels[i]['name']
            processed[i] = True
            for j in range(i + 1, len(levels)):
                if not processed[j] and abs(levels[i]['price'] - levels[j]['price']) <= threshold_price:
                    merged_name += ' & ' + levels[j]['name']
                    processed[j] = True
            merged.append({
                'name': merged_name,
                'price': levels[i]['price'],
                'color': levels[i]['color'],
            })
        levels = merged

    return (extraction_time, levels)


def _get_gamma_cache_dir():
    """Retorna o diretorio de cache para gamma (cria se necessario)."""
    base = os.path.dirname(os.path.abspath(__file__))
    cache_dir = os.path.join(base, 'gamma_cache')
    os.makedirs(cache_dir, exist_ok=True)
    return cache_dir


def _gamma_cache_key(asset_type, dt):
    """Gera nome do arquivo de cache: ASSET_YYYY-MM-DD.json"""
    if isinstance(dt, datetime):
        dt = dt.date()
    return f"{asset_type}_{dt.isoformat()}.json"


def save_gamma_cache(asset_type, levels, extraction_time, dt=None):
    """Salva niveis gamma em cache local (1 arquivo por ativo/dia)."""
    if not levels:
        return
    if dt is None:
        dt = datetime.now()
    cache_dir = _get_gamma_cache_dir()
    filename = _gamma_cache_key(asset_type, dt)
    path = os.path.join(cache_dir, filename)
    data = {
        'asset': asset_type,
        'date': dt.date().isoformat() if isinstance(dt, datetime) else dt.isoformat(),
        'extraction_time': extraction_time,
        'levels': levels,
    }
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def load_gamma_cache(asset_type, dt):
    """Carrega niveis gamma do cache local para um ativo/dia especifico.
    Retorna (extraction_time, levels) ou ('', []) se nao encontrado.
    """
    cache_dir = _get_gamma_cache_dir()
    filename = _gamma_cache_key(asset_type, dt)
    path = os.path.join(cache_dir, filename)
    if not os.path.exists(path):
        return ('', [])
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return (data.get('extraction_time', ''), data.get('levels', []))
    except Exception:
        return ('', [])


def load_gamma_cache_nearest(asset_type, dt):
    """Carrega gamma do cache para a data mais proxima disponivel (<= dt).
    Util para backtest quando nao ha cache do dia exato.
    Retorna (extraction_time, levels, cache_date_str) ou ('', [], '').
    """
    cache_dir = _get_gamma_cache_dir()
    if not os.path.isdir(cache_dir):
        return ('', [], '')
    if isinstance(dt, datetime):
        target = dt.date()
    elif isinstance(dt, date_type):
        target = dt
    else:
        return ('', [], '')

    prefix = f"{asset_type}_"
    candidates = []
    for fname in os.listdir(cache_dir):
        if fname.startswith(prefix) and fname.endswith('.json'):
            date_str = fname[len(prefix):-5]
            try:
                fdate = date_type.fromisoformat(date_str)
                if fdate <= target:
                    candidates.append((fdate, fname))
            except ValueError:
                continue

    if not candidates:
        return ('', [], '')

    candidates.sort(key=lambda x: x[0], reverse=True)
    best_date, best_file = candidates[0]
    path = os.path.join(cache_dir, best_file)
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return (data.get('extraction_time', ''), data.get('levels', []),
                best_date.isoformat())
    except Exception:
        return ('', [], '')


def fetch_gamma_via_server(symbol, server_url, hw_hash, user_id, dt=None):
    """Baixa niveis Gamma do SERVER LICENCIADO (nao da URL externa).

    Cliente NUNCA acessa a fonte original — apenas o server intermediario.
    Server valida a licenca antes de servir os dados (anti-pirata).

    Args:
        symbol: ex 'XAUUSDm', 'XAUUSD'
        server_url: URL do license server (do config.json)
        hw_hash: hardware fingerprint (header X-HW-Hash)
        user_id: user id do token (header X-User-Id)
        dt: data desejada. None = mais recente disponivel.

    Returns:
        (extraction_time, levels) ou ('', []) em caso de erro/nao autorizado.

    Salva automaticamente em cache local (gamma_cache/) pra fallback
    em caso de server inalcancavel apos uma operacao bem-sucedida.
    """
    try:
        import requests
    except ImportError:
        return ('', [])

    asset_type = detect_asset_type(symbol)
    if not asset_type:
        return ('', [])

    if dt is None:
        date_str = 'latest'
    elif isinstance(dt, datetime):
        date_str = dt.date().isoformat()
    elif isinstance(dt, date_type):
        date_str = dt.isoformat()
    else:
        date_str = str(dt)

    url = f"{server_url.rstrip('/')}/api/gamma/{asset_type}/{date_str}"
    headers = {
        'X-HW-Hash': hw_hash or '',
        'X-User-Id': user_id or '',
    }
    try:
        resp = requests.get(url, headers=headers, timeout=8)
    except Exception:
        return ('', [])
    if resp.status_code != 200:
        return ('', [])

    try:
        data = resp.json()
    except Exception:
        return ('', [])

    ext_time = data.get('extraction_time', '')
    levels = data.get('levels', [])
    if levels:
        # Salva localmente como cache de fallback (apenas pra performance,
        # nao como fonte alternativa quando server cair — cliente DEVE
        # estar autenticado pra renovar)
        save_gamma_cache(asset_type, levels, ext_time)

    return (ext_time, levels)


def fetch_gamma_levels(symbol):
    """DEPRECATED — fetch direto da URL externa.

    Mantida apenas pra modo dev/standalone (sem licenca). Em producao,
    o cliente deve usar fetch_gamma_via_server (gamma so via server
    autenticado, anti-pirata).

    Salva automaticamente em cache local (gamma_cache/).
    Retorna (extraction_time, levels) ou ('', []) em caso de erro.
    """
    asset_type = detect_asset_type(symbol)
    url = GAMMA_URLS.get(asset_type)
    if not url:
        return ('', [])

    try:
        import urllib.request
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode('utf-8', errors='ignore')
    except Exception:
        return ('', [])

    if '<!DOCTYPE' in raw or '<html' in raw:
        return ('', [])

    sym_info = get_symbol_info(symbol)
    ext_time, levels = parse_gamma_text(raw, merge_threshold=1.0, point=sym_info['point'])

    if levels:
        save_gamma_cache(asset_type, levels, ext_time)

    return (ext_time, levels)
