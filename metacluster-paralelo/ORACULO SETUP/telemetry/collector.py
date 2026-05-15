"""Coleta snapshot do estado do Oraculo pra enviar ao server.

Tudo vem do `vt` (VisualTerminal instance). Funcao pura — recebe vt,
retorna dict serializavel. Sem efeitos colaterais.

Campos coletados (referenciados em METACLUSTER SETUP/README.md):
    - identidade: hardware_hash, user_id, version
    - sessao: started_at, mode (real/sim/replay), symbol, ativo_atual
    - mercado: bid, ask, spread, last_tick_time
    - configs: price_step, delta_criterion, plotagem (bid+ask vs bid,ask)
    - posicoes: ordens reais abertas (ticket, dir, lot, entry, sl, tp, profit)
    - virtual: ordens virtuais OPEN
    - estatisticas: open/win/loss totais, winrate, total profit, lots traded
    - account: saldo, equity, profit floating, conta MT5
    - logs: ultimos N entries do log de trades (replay e real separados)
    - heartbeat: timestamp do snapshot
"""
import time
import platform


def _safe_get(obj, attr, default=None):
    """getattr seguro pra qualquer obj."""
    try:
        v = getattr(obj, attr, default)
        return v
    except Exception:
        return default


def _serialize_pos(p):
    """Converte position dict do MT5 cache pra dict serializavel."""
    if not isinstance(p, dict):
        return None
    return {
        'ticket': p.get('ticket'),
        'magic': p.get('magic'),
        'type': p.get('type'),  # 0=BUY, 1=SELL
        'volume': p.get('volume'),
        'price_open': p.get('price_open'),
        'sl': p.get('sl'),
        'tp': p.get('tp'),
        'profit': p.get('profit'),
        'swap': p.get('swap'),
    }


def _serialize_virtual(o):
    """Converte virtual order dict pra serializavel (sem campos pesados)."""
    if not isinstance(o, dict):
        return None
    return {
        'log_id': o.get('log_id'),
        'real_ticket': o.get('real_ticket'),
        'strategy': o.get('strategy'),
        'direction': o.get('direction'),
        'entry': o.get('entry'),
        'tp': o.get('tp'),
        'sl': o.get('sl'),
        'lot': o.get('lot'),
        'status': o.get('status'),
        'opened_idx': o.get('opened_idx'),
        'closed_idx': o.get('closed_idx'),
        'closed_price': o.get('closed_price'),
    }


def _detect_mode(vt):
    """Retorna 'replay', 'real' ou 'sim'."""
    if _safe_get(vt, '_replay_mode', False):
        return 'replay'
    if _safe_get(vt, '_sim_real_mode', False):
        return 'real'
    return 'sim'


def _collect_account_info(vt):
    """Tenta pegar info da conta MT5. None se nao disponivel."""
    try:
        import MetaTrader5 as mt5
        acc = mt5.account_info()
        if acc is None:
            return None
        return {
            'login': acc.login,
            'name': acc.name,
            'server': acc.server,
            'currency': acc.currency,
            'leverage': acc.leverage,
            'balance': acc.balance,
            'equity': acc.equity,
            'margin': acc.margin,
            'margin_free': acc.margin_free,
            'profit': acc.profit,  # floating
        }
    except Exception:
        return None


def collect_snapshot(vt, version='unknown', user_id=None,
                      hardware_hash=None, log_tail_n=20):
    """Coleta snapshot completo do estado atual.

    Args:
        vt: VisualTerminal instance
        version: versao do MetaCluster
        user_id: id do usuario (do token de licenca)
        hardware_hash: fingerprint
        log_tail_n: quantos entries finais do log incluir

    Returns:
        dict serializavel pra enviar como JSON.
    """
    now = int(time.time())
    mode = _detect_mode(vt)

    # Posicoes reais (se modo real e cache populated)
    real_positions = []
    try:
        for p in (_safe_get(vt, '_real_positions_cache', []) or []):
            sp = _serialize_pos(p)
            if sp:
                real_positions.append(sp)
    except Exception:
        pass

    # Ordens virtuais OPEN (sim ou replay-tick-a-tick)
    virtual_open = []
    try:
        for o in (_safe_get(vt, '_virtual_orders', []) or []):
            if isinstance(o, dict) and o.get('status') == 'OPEN':
                so = _serialize_virtual(o)
                if so:
                    virtual_open.append(so)
    except Exception:
        pass

    # Stats agregados
    stats = _safe_get(vt, '_sim_stats', {}) or {}

    # Engine info
    engine = _safe_get(vt, 'engine', None)
    engine_info = {}
    if engine is not None:
        engine_info = {
            'price_step': _safe_get(engine, 'price_step'),
            'criterion': _safe_get(engine, 'criterion'),
        }

    # Config visual
    plot_mode = _safe_get(vt, '_modo_exibicao', None)  # bid+ask vs bid,ask
    auto_adjust = _safe_get(vt, '_auto_adjust', False)
    speed_protect = _safe_get(vt, '_speed_protect', False)

    # Logs — enviamos 3 separados (REAL, SIM, REPLAY). Cada um em
    # arquivo proprio depois do split:
    #   entry_log.jsonl   -> REAL
    #   sim_log.jsonl     -> SIM/VIRTUAL
    #   replay_log.jsonl  -> REPLAY
    # Server categoriza via campo log_source na tabela trades.
    from pathlib import Path
    import json as _json

    log_tail = []  # legacy (so usado se nao houver _entry_log_path)
    log_entries_real = []    # entry_log.jsonl (REAL apenas)
    log_entries_sim = []     # sim_log.jsonl (SIM/VIRTUAL)
    log_entries_replay = []  # replay_log.jsonl

    def _parse_log_file(path, n_lines):
        """Le arquivo .jsonl, retorna lista de dicts (max n_lines)."""
        out = []
        try:
            if not path:
                return out
            p = Path(path)
            if not p.exists():
                return out
            lines = p.read_text(encoding='utf-8').strip().split('\n')
            tail = lines[-n_lines:] if n_lines > 0 else lines
            for line in tail:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(_json.loads(line))
                except Exception:
                    pass
        except Exception:
            pass
        return out

    def _filter_changed_trades(entries):
        """Otimizacao banda: envia so trades cujo CONTEUDO mudou desde
        ultimo heartbeat. Usa hash do dict no _trades_sent_hashes do vt.

        Sem isso, cada heartbeat reenviaria os mesmos 20 trades de ~30KB =
        540KB/user/30s. Com filtro: ~5KB/user/30s em media. Pra 200 users:
        100KB total/30s = 200KB/min — viavel.
        """
        cache = getattr(vt, '_trades_sent_hashes', None)
        if cache is None:
            cache = {}
            try:
                vt._trades_sent_hashes = cache
            except Exception:
                pass
        changed = []
        for e in entries:
            tid = e.get('id')
            if not tid:
                continue
            try:
                h = hash(_json.dumps(e, sort_keys=True))
            except Exception:
                h = id(e)
            if cache.get(tid) != h:
                changed.append(e)
                cache[tid] = h
        return changed

    try:
        # Path do log REAL (entry_log.jsonl)
        real_path = _safe_get(vt, '_entry_log_path', None)
        all_real = _parse_log_file(real_path, log_tail_n)
        # Path do log SIM (sim_log.jsonl, novo apos split)
        sim_path = _safe_get(vt, '_sim_log_path', None)
        all_sim = _parse_log_file(sim_path, log_tail_n)
        # Path do log REPLAY (fixo, separado)
        replay_path = _safe_get(vt, '_replay_log_path', None)
        all_replay = _parse_log_file(replay_path, log_tail_n)
        # Filtra so trades MODIFICADOS desde ultimo heartbeat (anti-spam)
        log_entries_real = _filter_changed_trades(all_real)
        log_entries_sim = _filter_changed_trades(all_sim)
        log_entries_replay = _filter_changed_trades(all_replay)
        # Tail legacy: o log "ativo" no momento (pode ser real ou replay)
        active_path = _safe_get(vt, '_active_log_path', None)
        if active_path:
            try:
                p = Path(active_path)
                if p.exists():
                    log_tail = (p.read_text(encoding='utf-8').strip()
                                .split('\n'))[-log_tail_n:]
            except Exception:
                pass
    except Exception:
        pass

    # NOTA HISTORICA: ate v1.0.x enviavamos clusters_snapshot (~25MB
    # JSON serializado a cada 30s) pro server saber o chart inteiro do
    # user e renderizar admin-view. Era LENTO — GIL do Python travava
    # main thread por 100-300ms a cada ciclo, podia atrasar ordens.
    #
    # Agora cada entry do log JA traz seu proprio contexto (10 clusters
    # antes do C0 + ate 10 depois quando ordem fecha). Admin-view
    # renderiza direto da entry. Telemetria periodica de clusters virou
    # codigo morto — REMOVIDA pra zerar overhead no main thread.
    clusters_snapshot = None
    symbol_info = None

    # Visual settings + strategies (snapshot da config do user).
    # Enviado periodicamente pro server poder reconstituir UI no inspector
    # / admin-view (admin abre MetaCluster com configs identicas do user).
    visual_settings = None
    strategies = None
    try:
        from pathlib import Path
        import json as _json
        # Tenta achar arquivos ao lado do Engine_master
        here = Path(__file__).parent.parent
        vs_path = here / 'visual_settings.json'
        if vs_path.exists():
            visual_settings = _json.loads(
                vs_path.read_text(encoding='utf-8'))
        st_path = here / 'strategies.json'
        if st_path.exists():
            strategies = _json.loads(st_path.read_text(encoding='utf-8'))
    except Exception:
        pass

    return {
        'ts': now,
        'version': version,
        'user_id': user_id,
        'hardware_hash': hardware_hash,
        'platform': platform.platform(),

        'mode': mode,
        'symbol': _safe_get(vt, '_symbol'),
        'sim_mode_on': bool(_safe_get(vt, '_sim_mode', False)),
        'sim_real_on': bool(_safe_get(vt, '_sim_real_mode', False)),
        'replay_mode': bool(_safe_get(vt, '_replay_mode', False)),

        'last_bid': _safe_get(vt, '_last_tick_bid'),
        'last_ask': _safe_get(vt, '_last_tick_ask'),

        'engine': engine_info,
        'plot_mode': plot_mode,
        'auto_adjust': bool(auto_adjust),
        'speed_protect': bool(speed_protect),

        'account': _collect_account_info(vt),

        'real_positions_count': len(real_positions),
        'real_positions': real_positions,
        'virtual_open_count': len(virtual_open),
        'virtual_open': virtual_open,

        'stats': {
            'open': stats.get('open', 0),
            'wins': stats.get('wins', 0),
            'losses': stats.get('losses', 0),
            'total_profit': stats.get('total_profit', 0),
        },

        'log_tail': log_tail,
        'log_tail_count': len(log_tail),
        # Trades parseados (3 categorias separadas).
        # Server categoriza com log_source=REAL/SIM/REPLAY.
        'log_entries_real': log_entries_real,
        'log_entries_sim': log_entries_sim,
        'log_entries_replay': log_entries_replay,
        # Compat com versoes antigas do server que liam log_entries (REAL apenas)
        'log_entries': log_entries_real,
        # Visual settings completo (zoom, cores, presets, ativo) —
        # usado pelo Inspector pra reconstituir a UI exata do user
        'visual_settings': visual_settings,
        # Strategies do user (read-only no admin-view)
        'strategies': strategies,
        # Clusters do dia (snapshot pro admin-view 100% offline).
        # Admin nao precisa do mesmo MT5/broker pra ver o chart do user.
        'clusters_snapshot': clusters_snapshot,
        'symbol_info': symbol_info,
    }
