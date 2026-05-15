"""Gamma Scheduler — fetch automatico das linhas gamma 24/7.

Roda em thread daemon junto com o Flask server. Periodicamente baixa
as linhas gamma das URLs externas (faculdadetrader.com.br/gamma/...)
e salva em server/gamma_cache/. Clientes consomem essas linhas via
endpoint /api/gamma/<asset>/<date>.

Antes deste scheduler: o usuario precisava abrir o Oraculo todo dia
pra puxar as linhas. Agora o server cuida sozinho — clientes apenas
baixam via API quando precisam.

Configuracao:
    GAMMA_FETCH_INTERVAL_SEC: intervalo entre fetches (default 1h).
    GAMMA_ASSETS: lista de simbolos a buscar.

Logs:
    Cada fetch loga sucesso/falha. Visivel na aba LOGS do admin UI.
"""
import os
import sys
import time
import threading
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

# Default: 1h. Ajuste se quiser mais agressivo (mas evita sobrecarregar
# o site da FaculdadeTrader).
GAMMA_FETCH_INTERVAL_SEC = 3600

# Simbolos a buscar (1 por ativo, e o suficiente — fetch_gamma_levels
# detecta o asset_type pelo simbolo).
GAMMA_ASSETS = ['XAUUSD', 'NASDAQ']


class GammaScheduler:
    """Thread daemon que faz fetch periodico das gammas."""

    def __init__(self, interval_sec=GAMMA_FETCH_INTERVAL_SEC,
                  assets=None, logger=None):
        self.interval_sec = interval_sec
        self.assets = assets or GAMMA_ASSETS
        self.logger = logger or (lambda msg: print(f"[GAMMA-SCHED] {msg}"))
        self._stop = threading.Event()
        self._thread = None
        self._last_fetch = {}  # {asset: {timestamp, success, n_levels}}

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, daemon=True, name='GammaScheduler')
        self._thread.start()

    def stop(self):
        self._stop.set()

    def get_status(self):
        """Retorna estado atual pra aba GAMMA do admin UI."""
        return {
            'running': self._thread is not None and self._thread.is_alive(),
            'interval_sec': self.interval_sec,
            'assets': list(self.assets),
            'last_fetch': dict(self._last_fetch),
        }

    def fetch_now(self):
        """Forca um fetch imediato (pra botao 'atualizar agora' no admin)."""
        threading.Thread(target=self._fetch_all, daemon=True).start()

    def _run(self):
        # Primeiro fetch ao iniciar (server liga -> ja garante gamma do dia)
        self._fetch_all()
        # Loop
        while not self._stop.is_set():
            # Espera o intervalo (com check de stop pra parada rapida)
            self._stop.wait(self.interval_sec)
            if self._stop.is_set():
                break
            self._fetch_all()

    def _fetch_all(self):
        try:
            # Import aqui pra evitar circular import + sempre pegar versao
            # mais recente do delta_ideal
            from delta_ideal import fetch_gamma_levels, save_gamma_cache
        except Exception as e:
            self.logger(f"erro importando delta_ideal: {e}")
            return

        for asset in self.assets:
            try:
                ext_time, levels = fetch_gamma_levels(asset)
                if levels:
                    # save_gamma_cache salva em delta_ideal.GAMMA_CACHE_DIR,
                    # que aponta pra `<METACLUSTER SETUP>/gamma_cache/`.
                    # Servidor le de `server/gamma_cache/` — entao copiamos.
                    self._copy_to_server_cache(asset, ext_time, levels)
                    self._last_fetch[asset] = {
                        'ts': int(time.time()),
                        'success': True,
                        'n_levels': len(levels),
                        'extraction_time': ext_time,
                    }
                    self.logger(
                        f"{asset}: {len(levels)} niveis ({ext_time})")
                else:
                    self._last_fetch[asset] = {
                        'ts': int(time.time()),
                        'success': False,
                        'n_levels': 0,
                    }
                    self.logger(f"{asset}: sem niveis (URL falhou ou vazia)")
            except Exception as e:
                self._last_fetch[asset] = {
                    'ts': int(time.time()),
                    'success': False,
                    'error': str(e),
                }
                self.logger(f"{asset}: erro fetch — {e}")

    def _copy_to_server_cache(self, asset, ext_time, levels):
        """Salva o JSON na pasta server/gamma_cache/ (que e a fonte servida
        pelo endpoint /api/gamma/<asset>/<date>).

        Formato identico ao usado pelo cliente (compatibilidade).
        """
        import json
        from datetime import datetime
        server_cache = HERE / 'gamma_cache'
        server_cache.mkdir(parents=True, exist_ok=True)
        dt = datetime.now().date().isoformat()
        fname = f"{asset}_{dt}.json"
        fpath = server_cache / fname
        data = {
            'asset': asset,
            'date': dt,
            'extraction_time': ext_time,
            'levels': levels,
        }
        try:
            with open(fpath, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            self.logger(f"erro salvando {fname}: {e}")


# Singleton (uma instancia por server)
_scheduler = None


def get_scheduler(logger=None):
    global _scheduler
    if _scheduler is None:
        _scheduler = GammaScheduler(logger=logger)
    return _scheduler


if __name__ == '__main__':
    # Standalone test: fetch uma vez e mostra resultado
    sched = GammaScheduler(logger=print)
    sched._fetch_all()
    import json
    print(json.dumps(sched.get_status(), indent=2))
