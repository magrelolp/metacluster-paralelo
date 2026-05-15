"""License client — STRICT MODE (anti-pirata).

Filosofia:
    - Token assinado tem TTL CURTO (1h por padrao, server-side).
    - Cliente PRECISA de contato com server periodicamente pra renovar.
    - Se internet cair, ha grace de poucos minutos durante uso.
    - Pirata copiando token nao roda offline alem do TTL curto.

Fluxo:
    1. Boot: cliente le cache local (XOR-ed com hardware_hash)
    2. Cache existe? Verifica assinatura/hardware/expiracao do token
    3. Se token NAO expirou ainda: tenta heartbeat pra refrescar
    4. Se server retorna OK: VALID + token novo
    5. Se server inalcancavel:
       - Token ainda valido + cache age < grace_minutes: GRACE_PERIOD
       - Token expirado OU cache age > grace_minutes: BLOCKED
    6. Boot sem cache = NOT_ACTIVATED (precisa license key)

Diferenca pro modo antigo:
    - grace_minutes (default 30) ao inves de grace_days (7)
    - Token expira em 1h ao inves de 365 dias
    - Server obrigatorio pelo menos 1x na primeira execucao do dia
    - Heartbeat refresca a cada 5 min (token nunca chega perto de expirar)

Token cache: %APPDATA%\\MetaCluster\\license.token (XOR com hardware_hash).
"""
import os
import json
import time
import threading
from pathlib import Path
from enum import Enum

try:
    import requests
except ImportError:
    requests = None

from .fingerprint import get_hardware_fingerprint, get_hardware_components
from .crypto import (verify_token, TokenInvalid, TokenExpired,
                     HardwareMismatch)


class LicenseStatus(Enum):
    VALID = 'valid'                  # tudo ok, pode operar
    GRACE_PERIOD = 'grace_period'    # server offline, dentro da janela curta
    EXPIRED = 'expired'              # token venceu (TTL curto OU licenca real)
    HARDWARE_MISMATCH = 'hw_mismatch'  # fingerprint nao bate
    INVALID = 'invalid'              # signature errada / token corrompido
    NOT_ACTIVATED = 'not_activated'  # nunca ativou nesse PC
    BLOCKED = 'blocked'              # server retornou 403 (banido/revogado)


def _get_token_cache_path():
    """Path do token offline. Em %APPDATA%\\MetaCluster\\.

    Migracao automatica do path legado %APPDATA%\\Oraculo\\license.token
    (versoes antigas) — copia uma vez e nao mexe mais.
    """
    appdata = os.environ.get('APPDATA', '')
    if not appdata:
        appdata = str(Path.home())
    base = Path(appdata) / 'MetaCluster'
    base.mkdir(parents=True, exist_ok=True)
    new_path = base / 'license.token'

    # Migracao do nome antigo (Oraculo) -> novo (MetaCluster)
    legacy = Path(appdata) / 'Oraculo' / 'license.token'
    if legacy.exists() and not new_path.exists():
        try:
            new_path.write_bytes(legacy.read_bytes())
        except Exception:
            pass
    return new_path


def _peek_expired_token(token_str):
    """Extrai payload de um token expirado SEM validar assinatura/expiry.
    Retorna dict (user_id, hardware_hash, etc) ou None.

    Usado quando precisa fazer heartbeat com user_id mas token TTL passou
    (e nao da pra usar verify_token que rejeita expirados). Apenas le os
    campos — nao confia no conteudo (server vai validar de novo).
    """
    if not token_str:
        return None
    import json as _json
    try:
        data = _json.loads(token_str)
        if isinstance(data, dict):
            data.pop('signature', None)
            return data
    except Exception:
        pass
    return None


def _xor_bytes(data, key):
    """XOR simples — proteção minima contra copia direta de token entre
    PCs (cracker precisa saber a key, que vem do hardware)."""
    key = key.encode() if isinstance(key, str) else key
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


class LicenseClient:
    """Client de licenca STRICT MODE.

    Args:
        server_url: URL do license server
        public_key_path: chave publica RSA pra validar tokens
        grace_minutes: minutos sem server permitidos durante uso (default 30)
        logger: callable(msg, tag) opcional

    Uso tipico:
        client = LicenseClient('https://license.example.com',
                               'public_key.pem', grace_minutes=30)
        status, token = client.check()
        if status not in (LicenseStatus.VALID, LicenseStatus.GRACE_PERIOD):
            # bloqueia
            ...
        client.start_heartbeat()  # roda em thread, ping a cada 5 min
    """

    # Heartbeat a cada 30s — equilibrio entre responsividade (detecta
    # revogacao em ~30s) e load no server (~2 req/min/cliente).
    # Server-side TTL = 5min (10 heartbeats de margem antes de expirar).
    HEARTBEAT_INTERVAL_SEC = 30

    def __init__(self, server_url, public_key_path,
                  grace_minutes=5, logger=None):
        self.server_url = server_url.rstrip('/')
        self.public_key_path = public_key_path
        self.grace_minutes = grace_minutes
        self.logger = logger or (lambda msg, tag='info': None)

        self._hardware_hash = get_hardware_fingerprint()
        self._token_cache_path = _get_token_cache_path()
        self._heartbeat_thread = None
        self._heartbeat_stop = threading.Event()
        self._on_status_change = None
        self._last_status = None
        self._last_token = None  # cache do payload mais recente (dict)
        self._last_server_ok_ts = 0  # ts do ultimo heartbeat sucedido

    @property
    def hardware_hash(self):
        return self._hardware_hash

    @property
    def hardware_components(self):
        return get_hardware_components()

    @property
    def last_token(self):
        """Ultimo payload de token validado. Tem username, license_type, etc."""
        return self._last_token

    @property
    def last_status(self):
        """Ultimo LicenseStatus observado pelo heartbeat (ou None)."""
        return self._last_status

    # ===== Token cache (offline) =====

    def _load_cached_token(self):
        try:
            if not self._token_cache_path.exists():
                return None
            encrypted = self._token_cache_path.read_bytes()
            decrypted = _xor_bytes(encrypted, self._hardware_hash[:32])
            return decrypted.decode('utf-8')
        except Exception:
            return None

    def _save_cached_token(self, token_str):
        try:
            data = token_str.encode('utf-8')
            encrypted = _xor_bytes(data, self._hardware_hash[:32])
            self._token_cache_path.write_bytes(encrypted)
        except Exception as e:
            self.logger(f"[LIC] erro salvando cache: {e}", 'warn')

    def _get_cache_age_seconds(self):
        try:
            if not self._token_cache_path.exists():
                return float('inf')
            mtime = self._token_cache_path.stat().st_mtime
            return time.time() - mtime
        except Exception:
            return float('inf')

    # ===== Activation =====

    def activate(self, license_key):
        """Ativa licenca: envia license_key + hardware pro server, recebe
        token assinado, salva em cache."""
        if requests is None:
            return False, "requests nao instalado (pip install requests)"
        try:
            resp = requests.post(
                f"{self.server_url}/api/activate",
                json={
                    'license_key': license_key,
                    'hardware_hash': self._hardware_hash,
                    'components': self.hardware_components,
                },
                timeout=5)
            if resp.status_code == 200:
                token_str = resp.json().get('token')
                if token_str:
                    self._save_cached_token(token_str)
                    # Ja valida + popula _last_token
                    try:
                        self._last_token = verify_token(
                            token_str, self._hardware_hash,
                            self.public_key_path)
                        self._last_server_ok_ts = time.time()
                    except Exception as e:
                        self.logger(f"[LIC] token recebido invalido: {e}",
                                     'warn')
                    return True, "Licenca ativada com sucesso"
                return False, "Server nao retornou token"
            elif resp.status_code == 403:
                return False, f"Licenca rejeitada: {resp.text[:200]}"
            else:
                return False, f"Erro server (HTTP {resp.status_code}): {resp.text[:200]}"
        except Exception as e:
            return False, f"Erro de conexao: {e}"

    def pull_user_settings(self):
        """Puxa visual_settings + strategies do server (cloud sync).

        Chamado tipicamente apos uma ativacao bem sucedida (cliente
        recem-instalado em PC novo). Server ja recebe push via
        telemetria, este endpoint complementa pro fluxo de PULL.

        Retorna dict {'visual_settings': ..., 'strategies': ...,
        'updated_at': ts} ou None se falhou / vazio.
        """
        if requests is None:
            return None
        try:
            user_id = self.get_user_id() or ''
            if not user_id:
                self.logger("[LIC] sem user_id — skip pull settings",
                             'info')
                return None
            resp = requests.get(
                f"{self.server_url}/api/sync/user_settings",
                headers={
                    'X-HW-Hash': self._hardware_hash,
                    'X-User-Id': user_id,
                },
                timeout=10)
            if resp.status_code != 200:
                self.logger(
                    f"[LIC] pull settings HTTP {resp.status_code}",
                    'warn')
                return None
            return resp.json()
        except Exception as e:
            self.logger(f"[LIC] pull settings exception: {e}", 'warn')
            return None

    def push_settings_events(self, events, source='visual_settings'):
        """Envia lista de diffs de settings pro server.

        events: lista de dicts {field, old, new, ts (opcional)}.
        source: 'visual_settings' (default) ou 'strategies'.

        Usado em Engine_master.py apos _save_settings detectar mudanca
        — push instantaneo do diff (vs esperar telemetria de 30s).
        Roda em fire-and-forget num thread pra nao bloquear UI.
        Retorna True se HTTP 200 (resposta sera ignorada por caller)."""
        if requests is None:
            return False
        if not events:
            return True  # nada a enviar — considera sucesso
        try:
            user_id = self.get_user_id() or ''
            if not user_id:
                return False
            resp = requests.post(
                f"{self.server_url}/api/settings_event",
                headers={
                    'X-HW-Hash': self._hardware_hash,
                    'X-User-Id': user_id,
                    'Content-Type': 'application/json',
                },
                json={'events': events, 'source': source},
                timeout=5)
            return resp.status_code == 200
        except Exception:
            return False

    # ===== Check =====

    def check(self, strict=False):
        """Verifica licenca — STRICT MODE.

        Retorna (status, token_dict_or_None).

        Args:
            strict: se True, exige contato com server. Sem server →
                BLOCKED (nao usa cache de grace). Usar no STARTUP da
                aplicacao pra evitar abrir sistema com server offline.
                Heartbeat usa strict=False (grace permite micro-quedas).

        Logica:
            1. Sem cache -> NOT_ACTIVATED
            2. Cache invalido (sig/hw/expirou) -> retorna o erro
            3. Cache valido + server responde 200 -> VALID + atualiza cache
            4. Cache valido + server responde 403 -> BLOCKED
            5. Cache valido + server inalcancavel:
               - strict=True: BLOCKED imediato (sem grace)
               - strict=False, age < grace_minutes: GRACE_PERIOD
               - strict=False, age >= grace_minutes: EXPIRED
        """
        cached = self._load_cached_token()
        if not cached:
            return LicenseStatus.NOT_ACTIVATED, None

        # Valida cache (assinatura, hardware, expiry)
        try:
            token = verify_token(
                cached, self._hardware_hash, self.public_key_path)
            self._last_token = token
        except HardwareMismatch as e:
            self.logger(f"[LIC] hardware mismatch: {e}", 'warn')
            return LicenseStatus.HARDWARE_MISMATCH, None
        except TokenExpired as e:
            # Token TTL expirou (normal: TTL curto). Tenta renovar via
            # heartbeat antes de retornar EXPIRED definitivo.
            # IMPORTANTE: extrai user_id do token expirado (mesmo invalido
            # ainda tem o payload visivel) pra mandar no heartbeat. Sem
            # isso, server nao acha a licenca e retorna 403.
            self.logger(f"[LIC] token TTL expirou, tentando renovar: {e}",
                         'info')
            expired_token = _peek_expired_token(cached)
            new_status, new_token = self._try_heartbeat_refresh(
                token=expired_token)
            if new_status == LicenseStatus.VALID:
                return new_status, new_token
            # Server nao deu refresh: BLOQUEIA (TTL passou + sem renovacao)
            return LicenseStatus.EXPIRED, None
        except TokenInvalid as e:
            self.logger(f"[LIC] token invalido: {e}", 'warn')
            return LicenseStatus.INVALID, None

        # Cache valido. Tenta heartbeat pra:
        # - Renovar token (TTL curto)
        # - Detectar revogacao
        # - Atualizar last_server_ok_ts
        new_status, new_token = self._try_heartbeat_refresh(token=token)
        if new_status is not None:
            return new_status, new_token

        # Server inalcancavel — aplica grace baseado em age do cache
        # MODO STRICT (startup): nao permite grace. Sistema nao abre se
        # server offline na primeira execucao do dia. Anti-pirata + garante
        # que admin pode bloquear/desbloquear acesso a qualquer momento.
        if strict:
            self.logger(
                "[LIC] startup STRICT — server inalcancavel, BLOQUEANDO",
                'warn')
            return LicenseStatus.BLOCKED, None

        cache_age_sec = self._get_cache_age_seconds()
        cache_age_min = cache_age_sec / 60.0
        if cache_age_min <= self.grace_minutes:
            self.logger(
                f"[LIC] server offline, grace {cache_age_min:.1f}min "
                f"<= {self.grace_minutes}min", 'info')
            return LicenseStatus.GRACE_PERIOD, token
        else:
            self.logger(
                f"[LIC] grace excedido ({cache_age_min:.1f}min > "
                f"{self.grace_minutes}min) — bloqueando", 'warn')
            return LicenseStatus.EXPIRED, None

    def _try_heartbeat_refresh(self, token):
        """Pinga server pra renovar token. Retorna:
            (LicenseStatus.VALID, novo_token_dict)  — server respondeu OK
            (LicenseStatus.BLOCKED, None)            — server retornou 403
            (None, None)                             — server inalcancavel

        Se VALID: salva o novo token no cache.
        """
        if requests is None:
            return None, None
        user_id_hint = (token.get('user_id') if token
                        else (self._last_token.get('user_id')
                              if self._last_token else None))
        try:
            resp = requests.post(
                f"{self.server_url}/api/heartbeat",
                json={
                    'hardware_hash': self._hardware_hash,
                    'token_user_id': user_id_hint,
                }, timeout=3)
            if resp.status_code == 200:
                self._last_server_ok_ts = time.time()
                # Server SEMPRE retorna refreshed_token em STRICT mode
                body = resp.json()
                new_token_str = body.get('refreshed_token')
                if new_token_str:
                    self._save_cached_token(new_token_str)
                    try:
                        validated = verify_token(
                            new_token_str, self._hardware_hash,
                            self.public_key_path)
                        self._last_token = validated
                        return LicenseStatus.VALID, validated
                    except Exception as e:
                        self.logger(
                            f"[LIC] token refresh invalido: {e}", 'warn')
                # Sem refreshed_token mas 200 = ainda valido
                return LicenseStatus.VALID, token or self._last_token
            elif resp.status_code == 403:
                self.logger("[LIC] licenca REVOGADA pelo server", 'warn')
                # NAO apaga cache aqui (regressao anterior fazia isso —
                # se admin desbloqueia depois, user precisava digitar
                # license key de novo). Cache fica, BLOCKED retorna.
                # Server e source of truth: proxima check checa de novo.
                return LicenseStatus.BLOCKED, None
            # Outros codigos: trata como server inalcancavel
            return None, None
        except Exception:
            return None, None

    # ===== Helpers de display (pra UI) =====

    def get_username(self):
        """Nome cadastrado da licenca (mostrado na UI)."""
        if not self._last_token:
            return ''
        return self._last_token.get('username', '') or ''

    def get_license_type(self):
        """'TRIAL' ou 'FULL'."""
        if not self._last_token:
            return 'UNKNOWN'
        return self._last_token.get('license_type', 'FULL') or 'FULL'

    def get_license_expires_at(self):
        """Timestamp Unix de quando a LICENCA real expira (nao o token TTL).
        FULL retorna timestamp ano 2099. TRIAL retorna a data real."""
        if not self._last_token:
            return 0
        return int(self._last_token.get('license_expires_at', 0))

    def get_days_remaining(self):
        """Dias ate licenca expirar. Retorna None pra FULL (eterna)."""
        if self.get_license_type() == 'FULL':
            return None
        exp = self.get_license_expires_at()
        if not exp:
            return 0
        remaining_sec = exp - time.time()
        return max(0, int(remaining_sec / 86400))

    def get_user_id(self):
        if not self._last_token:
            return ''
        return self._last_token.get('user_id', '') or ''

    # ===== Heartbeat (background thread) =====

    def start_heartbeat(self, on_status_change=None):
        """Inicia thread de heartbeat. Callback chamado quando status muda
        (ex: VALID -> BLOCKED). Usado pelo wrapper pra desconectar usuario."""
        if self._heartbeat_thread is not None:
            return
        self._on_status_change = on_status_change
        self._heartbeat_stop.clear()
        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop, daemon=True)
        self._heartbeat_thread.start()

    def stop_heartbeat(self):
        self._heartbeat_stop.set()

    def _heartbeat_loop(self):
        while not self._heartbeat_stop.is_set():
            try:
                status, _ = self.check()
                if status != self._last_status:
                    if self._on_status_change:
                        try:
                            self._on_status_change(status)
                        except Exception as e:
                            self.logger(f"[LIC] callback erro: {e}", 'warn')
                self._last_status = status
            except Exception as e:
                self.logger(f"[LIC] heartbeat erro: {e}", 'warn')
            self._heartbeat_stop.wait(self.HEARTBEAT_INTERVAL_SEC)


if __name__ == '__main__':
    import sys
    print(f"Hardware fingerprint: {get_hardware_fingerprint()}")
    if len(sys.argv) > 2:
        server = sys.argv[1]
        pubkey = sys.argv[2]
        client = LicenseClient(server, pubkey, logger=print)
        status, token = client.check()
        print(f"Status: {status}")
        print(f"Token: {token}")
        print(f"Username: {client.get_username()}")
        print(f"Type: {client.get_license_type()}")
        print(f"Days remaining: {client.get_days_remaining()}")
    else:
        print("Para testar contra server: "
              "python client.py <server_url> <public_key.pem>")
