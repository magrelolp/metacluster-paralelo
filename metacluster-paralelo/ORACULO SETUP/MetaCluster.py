"""MetaCluster — versao licenciada da engine.

Fluxo de inicializacao:
    1. Verifica updates no GitHub (silencioso — pergunta se ha)
    2. Carrega DLL nativa (core_engine.dll) — bloqueia se faltar
    3. Hardware fingerprinting + validacao de licenca contra server
    4. Se licenca invalida: bloqueia novas ordens, espera abertas
       fecharem (se houver), depois fecha sistema com mensagem
    5. Se valida: importa Engine_master.py (clone do Oraculo.py
       original com StrategyBuilder UI e Delta Ideal feature ja
       removidos no fonte — nao precisa mais de monkey-patch).
    6. Sobe a UI normal
    7. Inicia heartbeat de licenca + telemetry em background
    8. Em caso de revogacao durante uso: callback bloqueia novas
       ordens, espera abertas, fecha sistema

Engine_master.py vive na MESMA pasta — projeto self-contained.

Estrutura de arquivos esperada (ao lado deste script):
    Engine_master.py — engine principal (clone modificado de Oraculo.py)
    super_terminal.py / order_executor.py / cluster_strategy.py / delta_ideal.py
    license/        — modulos de licenca
    telemetry/      — modulos de telemetry
    native/         — core_engine.dll + wrapper
    updater/        — auto-update
    config.json     — config (server URL, repo updater, etc)
    public_key.pem  — chave publica RSA (embedded)
    VERSION.txt     — versao atual
"""
import sys
import os
import json
import time
import threading
from pathlib import Path

# ============================================================
# Bootstrap: paths e config
# ============================================================

HERE = Path(__file__).resolve().parent

# Adiciona METACLUSTER SETUP/ ao path (Engine_master + deps moram aqui)
sys.path.insert(0, str(HERE))

CONFIG_PATH = HERE / 'config.json'
PUBLIC_KEY_PATH = HERE / 'public_key.pem'
VERSION_PATH = HERE / 'VERSION.txt'
BOOT_LOG_PATH = HERE / 'boot.log'


# ============================================================
# ANTI-PIRATA: integridade de arquivos criticos
# ============================================================
# Sem isso: pirata troca public_key.pem pela dele + sobe server fake que
# assina tokens com a chave privada dele. Cliente acha valido.
#
# Com isso: hash SHA256 da public_key.pem real e comparado contra valor
# embutido aqui no codigo. Se trocou a chave, hash muda, sistema bloqueia.
#
# IMPORTANTE: este hash precisa ser regerado a cada vez que voce gerar
# uma nova RSA keypair. O build_release.py atualiza automatico.

# Hash SHA256 da public_key.pem oficial (atualizado por build_release.py).
# None = pula validacao (modo dev). Em prod sempre vem populado.
_EXPECTED_PUBKEY_SHA256 = "6849c2b90583214d1269c818be17f7e3f72d879e7c60feab73a849767a59ef3b"  # sera populado pelo build_release


def _verify_pubkey_integrity():
    """Valida que public_key.pem nao foi adulterada. Falha = sai."""
    if _EXPECTED_PUBKEY_SHA256 is None:
        # Modo dev: hash nao foi embutido. Aceita.
        return
    if not PUBLIC_KEY_PATH.exists():
        print("[ANTI-PIRATA] public_key.pem ausente — abortando.",
              file=sys.stderr)
        sys.exit(1)
    import hashlib
    h = hashlib.sha256()
    try:
        h.update(PUBLIC_KEY_PATH.read_bytes())
        actual = h.hexdigest()
    except Exception as e:
        print(f"[ANTI-PIRATA] erro lendo public_key: {e}", file=sys.stderr)
        sys.exit(1)
    if actual != _EXPECTED_PUBKEY_SHA256:
        print(f"[ANTI-PIRATA] public_key.pem ADULTERADA "
              f"(hash {actual[:16]}.. != esperado "
              f"{_EXPECTED_PUBKEY_SHA256[:16]}..). Reinstale o sistema.",
              file=sys.stderr)
        sys.exit(1)


def _boot_log(msg):
    """Loga boot info pra console + arquivo (debug user nao ve console)."""
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line)
    try:
        with open(BOOT_LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def _load_config():
    """Carrega config.json. Default se nao existe."""
    defaults = {
        'license_server': 'http://localhost:5000',
        'github_repo': 'DevMaverick42/metacluster_release',
        'update_asset_pattern': 'MetaCluster_',
        'check_updates_on_start': True,
        # STRICT MODE: minutos sem server permitidos durante uso (grace).
        # Token TTL no server = 5min, heartbeat cada 10s. Anti-pirata:
        # se server bloqueado, cliente roda no max ~5min offline.
        'grace_minutes': 5,
        'telemetry_interval_sec': 30,
        'allow_dev_mode': False,  # True = pula license check (DEV)
        # Plataforma de trading. 'MT5' (default, MetaTrader 5 via
        # package MetaTrader5) ou 'NT' (NinjaTrader 8 via TCP bridge
        # MetaClusterBridge AddOn).
        'platform': 'MT5',
    }
    if CONFIG_PATH.exists():
        try:
            user_cfg = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
            defaults.update(user_cfg)
        except Exception as e:
            print(f"[BOOT] erro lendo config.json: {e} — usando defaults")
    # Compat com versoes antigas que tinham grace_days
    if 'grace_days' in defaults and 'grace_minutes' not in defaults:
        defaults['grace_minutes'] = int(defaults['grace_days']) * 24 * 60
    return defaults


def _save_config(cfg: dict) -> bool:
    """Persiste config.json com merge sobre o que ja existia em disco.
    Retorna True se gravou, False senao."""
    try:
        existing = {}
        if CONFIG_PATH.exists():
            try:
                existing = json.loads(
                    CONFIG_PATH.read_text(encoding='utf-8'))
            except Exception:
                existing = {}
        existing.update(cfg or {})
        CONFIG_PATH.write_text(
            json.dumps(existing, indent=2, ensure_ascii=False),
            encoding='utf-8')
        return True
    except Exception as e:
        print(f"[BOOT] erro salvando config.json: {e}")
        return False


def _read_version():
    try:
        if VERSION_PATH.exists():
            return _normalize_version_text(
                VERSION_PATH.read_text(encoding='utf-8').strip())
    except Exception:
        pass
    return '0.0.0'


def _normalize_version_text(v):
    """Normaliza versoes legadas como 1.028 para 1.0.28."""
    try:
        raw = str(v).strip().lstrip('\ufeff').lstrip('v')
        parts = raw.split('.')
        if (len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit()
                and len(parts[1]) == 3 and parts[1].startswith('0')):
            return f"{int(parts[0])}.{int(parts[1][0])}.{int(parts[1][1:])}"
        out = []
        for p in parts:
            digits = ''
            for c in p:
                if c.isdigit():
                    digits += c
                else:
                    break
            out.append(int(digits) if digits else 0)
        while len(out) < 3:
            out.append(0)
        return f"{out[0]}.{out[1]}.{out[2]}"
    except Exception:
        return str(v).strip() or '0.0.0'


# ============================================================
# Tk dialog helpers (antes de subir UI principal)
# ============================================================

def _show_message(title, msg, error=False):
    """Popup simples antes da UI principal subir."""
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        if error:
            messagebox.showerror(title, msg)
        else:
            messagebox.showinfo(title, msg)
        root.destroy()
    except Exception:
        print(f"[{title}] {msg}")


def _ask_yes_no(title, msg):
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        ans = messagebox.askyesno(title, msg)
        root.destroy()
        return ans
    except Exception:
        return False


def _ask_update_dark(current_ver, latest_ver, release_notes):
    """Popup dark customizado pra notificar de update disponivel.

    Retorna True se usuario clicar ATUALIZAR, False se DEPOIS / fechar.
    Roda no boot, ANTES da UI principal subir, entao precisa de Tk
    proprio (root local com mainloop curto).
    """
    import tkinter as tk
    try:
        # Cores em sintonia com o app dark
        BG = '#0a0a14'
        HEADER = '#1a1a2e'
        TEXT = '#cccccc'
        ACCENT = '#88ccff'
        VER_ACTIVE = '#44ff88'  # verde pra "nova versao"
        VER_OLD = '#888'

        # Estado retornado via list (mutavel — closure friendly)
        result = [False]

        win = tk.Tk()
        win.withdraw()  # evita flash/posicionamento inicial no canto esquerdo
        win.title("MetaCluster — Atualizacao")
        win.configure(bg=BG)
        win.resizable(False, False)

        # Header com icone + titulo
        header = tk.Frame(win, bg=HEADER, pady=12)
        header.pack(fill='x')
        tk.Label(header, text="↻  Atualizacao Disponivel",
                 font=('Consolas', 13, 'bold'),
                 bg=HEADER, fg=ACCENT).pack(side='left', padx=18)

        # Body
        body = tk.Frame(win, bg=BG, padx=20, pady=14)
        body.pack(fill='both', expand=True)

        # Linha das versoes
        ver_row = tk.Frame(body, bg=BG)
        ver_row.pack(fill='x', pady=(0, 6))
        tk.Label(ver_row, text="Versao instalada:",
                 font=('Consolas', 9), bg=BG, fg='#888').pack(side='left')
        tk.Label(ver_row, text=f"v{current_ver}",
                 font=('Consolas', 11, 'bold'),
                 bg=BG, fg=VER_OLD).pack(side='left', padx=(8, 16))
        tk.Label(ver_row, text="→", font=('Consolas', 12),
                 bg=BG, fg='#666').pack(side='left', padx=(0, 16))
        tk.Label(ver_row, text="Nova versao:",
                 font=('Consolas', 9), bg=BG, fg='#888').pack(side='left')
        tk.Label(ver_row, text=f"v{latest_ver}",
                 font=('Consolas', 12, 'bold'),
                 bg=BG, fg=VER_ACTIVE).pack(side='left', padx=8)

        # Separador
        tk.Frame(body, bg='#2a2a44', height=1).pack(
            fill='x', pady=(10, 8))

        tk.Label(body, text="Notas da release",
                 font=('Consolas', 9, 'bold'),
                 bg=BG, fg=ACCENT).pack(anchor='w', pady=(0, 4))

        # Notas em Text scrollavel
        notes_frame = tk.Frame(body, bg=BG)
        notes_frame.pack(fill='both', expand=True)
        notes_text = tk.Text(notes_frame,
                              bg='#0e0e1c', fg=TEXT,
                              font=('Consolas', 9),
                              relief='flat', wrap='word',
                              padx=8, pady=6,
                              height=10,
                              insertbackground=TEXT,
                              selectbackground='#2a4a8a')
        sb = tk.Scrollbar(notes_frame, orient='vertical',
                          command=notes_text.yview,
                          bg='#1a1a2e', troughcolor=BG,
                          activebackground='#2a4a8a', relief='flat')
        notes_text.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        notes_text.pack(side='left', fill='both', expand=True)
        notes_text.insert('1.0', release_notes or 'sem notas')
        notes_text.configure(state='disabled')

        # Botoes
        btns = tk.Frame(win, bg=BG, pady=14)
        btns.pack(fill='x')

        def _do_update():
            result[0] = True
            try:
                win.destroy()
            except Exception:
                pass

        def _do_later():
            result[0] = False
            try:
                win.destroy()
            except Exception:
                pass

        tk.Button(btns, text="ATUALIZAR AGORA",
                  command=_do_update,
                  bg='#1a4a1a', fg='#88ff88', activebackground='#2a6a2a',
                  activeforeground='#aaffaa', relief='flat',
                  font=('Consolas', 10, 'bold'),
                  padx=22, pady=8, cursor='hand2'
                  ).pack(side='right', padx=(6, 20))
        tk.Button(btns, text="Depois",
                  command=_do_later,
                  bg='#2a2a3a', fg='#aaa', activebackground='#3a3a4a',
                  activeforeground='#ddd', relief='flat',
                  font=('Consolas', 10),
                  padx=18, pady=8, cursor='hand2'
                  ).pack(side='right', padx=4)

        # Atalhos teclado: Enter = atualizar, ESC = depois
        win.bind('<Return>', lambda e: _do_update())
        win.bind('<Escape>', lambda e: _do_later())
        win.protocol('WM_DELETE_WINDOW', _do_later)

        # Centraliza depois de montar todos os widgets. Sem isso, em alguns
        # boots do Tk a janela aparece primeiro no canto esquerdo e so depois
        # recebe a segunda geometria.
        win.update_idletasks()
        dlg_w = max(520, win.winfo_reqwidth())
        dlg_h = max(440, win.winfo_reqheight())
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        x = max(0, (sw - dlg_w) // 2)
        y = max(0, (sh - dlg_h) // 2)
        win.geometry(f"{dlg_w}x{dlg_h}+{x}+{y}")

        # Modal: mostra ja centralizado e traz pra frente.
        win.attributes('-topmost', True)
        win.deiconify()
        win.lift()
        win.focus_force()
        win.after(100, lambda: win.attributes('-topmost', False))

        win.mainloop()
        return bool(result[0])
    except Exception as e:
        print(f"[UPD] dark dialog falhou ({e}) — fallback messagebox")
        # Fallback pro popup nativo
        return _ask_yes_no(
            "Atualizacao disponivel",
            f"Versao atual: {current_ver}\n"
            f"Nova versao: {latest_ver}\n\n"
            f"Notas:\n{(release_notes or 'sem notas')[:400]}\n\n"
            f"Atualizar agora?")


def _prompt_license_key():
    """Popup pedindo license key ao usuario (na 1a ativacao)."""
    try:
        import tkinter as tk
        from tkinter import simpledialog
        root = tk.Tk()
        root.withdraw()
        key = simpledialog.askstring(
            "Ativar Licenca",
            "Cole sua license key:\n(recebida apos a compra)")
        root.destroy()
        return key
    except Exception:
        return None


# ============================================================
# Update check (na boot)
# ============================================================

def _on_copy_order_received(vt, root, payload):
    """Callback do CopyClient: master abriu ordem -> slave executa.

    Roda no thread do socketio. Agenda execucao no main thread via
    root.after(0, ...) pra respeitar Tk thread safety.

    Validacoes ANTES de executar:
    - Symbol IGUAL ao do user local (XAUUSD != XAUUSDm)
    - price_step IGUAL ao da engine local
    - criterion IGUAL ao do engine local
    Se algum falha: emite copy_result(status='skipped', reason='...')
    e nao executa.

    Se executa com sucesso: emite copy_result(status='executed').
    Se falha (saldo, broker etc): emite copy_result(status='failed').
    Se notify_on_error=True no payload, mostra popup local pro user."""
    def _apply():
        try:
            master_uid = payload.get('master_user_id', '')
            symbol = payload.get('symbol', '')
            direction = payload.get('direction', '')
            volume = float(payload.get('volume', 0) or 0)
            entry = float(payload.get('entry', 0) or 0)
            sl = float(payload.get('sl', 0) or 0)
            tp = float(payload.get('tp', 0) or 0)
            m_step = float(payload.get('price_step', 0) or 0)
            m_crit = int(payload.get('criterion', 0) or 0)
            notify_on_error = bool(payload.get('notify_on_error', False))
            # master_log_id: id do log entry da ordem no master. Slave
            # armazena na propria ordem pra conseguir correlacionar
            # eventos futuros (drag de TP/SL, close manual) com a copia.
            master_log_id = str(payload.get('master_log_id', '') or '')
            # master_emit_ts: timestamp do master no momento do emit.
            # Propagado de volta no copy_result pra server calcular
            # latencia end-to-end.
            master_emit_ts = payload.get('master_emit_ts', 0) or 0
            # copy_mode: 'real_only' (default), 'sim_only', 'both'.
            # Vem do pair config no server admin.
            copy_mode = str(payload.get('copy_mode', 'real_only')
                            or 'real_only').lower()

            cc = getattr(vt, '_copy_client', None)

            def _emit_skip(reason):
                if cc is not None:
                    cc.emit_copy_result(master_uid, symbol, direction,
                                          'skipped', reason, volume,
                                          master_emit_ts=master_emit_ts)
                try:
                    vt._log(f"[COPY] SKIP master={master_uid} "
                             f"sym={symbol} {direction}: {reason}",
                             'info')
                except Exception:
                    pass

            # 1. Symbol match exato (XAUUSD != XAUUSDm)
            my_symbol = getattr(vt, '_symbol', '') or ''
            if symbol != my_symbol:
                _emit_skip(
                    f"symbol diferente (master={symbol}, "
                    f"slave={my_symbol})")
                return
            # 2. price_step match
            try:
                my_step = (vt.engine.price_step
                            if getattr(vt, 'engine', None) else 0)
            except Exception:
                my_step = 0
            if abs(float(my_step) - m_step) > 1e-9:
                _emit_skip(
                    f"price_step diferente (master={m_step}, "
                    f"slave={my_step})")
                return
            # 3. criterion match — usa super_terminal direto pra evitar
            # stale binding (auto-ajuste delta muda super_terminal.
            # CLUSTER_CRITERION mas o re-export do Engine_master fica
            # com valor antigo porque ints sao imutaveis).
            try:
                import super_terminal as _st
                my_crit = int(_st.CLUSTER_CRITERION)
            except Exception:
                my_crit = 0
            if int(my_crit) != int(m_crit):
                _emit_skip(
                    f"criterion (delta) diferente (master={m_crit}, "
                    f"slave={my_crit})")
                return
            # 4. Resolve modo efetivo baseado em copy_mode + estado local
            real_active = bool(getattr(vt, '_sim_real_mode', False))
            if copy_mode == 'real_only':
                if not real_active:
                    _emit_skip("modo REAL desligado no slave "
                               "(pair=real_only)")
                    return
                effective_mode = 'REAL'
            elif copy_mode == 'sim_only':
                effective_mode = 'SIM'
            elif copy_mode == 'both':
                effective_mode = 'REAL' if real_active else 'SIM'
            else:
                _emit_skip(f"copy_mode invalido: {copy_mode}")
                return

            # 5. Executor MT5 requerido somente em REAL
            if effective_mode == 'REAL':
                executor = getattr(vt, '_order_executor', None)
                if executor is None:
                    _emit_skip("executor MT5 nao inicializado")
                    return
            # 6. BARREIRAS DE PROTECAO (protecao-ordens.md):
            # Em COPY mode, o slave PRECISA replicar TODAS as ordens do
            # master, inclusive paralelas (master tem ordem aberta E abre
            # outra). Por isso passamos allow_open_orders=True e
            # allow_same_c0=True — slave nao impoe limite de 1-ordem.
            # As barreiras criticas continuam ativas: _rebuilding,
            # cooldown pos-rebuild, _loading (carregando historico).
            try:
                blocked, reason = vt._is_orders_blocked(
                    allow_open_orders=True, allow_same_c0=True)
                if blocked:
                    _emit_skip(f"slave bloqueado: {reason}")
                    return
            except Exception as e:
                _emit_skip(f"erro checando barreiras: {e}")
                return
            # 7. Protecao de velocidade so se aplica em REAL (SIM e sem
            # impacto financeiro). Mesma logica da estrategia automatica.
            if (effective_mode == 'REAL'
                    and getattr(vt, '_speed_protect_paused', False)):
                _emit_skip("slave em prot.vel pausada")
                return
            # 8. Lockdown de licenca (defensivo)
            if getattr(vt, '_license_locked', False):
                _emit_skip("slave em license lockdown")
                return

            # 9. Modo SIM: cria ordem virtual e emite executed.
            # IMPORTANTE: mode_txt='SIM' (nao 'COPY-SIM') pra roteamento
            # correto pelo _log_path_for_mode -> sim_log.jsonl. O strategy
            # 'COPY:<master_uid>' eh sobrescrito apos o _log_append pra
            # garantir que o filtro 'Ver Log COPY (SIM)' encontre o entry.
            if effective_mode == 'SIM':
                try:
                    vorder = vt._bol_create_virtual_order(
                        direction=direction, entry=entry, tp=tp, sl=sl,
                        volume=volume, be_pts=0, tr_pts=0,
                        mode_txt='SIM')
                    log_id = vorder.get('log_id') if vorder else None
                    strat_label = f'COPY:{master_uid}'
                    try:
                        vorder['strategy'] = strat_label
                        if master_log_id:
                            vorder['master_log_id'] = master_log_id
                    except Exception:
                        pass
                    # Sobrescreve strategy no log persistido (sem isso
                    # fica 'BOL:<direction>' do _bol_create_virtual_order).
                    if log_id:
                        try:
                            vt._log_update_by_id(log_id, {
                                'strategy': strat_label,
                            })
                        except Exception:
                            pass
                    if cc is not None:
                        cc.emit_copy_result(master_uid, symbol, direction,
                                              'executed',
                                              'sim virtual', volume,
                                              ticket=log_id,
                                              master_emit_ts=master_emit_ts)
                    vt._log(f"[COPY-SIM] virtual ordem aberta "
                             f"master={master_uid} {direction} {symbol} "
                             f"vol={volume}", 'info')
                except Exception as e:
                    if cc is not None:
                        cc.emit_copy_result(master_uid, symbol, direction,
                                              'failed', str(e)[:200],
                                              volume,
                                              master_emit_ts=master_emit_ts)
                    vt._log(f"[COPY-SIM] FAILED master={master_uid}: {e}",
                             'warn')
                    if notify_on_error:
                        _on_notify_user_received(vt, root, {
                            'title': 'COPY Trading — virtual falhou',
                            'message': f"Master abriu {direction} em "
                                        f"{symbol}. Copia em SIM falhou."
                                        f"\n\nMotivo: {str(e)[:200]}",
                            'kind': 'error',
                        })
                return

            # Executa via boleta-style threaded send. Inclui SL/TP do
            # master. magic 1100 (mesmo do MetaCluster).
            # Usa _bol_create_virtual_order (mesma pattern da boleta REAL):
            # cria virtual tracker + log entry + append em _virtual_orders
            # com awaiting_real_fill=True. Sem isso, o slave nao consegue:
            #   1) achar a ordem em _virtual_orders pra processar drag/modify
            #   2) sincronizar com fill real via _sync_virtual_with_real
            #   3) trackear TP/SL no chart
            strat_label = f'COPY:{master_uid}'
            order_real = None
            try:
                order_real = vt._bol_create_virtual_order(
                    direction=direction, entry=entry, tp=tp, sl=sl,
                    volume=volume, be_pts=0, tr_pts=0,
                    mode_txt='REAL', awaiting_real_fill=True)
                # Completa campos especificos do COPY-REAL no order +
                # log entry. _bol_create_virtual_order ja escreveu o log
                # com strategy='BOL:<dir>' — sobrescrevemos pro filtro
                # 'Ver Log COPY (REAL)' encontrar (strategy.startswith COPY:).
                order_real['symbol'] = symbol
                order_real['volume'] = volume
                order_real['strategy'] = strat_label
                order_real['master_log_id'] = master_log_id
                order_real['copy_meta'] = {
                    'master_uid': master_uid,
                    'symbol': symbol,
                    'direction': direction,
                    'volume': volume,
                    'notify_on_error': notify_on_error,
                    # _on_order_result usa pra propagar ts do master no
                    # copy_result async (server calcula latencia total).
                    'master_emit_ts': master_emit_ts,
                }
                log_id_real = order_real.get('log_id')
                if log_id_real:
                    updates = {'strategy': strat_label}
                    if master_log_id:
                        updates['master_log_id'] = master_log_id
                    try:
                        vt._log_update_by_id(log_id_real, updates)
                    except Exception:
                        pass
            except Exception as _le:
                vt._log(f"[COPY] aviso: nao criou virtual REAL: {_le}",
                         'warn')
                log_id_real = None
            try:
                vt._send_order_threaded(
                    symbol=symbol, direction=direction,
                    volume=volume, entry=entry, tp=tp, sl=sl,
                    magic=1100,
                    strategy_name=strat_label,
                    comment=f'COPY:{master_uid[:20]}',
                    be_pts=0, tr_pts=0,
                    log_id=log_id_real,
                    order_dict=order_real)
                vt._log(f"[COPY] enviado master={master_uid} "
                         f"{direction} {symbol} vol={volume} "
                         f"(aguardando confirmacao broker)", 'info')
            except Exception as e:
                # Exception SINCRONO antes do thread disparar.
                # _on_order_result NAO vai rodar, entao emite aqui.
                if cc is not None:
                    cc.emit_copy_result(master_uid, symbol, direction,
                                          'failed', str(e)[:200], volume,
                                          master_emit_ts=master_emit_ts)
                vt._log(f"[COPY] FAILED (sincrono) master={master_uid}: "
                         f"{e}", 'warn')
                if notify_on_error:
                    _on_notify_user_received(vt, root, {
                        'title': 'COPY Trading — ordem falhou',
                        'message': f"Master abriu {direction} em "
                                    f"{symbol}, mas a copia local "
                                    f"FALHOU.\n\nMotivo: {str(e)[:200]}",
                        'kind': 'error',
                    })
        except Exception as e:
            try:
                vt._log(f"[COPY] erro em _apply: {e}", 'warn')
            except Exception:
                pass
    try:
        root.after(0, _apply)
    except Exception:
        pass


def _on_copy_params_change_received(vt, root, payload, _retry_count=0):
    """Master mudou passo/delta — slave aplica o mesmo via
    _apply_top_step_delta (rebuild silencioso da engine local).

    Validacao: skip se valores invalidos. Skip se slave esta em
    replay (auto-ajuste do master nao deve quebrar replay local).
    Skip se slave ja tem step+delta identicos (no-op).
    Retry: se ja ha rebuild em progresso (_rebuilding=True), agenda
    retry em 1s ate 5 tentativas, depois desiste.
    """
    MAX_RETRIES = 5
    RETRY_DELAY_MS = 1000

    def _apply():
        try:
            price_step = float(payload.get('price_step', 0) or 0)
            criterion = int(payload.get('criterion', 0) or 0)
            if price_step <= 0 or criterion <= 0:
                return
            if getattr(vt, '_replay_mode', False):
                try:
                    vt._log("[COPY-PARAMS] slave em replay, skip", 'info')
                except Exception:
                    pass
                return
            # Anti-reentrancia: se ja ha rebuild rolando (auto-ajuste
            # local OU outro params_change anterior), agenda retry em
            # vez de cascatear. Sem isso, dois rebuilds simultaneos
            # corrompem state da engine.
            if getattr(vt, '_rebuilding', False):
                if _retry_count >= MAX_RETRIES:
                    try:
                        vt._log(
                            f"[COPY-PARAMS] desiste apos {MAX_RETRIES} "
                            f"retries (rebuild persistente)", 'warn')
                    except Exception:
                        pass
                    return
                try:
                    root.after(
                        RETRY_DELAY_MS,
                        lambda: _on_copy_params_change_received(
                            vt, root, payload, _retry_count + 1))
                except Exception:
                    pass
                return
            try:
                cur_step = (vt.engine.price_step
                             if getattr(vt, 'engine', None) else 0)
            except Exception:
                cur_step = 0
            try:
                import super_terminal as _st
                cur_crit = int(_st.CLUSTER_CRITERION)
            except Exception:
                cur_crit = 0
            if (abs(float(cur_step) - price_step) < 1e-9
                    and int(cur_crit) == int(criterion)):
                return  # ja igual
            try:
                vt._top_ps_var.set(f"{price_step:.3f}")
                vt._top_dc_var.set(str(int(criterion)))
            except Exception as _e:
                vt._log(f"[COPY-PARAMS] erro setando vars UI: {_e}",
                         'warn')
                return
            try:
                vt._apply_top_step_delta(silent=True)
                vt._log(f"[COPY-PARAMS] aplicado step={price_step:.3f} "
                         f"delta={criterion} (vindo do master)", 'info')
            except Exception as _e:
                vt._log(f"[COPY-PARAMS] _apply_top_step_delta erro: {_e}",
                         'warn')
        except Exception as e:
            try:
                vt._log(f"[COPY-PARAMS] erro: {e}", 'warn')
            except Exception:
                pass
    try:
        root.after(0, _apply)
    except Exception:
        pass


def _on_copy_modify_order_received(vt, root, payload):
    """Master arrastou TP/SL — slave replica modificacao na ordem local.

    Acha a ordem pelo master_log_id armazenado em vt._virtual_orders.
    Atualiza memoria + log + dispara MT5 SLTP se ordem REAL com
    real_ticket valido. Skip se a ordem nao existe (slave nao copiou
    aquela ordem) ou ja fechou.

    Roda em thread do socketio — agenda apply via root.after(0)."""
    def _apply():
        try:
            master_log_id = str(payload.get('master_log_id', '') or '')
            field = payload.get('field')
            try:
                new_value = float(payload.get('new_value', 0) or 0)
            except (TypeError, ValueError):
                return
            if not master_log_id or field not in ('sl', 'tp'):
                return
            # Procura ordem aberta com esse master_log_id
            target = None
            for o in (getattr(vt, '_virtual_orders', None) or []):
                if (o.get('status') == 'OPEN' and
                        str(o.get('master_log_id', '')) == master_log_id):
                    target = o
                    break
            if target is None:
                try:
                    vt._log(f"[COPY-MOD] ordem master_log_id="
                             f"{master_log_id} nao encontrada (talvez ja "
                             f"fechou ou nao foi copiada)", 'info')
                except Exception:
                    pass
                return
            old_val = target.get(field)
            target[field] = new_value
            log_id = target.get('log_id')
            if log_id:
                try:
                    vt._log_update_by_id(log_id, {field: new_value})
                except Exception:
                    pass
            # Ordem REAL com ticket valido -> dispara modify MT5
            real_ticket = target.get('real_ticket')
            if real_ticket and getattr(vt, '_order_executor', None):
                try:
                    vt._modify_real_order_threaded(
                        real_ticket,
                        sl=target.get('sl'), tp=target.get('tp'),
                        order_dict=target, field=field,
                        old_value=old_val, log_id=log_id)
                except Exception as e:
                    vt._log(f"[COPY-MOD] modify real falhou: {e}", 'warn')
            try:
                vt._schedule_draw()
            except Exception:
                pass
            try:
                vt._log(f"[COPY-MOD] {field.upper()} -> "
                         f"{new_value:.3f} (master_log_id="
                         f"{master_log_id})", 'info')
            except Exception:
                pass
        except Exception as e:
            try:
                vt._log(f"[COPY-MOD] erro: {e}", 'warn')
            except Exception:
                pass
    try:
        root.after(0, _apply)
    except Exception:
        pass


def _on_copy_status_received(vt, root, status):
    """Server push do status COPY pro slave: pairs com o user como slave +
    summary_mode + any_show_badge.

    Atualiza vt._copy_status e dispara refresh da UI do badge (no rodape).

    Roda no thread do socketio. Agenda atualizacao via root.after(0)."""
    def _apply():
        try:
            vt._copy_status = dict(status or {})
            try:
                vt._refresh_copy_badge()
            except Exception:
                pass
        except Exception:
            pass
    try:
        root.after(0, _apply)
    except Exception:
        pass


def _on_notify_user_received(vt, root, msg):
    """Server pediu notificacao via popup local. msg = {title, message, kind}."""
    def _apply():
        try:
            import tkinter as tk
            popup = tk.Toplevel(root)
            popup.title(msg.get('title', 'COPY'))
            popup.configure(bg='#1a1a2e')
            popup.attributes('-topmost', True)
            kind = msg.get('kind', 'info')
            fg = ('#ff6666' if kind == 'error'
                   else '#ffcc66' if kind == 'warn'
                   else '#88ccff')
            tk.Label(popup, text=msg.get('title', ''),
                     font=('Consolas', 12, 'bold'),
                     bg='#1a1a2e', fg=fg).pack(padx=18, pady=(14, 6))
            tk.Label(popup, text=msg.get('message', ''),
                     font=('Consolas', 9),
                     bg='#1a1a2e', fg='#cccccc',
                     justify='left', wraplength=380
                     ).pack(padx=18, pady=4)
            tk.Button(popup, text="OK", command=popup.destroy,
                      bg='#333', fg='#fff', relief='flat',
                      font=('Consolas', 9), padx=20
                      ).pack(pady=(8, 14))
        except Exception:
            pass
    try:
        root.after(0, _apply)
    except Exception:
        pass


def _check_updates_blocking(cfg, version):
    """Checa update na startup. Se ha, pergunta se aplica."""
    try:
        from updater import check_for_updates, apply_update
        info = check_for_updates(
            cfg['github_repo'],
            asset_pattern=cfg['update_asset_pattern'],
            public_key_path=str(PUBLIC_KEY_PATH) if PUBLIC_KEY_PATH.exists()
                else None,
            logger=lambda m, t='info': print(f"[UPD] {m}"))
        if not info.available:
            return  # ja na ultima versao
        # Popup dark customizado (substitui o messagebox nativo do tk).
        if _ask_update_dark(info.current, info.latest, info.release_notes):
            ok, m = apply_update(
                info, cfg['github_repo'],
                asset_pattern=cfg['update_asset_pattern'],
                public_key_path=str(PUBLIC_KEY_PATH) if PUBLIC_KEY_PATH.exists()
                    else None,
                logger=lambda m, t='info': print(f"[UPD] {m}"))
            if ok:
                _show_message("Update", m + "\n\nFeche e abra o sistema novamente.")
                sys.exit(0)
            else:
                _show_message("Update FALHOU", m, error=True)
    except Exception as e:
        print(f"[UPD] erro check updates: {e}")


# ============================================================
# Validacao de DLL nativa
# ============================================================

def _check_native_dll(cfg):
    """Verifica se core_engine.dll carrega. Sem ela, bloqueia em RELEASE
    (a menos que allow_dev_mode=True)."""
    try:
        from native.core_wrapper import is_loaded, build_id, load_error
        if is_loaded():
            print(f"[BOOT] DLL OK: {build_id()}")
            return True
        if cfg.get('allow_dev_mode', False):
            print(f"[BOOT] DLL faltando ({load_error()}) — DEV MODE permite")
            return True
        _show_message(
            "Erro Critico",
            f"Modulo nativo nao carregou:\n{load_error()}\n\n"
            "Reinstale ou contate suporte.",
            error=True)
        return False
    except Exception as e:
        if cfg.get('allow_dev_mode', False):
            print(f"[BOOT] DLL erro ({e}) — DEV MODE permite")
            return True
        _show_message(
            "Erro Critico",
            f"Modulo nativo erro: {e}",
            error=True)
        return False


# ============================================================
# Validacao de licenca
# ============================================================

def _restore_cloud_settings(client):
    """Apos ativacao, puxa visual_settings + strategies do server e
    salva localmente (caso user esteja reativando em PC novo / apos
    desinstalar+reinstalar). Operacao opcional, falha grace.

    Server side: armazena via /api/telemetry e expoe pull via
    /api/sync/user_settings (autenticado por hw_hash + user_id).
    """
    try:
        pulled = client.pull_user_settings()
    except Exception as e:
        _boot_log(f"[SYNC] pull falhou: {e}")
        return
    if not pulled:
        _boot_log("[SYNC] server sem configs salvas (instalacao nova)")
        return
    vs = pulled.get('visual_settings')
    strats = pulled.get('strategies')
    updated_at = pulled.get('updated_at', 0)
    restored = []
    try:
        if vs:
            vs_path = HERE / 'visual_settings.json'
            with open(vs_path, 'w', encoding='utf-8') as f:
                json.dump(vs, f, indent=2, ensure_ascii=False)
            restored.append('visual_settings.json')
    except Exception as e:
        _boot_log(f"[SYNC] erro salvando visual_settings: {e}")
    try:
        if strats:
            sp = HERE / 'strategies.json'
            with open(sp, 'w', encoding='utf-8') as f:
                json.dump(strats, f, indent=2, ensure_ascii=False)
            restored.append('strategies.json')
    except Exception as e:
        _boot_log(f"[SYNC] erro salvando strategies: {e}")
    if restored:
        from datetime import datetime
        ts_str = (datetime.fromtimestamp(updated_at).strftime(
            '%Y-%m-%d %H:%M') if updated_at else '?')
        _boot_log(f"[SYNC] restaurado do server (last update {ts_str}): "
                  f"{', '.join(restored)}")
        try:
            _show_message(
                "Configuracoes restauradas",
                f"Suas configuracoes foram restauradas do servidor:\n"
                + "\n".join(f"  - {r}" for r in restored)
                + (f"\n\nUltima sincronizacao: {ts_str}"
                   if updated_at else ""))
        except Exception:
            pass
    else:
        _boot_log("[SYNC] server retornou OK mas sem dados pra restaurar")


def _check_license(cfg):
    """Retorna (LicenseClient, status, token_dict). Trata ativacao."""
    from license import LicenseClient, LicenseStatus, get_hardware_fingerprint

    if not PUBLIC_KEY_PATH.exists():
        _show_message(
            "Erro Critico",
            f"public_key.pem nao encontrado em {PUBLIC_KEY_PATH}.\n\n"
            "Reinstale ou contate suporte.",
            error=True)
        return None, LicenseStatus.INVALID, None

    client = LicenseClient(
        server_url=cfg['license_server'],
        public_key_path=str(PUBLIC_KEY_PATH),
        grace_minutes=cfg.get('grace_minutes', 30),
        logger=lambda m, t='info': _boot_log(f"[LIC] {m}"))

    _boot_log(f"LIC: token cache em {client._token_cache_path}")
    _boot_log(f"LIC: cache existe? {client._token_cache_path.exists()}")
    if client._token_cache_path.exists():
        try:
            sz = client._token_cache_path.stat().st_size
            age = (time.time() - client._token_cache_path.stat().st_mtime) / 86400
            _boot_log(f"LIC: cache size={sz}b age={age:.1f}d")
        except Exception:
            pass

    # STARTUP: usa strict=True. Se server inalcancavel -> BLOCKED
    # imediato (sem grace). Anti-pirata + garante admin tem controle
    # total: pra abrir o sistema, o server precisa estar respondendo.
    # Heartbeat usa strict=False (durante uso, internet ruim e tolerada).
    status, token = client.check(strict=True)
    _boot_log(f"LIC: client.check(strict=True) => {status.value}")

    # Primeira execucao: pede license key e ativa
    if status == LicenseStatus.NOT_ACTIVATED:
        key = _prompt_license_key()
        if not key:
            _show_message("Cancelado", "Ativacao cancelada.")
            return client, status, None
        ok, msg = client.activate(key.strip())
        if ok:
            _show_message("Ativacao OK", msg)
            status, token = client.check()
            # Apos ativacao bem sucedida, tenta restaurar configs do
            # server (cloud sync). Cenario: cliente desinstalou e
            # reinstalou OU instalou em PC novo com mesma license_key —
            # quer recuperar visual_settings + strategies da sessao
            # anterior. Operacao opcional: se vazio/falhar, segue com
            # defaults locais. Server salva via /api/telemetry, este
            # endpoint complementa pro pull.
            try:
                _restore_cloud_settings(client)
            except Exception as _e:
                _boot_log(f"[SYNC] restore falhou (nao critico): {_e}")
        else:
            _show_message("Ativacao FALHOU", msg, error=True)
            return client, status, None

    # Status invalidos (HARDWARE_MISMATCH/EXPIRED/BLOCKED/INVALID) NAO
    # mostram popup aqui — main() chama _show_blocked_screen com tela
    # cheia + botoes de contato.
    if status == LicenseStatus.GRACE_PERIOD:
        _show_message(
            "Aviso",
            "Sem contato com servidor de licenca.\n"
            "Operando em modo offline (grace period).")

    return client, status, token


# ============================================================
# License revocation handler — bloqueio gracioso
# ============================================================

class LicenseEnforcer:
    """Quando licenca e revogada/expira durante uso:
    1. Chama Engine_master `_apply_license_lockdown` (popup + banner +
       desabilita botoes de abrir ordens)
    2. NAO fecha o sistema — usuario decide se fecha as ordens abertas
       ou nao. Pode mover TP/SL e fechar manualmente.
    3. Heartbeat continua tentando renovar — se voltar pra VALID, sistema
       desbloqueia automaticamente.
    """
    def __init__(self, vt):
        self.vt = vt
        self.lockdown_active = False

    def trigger_lockdown(self, reason):
        if self.lockdown_active:
            return
        self.lockdown_active = True
        print(f"[ENFORCER] LOCKDOWN: {reason}")
        # Delega TUDO pro Engine_master: ele tem acesso aos botoes/UI
        # e sabe quais caminhos de ordem precisam bloquear.
        try:
            apply = getattr(self.vt, '_apply_license_lockdown', None)
            if apply:
                # Garante chamada no main thread (pode vir de heartbeat thread)
                self.vt.root.after(0, lambda: apply(reason))
            else:
                # Fallback: enforcer antigo (caso Engine_master nao tenha o metodo)
                try:
                    self.vt._bol_off_mode = True
                except Exception:
                    pass
        except Exception as e:
            print(f"[ENFORCER] erro aplicando lockdown: {e}")

    def clear_lockdown(self):
        """Restaura operacao normal (chamado se licenca voltar VALID).
        Delega pro Engine_master que sabe quais botoes reabilitar."""
        if not self.lockdown_active:
            return
        self.lockdown_active = False
        print("[ENFORCER] lockdown LIBERADO (licenca voltou)")
        try:
            self.vt._bol_off_mode = False
            clear = getattr(self.vt, '_clear_license_lockdown', None)
            if clear:
                self.vt.root.after(0, clear)
            else:
                self.vt._license_locked = False
                if hasattr(self.vt, '_render_license_label'):
                    self.vt.root.after(0, self.vt._render_license_label)
        except Exception as e:
            print(f"[ENFORCER] erro limpando lockdown: {e}")

    def _has_open_orders(self):
        try:
            for vo in (self.vt._virtual_orders or []):
                if vo.get('status') == 'OPEN':
                    return True
        except Exception:
            pass
        try:
            for p in (self.vt._real_positions_cache or []):
                if p.get('magic') == 1100:
                    return True
        except Exception:
            pass
        return False

    # Removido: _wait_and_shutdown / _final_shutdown.
    # User decide quando fechar — sistema fica aberto pra que possa
    # gerenciar ordens existentes (fechar, mover TP/SL).


# ============================================================
# Blocked screen (sem licenca / sem server / banido)
# ============================================================

# Contatos de suporte (centralizados — facil de mudar depois)
SUPPORT_SITE = "https://faculdadetrader.com.br/"
SUPPORT_WHATSAPP_PHONE = "+55 14 99133-7011"
SUPPORT_WHATSAPP_URL = "https://wa.me/5514991337011"


def _show_blocked_screen(reason, version='?', client=None, cfg=None):
    """Abre a janela COMPLETA do MetaCluster (mesmo tamanho, mesmo titulo
    da janela normal) mas em vez de carregar charts/engine, ocupa a area
    inteira com a tela de bloqueio (motivo em vermelho + botoes de contato).

    Engine NAO e importada, telemetry NAO inicia. So a UI de bloqueio.
    Quando user fechar a janela, processo encerra.
    """
    import tkinter as tk
    import webbrowser

    root = tk.Tk()
    root.title(f"MetaCluster v{version}")
    root.configure(bg='#0a0a14')

    # Tamanho cheio igual janela normal do MetaCluster — maximizada.
    try:
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        # 90% da tela, centralizado
        w = int(sw * 0.9)
        h = int(sh * 0.85)
        x = (sw - w) // 2
        y = (sh - h) // 2
        root.geometry(f"{w}x{h}+{x}+{y}")
        try:
            root.state('zoomed')  # maximizada Windows
        except Exception:
            pass
    except Exception:
        pass

    # ============= Container central com a tela de bloqueio =============
    # Card centralizado preenchendo a area onde estaria o chart.
    # Usa grid com expand pra ficar centralizado vertical+horizontal.
    main = tk.Frame(root, bg='#0a0a14')
    main.pack(fill='both', expand=True)
    main.grid_rowconfigure(0, weight=1)
    main.grid_rowconfigure(2, weight=1)
    main.grid_columnconfigure(0, weight=1)
    main.grid_columnconfigure(2, weight=1)

    card = tk.Frame(main, bg='#11111c', bd=2, relief='solid',
                     highlightbackground='#3a0a0a',
                     highlightthickness=2, padx=40, pady=30)
    card.grid(row=1, column=1, sticky='nsew', padx=20, pady=20)

    # Header de aviso (faixa vermelha no topo do card)
    hdr = tk.Frame(card, bg='#2a0a0a', pady=18)
    hdr.pack(fill='x', pady=(0, 20))
    tk.Label(hdr, text="⚠  ACESSO BLOQUEADO",
             font=('Consolas', 28, 'bold'),
             bg='#2a0a0a', fg='#ff3333').pack()

    # Motivo
    tk.Label(card, text="Motivo:",
             font=('Consolas', 12, 'bold'),
             bg='#11111c', fg='#888').pack(anchor='w', padx=8, pady=(0, 4))

    reason_box = tk.Frame(card, bg='#1a0a0a', bd=1, relief='solid',
                           highlightbackground='#ff3333',
                           highlightthickness=1)
    reason_box.pack(fill='x', padx=8, pady=(0, 24))
    tk.Label(reason_box, text=reason,
             font=('Consolas', 13, 'bold'),
             bg='#1a0a0a', fg='#ff6666',
             wraplength=700, justify='left',
             pady=14, padx=18).pack(anchor='w', fill='x')

    tk.Label(card,
             text="Entre em contato com a Faculdade Trader\n"
                  "para resolver e liberar seu acesso:",
             font=('Consolas', 11),
             bg='#11111c', fg='#cccccc',
             justify='left').pack(anchor='w', padx=8, pady=(0, 14))

    # Botoes de contato
    btns = tk.Frame(card, bg='#11111c')
    btns.pack(fill='x', padx=8, pady=4)

    def _open_site():
        try:
            webbrowser.open(SUPPORT_SITE)
        except Exception:
            pass

    def _open_whatsapp():
        try:
            webbrowser.open(SUPPORT_WHATSAPP_URL)
        except Exception:
            pass

    def _open_chat():
        try:
            from tkinter import messagebox
            messagebox.showinfo(
                "Chat (em breve)",
                "Suporte por chat estara disponivel em breve.\n\n"
                "Por enquanto use o WhatsApp ou o site da "
                "Faculdade Trader.")
        except Exception:
            pass

    btn_kw = dict(font=('Consolas', 12, 'bold'),
                   relief='flat', padx=14, pady=12, bd=0,
                   cursor='hand2')

    tk.Button(btns, text="\U0001F310  SITE FACULDADE TRADER",
              bg='#1a3a5a', fg='#88ccff',
              activebackground='#2a4a6a', activeforeground='#ffffff',
              command=_open_site, **btn_kw).pack(fill='x', pady=4)
    tk.Button(btns,
              text=f"\U0001F4F1  WHATSAPP SUPORTE  {SUPPORT_WHATSAPP_PHONE}",
              bg='#0a3a1a', fg='#44ff88',
              activebackground='#1a4a2a', activeforeground='#ffffff',
              command=_open_whatsapp, **btn_kw).pack(fill='x', pady=4)
    tk.Button(btns, text="\U0001F4AC  CHAT (em breve)",
              bg='#2a2a3a', fg='#888888',
              activebackground='#3a3a4a',
              command=_open_chat, **btn_kw).pack(fill='x', pady=4)

    # Footer com versao
    footer = tk.Frame(root, bg='#0a0a14', pady=6)
    footer.pack(fill='x', side='bottom')
    tk.Label(footer,
             text=f"MetaCluster v{version}  -  "
                  "feche e abra novamente apos resolver",
             font=('Consolas', 9),
             bg='#0a0a14', fg='#444').pack()

    print(f"[BLOCKED] {reason}")
    root.mainloop()


def _reason_for_status(status, extra=''):
    """Texto humano explicando o motivo pro usuario."""
    from license import LicenseStatus
    base = {
        LicenseStatus.NOT_ACTIVATED: (
            "Licenca nao ativada neste PC.\n"
            "Use a license key recebida na compra pra ativar."),
        LicenseStatus.HARDWARE_MISMATCH: (
            "Esta licenca esta vinculada a outro computador.\n"
            "Solicite a transferencia de PC pelo suporte."),
        LicenseStatus.EXPIRED: (
            "Sua licenca expirou.\n"
            "Renove para continuar usando o MetaCluster."),
        LicenseStatus.BLOCKED: (
            "Sua licenca foi revogada.\n"
            "Entre em contato com o suporte pra entender o motivo."),
        LicenseStatus.INVALID: (
            "Token de licenca corrompido ou invalido.\n"
            "Reative pelo suporte ou portal."),
    }
    msg = base.get(status, f"Erro de licenca: {status}")
    if extra:
        msg += f"\n\n({extra})"
    return msg


# ============================================================
# Platform choice prompt (dialogo de boot)
# ============================================================

def _prompt_platform_choice(cfg: dict) -> str:
    """Mostra dialogo de escolha de plataforma no boot.

    Retorna 'MT5' ou 'NT'. SEMPRE pergunta — sem opcao de "lembrar
    minha escolha". User deve escolher conscientemente a cada boot.

    Visual inspirado no NinjaTrader: 2 cards lado a lado, cada um com o
    icone da plataforma. User clica num card pra escolher.

    Icones esperados em (qualquer um dos formatos):
        installer/platform_mt5.png   (recomendado)
        icons/platform_mt5.png
        installer/platform_nt.png
        icons/platform_nt.png
    Se nao encontrar, usa texto fallback ('MT5' azul, 'NT' laranja).
    """
    # Compat: se config legado tem platform_choice_remembered=true,
    # limpa silenciosamente — prompt SEMPRE aparece nesta versao.
    if cfg.get('platform_choice_remembered', False):
        try:
            _save_config({'platform_choice_remembered': False})
        except Exception:
            pass

    try:
        import tkinter as tk
    except Exception:
        # Tk ausente — fallback silencioso.
        return (cfg.get('platform', 'MT5') or 'MT5').upper()

    # Localiza icones (PNG). Tk.PhotoImage suporta PNG nativamente em
    # Tk 8.6+ — Python 3.13 embedded ja vem com 8.6.X.
    here = HERE
    img_candidates_mt5 = [
        here / 'installer' / 'platform_mt5.png',
        here / 'icons' / 'platform_mt5.png',
        here / 'icons' / 'mt5.png',
    ]
    img_candidates_nt = [
        here / 'installer' / 'platform_nt.png',
        here / 'icons' / 'platform_nt.png',
        here / 'icons' / 'nt.png',
    ]
    def _find_icon(cands):
        for p in cands:
            try:
                if p.exists(): return str(p)
            except Exception:
                continue
        return None
    icon_mt5 = _find_icon(img_candidates_mt5)
    icon_nt = _find_icon(img_candidates_nt)

    root = tk.Tk()
    root.title("MetaCluster — Plataforma")
    BG = '#0a0a14'
    CARD_BG = '#1a1a2e'
    CARD_HOVER = '#252544'
    TXT = '#ffffff'
    root.configure(bg=BG)
    # Tamanho FIXO, NAO redimensionavel — user pediu pra nao ter botao
    # de maximizar e tudo caber dentro.
    W, H = 560, 360
    try:
        root.resizable(False, False)
    except Exception:
        pass
    # Esconde durante o setup pra evitar "flash" no canto esquerdo.
    # Centraliza com geometry+winfo_screen* e depois deiconify.
    try:
        root.withdraw()
    except Exception:
        pass
    try:
        root.update_idletasks()
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        x = max(0, (sw - W) // 2)
        y = max(0, (sh - H) // 2)
        root.geometry(f"{W}x{H}+{x}+{y}")
    except Exception:
        root.geometry(f"{W}x{H}")
    try:
        root.attributes('-topmost', True)
    except Exception:
        pass
    try:
        root.deiconify()
    except Exception:
        pass
    # Icone da janela (se houver icon.ico)
    try:
        ico = here / 'icon.ico'
        if ico.exists():
            root.iconbitmap(str(ico))
    except Exception:
        pass

    state = {'choice': None, 'remember': False}

    # ----- Header -----
    tk.Label(root,
             text="Como voce quer negociar?",
             font=('Segoe UI', 16, 'bold'),
             bg=BG, fg=TXT).pack(pady=(20, 12))

    # ----- Cards container -----
    cards = tk.Frame(root, bg=BG)
    cards.pack(expand=True, fill='both', padx=20, pady=(0, 8))

    # Mantem refs das PhotoImage pra Tk nao GC-las
    state['_imgs'] = []

    # Tamanho alvo do icone dentro do card (px). Cards tem ~250x250
    # disponivel — alvo 140 deixa folga pra padding sem ocupar tudo.
    ICON_TARGET = 140

    def _load_icon_scaled(icon_path):
        """Carrega PNG e aplica subsample pra ~ICON_TARGET px se grande.
        Tk.PhotoImage so faz subsample por int divisor — nao da pra
        scale exato. Pega o int que aproxima melhor."""
        try:
            img = tk.PhotoImage(file=icon_path)
        except Exception:
            return None
        try:
            w = img.width()
            h = img.height()
            big = max(w, h)
            if big > ICON_TARGET:
                # Divisor inteiro pra chegar perto do alvo
                k = max(1, big // ICON_TARGET)
                img = img.subsample(k, k)
        except Exception:
            pass
        return img

    def _make_card(parent, side, platform_code, fallback_text,
                    fallback_color, icon_path):
        card = tk.Frame(parent, bg=CARD_BG, relief='solid', bd=1,
                         highlightbackground='#333', highlightthickness=1,
                         cursor='hand2')
        card.pack(side=side, fill='both', expand=True, padx=8)
        # Icone (PhotoImage ou texto)
        img_lbl = None
        if icon_path:
            img = _load_icon_scaled(icon_path)
            if img is not None:
                state['_imgs'].append(img)
                img_lbl = tk.Label(card, image=img, bg=CARD_BG,
                                    cursor='hand2')
                img_lbl.pack(expand=True, pady=20)
        if img_lbl is None:
            # Fallback: letras grandes coloridas (menor pra caber)
            img_lbl = tk.Label(card, text=fallback_text,
                                font=('Arial Black', 44, 'bold'),
                                bg=CARD_BG, fg=fallback_color,
                                cursor='hand2')
            img_lbl.pack(expand=True, pady=20)

        # Click em qualquer parte do card seleciona a plataforma
        def _choose(_evt=None, p=platform_code):
            state['choice'] = p
            try: root.destroy()
            except Exception: pass

        # Hover effect
        def _enter(_evt=None):
            try:
                card.configure(bg=CARD_HOVER)
                img_lbl.configure(bg=CARD_HOVER)
            except Exception: pass
        def _leave(_evt=None):
            try:
                card.configure(bg=CARD_BG)
                img_lbl.configure(bg=CARD_BG)
            except Exception: pass

        for w in (card, img_lbl):
            w.bind('<Button-1>', _choose)
            w.bind('<Enter>', _enter)
            w.bind('<Leave>', _leave)
        return card

    _make_card(cards, 'left',  'MT5', 'MT5', '#1199dd', icon_mt5)
    _make_card(cards, 'left',  'NT',  'NT',  '#ff6633', icon_nt)

    # Fechar pelo X = cancela com default MT5
    def _on_close():
        state['choice'] = state['choice'] or 'MT5'
        try: root.destroy()
        except Exception: pass
    root.protocol("WM_DELETE_WINDOW", _on_close)

    # Mainloop bloqueante. User clica num card → root.destroy → sai.
    try:
        root.mainloop()
    except Exception:
        pass

    choice = (state['choice'] or 'MT5').upper()
    # Salva so a plataforma escolhida. NUNCA seta
    # platform_choice_remembered — prompt aparece sempre.
    _save_config({'platform': choice,
                   'platform_choice_remembered': False})
    return choice


# ============================================================
# Main
# ============================================================

def main():
    # Reseta log a cada boot
    try:
        if BOOT_LOG_PATH.exists():
            BOOT_LOG_PATH.unlink()
    except Exception:
        pass
    # PRIMEIRA COISA: validar integridade da public_key.pem.
    # Se foi adulterada (pirata trocou pela dele), aborta antes de
    # qualquer outra coisa.
    _verify_pubkey_integrity()

    cfg = _load_config()
    version = _read_version()
    _boot_log(f"=== MetaCluster v{version} ===")
    _boot_log(f"BOOT pasta: {HERE}")
    _boot_log(f"BOOT config server={cfg['license_server']}")
    _boot_log(f"BOOT allow_dev_mode={cfg.get('allow_dev_mode', False)}")
    _boot_log(f"BOOT grace_minutes={cfg.get('grace_minutes', 30)}")
    _boot_log(f"BOOT dev_force_blocked={cfg.get('dev_force_blocked')}")

    # STEP -1: Prompt de escolha de plataforma (MT5 vs NT). Bloqueante.
    # SEMPRE aparece — sem opcao de "lembrar minha escolha". User
    # decide conscientemente a cada boot qual plataforma usar.
    chosen_platform = _prompt_platform_choice(cfg)
    cfg['platform'] = chosen_platform
    _boot_log(f"BOOT platform escolhida = {chosen_platform}")

    # === DEV TEST: forca tela de bloqueio sem checar nada ===
    # 3 formas de ativar (a primeira que detectar dispara):
    #   A) Arquivo FORCE_BLOCKED.txt na pasta de instalacao
    #      (conteudo opcional = nome do status, ex: "EXPIRED").
    #      MAIS FACIL pra testar: cria/deleta o arquivo e abre o sistema.
    #   B) Variavel de ambiente METACLUSTER_FORCE_BLOCKED=EXPIRED
    #   C) Campo "dev_force_blocked" no config.json
    # Status validos: EXPIRED, BLOCKED, HARDWARE_MISMATCH, INVALID, NOT_ACTIVATED.
    forced = None
    forced_src = None
    flag_file = HERE / 'FORCE_BLOCKED.txt'
    if flag_file.exists():
        try:
            content = flag_file.read_text(encoding='utf-8').strip()
            forced = content if content else 'EXPIRED'
            forced_src = f"arquivo {flag_file.name}"
        except Exception:
            forced = 'EXPIRED'
            forced_src = f"arquivo {flag_file.name}"
    elif os.environ.get('METACLUSTER_FORCE_BLOCKED'):
        forced = os.environ['METACLUSTER_FORCE_BLOCKED']
        forced_src = "env METACLUSTER_FORCE_BLOCKED"
    elif cfg.get('dev_force_blocked'):
        forced = cfg['dev_force_blocked']
        forced_src = "config.json dev_force_blocked"

    if forced:
        from license import LicenseStatus
        try:
            status = LicenseStatus[forced.upper()]
        except (KeyError, AttributeError):
            status = LicenseStatus.INVALID
        reason = _reason_for_status(status)
        _boot_log(f"FORCE_BLOCKED ativo (origem: {forced_src}, status={forced})")
        _show_blocked_screen(reason, version=version)
        sys.exit(1)

    # 1. Update check
    # COMENTADO TEMPORARIAMENTE PARA DEV (Herbert)
    # if cfg.get('check_updates_on_start', True):
    #     _boot_log("STEP 1: checking updates")
    #     _check_updates_blocking(cfg, version)
    _boot_log("STEP 1: update check PULADO (dev mode)")

    # 1.5. Migrations pos-update (ver migrations.py).
    # Roda tarefas que precisam acontecer apos auto-update entregar
    # codigo novo — ex: cleanup de icon cache, recriar atalho do
    # desktop com nome+icone atualizados. Dispara automaticamente
    # quando VERSION.txt muda em relacao ao last_seen_version.txt
    # cacheado em %APPDATA%\\MetaCluster\\.
    try:
        from migrations import run_pending_migrations
        _boot_log("STEP 1.5: checando migrations pos-update")
        ran = run_pending_migrations(
            current_version=version,
            install_dir=str(HERE),
            app_name='MetaCluster',
            logger=lambda m: _boot_log(m))
        if ran > 0:
            _boot_log(f"STEP 1.5: rodou {ran} migration(s)")
    except ImportError:
        # migrations.py nao existe (clientes pre-1.0.12 ainda nao
        # tem este modulo, e app nao deve quebrar por causa disso).
        _boot_log("STEP 1.5: migrations.py ausente (skip)")
    except Exception as e:
        _boot_log(f"STEP 1.5: erro inesperado em migrations: {e}")

    # 2. DLL nativa
    _boot_log("STEP 2: DLL nativa")
    if not _check_native_dll(cfg):
        _boot_log("STEP 2: FALHOU — saindo")
        sys.exit(1)

    # 3. Licenca — com retry loop pra server inalcancavel intermitente
    # COMENTADO TEMPORARIAMENTE PARA DEV (Herbert)
    # _boot_log("STEP 3: checando licenca")
    # from license import LicenseStatus
    # max_retries = 3
    # for attempt in range(max_retries):
    #     client, status, token = _check_license(cfg)
    #     _boot_log(f"STEP 3: licenca status="
    #                f"{status.value if status else None} "
    #                f"(tentativa {attempt + 1}/{max_retries})")
    #     if status in (LicenseStatus.VALID, LicenseStatus.GRACE_PERIOD):
    #         break
    #     # EXPIRED quando cache existe mas server caiu = transient.
    #     # Tenta de novo apos 2s antes de bloquear definitivamente.
    #     if status == LicenseStatus.EXPIRED and attempt < max_retries - 1:
    #         _boot_log(f"STEP 3: tentativa {attempt + 1} falhou — "
    #                   f"retry em 2s...")
    #         time.sleep(2)
    #         continue
    #     # Sem retry: bloqueia
    #     reason = _reason_for_status(status)
    #     _boot_log(f"STEP 3: BLOQUEANDO — motivo: {reason[:60]}...")
    #     _show_blocked_screen(reason, version=version,
    #                           client=client, cfg=cfg)
    #     sys.exit(1)
    # _boot_log(f"STEP 3: PASSOU ({status.value}) — vai carregar chart")
    #
    # user_id = token.get('user_id') if token else None
    # username = token.get('username', '') if token else ''
    # license_type = token.get('license_type', 'FULL') if token else 'FULL'
    # license_expires_at = token.get('license_expires_at', 0) if token else 0
    # _boot_log(f"LIC: user_id={user_id} username={username!r} "
    #           f"type={license_type} exp={license_expires_at}")

    # DEV MODE: bypass licenca
    _boot_log("STEP 3: licenca PULADA (dev mode)")
    from license import LicenseStatus  # import necessario pro resto do codigo
    # Cria um client dummy com todos os metodos necessarios
    class _DummyClient:
        hardware_hash = 'dev_hash_000'
        last_token = None
        def start_heartbeat(self, on_status_change=None): pass
        def stop_heartbeat(self): pass
        def get_username(self): return 'Developer'
        def get_license_type(self): return 'FULL'
        def get_license_expires_at(self): return 0
    client = _DummyClient()
    token = None
    user_id = 'dev_user'
    username = 'Developer'
    license_type = 'FULL'
    license_expires_at = 0

    # 4. Importa Engine_master (clone do Oraculo.py com features removidas
    #    no FONTE — sem necessidade de monkey-patches mais).
    # Seta flag de bypass do self-check anti-pirata do Engine_master
    # (ja validamos a licenca aqui em main(), nao precisa double-check).
    os.environ['METACLUSTER_LICENSE_OK'] = '1'
    _boot_log("STEP 4: importando Engine_master")
    import Engine_master as _engine

    # 5. Sobe a UI principal
    _boot_log("STEP 5: iniciando UI")
    import tkinter as tk
    root = tk.Tk()
    root.title(f"MetaCluster v{version}")
    # CRITICO: passar platform pro VisualTerminal saber ANTES de
    # construir a topbar (widgets MT5-only escondem em modo NT).
    vt = _engine.VisualTerminal(
        root, platform=cfg.get('platform', 'MT5'))
    # Injeta info da licenca no VisualTerminal pra mostrar na toolbar.
    # Engine_master le esses atributos pra renderizar a label.
    try:
        vt._license_username = username
        vt._license_type = license_type
        vt._license_expires_at = license_expires_at
        vt._license_user_id = user_id
        vt._license_client = client  # pra atualizar dias dinamicamente
        if hasattr(vt, '_render_license_label'):
            vt._render_license_label()
    except Exception as e:
        _boot_log(f"WARN: nao consegui injetar license info: {e}")

    # 5a. Trading adapter (camada de abstracao MT5 vs NT).
    # Config 'platform' decide qual plataforma usar (default 'MT5').
    # Adapter eh injetado em vt._adapter pra que Engine_master/
    # order_executor/super_terminal possam fazer trade ops via interface
    # comum em vez de chamar mt5.* direto. Fase 4 do plano de
    # integracao NinjaTrader — refator gradual dos callers mt5.*.
    platform = (cfg.get('platform', 'MT5') or 'MT5').upper()
    _boot_log(f"STEP 5a: platform={platform}")
    try:
        from trading_adapter import get_adapter
        adapter = get_adapter(platform)
        vt._adapter = adapter
        vt._platform = platform
        _boot_log(f"STEP 5a: {platform}Adapter instanciado")
    except NotImplementedError as e:
        # NT escolhido mas NTAdapter ainda nao integrado totalmente.
        # Fallback pra MT5 com toast pro user. Em Fase 4 essa falha
        # deve sumir conforme integracao avanca.
        _boot_log(f"STEP 5a: {platform} indisponivel ({e}); usa MT5")
        from trading_adapter import get_adapter
        adapter = get_adapter('MT5')
        vt._adapter = adapter
        vt._platform = 'MT5'
    except Exception as e:
        _boot_log(f"STEP 5a: erro instanciando adapter: {e}")
        vt._adapter = None
        vt._platform = 'MT5'

    # 5b. Inicia a engine automaticamente (auto-IR no boot).
    # Sem isso, fica "Carregando grafico..." ate o user clicar no IR.
    # O Engine_master quando rodado standalone faz isso na linha 29745
    # (bloco __main__), mas aqui MetaCluster.py importa, entao precisa
    # disparar manualmente.
    try:
        if not getattr(vt, '_engine_started', False):
            vt._start_engine()
            vt._engine_started = True
            _boot_log("STEP 5b: engine iniciada automaticamente")
    except Exception as e:
        _boot_log(f"WARN: nao consegui iniciar engine auto: {e}")

    # 6. Telemetry + heartbeat
    from telemetry import TelemetryReporter
    reporter = TelemetryReporter(
        cfg['license_server'], vt, version=version,
        user_id=user_id, hardware_hash=client.hardware_hash,
        interval_sec=cfg.get('telemetry_interval_sec', 30),
        # Logger vai pro boot.log (com pythonw silent, prints somem)
        logger=lambda m, t='info': _boot_log(f"[TELE] {m}"))
    # Expoe no vt pra Engine_master.py poder chamar trigger_immediate_send
    # quando user salva settings (push instantaneo em vez de esperar 30s).
    vt._telemetry_reporter = reporter
    reporter.start()

    # 6b. COPY trading (WebSocket). Real-time copy de ordens master->slaves.
    # Roda em thread daemon, sem impacto na UI ou engine. Se a lib
    # socketio-client nao estiver instalada, o cliente nao conecta mas
    # tudo o resto continua funcionando.
    try:
        from copy_client import CopyClient
        copy_cc = CopyClient(
            server_url=cfg['license_server'],
            user_id=user_id,
            hardware_hash=client.hardware_hash,
            on_copy_order=lambda p: _on_copy_order_received(vt, root, p),
            on_notify_user=lambda m: _on_notify_user_received(vt, root, m),
            on_copy_status=lambda s: _on_copy_status_received(vt, root, s),
            on_copy_modify_order=lambda p: _on_copy_modify_order_received(
                vt, root, p),
            on_copy_params_change=lambda p: _on_copy_params_change_received(
                vt, root, p),
            logger=lambda msg, tag='info': _boot_log(f"[COPY] {msg}"))
        vt._copy_client = copy_cc
        if copy_cc.start():
            _boot_log("STEP 6b: COPY trading WS iniciado")
            # Atacha cliente WS ao telemetry reporter — quando conectado,
            # snapshots vao via WebSocket (latencia ~1ms) em vez de HTTP
            # POST 30s. Fallback HTTP automatico se WS desconectar.
            try:
                reporter.set_ws_client(copy_cc)
                _boot_log("STEP 6b: telemetria com fast-path WS habilitada")
            except Exception as _e:
                _boot_log(f"STEP 6b: telemetria WS fail: {_e}")
        else:
            _boot_log("STEP 6b: COPY trading desativado (lib indisponivel)")
    except Exception as e:
        _boot_log(f"STEP 6b: erro iniciando COPY trading: {e}")

    # 7. Enforcer pra revogacao
    enforcer = LicenseEnforcer(vt)

    # Mapa pra mensagens humanas do motivo do lockdown
    _STATUS_MSG = {
        LicenseStatus.BLOCKED: 'Licenca revogada pelo administrador',
        LicenseStatus.EXPIRED: 'Licenca expirou',
        LicenseStatus.HARDWARE_MISMATCH: 'Hardware nao bate',
        LicenseStatus.INVALID: 'Token de licenca invalido',
    }

    def _on_status_change(new_status):
        # Atualiza indicador visual do status do server (bolinha colorida)
        try:
            update = getattr(vt, '_update_server_status_indicator', None)
            if update:
                root.after(0, lambda: update(new_status))
        except Exception:
            pass

        # Status invalidos -> dispara lockdown (popup + bloqueio de ordens)
        if new_status in (LicenseStatus.BLOCKED, LicenseStatus.INVALID,
                          LicenseStatus.HARDWARE_MISMATCH,
                          LicenseStatus.EXPIRED):
            reason = _STATUS_MSG.get(
                new_status, f"Status: {new_status.value}")
            root.after(0, lambda: enforcer.trigger_lockdown(reason))
        # GRACE_PERIOD: server caiu mas cache valido. Avisa user via
        # banner amarelo persistente + popup 1x. Operacao continua.
        # Quando grace expira, check() retorna EXPIRED -> trigger_lockdown
        # (cai no branch acima e bloqueia tudo).
        elif new_status == LicenseStatus.GRACE_PERIOD:
            try:
                vt._log("[LIC] Server inalcancavel — operando do "
                        f"cache local (grace {client.grace_minutes}min)",
                        'warn')
            except Exception:
                pass
            grace = client.grace_minutes
            # Banner amarelo no topo (persistente ate volver VALID)
            if hasattr(vt, '_show_grace_banner'):
                root.after(0, lambda: vt._show_grace_banner(grace))
            # Popup avisando 1x (so na primeira transicao pra GRACE)
            if hasattr(vt, '_show_grace_popup'):
                root.after(150, lambda: vt._show_grace_popup(grace))
        # Voltou pra VALID? Limpa lockdown + banner de grace (server voltou).
        elif new_status == LicenseStatus.VALID:
            root.after(0, enforcer.clear_lockdown)
            # Esconde banner amarelo de grace (server voltou a responder)
            if hasattr(vt, '_hide_grace_banner'):
                root.after(0, vt._hide_grace_banner)
            # Re-renderiza label da licenca (pode ter mudado de TRIAL pra FULL,
            # ou dias restantes mudou)
            if hasattr(vt, '_render_license_label'):
                root.after(0, vt._render_license_label)
            # Sincroniza atributos da licenca (se admin editou)
            try:
                if client.last_token:
                    vt._license_username = client.get_username()
                    vt._license_type = client.get_license_type()
                    vt._license_expires_at = client.get_license_expires_at()
            except Exception:
                pass
    client.start_heartbeat(on_status_change=_on_status_change)

    # 8. Cleanup ao fechar
    def _on_close():
        print("[BOOT] fechando — parando heartbeat + telemetry")
        try:
            client.stop_heartbeat()
        except Exception:
            pass
        try:
            reporter.stop()
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass
    root.protocol("WM_DELETE_WINDOW", _on_close)

    try:
        root.mainloop()
    finally:
        _on_close()


if __name__ == '__main__':
    main()
