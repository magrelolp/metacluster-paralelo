"""Python wrapper para core_engine.dll via ctypes.

DLL contem a formula de volume "faculdade" e POC scan — codigo critico
mantido em nativo pra dificultar engenharia reversa do bytecode Python.

Se DLL nao carregar (build faltante), funcoes sao no-op e codigo
chamador pode fallback para implementacao Python (degradacao graciosa
em DEV — mas em RELEASE a ausencia da DLL deve travar o sistema).

Compilacao: ver core_engine.cpp ou build/build_dll.bat.
"""
import ctypes
import os
from pathlib import Path
from ctypes import c_double, c_int, c_longlong, POINTER, c_char_p


# ============================================================
# Carregar DLL
# ============================================================

_dll = None
_dll_load_error = None


def _try_load_dll():
    """Procura core_engine.dll em locais conhecidos. Retorna handle ou None."""
    global _dll, _dll_load_error
    if _dll is not None:
        return _dll
    candidates = [
        Path(__file__).parent / 'core_engine.dll',
        Path(__file__).parent.parent / 'native' / 'core_engine.dll',
        Path.cwd() / 'core_engine.dll',
    ]
    for p in candidates:
        if p.exists():
            try:
                _dll = ctypes.CDLL(str(p))
                _setup_signatures(_dll)
                return _dll
            except Exception as e:
                _dll_load_error = f"{p}: {e}"
                continue
    _dll_load_error = (
        f"core_engine.dll nao encontrado. Procurado em: "
        f"{[str(p) for p in candidates]}")
    return None


def _setup_signatures(dll):
    """Define argtypes/restype de cada funcao exportada."""
    dll.compute_volume_faculdade.argtypes = [
        c_double, c_double, c_double, c_double, c_double, POINTER(c_int)]
    dll.compute_volume_faculdade.restype = c_int

    dll.normalize_price_step.argtypes = [c_double, c_double, c_double]
    dll.normalize_price_step.restype = c_double

    dll.find_poc_index.argtypes = [
        POINTER(c_longlong), POINTER(c_longlong), c_int]
    dll.find_poc_index.restype = c_int

    dll.engine_build_id.argtypes = []
    dll.engine_build_id.restype = c_char_p

    dll.engine_protocol_version.argtypes = []
    dll.engine_protocol_version.restype = c_int


# ============================================================
# API publica
# ============================================================

class CoreEngineNotLoaded(RuntimeError):
    pass


def is_loaded():
    """True se DLL carregou. Use pra detectar se rodando em modo dev."""
    return _try_load_dll() is not None


def load_error():
    """Mensagem de erro do load (ou None se carregou)."""
    _try_load_dll()
    return _dll_load_error


def build_id():
    """Identificador do build da DLL. Use pra validar versao."""
    dll = _try_load_dll()
    if dll is None:
        raise CoreEngineNotLoaded(_dll_load_error)
    return dll.engine_build_id().decode('utf-8')


def protocol_version():
    dll = _try_load_dll()
    if dll is None:
        raise CoreEngineNotLoaded(_dll_load_error)
    return dll.engine_protocol_version()


def compute_volume_faculdade(ask, bid, prev_ask, prev_bid, tick_size):
    """Computa volume + deal direction via formula faculdade.
    Retorna (volume, deal). deal: 1 = compra, 0 = venda."""
    dll = _try_load_dll()
    if dll is None:
        raise CoreEngineNotLoaded(_dll_load_error)
    deal_out = c_int(0)
    vol = dll.compute_volume_faculdade(
        c_double(ask), c_double(bid),
        c_double(prev_ask), c_double(prev_bid),
        c_double(tick_size), ctypes.byref(deal_out))
    return int(vol), int(deal_out.value)


def normalize_price_step(price, price_step, tick_size):
    """NPS — normaliza preco pro centro do nivel."""
    dll = _try_load_dll()
    if dll is None:
        raise CoreEngineNotLoaded(_dll_load_error)
    return float(dll.normalize_price_step(
        c_double(price), c_double(price_step), c_double(tick_size)))


def find_poc_index(asks, bids):
    """Acha indice do nivel com maior (ask+bid). asks/bids = listas de int."""
    dll = _try_load_dll()
    if dll is None:
        raise CoreEngineNotLoaded(_dll_load_error)
    n = len(asks)
    if n == 0 or n != len(bids):
        return -1
    AskArr = c_longlong * n
    BidArr = c_longlong * n
    asks_arr = AskArr(*asks)
    bids_arr = BidArr(*bids)
    return int(dll.find_poc_index(asks_arr, bids_arr, c_int(n)))


# ============================================================
# Self-test (roda com `python core_wrapper.py`)
# ============================================================

if __name__ == '__main__':
    print(f"DLL loaded: {is_loaded()}")
    if is_loaded():
        print(f"Build ID: {build_id()}")
        print(f"Protocol: {protocol_version()}")
        # Test volume formula
        vol, deal = compute_volume_faculdade(
            ask=4700.150, bid=4700.000,
            prev_ask=4700.000, prev_bid=4699.850,
            tick_size=0.01)
        print(f"Volume test: vol={vol}, deal={deal}")
        # Test NPS
        nps = normalize_price_step(4700.073, 0.150, 0.01)
        print(f"NPS test: 4700.073 -> {nps}")
        # Test POC
        poc = find_poc_index([10, 50, 30], [5, 80, 20])
        print(f"POC test: idx={poc} (expected: 1)")
    else:
        print(f"Load error: {load_error()}")
        print("\nCompile com: cd METACLUSTER SETUP/native && build_dll.bat")
