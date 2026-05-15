"""Admin UI — gerenciar License Server graficamente.

Janela Tkinter com tabs:
    1. SERVER       — start/stop Flask em thread, URL, admin token
    2. LICENCAS     — listar/criar/revogar/transferir
    3. USUARIOS     — lista + telemetria recente do usuario
    4. SNAPSHOTS    — feed de snapshots por user/hardware
    5. LOGS         — stream de logs do server

Roda app.py em thread daemon. Le DB direto (sqlite) pra tabelas.
Para producao real, use gunicorn separado e este UI so como cliente HTTP
do server remoto (modo "dashboard remoto" — ver TODO).
"""
import os
import sys
import json
import time
import sqlite3
import secrets
import threading
import queue 
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))


# ============================================================
# Config / DB helpers
# ============================================================

DB_PATH = HERE / 'license_db.sqlite'
PRIV_KEY = HERE / 'private_key.pem'
DEFAULT_PORT = 5000


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def ensure_settings_events_table():
    """Garante a tabela nova mesmo se o Admin abrir antes do Flask migrar."""
    conn = get_db()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                hardware_hash TEXT,
                ts INTEGER NOT NULL,
                field_path TEXT NOT NULL,
                old_value TEXT,
                new_value TEXT,
                source TEXT DEFAULT 'visual_settings'
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_settings_events_user "
                     "ON settings_events(user_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_settings_events_ts "
                     "ON settings_events(ts)")
        conn.commit()
    finally:
        conn.close()


def fmt_ts(ts):
    if not ts:
        return '-'
    try:
        return time.strftime('%Y-%m-%d %H:%M', time.localtime(int(ts)))
    except Exception:
        return str(ts)


def days_until(ts):
    if not ts:
        return 0
    return max(0, int((int(ts) - time.time()) / 86400))


# ============================================================
# Server runner (Flask in thread)
# ============================================================

class ServerRunner:
    """Roda app.py do mesmo processo, em thread daemon. Captura logs."""

    def __init__(self, port=DEFAULT_PORT, log_queue=None):
        self.port = port
        self.log_queue = log_queue
        self.thread = None
        self.app = None
        self.running = False
        self.server = None  # werkzeug server (pra shutdown)
        self.last_error = None  # capturado se _run falhar

    def start(self, admin_token=None):
        if self.running:
            return False, "Ja esta rodando"
        if admin_token:
            os.environ['ORACULO_ADMIN_TOKEN'] = admin_token
        self.last_error = None
        self.thread = threading.Thread(
            target=self._run, daemon=True, name='LicenseServer')
        self.thread.start()
        # Espera ate 3s pra confirmar que subiu
        for _ in range(30):
            time.sleep(0.1)
            if self.running:
                return True, f"Server rodando em :{self.port}"
            if self.last_error:
                return False, f"Server falhou ao subir:\n{self.last_error}"
        return False, "Server nao subiu (timeout 3s)\n\n" \
                      "Veja a aba LOGS pra detalhes."

    def stop(self):
        if not self.running:
            return False, "Nao esta rodando"
        try:
            if self.server is not None:
                self.server.shutdown()
        except Exception as e:
            return False, f"Erro shutdown: {e}"
        self.running = False
        return True, "Server parado"

    def _log(self, msg):
        if self.log_queue:
            try:
                self.log_queue.put_nowait(f"[SRV] {msg}")
            except Exception:
                pass

    def _run(self):
        try:
            from werkzeug.serving import make_server
            # Importa app *depois* do env var ja setado
            import app as _app_mod
            self.app = _app_mod.app
            self.server = make_server('0.0.0.0', self.port, self.app,
                                       threaded=True)
            self.running = True
            self._log(f"Iniciado em http://localhost:{self.port}")
            self.server.serve_forever()
        except Exception as e:
            import traceback
            err = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
            self.last_error = err
            self._log(f"ERRO: {err}")
            self.running = False


# ============================================================
# UI
# ============================================================

THEME = {
    'bg': '#111310',
    'panel': '#171a16',
    'panel_alt': '#1d211c',
    'field': '#0d0f0d',
    'line': '#2d332c',
    'line_soft': '#242922',
    'text': '#ece9df',
    'muted': '#9da596',
    'faint': '#687063',
    'accent': '#d6b86a',
    'accent_2': '#6fb6a0',
    'success': '#69b779',
    'warn': '#d4a259',
    'danger': '#d86a5f',
    'primary_bg': '#263a35',
    'success_bg': '#223628',
    'warn_bg': '#3a3020',
    'danger_bg': '#3b2421',
    'neutral_bg': '#232722',
    'selected': '#3b463d',
}

FONT_UI = ('Segoe UI', 9)
FONT_UI_BOLD = ('Segoe UI Semibold', 9)
FONT_TITLE = ('Segoe UI Semibold', 14)
FONT_SUB = ('Segoe UI', 8)
FONT_MONO = ('Cascadia Mono', 9)


def _button_palette(text):
    s = (text or '').upper()
    if any(k in s for k in ('DELET', 'REVOG', 'PARAR', 'LIMPAR')):
        return THEME['danger_bg'], THEME['danger']
    if any(k in s for k in ('INICIAR', 'NOVA', 'GERAR', 'REATIVAR',
                            'FETCH', 'SALVAR', 'OK')):
        return THEME['success_bg'], THEME['success']
    if any(k in s for k in ('TRANSFER', 'SNAPSHOT')):
        return THEME['warn_bg'], THEME['warn']
    if any(k in s for k in ('ABRIR', 'COPIAR', 'EDITAR', 'REFRESH')):
        return THEME['primary_bg'], THEME['accent_2']
    return THEME['neutral_bg'], THEME['text']


def _map_legacy_fg(fg):
    return {
        '#44ff44': THEME['success'],
        '#44ff66': THEME['success'],
        '#44ff88': THEME['success'],
        '#44ffaa': THEME['accent_2'],
        '#44ffcc': THEME['accent_2'],
        '#88ccff': THEME['accent_2'],
        '#ffaa00': THEME['accent'],
        '#ffaa44': THEME['warn'],
        '#ffcc66': THEME['accent'],
        '#ffd066': THEME['accent'],
        '#ff4444': THEME['danger'],
        '#ff6666': THEME['danger'],
        '#ff8866': THEME['danger'],
        '#fff': THEME['text'],
        '#ffffff': THEME['text'],
        '#ccc': THEME['text'],
        '#aaaaaa': THEME['muted'],
        '#aaa': THEME['muted'],
        '#888': THEME['muted'],
        '#666': THEME['faint'],
        '#555': THEME['faint'],
    }.get(str(fg).lower(), THEME['muted'])


def _polish_dialog_tree(widget):
    """Aplica a mesma identidade visual aos popups internos."""
    try:
        if widget.winfo_class() in ('Toplevel', 'Tk'):
            widget.configure(bg=THEME['bg'])
    except Exception:
        pass
    for child in widget.winfo_children():
        cls = child.winfo_class()
        try:
            if cls in ('Frame', 'TFrame'):
                child.configure(bg=THEME['bg'])
            elif cls == 'Labelframe':
                child.configure(
                    bg=THEME['panel'], fg=THEME['accent'],
                    font=FONT_UI_BOLD, bd=1, relief='solid',
                    highlightthickness=1,
                    highlightbackground=THEME['line'])
            elif cls == 'Label':
                parent_bg = child.master.cget('bg')
                current_fg = child.cget('fg')
                child.configure(
                    bg=parent_bg, fg=_map_legacy_fg(current_fg),
                    font=child.cget('font'))
            elif cls == 'Button':
                bg, fg = _button_palette(child.cget('text'))
                child.configure(
                    bg=bg, fg=fg, activebackground=THEME['selected'],
                    activeforeground=THEME['text'], relief='flat',
                    bd=0, cursor='hand2', font=FONT_UI_BOLD)
            elif cls == 'Entry':
                child.configure(
                    bg=THEME['field'], fg=THEME['text'],
                    insertbackground=THEME['accent'], relief='flat',
                    readonlybackground=THEME['field'])
            elif cls == 'Radiobutton':
                child.configure(
                    bg=THEME['bg'], fg=THEME['text'],
                    selectcolor=THEME['field'],
                    activebackground=THEME['bg'],
                    activeforeground=THEME['accent'], font=FONT_UI)
        except Exception:
            pass
        _polish_dialog_tree(child)


class AdminUI:
    def __init__(self, root):
        self.root = root
        root.title("MetaCluster Admin Console")
        root.geometry("1220x740")
        root.minsize(1080, 650)
        root.configure(bg=THEME['bg'])
        self._configure_ttk_theme()

        self.log_queue = queue.Queue()
        self.runner = ServerRunner(port=DEFAULT_PORT, log_queue=self.log_queue)
        self.admin_token = self._load_or_generate_token()

        # Header
        header = tk.Frame(root, bg=THEME['panel'], highlightthickness=1,
                          highlightbackground=THEME['line_soft'])
        header.pack(fill='x', padx=0, pady=0)
        tk.Frame(header, bg=THEME['accent'], width=4).pack(
            side='left', fill='y')
        brand = tk.Frame(header, bg=THEME['panel'])
        brand.pack(side='left', padx=16, pady=10)
        tk.Label(brand, text="MetaCluster Admin",
                 font=FONT_TITLE, bg=THEME['panel'],
                 fg=THEME['text']).pack(anchor='w')
        tk.Label(brand, text="License, telemetry and release operations",
                 font=FONT_SUB, bg=THEME['panel'],
                 fg=THEME['muted']).pack(anchor='w', pady=(1, 0))
        self.status_lbl = tk.Label(
            header, text="● OFFLINE",
            font=('Consolas', 11, 'bold'),
            bg='#11111c', fg='#666')
        self.status_lbl.pack(side='right', padx=10)
        # Badge de users online (ao lado do status do server)
        self.online_lbl = tk.Label(
            header, text="0 online",
            font=('Consolas', 10, 'bold'),
            bg='#11111c', fg='#888')
        self.online_lbl.pack(side='right', padx=10)

        # CRITICAL: setar env var ANTES de importar 'app' pra que a
        # constante module-level ADMIN_TOKEN leia o valor correto. Sem
        # isso, import dispara linha global ADMIN_TOKEN = os.environ.get
        # ('ORACULO_ADMIN_TOKEN', 'change-me-please') que pega o fallback
        # e os requests do admin_ui (com token verdadeiro) batem com
        # 'change-me-please' no server -> 401 unauthorized.
        os.environ['ORACULO_ADMIN_TOKEN'] = self.admin_token

        # Forca init_db (idempotente: CREATE TABLE IF NOT EXISTS +
        # ALTER TABLE atras de _has_column). Sem isso, abas que leem
        # tabelas/colunas adicionadas em versoes recentes (ex:
        # copy_events.latency_ms) crashavam se o user nao tinha clicado
        # INICIAR SERVER ainda. Idempotente — pode rodar varias vezes.
        try:
            import app as _app_init
            _app_init.init_db()
        except Exception as _e_init:
            print(f"[ADMIN] init_db preview falhou: {_e_init}")

        # Notebook
        nb = ttk.Notebook(root)
        nb.pack(fill='both', expand=True, padx=10, pady=10)

        self.tab_server = self._build_tab_server(nb)
        self.tab_licenses = self._build_tab_licenses(nb)
        self.tab_users = self._build_tab_users(nb)
        self.tab_gamma = self._build_tab_gamma(nb)
        self.tab_copy = self._build_tab_copy(nb)
        self.tab_logs = self._build_tab_logs(nb)

        nb.add(self.tab_server, text='  SERVER  ')
        nb.add(self.tab_licenses, text='  LICENCAS  ')
        nb.add(self.tab_users, text='  USUARIOS  ')
        nb.add(self.tab_gamma, text='  GAMMA  ')
        nb.add(self.tab_copy, text='  COPY  ')
        nb.add(self.tab_logs, text='  LOGS  ')

        self._polish_widget_tree(root)

        # Refresh periodico (status + logs)
        self._poll_loop()

        # Cleanup on close
        root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _configure_ttk_theme(self):
        """Visual system do admin: discreto, legivel, operacional."""
        try:
            style = ttk.Style()
            style.theme_use('clam')
            style.configure(
                "TNotebook", background=THEME['bg'], borderwidth=0,
                tabmargins=(0, 0, 0, 0))
            style.configure(
                "TNotebook.Tab", background=THEME['panel_alt'],
                foreground=THEME['muted'], borderwidth=0,
                padding=(16, 9), font=FONT_UI_BOLD)
            style.map(
                "TNotebook.Tab",
                background=[('selected', THEME['panel'])],
                foreground=[('selected', THEME['text']),
                            ('active', THEME['accent'])])
            style.configure(
                "Treeview", background=THEME['field'],
                fieldbackground=THEME['field'], foreground=THEME['text'],
                borderwidth=0, rowheight=27, font=FONT_MONO)
            style.configure(
                "Treeview.Heading", background=THEME['panel_alt'],
                foreground=THEME['accent'], borderwidth=0,
                relief='flat', padding=(8, 6), font=FONT_UI_BOLD)
            style.map(
                "Treeview",
                background=[('selected', THEME['selected'])],
                foreground=[('selected', THEME['text'])])
            for name in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
                style.configure(
                    name, background=THEME['panel_alt'],
                    troughcolor=THEME['bg'], bordercolor=THEME['bg'],
                    arrowcolor=THEME['muted'], relief='flat')
            style.configure("TPanedwindow", background=THEME['bg'])
        except Exception:
            pass

    def _button_theme(self, text):
        return _button_palette(text)

    def _polish_widget_tree(self, widget):
        """Reaplica a identidade visual em widgets Tk ja existentes."""
        for child in widget.winfo_children():
            cls = child.winfo_class()
            try:
                if cls in ('Frame', 'TFrame'):
                    current_bg = child.cget('bg')
                    if current_bg in (THEME['accent'], THEME['panel']):
                        bg = current_bg
                    else:
                        bg = (THEME['panel'] if child.master is self.root
                              else THEME['bg'])
                    child.configure(bg=bg)
                elif cls == 'Labelframe':
                    child.configure(
                        bg=THEME['panel'], fg=THEME['accent'],
                        font=FONT_UI_BOLD, bd=1, relief='solid',
                        highlightthickness=1,
                        highlightbackground=THEME['line'])
                elif cls == 'Label':
                    text = child.cget('text')
                    parent_cls = child.master.winfo_class()
                    try:
                        parent_bg = child.master.cget('bg')
                    except Exception:
                        parent_bg = THEME['bg']
                    bg = THEME['panel'] if parent_cls == 'Labelframe' else parent_bg
                    fg = THEME['muted']
                    font = FONT_UI
                    if child is getattr(self, 'status_lbl', None):
                        child.configure(
                            bg=THEME['neutral_bg'], fg=THEME['faint'],
                            font=FONT_UI_BOLD, padx=12, pady=5)
                        self._polish_widget_tree(child)
                        continue
                    if child is getattr(self, 'online_lbl', None):
                        child.configure(
                            bg=THEME['field'], fg=THEME['muted'],
                            font=FONT_UI_BOLD, padx=12, pady=5)
                        self._polish_widget_tree(child)
                        continue
                    if 'METACLUSTER' in str(text).upper():
                        text = "MetaCluster Admin"
                        fg = THEME['text']
                        font = FONT_TITLE
                        bg = THEME['panel']
                    child.configure(text=text, bg=bg, fg=fg, font=font)
                elif cls == 'Button':
                    bg, fg = self._button_theme(child.cget('text'))
                    child.configure(
                        bg=bg, fg=fg, activebackground=THEME['selected'],
                        activeforeground=THEME['text'], relief='flat',
                        bd=0, cursor='hand2', font=FONT_UI_BOLD)
                elif cls == 'Entry':
                    child.configure(
                        bg=THEME['field'], fg=THEME['text'],
                        insertbackground=THEME['accent'], relief='flat',
                        font=FONT_MONO,
                        readonlybackground=THEME['field'])
                elif cls == 'Text':
                    child.configure(
                        bg=THEME['field'], fg=THEME['text'],
                        insertbackground=THEME['accent'],
                        selectbackground=THEME['selected'], relief='flat',
                        font=FONT_MONO)
                elif cls == 'Radiobutton':
                    child.configure(
                        bg=THEME['bg'], fg=THEME['text'],
                        selectcolor=THEME['field'],
                        activebackground=THEME['bg'],
                        activeforeground=THEME['accent'], font=FONT_UI)
            except Exception:
                pass
            self._polish_widget_tree(child)

    def _load_or_generate_token(self):
        """Token admin persistido em admin_token.txt ao lado do DB."""
        token_path = HERE / 'admin_token.txt'
        if token_path.exists():
            t = token_path.read_text().strip()
            if t:
                return t
        t = secrets.token_urlsafe(24)
        token_path.write_text(t)
        return t

    # ============================================================
    # TAB 1: Server Control
    # ============================================================
    def _build_tab_server(self, parent):
        f = tk.Frame(parent, bg='#0a0a14')
        # URL info
        info = tk.LabelFrame(f, text="Servidor", bg='#0a0a14',
                              fg='#88ccff', font=('Consolas', 10, 'bold'),
                              padx=10, pady=10)
        info.pack(fill='x', padx=12, pady=8)

        row = tk.Frame(info, bg='#0a0a14')
        row.pack(fill='x', pady=2)
        tk.Label(row, text="Porta:", bg='#0a0a14', fg='#888',
                 font=('Consolas', 9), width=14, anchor='w').pack(side='left')
        self.port_var = tk.StringVar(value=str(DEFAULT_PORT))
        tk.Entry(row, textvariable=self.port_var, width=8,
                 bg='#1a1a2e', fg='#fff', insertbackground='#fff',
                 font=('Consolas', 10), relief='flat').pack(side='left')

        row = tk.Frame(info, bg='#0a0a14')
        row.pack(fill='x', pady=2)
        tk.Label(row, text="URL local:", bg='#0a0a14', fg='#888',
                 font=('Consolas', 9), width=14, anchor='w').pack(side='left')
        self.url_lbl = tk.Label(row, text=f"http://localhost:{DEFAULT_PORT}",
                                 bg='#0a0a14', fg='#44ffaa',
                                 font=('Consolas', 10, 'bold'))
        self.url_lbl.pack(side='left')
        tk.Button(row, text="abrir /health", bg='#1a3a5a', fg='#88ccff',
                  relief='flat',
                  command=self._open_health).pack(side='left', padx=6)

        row = tk.Frame(info, bg='#0a0a14')
        row.pack(fill='x', pady=2)
        tk.Label(row, text="Admin Token:", bg='#0a0a14', fg='#888',
                 font=('Consolas', 9), width=14, anchor='w').pack(side='left')
        self.token_var = tk.StringVar(value=self.admin_token)
        tk.Entry(row, textvariable=self.token_var, width=50,
                 bg='#1a1a2e', fg='#ffd066', insertbackground='#fff',
                 font=('Consolas', 9), relief='flat',
                 state='readonly').pack(side='left')
        tk.Button(row, text="copiar", bg='#1a3a5a', fg='#88ccff',
                  relief='flat',
                  command=self._copy_token).pack(side='left', padx=6)

        row = tk.Frame(info, bg='#0a0a14')
        row.pack(fill='x', pady=2)
        tk.Label(row, text="DB:", bg='#0a0a14', fg='#888',
                 font=('Consolas', 9), width=14, anchor='w').pack(side='left')
        tk.Label(row, text=str(DB_PATH), bg='#0a0a14', fg='#aaa',
                 font=('Consolas', 8)).pack(side='left')

        # Pre-reqs check
        prereq = tk.LabelFrame(f, text="Pre-requisitos", bg='#0a0a14',
                                fg='#88ccff', font=('Consolas', 10, 'bold'),
                                padx=10, pady=10)
        prereq.pack(fill='x', padx=12, pady=8)
        self.prereq_lbl = tk.Label(prereq, text="...", bg='#0a0a14',
                                    fg='#aaa', font=('Consolas', 9),
                                    justify='left', anchor='w')
        self.prereq_lbl.pack(fill='x')
        self._update_prereq_label()

        # Botoes start/stop
        btn_frame = tk.Frame(f, bg='#0a0a14')
        btn_frame.pack(pady=14)
        self.btn_start = tk.Button(
            btn_frame, text="▶ INICIAR SERVER",
            font=('Consolas', 11, 'bold'),
            bg='#1a4a1a', fg='#44ff44', relief='flat',
            padx=20, pady=8, command=self._on_start)
        self.btn_start.pack(side='left', padx=4)
        self.btn_stop = tk.Button(
            btn_frame, text="■ PARAR SERVER",
            font=('Consolas', 11, 'bold'),
            bg='#4a1a1a', fg='#ff6666', relief='flat',
            padx=20, pady=8, state='disabled',
            command=self._on_stop)
        self.btn_stop.pack(side='left', padx=4)

        return f

    def _update_prereq_label(self):
        lines = []
        if PRIV_KEY.exists():
            lines.append("  [OK] private_key.pem")
        else:
            lines.append("  [!!] private_key.pem AUSENTE — rode license/crypto.py genkey")
        try:
            import flask  # noqa
            lines.append(f"  [OK] flask {flask.__version__}")
        except Exception:
            lines.append("  [!!] flask AUSENTE — pip install flask")
        try:
            import cryptography  # noqa
            lines.append(f"  [OK] cryptography {cryptography.__version__}")
        except Exception:
            lines.append("  [!!] cryptography AUSENTE — pip install cryptography")
        if DB_PATH.exists():
            lines.append(f"  [OK] DB existente ({DB_PATH.stat().st_size:,} bytes)")
        else:
            lines.append("  [..] DB sera criado no primeiro start")
        self.prereq_lbl.config(text='\n'.join(lines))

    def _on_start(self):
        try:
            port = int(self.port_var.get())
        except ValueError:
            messagebox.showerror("Erro", "Porta invalida")
            return
        if not PRIV_KEY.exists():
            messagebox.showerror(
                "Pre-req faltando",
                "private_key.pem nao existe.\n\n"
                "Rode: cd license && python crypto.py genkey")
            return
        self.runner.port = port
        ok, msg = self.runner.start(admin_token=self.admin_token)
        if ok:
            self.url_lbl.config(text=f"http://localhost:{port}")
            messagebox.showinfo("Server", msg)
            self.btn_start.config(state='disabled')
            self.btn_stop.config(state='normal')
            # Refresh tabelas
            self._refresh_licenses()
            self._refresh_users()
        else:
            messagebox.showerror("Server", msg)

    def _on_stop(self):
        ok, msg = self.runner.stop()
        if ok:
            self.btn_start.config(state='normal')
            self.btn_stop.config(state='disabled')
        messagebox.showinfo("Server", msg)

    def _open_health(self):
        try:
            port = int(self.port_var.get())
        except Exception:
            port = DEFAULT_PORT
        webbrowser.open(f"http://localhost:{port}/health")

    def _copy_token(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.admin_token)
        # mini feedback visual
        self.status_lbl.config(text="● token copiado",
                               bg=THEME['primary_bg'],
                               fg=THEME['accent_2'])
        self.root.after(1500, self._update_status)

    # ============================================================
    # TAB 2: Licenses
    # ============================================================
    def _build_tab_licenses(self, parent):
        f = tk.Frame(parent, bg='#0a0a14')

        # Toolbar (linha 1: criar/refresh + acoes na selecionada)
        tb = tk.Frame(f, bg='#0a0a14')
        tb.pack(fill='x', padx=8, pady=4)
        tk.Button(tb, text="+ NOVA LICENCA", bg='#1a4a1a', fg='#44ff44',
                  relief='flat', padx=10, pady=4,
                  font=('Consolas', 10, 'bold'),
                  command=self._on_new_license).pack(side='left', padx=2)
        tk.Button(tb, text="🔄 Refresh", bg='#1a3a5a', fg='#88ccff',
                  relief='flat', padx=10, pady=4,
                  command=self._refresh_licenses).pack(side='left', padx=2)
        tk.Label(tb, text="  |  ", bg='#0a0a14', fg='#444',
                 font=('Consolas', 12)).pack(side='left')
        tk.Label(tb, text="Acoes na linha selecionada:",
                 bg='#0a0a14', fg='#888',
                 font=('Consolas', 9)).pack(side='left', padx=2)

        # Toolbar (linha 2: acoes na selecionada — destacadas)
        tb2 = tk.Frame(f, bg='#0a0a14')
        tb2.pack(fill='x', padx=8, pady=2)
        tk.Button(tb2, text="📋 COPIAR KEY",
                  bg='#1a3a5a', fg='#88ccff', relief='flat',
                  padx=10, pady=4, font=('Consolas', 9, 'bold'),
                  command=self._on_copy_key).pack(side='left', padx=2)
        tk.Button(tb2, text="✎ EDITAR (tipo/dias/nome)",
                  bg='#1a4a4a', fg='#44ffcc', relief='flat',
                  padx=10, pady=4, font=('Consolas', 9, 'bold'),
                  command=self._on_edit_license).pack(side='left', padx=2)
        tk.Button(tb2, text="× REVOGAR (mantem no DB)",
                  bg='#4a1a1a', fg='#ff8866', relief='flat',
                  padx=10, pady=4,
                  command=self._on_revoke).pack(side='left', padx=2)
        tk.Button(tb2, text="✓ REATIVAR (desfaz revogar)",
                  bg='#1a4a1a', fg='#44ff88', relief='flat',
                  padx=10, pady=4, font=('Consolas', 9, 'bold'),
                  command=self._on_unrevoke).pack(side='left', padx=2)
        tk.Button(tb2, text="↻ TRANSFERIR (limpa hardware)",
                  bg='#3a2a1a', fg='#ffaa44', relief='flat',
                  padx=10, pady=4,
                  command=self._on_transfer).pack(side='left', padx=2)
        tk.Button(tb2, text="🗑 DELETAR (permanente)",
                  bg='#5a0a0a', fg='#ff4444', relief='flat',
                  padx=10, pady=4, font=('Consolas', 9, 'bold'),
                  command=self._on_delete_license).pack(side='left', padx=2)

        # Treeview de licencas
        cols = ('id', 'key', 'user_id', 'username', 'lic_type',
                'tier', 'expires', 'days_left', 'hw', 'activated',
                'last_seen', 'revoked', 'notes')
        self.lic_tree = ttk.Treeview(f, columns=cols, show='headings',
                                      height=18)
        widths = {
            'id': 40, 'key': 160, 'user_id': 110, 'username': 110,
            'lic_type': 60, 'tier': 50, 'expires': 110, 'days_left': 60,
            'hw': 80, 'activated': 110, 'last_seen': 110,
            'revoked': 50, 'notes': 140,
        }
        labels = {
            'id': 'ID', 'key': 'License Key', 'user_id': 'User ID',
            'username': 'Nome', 'lic_type': 'Tipo',
            'tier': 'Tier', 'expires': 'Expira', 'days_left': 'Dias',
            'hw': 'Hardware', 'activated': 'Ativada em',
            'last_seen': 'Ultimo HB', 'revoked': 'Revog.',
            'notes': 'Notas',
        }
        for c in cols:
            self.lic_tree.heading(c, text=labels[c])
            self.lic_tree.column(c, width=widths[c], anchor='w')
        vsb = ttk.Scrollbar(f, orient='vertical', command=self.lic_tree.yview)
        self.lic_tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side='right', fill='y')
        self.lic_tree.pack(fill='both', expand=True, padx=8, pady=4)

        # Status footer
        self.lic_count_lbl = tk.Label(f, text="0 licencas",
                                       bg='#0a0a14', fg='#888',
                                       font=('Consolas', 9))
        self.lic_count_lbl.pack(anchor='w', padx=10, pady=4)
        return f

    def _refresh_licenses(self):
        if not DB_PATH.exists():
            self.lic_count_lbl.config(text="DB nao existe — inicie server")
            return
        for item in self.lic_tree.get_children():
            self.lic_tree.delete(item)
        try:
            conn = get_db()
            rows = conn.execute(
                "SELECT * FROM licenses ORDER BY created_at DESC").fetchall()
            conn.close()
        except Exception as e:
            self.lic_count_lbl.config(text=f"Erro lendo DB: {e}")
            return
        n_trial = 0
        n_full = 0
        for r in rows:
            hw_short = (r['hardware_hash'][:12] + '...') if r['hardware_hash'] \
                else '(nao ativada)'
            keys = r.keys() if hasattr(r, 'keys') else []
            lic_type = (r['license_type'] if 'license_type' in keys
                        else None) or 'FULL'
            if lic_type == 'TRIAL':
                n_trial += 1
            else:
                n_full += 1
            username = (r['username'] if 'username' in keys else '') or ''
            last_hb = (r['last_heartbeat_at'] if 'last_heartbeat_at' in keys
                       else None)
            # Pra FULL, dias = "∞"
            if lic_type == 'FULL':
                days_str = '∞'
                exp_str = 'FULL'
            else:
                days_str = str(days_until(r['expires_at']))
                exp_str = fmt_ts(r['expires_at'])
            self.lic_tree.insert('', 'end', values=(
                r['id'], r['key'], r['user_id'], username, lic_type,
                r['tier'], exp_str, days_str,
                hw_short,
                fmt_ts(r['activated_at']),
                fmt_ts(last_hb) if last_hb else '-',
                'SIM' if r['revoked'] else '-',
                r['notes'] or '',
            ))
        self.lic_count_lbl.config(
            text=f"{len(rows)} licencas (TRIAL: {n_trial} | FULL: {n_full})")

    def _on_new_license(self):
        if not self.runner.running and not DB_PATH.exists():
            messagebox.showwarning(
                "Server offline",
                "Inicie o server pelo menos 1x pra criar o DB.")
            return
        # Garante DB existe + migrado (cria se preciso)
        try:
            import app as _app_mod  # noqa
            _app_mod.init_db()
        except Exception as e:
            messagebox.showerror("Erro DB", str(e))
            return
        dlg = NewLicenseDialog(self.root)
        self.root.wait_window(dlg.top)
        if not dlg.result:
            return
        user_id, username, tier, license_type, days, notes = dlg.result
        try:
            from app import ETERNAL_EXPIRES_AT
        except Exception:
            ETERNAL_EXPIRES_AT = 4070908800
        try:
            conn = get_db()
            key = secrets.token_urlsafe(16)
            now = int(time.time())
            if license_type == 'TRIAL':
                expires = now + days * 86400
            else:  # FULL
                expires = ETERNAL_EXPIRES_AT
            conn.execute(
                "INSERT INTO licenses (key, user_id, username, "
                "license_type, tier, expires_at, created_at, notes) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (key, user_id, username, license_type, tier, expires,
                 now, notes))
            conn.commit()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", f"Insert falhou: {e}")
            return
        KeyDisplayDialog(self.root, user_id, key, expires,
                          license_type=license_type, username=username)
        self._refresh_licenses()
        self._refresh_users()

    def _on_edit_license(self):
        """Edita licenca existente: mudar tipo (TRIAL/FULL), dias, username."""
        lid = self._selected_license_id()
        if lid is None:
            return
        try:
            conn = get_db()
            row = conn.execute(
                "SELECT * FROM licenses WHERE id=?", (lid,)).fetchone()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        if not row:
            messagebox.showerror("Erro", f"Licenca {lid} nao existe")
            return
        dlg = EditLicenseDialog(self.root, dict(row))
        self.root.wait_window(dlg.top)
        if not dlg.result:
            return
        username, license_type, days, tier, notes = dlg.result
        try:
            from app import ETERNAL_EXPIRES_AT
        except Exception:
            ETERNAL_EXPIRES_AT = 4070908800
        try:
            conn = get_db()
            updates = ['username=?', 'license_type=?', 'tier=?', 'notes=?']
            params = [username, license_type, tier, notes]
            if license_type == 'FULL':
                updates.append('expires_at=?')
                params.append(ETERNAL_EXPIRES_AT)
            elif days and days > 0:
                # Renova: dias a partir de AGORA
                updates.append('expires_at=?')
                params.append(int(time.time()) + days * 86400)
            params.append(lid)
            conn.execute(f"UPDATE licenses SET {', '.join(updates)} "
                          f"WHERE id=?", params)
            conn.commit()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", f"Update falhou: {e}")
            return
        self._refresh_licenses()
        self.status_lbl.config(text=f"● licenca #{lid} editada",
                                bg=THEME['primary_bg'],
                                fg=THEME['accent_2'])
        self.root.after(2000, self._update_status)

    def _selected_license_id(self):
        sel = self.lic_tree.selection()
        if not sel:
            messagebox.showwarning("Selecao", "Selecione uma licenca primeiro")
            return None
        vals = self.lic_tree.item(sel[0], 'values')
        return int(vals[0])

    def _on_revoke(self):
        lid = self._selected_license_id()
        if lid is None:
            return
        if not messagebox.askyesno(
                "Revogar?",
                f"Revogar licenca id={lid}?\n"
                "Cliente sera bloqueado no proximo heartbeat (~30s)."):
            return
        try:
            conn = get_db()
            conn.execute("UPDATE licenses SET revoked=1 WHERE id=?", (lid,))
            conn.commit()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        self._refresh_licenses()

    def _on_unrevoke(self):
        """Reativa licenca revogada. Cliente desbloqueia no proximo heartbeat."""
        lid = self._selected_license_id()
        if lid is None:
            return
        # Verifica se esta revogada (evita reativar algo que nao precisa)
        try:
            conn = get_db()
            row = conn.execute(
                "SELECT revoked FROM licenses WHERE id=?",
                (lid,)).fetchone()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        if not row:
            messagebox.showerror("Erro", f"Licenca {lid} nao existe")
            return
        if not row['revoked']:
            messagebox.showinfo("Reativar",
                                 f"Licenca {lid} ja esta ativa.")
            return
        if not messagebox.askyesno(
                "Reativar?",
                f"Reativar licenca id={lid}?\n"
                "Cliente vai voltar a operar no proximo heartbeat (~30s)."):
            return
        try:
            conn = get_db()
            conn.execute("UPDATE licenses SET revoked=0 WHERE id=?", (lid,))
            conn.commit()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        self._refresh_licenses()
        self.status_lbl.config(text=f"● licenca #{lid} reativada",
                                bg=THEME['success_bg'],
                                fg=THEME['success'])
        self.root.after(2000, self._update_status)

    def _on_transfer(self):
        lid = self._selected_license_id()
        if lid is None:
            return
        if not messagebox.askyesno(
                "Transferir?",
                f"Limpar hardware_hash da licenca id={lid}?\n"
                "Permite reativar em outro PC. Cliente atual perde acesso."):
            return
        try:
            conn = get_db()
            conn.execute(
                "UPDATE licenses SET hardware_hash=NULL, "
                "activated_at=NULL WHERE id=?", (lid,))
            conn.commit()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        self._refresh_licenses()

    def _on_copy_key(self):
        """Copia a license key da linha selecionada pro clipboard."""
        sel = self.lic_tree.selection()
        if not sel:
            messagebox.showwarning("Selecao", "Selecione uma licenca primeiro")
            return
        vals = self.lic_tree.item(sel[0], 'values')
        # Indice da coluna 'key' = 1 (id, key, user_id, ...)
        key = vals[1] if len(vals) > 1 else ''
        if not key:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(key)
        # Feedback visual no header
        self.status_lbl.config(text=f"● key {key[:8]}... copiada",
                                bg=THEME['primary_bg'],
                                fg=THEME['accent_2'])
        self.root.after(1800, self._update_status)

    def _on_delete_license(self):
        """Remove licenca PERMANENTEMENTE do DB. Cliente fica sem acesso
        no proximo heartbeat (hardware_hash some)."""
        lid = self._selected_license_id()
        if lid is None:
            return
        # Confirmacao dupla por ser destrutivo
        if not messagebox.askyesno(
                "DELETAR licenca?",
                f"DELETAR PERMANENTEMENTE a licenca id={lid}?\n\n"
                f"Diferente de revogar:\n"
                f"  - REVOGAR mantem no DB (auditoria, pode reverter)\n"
                f"  - DELETAR remove pra sempre + apaga ativacoes\n\n"
                f"Tem certeza?"):
            return
        if not messagebox.askyesno(
                "Confirmar DELETE",
                "Ultima chance. Confirma DELETE permanente?",
                icon='warning'):
            return
        try:
            conn = get_db()
            # Apaga ativacoes vinculadas + a licenca
            conn.execute("DELETE FROM activations WHERE license_id=?", (lid,))
            conn.execute("DELETE FROM licenses WHERE id=?", (lid,))
            conn.commit()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        self._refresh_licenses()
        self._refresh_users()

    # ============================================================
    # TAB 3: Users / Telemetry
    # ============================================================
    def _build_tab_users(self, parent):
        f = tk.Frame(parent, bg='#0a0a14')
        # Split: lista de users (esq) + detalhes (dir)
        paned = ttk.PanedWindow(f, orient='horizontal')
        paned.pack(fill='both', expand=True, padx=8, pady=8)

        # Esquerda: lista users
        left = tk.Frame(paned, bg='#0a0a14')
        paned.add(left, weight=1)

        toolbar = tk.Frame(left, bg='#0a0a14')
        toolbar.pack(fill='x', pady=2)
        tk.Label(toolbar, text="Usuarios", bg='#0a0a14',
                 fg='#88ccff', font=('Consolas', 10, 'bold')).pack(side='left')
        tk.Button(toolbar, text="🔄", bg='#1a3a5a', fg='#88ccff',
                  relief='flat', command=self._refresh_users
                  ).pack(side='right', padx=2)
        tk.Button(toolbar, text="🗑 DELETAR USUARIO",
                  bg='#5a0a0a', fg='#ff4444', relief='flat',
                  font=('Consolas', 8, 'bold'),
                  command=self._on_delete_user).pack(side='right', padx=2)
        tk.Button(toolbar, text="🧹 Limpar snapshots",
                  bg='#3a2a1a', fg='#ffaa44', relief='flat',
                  font=('Consolas', 8),
                  command=self._on_clear_snapshots).pack(side='right', padx=2)
        tk.Button(toolbar, text="🔍 ABRIR METACLUSTER DO USUARIO",
                  bg='#1a3a5a', fg='#88ccff', relief='flat',
                  font=('Consolas', 8, 'bold'),
                  command=self._on_open_admin_view).pack(side='right',
                                                           padx=2)

        cols = ('online', 'user_id', 'licenses', 'last_seen', 'mode')
        labels = {
            'online': '●', 'user_id': 'User ID',
            'licenses': 'Lic', 'last_seen': 'Ultimo HB',
            'mode': 'Modo',
        }
        widths = {'online': 30, 'user_id': 130, 'licenses': 50,
                  'last_seen': 130, 'mode': 70}
        self.user_tree = ttk.Treeview(left, columns=cols, show='headings',
                                       height=20)
        for c in cols:
            self.user_tree.heading(c, text=labels[c])
            self.user_tree.column(c, width=widths[c], anchor='w')
        # Tags pra colorir online/offline
        self.user_tree.tag_configure('online', foreground=THEME['success'])
        self.user_tree.tag_configure('recent', foreground=THEME['warn'])
        self.user_tree.tag_configure('offline', foreground=THEME['faint'])
        self.user_tree.pack(fill='both', expand=True)
        self.user_tree.bind('<<TreeviewSelect>>', self._on_user_selected)
        # Auto-refresh da lista a cada 5s pra atualizar status online.
        # O primeiro refresh tambem precisa ser rapido; antes ele esperava
        # 10s mesmo com o loop interno ajustado para 5s.
        self.root.after(5000, self._auto_refresh_users)

        # Direita: detalhes do user + sub-abas (Snapshots / Trades)
        right = tk.Frame(paned, bg='#0a0a14')
        paned.add(right, weight=2)

        self.user_detail_lbl = tk.Label(
            right, text="Selecione um usuario", bg='#0a0a14',
            fg='#888', font=('Consolas', 10), anchor='w', justify='left')
        self.user_detail_lbl.pack(fill='x', padx=4, pady=2)

        # Sub-notebook: TRADES REAL | TRADES SIM | TRADES REPLAY | Snapshots
        # Apos split, SIM tem aba propria (antes estava junto do REAL).
        sub_nb = ttk.Notebook(right)
        sub_nb.pack(fill='both', expand=True, padx=4, pady=4)

        # Cria as 3 trees (real, sim, replay) — todas reusam helper
        self.trades_tree_real, self.trades_count_lbl_real = \
            self._build_trades_subtab(sub_nb, 'real')
        self.trades_tree_sim, self.trades_count_lbl_sim = \
            self._build_trades_subtab(sub_nb, 'sim')
        self.trades_tree_replay, self.trades_count_lbl_replay = \
            self._build_trades_subtab(sub_nb, 'replay')

        # Sub-aba SNAPSHOTS (telemetria periodica) — diagnostico geral
        snap_tab = tk.Frame(sub_nb, bg='#0a0a14')
        snap_cols = ('ts', 'mode', 'symbol', 'open', 'wins',
                      'losses', 'real_pos', 'balance', 'profit')
        self.snap_tree = ttk.Treeview(snap_tab, columns=snap_cols,
                                        show='headings', height=18)
        widths_s = {'ts': 130, 'mode': 70, 'symbol': 80, 'open': 50,
                    'wins': 50, 'losses': 60, 'real_pos': 60,
                    'balance': 90, 'profit': 80}
        for c in snap_cols:
            self.snap_tree.heading(c, text=c)
            self.snap_tree.column(c, width=widths_s[c], anchor='w')
        snap_vsb = ttk.Scrollbar(snap_tab, orient='vertical',
                                  command=self.snap_tree.yview)
        self.snap_tree.configure(yscrollcommand=snap_vsb.set)
        snap_vsb.pack(side='right', fill='y')
        self.snap_tree.pack(fill='both', expand=True, padx=4, pady=4)
        self.snap_tree.bind('<Double-1>', self._on_snapshot_double_click)

        # Sub-aba CONFIGS — settings atuais do user (cores, zoom, presets,
        # estrategias). Le de user_settings.visual_settings_json.
        cfg_tab = self._build_configs_subtab(sub_nb)
        # Sub-aba MUDANCAS — historico de diffs em visual_settings
        # (cliente envia em _save_settings via POST /api/settings_event).
        events_tab = self._build_settings_events_subtab(sub_nb)

        sub_nb.add(self.trades_tree_real.master, text='  TRADES REAL  ')
        sub_nb.add(self.trades_tree_sim.master, text='  TRADES SIM  ')
        sub_nb.add(self.trades_tree_replay.master,
                    text='  TRADES REPLAY  ')
        sub_nb.add(snap_tab, text='  Snapshots  ')
        sub_nb.add(cfg_tab, text='  Configs  ')
        sub_nb.add(events_tab, text='  Mudancas  ')

        return f

    def _build_trades_subtab(self, parent, kind):
        """Cria uma sub-aba de trades (kind='real', 'sim' ou 'replay')."""
        tab = tk.Frame(parent, bg='#0a0a14')
        top = tk.Frame(tab, bg='#0a0a14')
        top.pack(fill='x', pady=2)
        kind_labels = {
            'real': 'REAL (operacao em conta MT5)',
            'sim': 'SIM (operacao simulada/virtual)',
            'replay': 'REPLAY (backtest visual)',
        }
        kind_label = kind_labels.get(kind, kind.upper())
        tk.Label(top,
                 text=f"{kind_label} — Double-click: detalhes",
                 bg='#0a0a14', fg='#888',
                 font=('Consolas', 9, 'italic')).pack(side='left', padx=4)
        # Botoes de delete (so admin tem esse poder)
        source_map = {'real': 'REAL', 'sim': 'SIM', 'replay': 'REPLAY'}
        source = source_map.get(kind, 'REAL')
        tk.Button(
            top, text="🗑 Deletar selecionado",
            bg='#4a1a1a', fg='#ff8866', relief='flat',
            font=('Consolas', 8, 'bold'),
            command=lambda s=source: self._on_delete_trade(s)
        ).pack(side='right', padx=2)
        tk.Button(
            top, text=f"🗑 LIMPAR TODOS ({kind.upper()})",
            bg='#5a0a0a', fg='#ff4444', relief='flat',
            font=('Consolas', 8, 'bold'),
            command=lambda s=source: self._on_clear_all_trades(s)
        ).pack(side='right', padx=2)
        count_lbl = tk.Label(
            top, text="", bg='#0a0a14', fg='#aaa',
            font=('Consolas', 9))
        count_lbl.pack(side='right', padx=8)
        # Filtro COPY only: mostra so trades com strategy LIKE 'COPY:%'
        # (ordens replicadas via copy trading).
        copy_only_var = tk.BooleanVar(value=False)
        if not hasattr(self, '_copy_only_vars'):
            self._copy_only_vars = {}
        self._copy_only_vars[kind] = copy_only_var
        tk.Checkbutton(
            top, text="COPY only", variable=copy_only_var,
            bg='#0a0a14', fg='#88ccff', selectcolor='#1a2a4a',
            activebackground='#0a0a14', activeforeground='#88ccff',
            font=('Consolas', 8, 'bold'),
            command=lambda: self._on_copy_only_toggle()
        ).pack(side='right', padx=4)

        trade_cols = ('opened_at', 'symbol', 'dir', 'mode', 'mt5_server',
                       'login', 'entry', 'tp', 'sl', 'result',
                       'closed_price', 'pnl_usd', 'strategy')
        tree = ttk.Treeview(
            tab, columns=trade_cols, show='headings', height=18)
        widths = {
            'opened_at': 130, 'symbol': 80, 'dir': 50, 'mode': 60,
            'mt5_server': 100, 'login': 80, 'entry': 80, 'tp': 80,
            'sl': 80, 'result': 60, 'closed_price': 80, 'pnl_usd': 70,
            'strategy': 200,
        }
        labels = {
            'opened_at': 'Aberto em', 'symbol': 'Ativo', 'dir': 'Dir',
            'mode': 'Modo', 'mt5_server': 'MT5 Server',
            'login': 'Conta', 'entry': 'Entry', 'tp': 'TP',
            'sl': 'SL', 'result': 'Result', 'closed_price': 'Saida',
            'pnl_usd': 'PnL US$', 'strategy': 'Estrategia',
        }
        for c in trade_cols:
            tree.heading(c, text=labels[c])
            tree.column(c, width=widths[c], anchor='w')
        # Tags pra colorir por result
        tree.tag_configure('win', foreground=THEME['success'])
        tree.tag_configure('loss', foreground=THEME['danger'])
        tree.tag_configure('open', foreground=THEME['warn'])
        vsb = ttk.Scrollbar(tab, orient='vertical', command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side='right', fill='y')
        tree.pack(fill='both', expand=True)
        tree.bind('<Double-1>', self._on_trade_double_click)
        return tree, count_lbl

    def _build_configs_subtab(self, parent):
        """Aba CONFIGS — settings atuais do user (parsed do
        user_settings.visual_settings_json). Estrutura em arvore:
        categoria > campo > valor. Cores mostram preview colorido."""
        tab = tk.Frame(parent, bg='#0a0a14')
        top = tk.Frame(tab, bg='#0a0a14')
        top.pack(fill='x', pady=2)
        tk.Label(
            top,
            text="CONFIGS DO USUARIO — settings atuais (visual_settings.json)",
            bg='#0a0a14', fg='#888',
            font=('Consolas', 9, 'italic')).pack(side='left', padx=4)
        self.configs_count_lbl = tk.Label(
            top, text="", bg='#0a0a14', fg='#aaa',
            font=('Consolas', 9))
        self.configs_count_lbl.pack(side='right', padx=8)

        # Tree com columns: categoria/campo, valor, hint
        cfg_cols = ('campo', 'valor', 'tipo')
        self.configs_tree = ttk.Treeview(
            tab, columns=cfg_cols, show='tree headings', height=20)
        self.configs_tree.heading('#0', text='Categoria')
        self.configs_tree.column('#0', width=180, anchor='w')
        widths_c = {'campo': 180, 'valor': 280, 'tipo': 80}
        for col in cfg_cols:
            self.configs_tree.heading(col, text=col.upper())
            self.configs_tree.column(col, width=widths_c[col], anchor='w')
        vsb = ttk.Scrollbar(tab, orient='vertical',
                             command=self.configs_tree.yview)
        self.configs_tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side='right', fill='y')
        self.configs_tree.pack(fill='both', expand=True, padx=4, pady=4)
        return tab

    def _load_configs_for_user(self, user_id):
        """Popula a aba CONFIGS com visual_settings + strategies do user."""
        if not hasattr(self, 'configs_tree'):
            return
        for item in self.configs_tree.get_children():
            self.configs_tree.delete(item)
        try:
            conn = get_db()
            row = conn.execute(
                "SELECT visual_settings_json, strategies_json, updated_at "
                "FROM user_settings WHERE user_id=?",
                (user_id,)).fetchone()
            conn.close()
        except Exception as e:
            self.configs_count_lbl.config(text=f"erro: {e}")
            return
        if not row:
            self.configs_count_lbl.config(
                text="sem dados (user nao enviou telemetria ainda)")
            return
        try:
            vs = json.loads(row['visual_settings_json']) \
                if row['visual_settings_json'] else {}
        except Exception:
            vs = {}
        try:
            strats = json.loads(row['strategies_json']) \
                if row['strategies_json'] else []
        except Exception:
            strats = []

        # Agrupa keys em categorias legiveis
        groups = {
            'Zoom & Navegacao': [
                'zoom_x', 'zoom_y', 'view_count', 'sens_h', 'sens_v',
                'forming_margin'],
            'Display': [
                'cluster_display_mode', 'marker_font_size',
                'level_font_size', 'show_speedometer', 'show_bid_ask_band'],
            'Step / Delta': [
                'default_step', 'default_delta', 'current_step',
                'current_delta', 'step_delta_presets',
                'active_step_delta_preset', 'step_equals_spread'],
            'Modo Real': [
                'sim_real_mode', 'sim_real_lot', 'show_real_positions',
                'real_pos_interval', 'sim_realtime_tpsl'],
            'Auto / Protecoes': [
                'auto_adjust', 'spread_adjust', 'speed_protect',
                'speed_threshold', 'spread_threshold',
                'auto_adjust_target_speed', 'real_schedule_enabled',
                'real_schedule_windows'],
            'Replay': [
                'replay_zoom_preset', 'replay_lot'],
            'Performance': [
                'poll_sec', 'draw_debounce_ms', 'direct_draw',
                'popup_realtime'],
            'Cores': [],   # special — populated below
            'Alphas': [],  # special — populated below
            'Boleta EST': ['boleta_est_presets'],
            'Outros': [],  # fallback pra keys nao mapeadas
        }
        # All keys ja consumidas pelos grupos acima
        consumed = set()
        for v in groups.values():
            consumed.update(v)
        consumed.update(['colors', 'alphas', 'analysis'])

        def _fmt_value(v):
            """Formata valor pra display compacto."""
            if v is None:
                return '(nao definido)'
            if isinstance(v, bool):
                return 'sim' if v else 'nao'
            if isinstance(v, (int, float)):
                return str(v)
            if isinstance(v, str):
                return v[:80] + ('...' if len(v) > 80 else '')
            if isinstance(v, list):
                return f'[{len(v)} item(s)]'
            if isinstance(v, dict):
                return f'{{{len(v)} chave(s)}}'
            return str(v)[:80]

        def _type_label(v):
            if isinstance(v, bool):
                return 'bool'
            if isinstance(v, int):
                return 'int'
            if isinstance(v, float):
                return 'float'
            if isinstance(v, str):
                return 'str'
            if isinstance(v, list):
                return 'list'
            if isinstance(v, dict):
                return 'dict'
            return type(v).__name__

        # Insere grupos
        for cat, keys in groups.items():
            if cat in ('Cores', 'Alphas'):
                continue  # tratados abaixo
            cat_id = self.configs_tree.insert(
                '', 'end', text=cat, values=('', '', ''),
                tags=('category',), open=True)
            for k in keys:
                if k not in vs:
                    continue
                self.configs_tree.insert(
                    cat_id, 'end', text='',
                    values=(k, _fmt_value(vs[k]), _type_label(vs[k])))
        # Cores
        colors = vs.get('colors') or {}
        if colors:
            cat_id = self.configs_tree.insert(
                '', 'end', text='Cores',
                values=(f'{len(colors)} cor(es)', '', ''),
                tags=('category',))
            for k, v in sorted(colors.items()):
                self.configs_tree.insert(
                    cat_id, 'end', text='',
                    values=(k, str(v), 'cor'))
        # Alphas
        alphas = vs.get('alphas') or {}
        if alphas:
            cat_id = self.configs_tree.insert(
                '', 'end', text='Alphas',
                values=(f'{len(alphas)} alpha(s)', '', ''),
                tags=('category',))
            for k, v in sorted(alphas.items()):
                self.configs_tree.insert(
                    cat_id, 'end', text='',
                    values=(k, str(v), 'float'))
        # Estrategias
        if strats:
            cat_id = self.configs_tree.insert(
                '', 'end', text='Estrategias',
                values=(f'{len(strats)} estrategia(s)', '', ''),
                tags=('category',), open=True)
            for s in strats:
                if not isinstance(s, dict):
                    continue
                name = s.get('name', '(sem nome)')
                enabled = s.get('enabled', True)
                direction = s.get('direction', '?')
                n_conds = len(s.get('conditions') or [])
                status = 'on' if enabled else 'off'
                self.configs_tree.insert(
                    cat_id, 'end', text='',
                    values=(name, f'{direction} | {n_conds} cond(s)', status))
        # Outros (keys nao mapeadas)
        unmapped = [k for k in vs.keys() if k not in consumed]
        if unmapped:
            cat_id = self.configs_tree.insert(
                '', 'end', text='Outros',
                values=(f'{len(unmapped)} key(s) nao categorizadas', '', ''),
                tags=('category',))
            for k in sorted(unmapped):
                self.configs_tree.insert(
                    cat_id, 'end', text='',
                    values=(k, _fmt_value(vs[k]), _type_label(vs[k])))

        # Status no count_lbl
        ts_updated = row['updated_at'] or 0
        self.configs_count_lbl.config(
            text=(f"ultima atualizacao: {fmt_ts(ts_updated)} | "
                  f"{len(vs)} keys | {len(strats)} estrategias"))

        # Configura tag pra categorias (cor diferente)
        self.configs_tree.tag_configure(
            'category', background=THEME['panel_alt'],
            foreground=THEME['accent'])

    def _build_settings_events_subtab(self, parent):
        """Aba MUDANCAS — historico de diffs em visual_settings.
        Cliente envia via POST /api/settings_event quando user salva
        config. Admin ve cronologia 'campo X mudou de A pra B em T'."""
        tab = tk.Frame(parent, bg='#0a0a14')
        top = tk.Frame(tab, bg='#0a0a14')
        top.pack(fill='x', pady=2)
        tk.Label(
            top,
            text="MUDANCAS DE CONFIG — historico de diffs (cliente envia ao salvar)",
            bg='#0a0a14', fg='#888',
            font=('Consolas', 9, 'italic')).pack(side='left', padx=4)
        self.events_count_lbl = tk.Label(
            top, text="", bg='#0a0a14', fg='#aaa',
            font=('Consolas', 9))
        self.events_count_lbl.pack(side='right', padx=8)

        ev_cols = ('ts', 'field', 'old', 'new', 'source')
        self.events_tree = ttk.Treeview(
            tab, columns=ev_cols, show='headings', height=20)
        widths_e = {'ts': 130, 'field': 220, 'old': 200, 'new': 200,
                    'source': 100}
        labels_e = {'ts': 'Quando', 'field': 'Campo', 'old': 'Antes',
                    'new': 'Depois', 'source': 'Fonte'}
        for col in ev_cols:
            self.events_tree.heading(col, text=labels_e[col])
            self.events_tree.column(col, width=widths_e[col], anchor='w')
        vsb = ttk.Scrollbar(tab, orient='vertical',
                             command=self.events_tree.yview)
        self.events_tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side='right', fill='y')
        self.events_tree.pack(fill='both', expand=True, padx=4, pady=4)
        return tab

    def _load_settings_events_for_user(self, user_id):
        """Popula a aba MUDANCAS com eventos do user (mais recentes
        primeiro). Le direto de settings_events via SQL — endpoint
        /api/admin/settings_events tambem disponivel pra clientes externos."""
        if not hasattr(self, 'events_tree'):
            return
        for item in self.events_tree.get_children():
            self.events_tree.delete(item)
        try:
            ensure_settings_events_table()
            conn = get_db()
            rows = conn.execute(
                "SELECT ts, field_path, old_value, new_value, source "
                "FROM settings_events WHERE user_id=? "
                "ORDER BY ts DESC LIMIT 500",
                (user_id,)).fetchall()
            conn.close()
        except Exception as e:
            self.events_count_lbl.config(text=f"erro: {e}")
            return

        def _fmt_jsonval(s):
            """Renderiza valor JSON-serializado de forma compacta."""
            if s is None:
                return '-'
            try:
                v = json.loads(s)
            except Exception:
                return str(s)[:60]
            if isinstance(v, bool):
                return 'sim' if v else 'nao'
            if isinstance(v, (int, float)):
                return str(v)
            if isinstance(v, str):
                return v[:60]
            if isinstance(v, list):
                return f'[{len(v)} item(s)]'
            if isinstance(v, dict):
                return f'{{{len(v)} chave(s)}}'
            return str(v)[:60]

        for r in rows:
            self.events_tree.insert('', 'end', values=(
                fmt_ts(r['ts']),
                r['field_path'],
                _fmt_jsonval(r['old_value']),
                _fmt_jsonval(r['new_value']),
                r['source'] or 'visual_settings',
            ))
        self.events_count_lbl.config(
            text=f"{len(rows)} evento(s) — mais recentes primeiro")

    def _refresh_users(self):
        if not DB_PATH.exists():
            return
        # Preserva selecao e scroll position pra nao "pular" durante
        # auto-refresh
        prev_sel_user = None
        try:
            sel = self.user_tree.selection()
            if sel:
                prev_sel_user = self.user_tree.item(
                    sel[0], 'values')[1]  # index 1 = user_id (apos online)
        except Exception:
            pass
        for item in self.user_tree.get_children():
            self.user_tree.delete(item)
        try:
            conn = get_db()
            # User + licenses + ULTIMO HEARTBEAT (mais recente entre
            # licencas do mesmo user) + ultimo snapshot/mode.
            #
            # Importante: nao usar MAX(payload_json), porque isso pega o
            # maior texto JSON, nao o payload da maior ts. As subqueries
            # abaixo buscam o snapshot realmente mais recente.
            rows = conn.execute("""
                SELECT l.user_id,
                       COUNT(DISTINCT l.id) as num_lic,
                       MAX(l.last_heartbeat_at) as last_hb,
                       (
                         SELECT s2.ts FROM snapshots s2
                         WHERE s2.user_id = l.user_id
                         ORDER BY s2.ts DESC, s2.id DESC
                         LIMIT 1
                       ) as last_ts,
                       (
                         SELECT s2.payload_json FROM snapshots s2
                         WHERE s2.user_id = l.user_id
                         ORDER BY s2.ts DESC, s2.id DESC
                         LIMIT 1
                       ) as last_payload
                FROM licenses l
                GROUP BY l.user_id
                ORDER BY MAX(l.last_heartbeat_at) DESC,
                          last_ts DESC
            """).fetchall()
            conn.close()
        except Exception:
            return
        now = int(time.time())
        # Thresholds: <45s = online, <90s = recente, >90s = offline.
        # Heartbeat client roda a cada 30s. 45s tolera 1.5x = 1 hb perdido.
        # 90s = 3 hbs perdidos = user fechou app. Antes era 60s/300s e
        # demorava 2-3min pra mostrar offline.
        # Simbolos distintos por estado: online (cheio), recente (meio),
        # offline (vazio) — antes online e recent usavam mesmo dot.
        ONLINE_THRESHOLD = 45
        RECENT_THRESHOLD = 90
        n_online = 0
        for r in rows:
            mode = '-'
            shutdown = False
            last_ts = r['last_ts'] or 0
            if r['last_payload']:
                try:
                    p = json.loads(r['last_payload'])
                    mode = p.get('mode', '-')
                    shutdown = bool(p.get('shutdown'))
                except Exception:
                    pass
            last_hb = r['last_hb'] or 0
            ago = now - last_hb if last_hb else 999999
            # Como a tela agrupa por user_id, pode haver mais de um hardware
            # no mesmo user. So considera shutdown se ele for tao recente
            # quanto o ultimo heartbeat; se outro PC mandou heartbeat depois,
            # o user continua online.
            shutdown_effective = (
                shutdown and last_ts and (not last_hb or last_ts >= last_hb - 5)
            )
            if shutdown_effective:
                online_dot = '○'  # cliente fechou normalmente
                tag = 'offline'
            elif ago < ONLINE_THRESHOLD:
                online_dot = '●'  # cheio verde
                tag = 'online'
                n_online += 1
            elif ago < RECENT_THRESHOLD:
                online_dot = '◐'  # meio-cheio amarelo (transicao)
                tag = 'recent'
            else:
                online_dot = '○'  # vazio (offline)
                tag = 'offline'
            # Last seen: usa shutdown snapshot quando existe; senao usa
            # heartbeat (mais frequente que snapshot).
            seen_ts = last_ts if shutdown_effective and last_ts else last_hb
            seen_ago = now - seen_ts if seen_ts else 999999
            seen_prefix = 'fechou ' if shutdown_effective else ''
            if seen_ts:
                if seen_ago < 60:
                    last_seen = f"{seen_prefix}{seen_ago}s atras"
                elif seen_ago < 3600:
                    last_seen = f"{seen_prefix}{seen_ago // 60}min atras"
                elif seen_ago < 86400:
                    last_seen = f"{seen_prefix}{seen_ago // 3600}h atras"
                else:
                    last_seen = fmt_ts(seen_ts)
            else:
                last_seen = '(nunca)'
            self.user_tree.insert('', 'end', values=(
                online_dot,
                r['user_id'],
                r['num_lic'],
                last_seen,
                mode,
            ), tags=(tag,))
        # Restaura selecao
        if prev_sel_user:
            try:
                for item in self.user_tree.get_children():
                    if self.user_tree.item(item, 'values')[1] == prev_sel_user:
                        self.user_tree.selection_set(item)
                        break
            except Exception:
                pass
        # Badge no header: "X online"
        try:
            self.online_lbl.config(
                text=f"● {n_online} online",
                bg=THEME['success_bg'] if n_online > 0 else THEME['field'],
                fg=THEME['success'] if n_online > 0 else THEME['muted'])
        except Exception:
            pass

    def _auto_refresh_users(self):
        """Refresh periodico da lista de users (a cada 5s) — atualiza
        status online sem precisar clicar em Refresh.

        Antes era 10s mas user reclamou que precisava clicar Atualizar
        pra ver offline. 5s e baixo overhead (1 SQL query simples) e
        match com online threshold de 45s (3 refreshes ate marcar).

        TAMBEM refresca o detalhe do user selecionado (trades, snapshots,
        licencas). Sem isso, trades novos do user nao apareciam ate o
        admin clicar de novo no user."""
        try:
            self._refresh_users()
        except Exception:
            pass
        # Refresh do detalhe do user selecionado (se houver). Caro pra
        # snapshots (100 rows) mas SQLite handle isso em <10ms.
        try:
            if hasattr(self, 'user_tree') and self.user_tree.selection():
                self._on_user_selected()
        except Exception:
            pass
        try:
            self.root.after(5000, self._auto_refresh_users)
        except Exception:
            pass

    def _on_user_selected(self, _evt=None):
        sel = self.user_tree.selection()
        if not sel:
            return
        # values: (online_dot, user_id, licenses, last_seen, mode)
        user_id = self.user_tree.item(sel[0], 'values')[1]
        # Detalhes do user
        try:
            conn = get_db()
            licenses = conn.execute(
                "SELECT id, key, tier, expires_at, hardware_hash, "
                "activated_at, revoked FROM licenses WHERE user_id=?",
                (user_id,)).fetchall()
            snaps = conn.execute(
                "SELECT id, ts, payload_json FROM snapshots "
                "WHERE user_id=? ORDER BY ts DESC LIMIT 100",
                (user_id,)).fetchall()
            conn.close()
        except Exception as e:
            self.user_detail_lbl.config(text=f"Erro: {e}")
            return

        lines = [f"USER: {user_id}", "", "LICENCAS:"]
        for r in licenses:
            hw = (r['hardware_hash'][:12] + '...') if r['hardware_hash'] \
                else '(nao ativada)'
            rev = ' [REVOGADA]' if r['revoked'] else ''
            lines.append(f"  #{r['id']} {r['tier']} expira {fmt_ts(r['expires_at'])} "
                         f"hw={hw}{rev}")
        self.user_detail_lbl.config(text='\n'.join(lines))

        # Snapshots na tree
        for item in self.snap_tree.get_children():
            self.snap_tree.delete(item)
        for s in snaps:
            try:
                p = json.loads(s['payload_json'])
            except Exception:
                p = {}
            stats = p.get('stats', {})
            acc = p.get('account') or {}
            self.snap_tree.insert('', 'end', values=(
                fmt_ts(s['ts']),
                p.get('mode', '-'),
                p.get('symbol', '-'),
                stats.get('open', 0),
                stats.get('wins', 0),
                stats.get('losses', 0),
                p.get('real_positions_count', 0),
                f"{acc.get('balance', '-'):,.2f}" if acc.get('balance') else '-',
                f"{acc.get('profit', 0):+.2f}" if acc.get('profit') else '-',
            ), tags=(str(s['id']),))

        # Trades na tree (carrega do server)
        self._current_user_id = user_id
        self._load_trades_for_user(user_id)
        # Configs do user (visual_settings + strategies)
        self._load_configs_for_user(user_id)
        # Historico de mudancas em settings (diff events)
        self._load_settings_events_for_user(user_id)

    def _load_trades_for_user(self, user_id):
        """Popula as 3 trees (REAL, SIM, REPLAY) com trades do usuario."""
        if not hasattr(self, 'trades_tree_real'):
            return
        # Carrega cada source na sua tree
        self._populate_trades(user_id, 'REAL',
                               self.trades_tree_real,
                               self.trades_count_lbl_real)
        if hasattr(self, 'trades_tree_sim'):
            self._populate_trades(user_id, 'SIM',
                                   self.trades_tree_sim,
                                   self.trades_count_lbl_sim)
        self._populate_trades(user_id, 'REPLAY',
                               self.trades_tree_replay,
                               self.trades_count_lbl_replay)

    def _on_copy_only_toggle(self):
        """Recarrega trades quando o checkbox COPY only muda."""
        uid = getattr(self, '_current_user_id', None)
        if uid:
            self._load_trades_for_user(uid)

    def _populate_trades(self, user_id, source, tree, count_lbl):
        """Helper: popula 1 tree com trades filtrados por source.
        Aplica filtro COPY only se o checkbox da sub-aba estiver marcado."""
        for item in tree.get_children():
            tree.delete(item)
        # Determina se filtro COPY esta ativo pra essa sub-aba
        kind_map = {'REAL': 'real', 'SIM': 'sim', 'REPLAY': 'replay'}
        kind = kind_map.get(source, 'real')
        copy_only = False
        try:
            var = (self._copy_only_vars or {}).get(kind)
            copy_only = bool(var.get()) if var is not None else False
        except Exception:
            copy_only = False
        where = "user_id=? AND log_source=?"
        params = [user_id, source]
        if copy_only:
            where += " AND strategy LIKE 'COPY:%'"
        try:
            conn = get_db()
            rows = conn.execute(
                f"SELECT id, opened_at, symbol, direction, mode, "
                f"mt5_server, mt5_login, entry, tp, sl, result, "
                f"closed_price, pnl_usd, strategy "
                f"FROM trades WHERE {where} "
                f"ORDER BY opened_at DESC LIMIT 500",
                params).fetchall()
            conn.close()
        except Exception as e:
            count_lbl.config(text=f"Erro: {e}")
            return

        n_win = n_loss = n_open = 0
        total_pnl = 0.0
        for r in rows:
            res = (r['result'] or 'OPEN').upper()
            if res == 'WIN':
                n_win += 1
                tag = 'win'
            elif res == 'LOSS':
                n_loss += 1
                tag = 'loss'
            else:
                n_open += 1
                tag = 'open'
            try:
                if r['pnl_usd'] is not None:
                    total_pnl += float(r['pnl_usd'])
            except (TypeError, ValueError):
                pass
            entry = r['entry']
            tp = r['tp']
            sl = r['sl']
            cp = r['closed_price']
            pnl = r['pnl_usd']
            tree.insert('', 'end', values=(
                r['opened_at'] or '-',
                r['symbol'] or '-',
                r['direction'] or '-',
                r['mode'] or '-',
                r['mt5_server'] or '-',
                r['mt5_login'] or '-',
                f"{entry:.5f}" if entry is not None else '-',
                f"{tp:.5f}" if tp is not None else '-',
                f"{sl:.5f}" if sl is not None else '-',
                res,
                f"{cp:.5f}" if cp is not None else '-',
                f"{pnl:+.2f}" if pnl is not None else '-',
                r['strategy'] or '-',
            ), tags=(tag, r['id']))
        wr = (n_win / (n_win + n_loss) * 100) if (n_win + n_loss) > 0 else 0
        count_lbl.config(
            text=f"Total: {len(rows)} | W:{n_win} L:{n_loss} "
                 f"O:{n_open} | WR:{wr:.0f}% | PnL:${total_pnl:+.2f}")

    def _on_delete_trade(self, source):
        """Deleta o trade selecionado (na sub-aba REAL, SIM ou REPLAY).
        IMPORTANTE: tambem cria TOMBSTONE em deleted_trades pra que o
        cliente nao ressuscite o trade ao enviar telemetria."""
        tree_map = {
            'REAL': self.trades_tree_real,
            'SIM': getattr(self, 'trades_tree_sim', None),
            'REPLAY': self.trades_tree_replay,
        }
        tree = tree_map.get(source) or self.trades_tree_real
        sel = tree.selection()
        if not sel:
            messagebox.showwarning("Selecao",
                                    "Selecione um trade primeiro")
            return
        tags = tree.item(sel[0], 'tags')
        if len(tags) < 2:
            return
        trade_id = tags[1]
        if not messagebox.askyesno(
                "Deletar trade?",
                f"Deletar PERMANENTEMENTE o trade:\n  {trade_id}\n\n"
                "Acao nao pode ser desfeita."):
            return
        try:
            conn = get_db()
            # Pega user_id antes de deletar (pra criar tombstone)
            row = conn.execute(
                "SELECT user_id FROM trades WHERE id=?",
                (trade_id,)).fetchone()
            user_id_for_tomb = row['user_id'] if row else None
            conn.execute("DELETE FROM trades WHERE id=?", (trade_id,))
            # TOMBSTONE: cliente nao vai ressuscitar via telemetria
            if user_id_for_tomb:
                conn.execute(
                    "INSERT OR IGNORE INTO deleted_trades "
                    "(id, user_id, deleted_at) VALUES (?,?,?)",
                    (trade_id, user_id_for_tomb, int(time.time())))
            conn.commit()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        # Recarrega tabela
        user_id = self._selected_user_id()
        if user_id:
            self._load_trades_for_user(user_id)

    def _on_clear_all_trades(self, source):
        """Deleta TODOS os trades de uma fonte (REAL, SIM ou REPLAY).
        IMPORTANTE: cria TOMBSTONES pra cliente nao ressuscitar via
        telemetria (sync_trades_diff vai removê-los do log local)."""
        user_id = self._selected_user_id()
        if not user_id:
            return
        # Conta primeiro
        try:
            conn = get_db()
            n = conn.execute(
                "SELECT COUNT(*) FROM trades "
                "WHERE user_id=? AND log_source=?",
                (user_id, source)).fetchone()[0]
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        if n == 0:
            messagebox.showinfo(
                "Sem trades",
                f"Usuario '{user_id}' nao tem trades {source}.")
            return
        if not messagebox.askyesno(
                f"LIMPAR TODOS trades {source}?",
                f"Deletar PERMANENTEMENTE {n} trade(s) {source} de "
                f"'{user_id}'?\n\nAcao nao pode ser desfeita."):
            return
        if not messagebox.askyesno(
                "Confirmar",
                f"Ultima chance — DELETE PERMANENTE de {n} trades?",
                icon='warning'):
            return
        try:
            conn = get_db()
            # Pega IDs antes de deletar (pra criar tombstones)
            ids = [r['id'] for r in conn.execute(
                "SELECT id FROM trades "
                "WHERE user_id=? AND log_source=?",
                (user_id, source)).fetchall()]
            conn.execute(
                "DELETE FROM trades WHERE user_id=? AND log_source=?",
                (user_id, source))
            # TOMBSTONES: cliente nao vai ressuscitar via telemetria
            now_ts = int(time.time())
            for tid in ids:
                conn.execute(
                    "INSERT OR IGNORE INTO deleted_trades "
                    "(id, user_id, deleted_at) VALUES (?,?,?)",
                    (tid, user_id, now_ts))
            conn.commit()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        self._load_trades_for_user(user_id)
        self.status_lbl.config(
            text=f"● {n} trades {source} deletados (tombstones criados)",
            bg=THEME['danger_bg'],
            fg=THEME['danger'])
        self.root.after(2500, self._update_status)

    def _on_trade_double_click(self, evt=None):
        """Abre janela com payload completo do trade selecionado.

        Detecta qual tree disparou (REAL, SIM ou REPLAY) via evt.widget.
        Botao 'Abrir no Inspector' agora funcional — dispara Engine_master
        em modo offline read-only com a UI exata do user.
        """
        # Identifica qual tree disparou
        tree = evt.widget if evt else self.trades_tree_real
        sel = tree.selection()
        if not sel:
            return
        tags = tree.item(sel[0], 'tags')
        if len(tags) < 2:
            return
        trade_id = tags[1]
        try:
            conn = get_db()
            row = conn.execute(
                "SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        if not row:
            messagebox.showerror("Erro", f"Trade {trade_id} nao existe")
            return
        TradeDetailDialog(self.root, dict(row))

    def _selected_user_id(self):
        sel = self.user_tree.selection()
        if not sel:
            messagebox.showwarning("Selecao", "Selecione um usuario primeiro")
            return None
        vals = self.user_tree.item(sel[0], 'values')
        # values: (online_dot, user_id, licenses, last_seen, mode)
        return vals[1] if vals and len(vals) > 1 else None

    def _on_delete_user(self):
        """Deleta TUDO do usuario: licencas + ativacoes + snapshots."""
        user_id = self._selected_user_id()
        if not user_id:
            return
        # Conta o que vai apagar pra mostrar no aviso
        try:
            conn = get_db()
            n_lic = conn.execute(
                "SELECT COUNT(*) FROM licenses WHERE user_id=?",
                (user_id,)).fetchone()[0]
            n_snap = conn.execute(
                "SELECT COUNT(*) FROM snapshots WHERE user_id=?",
                (user_id,)).fetchone()[0]
            n_act = conn.execute(
                "SELECT COUNT(*) FROM activations a "
                "JOIN licenses l ON a.license_id=l.id "
                "WHERE l.user_id=?", (user_id,)).fetchone()[0]
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", f"Lendo DB: {e}")
            return
        if not messagebox.askyesno(
                "DELETAR USUARIO?",
                f"DELETAR PERMANENTEMENTE o usuario '{user_id}'?\n\n"
                f"Sera removido:\n"
                f"  - {n_lic} licenca(s)\n"
                f"  - {n_act} ativacao(oes)\n"
                f"  - {n_snap} snapshot(s) de telemetria\n\n"
                f"Tem certeza?"):
            return
        if not messagebox.askyesno(
                "Confirmar DELETE TOTAL",
                f"Ultima chance — DELETE PERMANENTE de '{user_id}'?",
                icon='warning'):
            return
        try:
            conn = get_db()
            # Apaga ativacoes (precisa fazer antes pq tem FK)
            conn.execute(
                "DELETE FROM activations WHERE license_id IN "
                "(SELECT id FROM licenses WHERE user_id=?)", (user_id,))
            conn.execute("DELETE FROM licenses WHERE user_id=?", (user_id,))
            conn.execute("DELETE FROM snapshots WHERE user_id=?", (user_id,))
            conn.commit()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        # Limpa UI
        self.user_detail_lbl.config(text="(usuario deletado)")
        for item in self.snap_tree.get_children():
            self.snap_tree.delete(item)
        self._refresh_users()
        self._refresh_licenses()

    def _on_open_admin_view(self):
        """Abre MetaCluster do admin com configs/logs do usuario.

        Fluxo:
        1. Le visual_settings + strategies + entry_log + replay_log do user
           da DB (populados pela telemetria).
        2. Salva tudo num arquivo JSON temp.
        3. Spawna `python Engine_master.py --admin-view <file>` em subprocess.
        4. Engine_master abre UI normal mas read-only, com configs do user
           pre-aplicadas e logs apontados pros do user.

        Admin pode entao usar o LOG / LOG REPLAY normal do MetaCluster pra
        navegar pelas entradas — clique abre cluster do dia (mesma UX
        que o user tem).
        """
        import tempfile
        import subprocess
        import sys as _sys
        user_id = self._selected_user_id()
        if not user_id:
            return

        # Carrega visual_settings + strategies do server
        user_visual = None
        strategies = None
        username = ''
        try:
            conn = get_db()
            row = conn.execute(
                "SELECT visual_settings_json, strategies_json "
                "FROM user_settings WHERE user_id=?",
                (user_id,)).fetchone()
            if row:
                if row['visual_settings_json']:
                    user_visual = json.loads(row['visual_settings_json'])
                if row['strategies_json']:
                    strategies = json.loads(row['strategies_json'])
            row2 = conn.execute(
                "SELECT username FROM licenses WHERE user_id=? LIMIT 1",
                (user_id,)).fetchone()
            if row2:
                username = row2['username'] or ''
            # Constroi os 3 logs (REAL, SIM e REPLAY) a partir da tabela trades
            real_lines = []
            sim_lines = []
            replay_lines = []
            for r in conn.execute(
                "SELECT log_source, payload_json FROM trades "
                "WHERE user_id=? ORDER BY opened_at ASC",
                (user_id,)).fetchall():
                src = r['log_source'] or 'REAL'
                pj = r['payload_json'] or ''
                if src == 'REAL':
                    real_lines.append(pj)
                elif src == 'SIM':
                    sim_lines.append(pj)
                elif src == 'REPLAY':
                    replay_lines.append(pj)
            conn.close()
        except Exception as e:
            messagebox.showerror("Admin View", f"Erro lendo DB: {e}")
            return

        if (not user_visual and not strategies and not real_lines
                and not sim_lines and not replay_lines):
            if not messagebox.askyesno(
                    "Sem dados",
                    f"Usuario '{user_id}' nao tem visual_settings, "
                    f"strategies nem trades salvos no server.\n\n"
                    f"O MetaCluster vai abrir sem configs do user.\n"
                    f"Continuar mesmo assim?"):
                return

        # Carrega clusters do user (snapshots por symbol/date) — pra
        # admin-view OFFLINE renderizar chart sem MT5.
        clusters_by_date = {}
        try:
            conn = get_db()
            rows = conn.execute(
                "SELECT symbol, date, payload_json, symbol_info_json "
                "FROM user_clusters WHERE user_id=?",
                (user_id,)).fetchall()
            conn.close()
            for r in rows:
                try:
                    sym = r['symbol']
                    dt = r['date']
                    payload = json.loads(r['payload_json'])
                    sym_info = (json.loads(r['symbol_info_json'])
                                 if r['symbol_info_json'] else {})
                    clusters_by_date.setdefault(sym, {})[dt] = {
                        'clusters': payload.get('clusters', []),
                        'symbol_info': sym_info,
                    }
                except Exception:
                    continue
        except Exception as e:
            print(f"[ADMIN-VIEW] erro carregando clusters: {e}")

        export = {
            'user_id': user_id,
            'username': username or user_id,
            'visual_settings': user_visual or {},
            'strategies': strategies or [],
            'entry_log_jsonl': '\n'.join(real_lines),
            'sim_log_jsonl': '\n'.join(sim_lines),
            'replay_log_jsonl': '\n'.join(replay_lines),
            'clusters_by_date': clusters_by_date,
            # Pra lazy-load de outros dias quando admin clicar no log:
            'server_url': f'http://localhost:{self.runner.port}',
            'admin_token': self.admin_token,
        }
        try:
            tmp = tempfile.NamedTemporaryFile(
                mode='w', suffix='_admin_view.json',
                prefix='metacluster_', delete=False, encoding='utf-8')
            json.dump(export, tmp, ensure_ascii=False, indent=2)
            tmp.close()
            tmp_path = tmp.name
        except Exception as e:
            messagebox.showerror("Admin View",
                                  f"Erro criando arquivo temp: {e}")
            return

        engine_path = HERE.parent / 'Engine_master.py'
        if not engine_path.exists():
            messagebox.showerror(
                "Admin View",
                f"Engine_master.py nao encontrado em {engine_path}.")
            return

        # Usa python.exe (NAO pythonw) pra capturar erros se algo
        # crashar — admin precisa de visibilidade. Janela CMD aparece
        # mas e util pra debug. (Pra producao, trocar pra pythonw.)
        py_exe = _sys.executable

        # Captura stdout+stderr num arquivo log pra admin debugar
        log_path = HERE / f'admin_view_{user_id}.log'
        try:
            log_file = open(log_path, 'w', encoding='utf-8')
        except Exception:
            log_file = None

        try:
            cmd = [py_exe, str(engine_path), '--admin-view', tmp_path]
            print(f"[ADMIN-VIEW] disparando: {' '.join(cmd)}")
            print(f"[ADMIN-VIEW] cwd: {engine_path.parent}")
            print(f"[ADMIN-VIEW] log: {log_path}")
            proc = subprocess.Popen(
                cmd,
                cwd=str(engine_path.parent),
                stdout=log_file or subprocess.DEVNULL,
                stderr=subprocess.STDOUT if log_file else subprocess.DEVNULL,
                creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP |
                                getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    if hasattr(subprocess, 'CREATE_NEW_PROCESS_GROUP')
                    else 0)
            # Aguarda 2s pra detectar se crashou imediatamente
            self.status_lbl.config(
                text=f"● disparando admin view de '{username or user_id}'...",
                bg=THEME['primary_bg'],
                fg=THEME['accent_2'])

            def _check_alive():
                rc = proc.poll()
                if rc is None:
                    # Ainda rodando — sucesso
                    self.status_lbl.config(
                        text=f"● admin view aberto (pid {proc.pid})",
                        bg=THEME['success_bg'],
                        fg=THEME['success'])
                    self.root.after(3000, self._update_status)
                else:
                    # Crashou
                    log_content = ''
                    try:
                        if log_file:
                            log_file.close()
                        if log_path.exists():
                            log_content = log_path.read_text(
                                encoding='utf-8', errors='replace')[-2000:]
                    except Exception:
                        pass
                    msg = (f"Admin view CRASHOU (exit code {rc})\n\n"
                           f"Log salvo em:\n{log_path}\n\n"
                           f"Ultimas linhas:\n{log_content[-1500:]}")
                    messagebox.showerror("Admin View — falhou", msg)
                    self.status_lbl.config(text="● admin view falhou",
                                            bg=THEME['danger_bg'],
                                            fg=THEME['danger'])
                    self.root.after(3000, self._update_status)
            self.root.after(2500, _check_alive)
        except Exception as e:
            try:
                if log_file:
                    log_file.close()
            except Exception:
                pass
            import traceback
            tb = traceback.format_exc()
            messagebox.showerror(
                "Admin View",
                f"Erro disparando admin view:\n{e}\n\n"
                f"Traceback:\n{tb[-1000:]}\n\n"
                f"Tente rodar manual:\n"
                f'python "{engine_path}" --admin-view "{tmp_path}"')

    def _on_clear_snapshots(self):
        """Limpa snapshots antigos do usuario selecionado (mantem licenca)."""
        user_id = self._selected_user_id()
        if not user_id:
            return
        try:
            conn = get_db()
            n = conn.execute(
                "SELECT COUNT(*) FROM snapshots WHERE user_id=?",
                (user_id,)).fetchone()[0]
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        if n == 0:
            messagebox.showinfo("Limpar snapshots",
                                f"Usuario '{user_id}' nao tem snapshots")
            return
        if not messagebox.askyesno(
                "Limpar snapshots?",
                f"Remover {n} snapshot(s) do usuario '{user_id}'?\n"
                "(Licenca + ativacoes preservadas. Telemetria comeca do zero.)"):
            return
        try:
            conn = get_db()
            conn.execute("DELETE FROM snapshots WHERE user_id=?", (user_id,))
            conn.commit()
            conn.close()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        self._refresh_users()
        # Re-seleciona pra atualizar painel direito
        # values: (online_dot, user_id, licenses, last_seen, mode)
        for item in self.user_tree.get_children():
            if self.user_tree.item(item, 'values')[1] == user_id:
                self.user_tree.selection_set(item)
                self._on_user_selected()
                break

    def _on_snapshot_double_click(self, _evt=None):
        """Mostra payload completo do snapshot em popup."""
        sel = self.snap_tree.selection()
        if not sel:
            return
        tags = self.snap_tree.item(sel[0], 'tags')
        if not tags:
            return
        sid = int(tags[0])
        try:
            conn = get_db()
            row = conn.execute(
                "SELECT payload_json FROM snapshots WHERE id=?",
                (sid,)).fetchone()
            conn.close()
        except Exception:
            return
        if not row:
            return
        try:
            payload = json.loads(row['payload_json'])
            pretty = json.dumps(payload, indent=2, ensure_ascii=False)
        except Exception:
            pretty = row['payload_json']

        pop = tk.Toplevel(self.root)
        pop.title(f"Snapshot #{sid}")
        pop.geometry("800x600")
        pop.configure(bg='#0a0a14')
        txt = tk.Text(pop, bg='#000000', fg='#cccccc',
                      font=('Consolas', 9), wrap='none')
        txt.insert('1.0', pretty)
        txt.config(state='disabled')
        scroll = tk.Scrollbar(pop, orient='vertical', command=txt.yview)
        txt.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        txt.pack(side='left', fill='both', expand=True)

    # ============================================================
    # TAB 4: Logs
    # ============================================================
    # ============================================================
    # TAB 4: Gamma cache (controle dos arquivos servidos pros clientes)
    # ============================================================
    def _build_tab_gamma(self, parent):
        f = tk.Frame(parent, bg='#0a0a14')

        # Topo: explicacao + acoes
        top = tk.Frame(f, bg='#0a0a14')
        top.pack(fill='x', padx=8, pady=4)
        tk.Label(top,
                 text="ARQUIVOS GAMMA — servidos pros clientes via /api/gamma/...",
                 bg='#0a0a14', fg='#88ccff',
                 font=('Consolas', 10, 'bold')).pack(side='left')
        tk.Button(top, text="🔄 Refresh", bg='#1a3a5a', fg='#88ccff',
                  relief='flat', padx=10, pady=4,
                  command=self._refresh_gamma).pack(side='right', padx=2)
        tk.Button(top, text="📁 Abrir pasta", bg='#1a3a5a', fg='#88ccff',
                  relief='flat', padx=10, pady=4,
                  command=self._open_gamma_dir).pack(side='right', padx=2)
        tk.Button(top, text="🗑 Deletar arquivo", bg='#5a0a0a', fg='#ff4444',
                  relief='flat', padx=10, pady=4,
                  font=('Consolas', 9, 'bold'),
                  command=self._on_delete_gamma).pack(side='right', padx=2)

        # Status do scheduler de gamma + botao "fetch agora"
        sched_box = tk.LabelFrame(
            f, text="Scheduler automatico (server fetch das URLs)",
            bg='#0a0a14', fg='#ffaa00',
            font=('Consolas', 9, 'bold'), padx=10, pady=6)
        sched_box.pack(fill='x', padx=8, pady=4)
        self.gamma_sched_lbl = tk.Label(
            sched_box, text="(carregando...)",
            bg='#0a0a14', fg='#ccc',
            font=('Consolas', 9), justify='left', anchor='w')
        self.gamma_sched_lbl.pack(side='left', fill='x', expand=True)
        tk.Button(sched_box, text="⚡ FETCH AGORA",
                  bg='#1a4a1a', fg='#44ff44', relief='flat',
                  padx=10, pady=4, font=('Consolas', 9, 'bold'),
                  command=self._on_gamma_fetch_now).pack(side='right',
                                                          padx=2)

        # Info pra admin
        tk.Label(f,
                 text="Server faz fetch automatico das URLs gamma a cada "
                      "1h e salva em gamma_cache/.\n"
                      "Pra adicionar manual: copie arquivos JSON pra pasta "
                      "(formato ASSET_YYYY-MM-DD.json).",
                 bg='#0a0a14', fg='#888',
                 font=('Consolas', 9), justify='left').pack(
                     anchor='w', padx=10, pady=4)

        # Tree de arquivos
        cols = ('name', 'asset', 'date', 'size', 'mtime')
        self.gamma_tree = ttk.Treeview(f, columns=cols, show='headings',
                                         height=20)
        widths = {'name': 220, 'asset': 80, 'date': 110,
                  'size': 80, 'mtime': 140}
        labels = {'name': 'Arquivo', 'asset': 'Ativo', 'date': 'Data',
                  'size': 'Tamanho', 'mtime': 'Modificado'}
        for c in cols:
            self.gamma_tree.heading(c, text=labels[c])
            self.gamma_tree.column(c, width=widths[c], anchor='w')
        vsb = ttk.Scrollbar(f, orient='vertical',
                              command=self.gamma_tree.yview)
        self.gamma_tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side='right', fill='y')
        self.gamma_tree.pack(fill='both', expand=True, padx=8, pady=4)

        self.gamma_count_lbl = tk.Label(f, text="0 arquivos",
                                          bg='#0a0a14', fg='#888',
                                          font=('Consolas', 9))
        self.gamma_count_lbl.pack(anchor='w', padx=10, pady=4)

        # Refresh inicial
        self._refresh_gamma()
        return f

    def _refresh_gamma(self):
        gd = HERE / 'gamma_cache'
        if not gd.exists():
            try:
                gd.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
        # Atualiza info do scheduler
        try:
            from gamma_scheduler import get_scheduler
            sched = get_scheduler()
            st = sched.get_status()
            running = "RODANDO" if st['running'] else "PARADO"
            color = THEME['success'] if st['running'] else THEME['danger']
            interval_min = st['interval_sec'] // 60
            lines = [
                f"Status: {running}  |  Intervalo: {interval_min} min  "
                f"|  Ativos: {', '.join(st['assets'])}",
            ]
            for asset, info in st.get('last_fetch', {}).items():
                ts = info.get('ts', 0)
                ago = int(time.time() - ts) if ts else 999999
                ago_str = (f"{ago}s atras" if ago < 60
                           else f"{ago // 60}min atras"
                           if ago < 3600 else f"{ago // 3600}h atras")
                if info.get('success'):
                    lines.append(
                        f"  {asset}: OK ({info.get('n_levels')} niveis, "
                        f"{ago_str})")
                else:
                    err = info.get('error', 'sem niveis')
                    lines.append(f"  {asset}: FALHOU ({err}, {ago_str})")
            self.gamma_sched_lbl.config(text='\n'.join(lines), fg=color)
        except Exception as e:
            self.gamma_sched_lbl.config(
                text=f"Scheduler indisponivel: {e}", fg=THEME['muted'])
        for item in self.gamma_tree.get_children():
            self.gamma_tree.delete(item)
        try:
            files = sorted(gd.glob('*.json'),
                            key=lambda p: p.stat().st_mtime, reverse=True)
        except Exception as e:
            self.gamma_count_lbl.config(text=f"Erro: {e}")
            return
        for fp in files:
            name = fp.name
            # Parse ASSET_DATE.json
            stem = fp.stem  # ASSET_DATE
            parts = stem.rsplit('_', 1)
            if len(parts) == 2:
                asset, date = parts
            else:
                asset, date = stem, '?'
            sz = fp.stat().st_size
            mtime = fmt_ts(int(fp.stat().st_mtime))
            self.gamma_tree.insert('', 'end', values=(
                name, asset, date,
                f"{sz:,}b" if sz < 10000 else f"{sz / 1024:.1f}KB",
                mtime,
            ))
        self.gamma_count_lbl.config(
            text=f"{len(files)} arquivos em {gd}")

    def _on_gamma_fetch_now(self):
        try:
            from gamma_scheduler import get_scheduler
            sched = get_scheduler()
            sched.fetch_now()
            self.status_lbl.config(text="● gamma fetch disparado",
                                    bg=THEME['success_bg'],
                                    fg=THEME['success'])
            self.root.after(2000, self._update_status)
            # Refresh em 5s pra ver resultado
            self.root.after(5000, self._refresh_gamma)
        except Exception as e:
            messagebox.showerror("Erro", f"Erro disparando fetch: {e}")

    def _open_gamma_dir(self):
        gd = HERE / 'gamma_cache'
        try:
            os.startfile(str(gd))
        except Exception as e:
            messagebox.showerror("Erro", f"Nao consegui abrir pasta: {e}")

    def _on_delete_gamma(self):
        sel = self.gamma_tree.selection()
        if not sel:
            messagebox.showwarning("Selecao",
                                    "Selecione um arquivo primeiro")
            return
        vals = self.gamma_tree.item(sel[0], 'values')
        fname = vals[0]
        if not messagebox.askyesno(
                "Deletar?",
                f"Deletar {fname} do server?\n\n"
                "Clientes nao vao mais conseguir baixar gamma deste dia."):
            return
        gd = HERE / 'gamma_cache'
        fpath = gd / fname
        try:
            fpath.unlink()
        except Exception as e:
            messagebox.showerror("Erro", str(e))
            return
        self._refresh_gamma()

    # ============================================================
    # TAB: COPY (copy trading master -> slaves via WebSocket)
    # ============================================================
    def _build_tab_copy(self, parent):
        f = tk.Frame(parent, bg='#0a0a14')

        # ----- Top: explicacao + status WS + refresh -----
        top = tk.Frame(f, bg='#0a0a14')
        top.pack(fill='x', padx=8, pady=6)
        tk.Label(top, text="COPY TRADING — master abre ordem, slaves "
                            "copiam em real-time via WebSocket",
                 font=('Consolas', 9, 'italic'),
                 bg='#0a0a14', fg='#888').pack(side='left')
        self.copy_status_lbl = tk.Label(top, text="● 0 online",
                                          font=('Consolas', 9, 'bold'),
                                          bg='#0a0a14', fg='#666')
        self.copy_status_lbl.pack(side='right', padx=(4, 8))
        tk.Button(top, text="↻ Atualizar",
                  command=self._refresh_copy_tab,
                  bg='#1a3a5a', fg='#88ccff', relief='flat',
                  padx=8, font=('Consolas', 9, 'bold')
                  ).pack(side='right', padx=2)

        # Sub-abas: Pairs (config) e Eventos (timeline + latencia)
        sub_nb = ttk.Notebook(f)
        sub_nb.pack(fill='both', expand=True, padx=4, pady=4)
        tab_pairs = tk.Frame(sub_nb, bg='#0a0a14')
        tab_events = tk.Frame(sub_nb, bg='#0a0a14')
        sub_nb.add(tab_pairs, text='  PAIRS  ')
        sub_nb.add(tab_events, text='  EVENTOS + LATENCIA  ')
        self._build_copy_events_subtab(tab_events)

        # ----- Painel esquerdo: lista de pairs existentes -----
        main = tk.Frame(tab_pairs, bg='#0a0a14')
        main.pack(fill='both', expand=True, padx=8, pady=4)

        left = tk.Frame(main, bg='#0a0a14')
        left.pack(side='left', fill='both', expand=True)
        tk.Label(left, text="PAIRS CONFIGURADOS",
                 font=('Consolas', 10, 'bold'),
                 bg='#0a0a14', fg='#ffcc66').pack(anchor='w', pady=(0, 4))

        pair_cols = ('master', 'slave', 'status', 'mode', 'badge', 'notify')
        self.copy_tree = ttk.Treeview(left, columns=pair_cols,
                                        show='headings', height=18)
        widths = {'master': 170, 'slave': 170, 'status': 80,
                  'mode': 90, 'badge': 60, 'notify': 70}
        labels = {'master': 'Master', 'slave': 'Slave',
                  'status': 'Status', 'mode': 'Modo',
                  'badge': 'Badge', 'notify': 'Notify'}
        for col in pair_cols:
            self.copy_tree.heading(col, text=labels[col])
            self.copy_tree.column(col, width=widths[col], anchor='w')
        scroll_p = ttk.Scrollbar(left, orient='vertical',
                                   command=self.copy_tree.yview)
        self.copy_tree.configure(yscrollcommand=scroll_p.set)
        scroll_p.pack(side='right', fill='y')
        self.copy_tree.pack(fill='both', expand=True)

        # Botoes de acao sobre seleção
        btns = tk.Frame(left, bg='#0a0a14')
        btns.pack(fill='x', pady=4)
        tk.Button(btns, text="🗑 Remover selecionado",
                  bg='#4a1a1a', fg='#ff8866', relief='flat',
                  font=('Consolas', 9, 'bold'),
                  command=self._on_copy_pair_remove
                  ).pack(side='left', padx=2)

        # ----- Painel direito: novo pair / edit -----
        right = tk.Frame(main, bg='#0a0a14', width=380)
        right.pack(side='left', fill='y', padx=(12, 0))
        right.pack_propagate(False)

        tk.Label(right, text="NOVO PAIR",
                 font=('Consolas', 10, 'bold'),
                 bg='#0a0a14', fg='#88ccff').pack(anchor='w', pady=(0, 6))

        # Master combobox
        tk.Label(right, text="Master (quem ABRE a ordem):",
                 font=('Consolas', 9), bg='#0a0a14', fg='#aaa'
                 ).pack(anchor='w')
        self.copy_master_var = tk.StringVar()
        self.copy_master_combo = ttk.Combobox(
            right, textvariable=self.copy_master_var,
            state='readonly', font=('Consolas', 10))
        self.copy_master_combo.pack(fill='x', pady=(0, 8))

        # Slave combobox
        tk.Label(right, text="Slave (quem COPIA a ordem):",
                 font=('Consolas', 9), bg='#0a0a14', fg='#aaa'
                 ).pack(anchor='w')
        self.copy_slave_var = tk.StringVar()
        self.copy_slave_combo = ttk.Combobox(
            right, textvariable=self.copy_slave_var,
            state='readonly', font=('Consolas', 10))
        self.copy_slave_combo.pack(fill='x', pady=(0, 8))

        # Modo de copy: REAL apenas | SIM apenas | AMBOS
        tk.Label(right, text="Modo de copia no slave:",
                 font=('Consolas', 9), bg='#0a0a14', fg='#aaa'
                 ).pack(anchor='w')
        self.copy_mode_var = tk.StringVar(value='real_only')
        copy_mode_options = [
            ('real_only', 'Apenas REAL (slave precisa Modo Real ON)'),
            ('sim_only', 'Apenas SIM (cria ordem virtual)'),
            ('both', 'AMBOS (se REAL ON, vira REAL; senao, SIM)'),
        ]
        for val, lbl in copy_mode_options:
            tk.Radiobutton(
                right, text=lbl, variable=self.copy_mode_var, value=val,
                bg='#0a0a14', fg='#cccccc', selectcolor='#1a1a2e',
                activebackground='#0a0a14', activeforeground='#fff',
                font=('Consolas', 8), anchor='w'
                ).pack(anchor='w', fill='x', pady=1)

        tk.Frame(right, bg='#222', height=1).pack(fill='x', pady=8)

        # Show status badge no rodape do slave
        self.copy_show_badge_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            right, text="Mostrar badge discreto de COPY no rodape "
                         "do slave (junto ao GAMMA SERVER)",
            variable=self.copy_show_badge_var, bg='#0a0a14', fg='#cccccc',
            selectcolor='#1a1a2e',
            activebackground='#0a0a14', activeforeground='#fff',
            font=('Consolas', 8), wraplength=350, justify='left'
            ).pack(anchor='w', pady=(0, 4))

        # Notify slave on error
        self.copy_notify_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            right, text="Notificar slave via popup se ordem falhar "
                         "(saldo, broker, etc)",
            variable=self.copy_notify_var, bg='#0a0a14', fg='#cccccc',
            selectcolor='#1a1a2e',
            activebackground='#0a0a14', activeforeground='#fff',
            font=('Consolas', 8), wraplength=350, justify='left'
            ).pack(anchor='w', pady=(0, 12))

        tk.Button(right, text="+ ADICIONAR PAIR",
                  bg='#1a3a1a', fg='#44ff66', relief='flat',
                  font=('Consolas', 10, 'bold'), padx=12, pady=6,
                  command=self._on_copy_pair_add
                  ).pack(fill='x', pady=(4, 12))

        # Eventos recentes
        tk.Label(right, text="EVENTOS RECENTES",
                 font=('Consolas', 9, 'bold'),
                 bg='#0a0a14', fg='#ffcc66').pack(anchor='w',
                                                    pady=(8, 4))
        self.copy_events_text = tk.Text(right, bg='#000', fg='#aaa',
                                          font=('Consolas', 8),
                                          height=12, wrap='word')
        self.copy_events_text.pack(fill='both', expand=True)
        self.copy_events_text.config(state='disabled')

        return f

    def _build_copy_events_subtab(self, parent):
        """Sub-aba EVENTOS + LATENCIA: lista cronologica completa com
        coluna ms (end-to-end master->slave). Permite filtrar por tipo
        e ver tempo de resposta de cada abertura/falha/skip."""
        # Stats no topo
        stats_frame = tk.Frame(parent, bg='#0a0a14')
        stats_frame.pack(fill='x', padx=8, pady=(8, 4))
        self.copy_evt_stats_lbl = tk.Label(
            stats_frame, text='',
            font=('Consolas', 9), bg='#0a0a14', fg='#aaa', anchor='w')
        self.copy_evt_stats_lbl.pack(side='left', fill='x', expand=True)
        tk.Button(stats_frame, text="↻ Atualizar",
                  command=self._refresh_copy_events_tab,
                  bg='#1a3a5a', fg='#88ccff', relief='flat',
                  padx=8, font=('Consolas', 9, 'bold')
                  ).pack(side='right', padx=2)

        # Filtros
        filt_frame = tk.Frame(parent, bg='#0a0a14')
        filt_frame.pack(fill='x', padx=8, pady=(0, 4))
        tk.Label(filt_frame, text="Filtro tipo:",
                 font=('Consolas', 9), bg='#0a0a14',
                 fg='#888').pack(side='left', padx=(0, 4))
        self.copy_evt_filter_var = tk.StringVar(value='todos')
        for label, value in [('Todos', 'todos'),
                              ('Relayed', 'order_relayed'),
                              ('Executed', 'slave_executed'),
                              ('Failed', 'slave_failed'),
                              ('Skipped', 'slave_skipped')]:
            tk.Radiobutton(filt_frame, text=label,
                            variable=self.copy_evt_filter_var,
                            value=value, bg='#0a0a14', fg='#ccc',
                            selectcolor='#1a2a4a',
                            activebackground='#0a0a14',
                            activeforeground='#ccc',
                            font=('Consolas', 8),
                            command=self._refresh_copy_events_tab
                            ).pack(side='left', padx=2)

        # Treeview
        cols = ('ts', 'event', 'master', 'slave', 'symbol',
                'dir', 'lat_ms', 'reason')
        tree = ttk.Treeview(parent, columns=cols, show='headings',
                             height=20)
        widths = {'ts': 140, 'event': 110, 'master': 150, 'slave': 150,
                  'symbol': 80, 'dir': 50, 'lat_ms': 80, 'reason': 280}
        labels = {'ts': 'Quando', 'event': 'Tipo',
                  'master': 'Master', 'slave': 'Slave',
                  'symbol': 'Ativo', 'dir': 'Dir',
                  'lat_ms': 'Latencia', 'reason': 'Detalhe / Motivo'}
        for c in cols:
            tree.heading(c, text=labels[c])
            tree.column(c, width=widths[c], anchor='w')
        # Tags pra colorir por tipo
        tree.tag_configure('relayed', foreground='#88ccff')
        tree.tag_configure('executed', foreground=THEME['success'])
        tree.tag_configure('failed', foreground=THEME['danger'])
        tree.tag_configure('skipped', foreground=THEME['warn'])
        vsb = ttk.Scrollbar(parent, orient='vertical',
                              command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side='right', fill='y')
        tree.pack(fill='both', expand=True, padx=8, pady=4)
        self.copy_evt_tree = tree
        self._refresh_copy_events_tab()

    def _refresh_copy_events_tab(self):
        """Carrega copy_events com filtro e popula tree + stats."""
        if not hasattr(self, 'copy_evt_tree'):
            return
        tree = self.copy_evt_tree
        for it in tree.get_children():
            tree.delete(it)
        filt = (self.copy_evt_filter_var.get()
                 if hasattr(self, 'copy_evt_filter_var') else 'todos')
        try:
            conn = get_db()
            if filt and filt != 'todos':
                rows = conn.execute(
                    "SELECT * FROM copy_events WHERE event_type=? "
                    "ORDER BY ts DESC LIMIT 500", (filt,)).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM copy_events "
                    "ORDER BY ts DESC LIMIT 500").fetchall()
            conn.close()
        except Exception as e:
            self.copy_evt_stats_lbl.config(text=f"Erro: {e}")
            return
        # Converte rows pra dicts pra acesso defensivo com .get()
        # (algumas instalacoes antigas podem nao ter a coluna latency_ms
        # se a migration ainda nao rodou — dict.get() retorna None).
        rows_d = [dict(r) for r in rows]
        n_total = len(rows_d)
        n_executed = sum(1 for r in rows_d
                          if r.get('event_type') == 'slave_executed')
        n_failed = sum(1 for r in rows_d
                        if r.get('event_type') == 'slave_failed')
        n_skipped = sum(1 for r in rows_d
                         if r.get('event_type') == 'slave_skipped')
        lats = [r.get('latency_ms') for r in rows_d
                 if r.get('latency_ms') is not None
                 and r.get('event_type') == 'slave_executed']
        if lats:
            avg_lat = int(sum(lats) / len(lats))
            min_lat = min(lats)
            max_lat = max(lats)
            stats = (f"Total: {n_total}  |  Executed: {n_executed}  "
                     f"|  Failed: {n_failed}  |  Skipped: {n_skipped}  "
                     f"||  Latencia abertura: avg {avg_lat}ms  "
                     f"min {min_lat}ms  max {max_lat}ms  "
                     f"(n={len(lats)})")
        else:
            stats = (f"Total: {n_total}  |  Executed: {n_executed}  "
                     f"|  Failed: {n_failed}  |  Skipped: {n_skipped}  "
                     f"||  Latencia: (sem dados)")
        self.copy_evt_stats_lbl.config(text=stats)
        # Mapa de tags por tipo
        tag_map = {'order_relayed': 'relayed',
                    'slave_executed': 'executed',
                    'slave_failed': 'failed',
                    'slave_skipped': 'skipped'}
        for r in rows_d:
            ev = r.get('event_type') or ''
            tag = tag_map.get(ev, '')
            lat = r.get('latency_ms')
            lat_str = f"{lat}ms" if lat is not None else '-'
            payload = r.get('payload_json') or ''
            reason = ''
            try:
                if payload:
                    import json as _j
                    p = _j.loads(payload)
                    reason = (p.get('reason') or
                                p.get('ticket') or
                                '')
                    if isinstance(reason, (int, float)):
                        reason = f"ticket {reason}"
                    reason = str(reason)[:80]
            except Exception:
                reason = ''
            tree.insert('', 'end', values=(
                fmt_ts(r.get('ts')),
                ev,
                r.get('master_user_id') or '-',
                r.get('slave_user_id') or '-',
                r.get('symbol') or '-',
                r.get('direction') or '-',
                lat_str,
                reason,
            ), tags=(tag,) if tag else ())

    def _refresh_copy_tab(self):
        """Recarrega lista de pairs + users online + eventos recentes."""
        if not hasattr(self, 'copy_tree'):
            return
        # 1. Carrega pairs
        try:
            conn = get_db()
            pairs = conn.execute(
                "SELECT * FROM copy_pairs "
                "ORDER BY master_user_id, slave_user_id").fetchall()
            conn.close()
        except Exception as e:
            return
        for item in self.copy_tree.get_children():
            self.copy_tree.delete(item)
        mode_labels = {
            'real_only': 'REAL',
            'sim_only': 'SIM',
            'both': 'AMBOS',
        }
        for p in pairs:
            tag = 'enabled' if p['enabled'] else 'disabled'
            mode = (p['copy_mode']
                    if 'copy_mode' in p.keys() else 'real_only') or 'real_only'
            show_badge = (p['show_status_badge']
                          if 'show_status_badge' in p.keys() else 0)
            self.copy_tree.insert('', 'end', values=(
                p['master_user_id'],
                p['slave_user_id'],
                '● ON' if p['enabled'] else '○ OFF',
                mode_labels.get(mode, mode),
                'sim' if show_badge else 'nao',
                'sim' if p['notify_slave_on_error'] else 'nao',
            ), tags=(tag, str(p['id'])))
        self.copy_tree.tag_configure('enabled', foreground='#88ff88')
        self.copy_tree.tag_configure('disabled', foreground='#888')

        # 2. Lista de users pra dropdowns
        try:
            conn = get_db()
            users = conn.execute(
                "SELECT DISTINCT user_id FROM licenses "
                "WHERE revoked=0 ORDER BY user_id").fetchall()
            conn.close()
            user_ids = [u['user_id'] for u in users]
            self.copy_master_combo['values'] = user_ids
            self.copy_slave_combo['values'] = user_ids
        except Exception:
            pass

        # 3. Status online (usa _user_sids do app.py via funcao auxiliar)
        try:
            from app import _user_sids, _ws_lock
            with _ws_lock:
                n_online = len(_user_sids)
            self.copy_status_lbl.config(
                text=f"● {n_online} online",
                fg='#44ff66' if n_online > 0 else '#666')
        except Exception:
            self.copy_status_lbl.config(text="● ?", fg='#666')

        # 4. Eventos recentes
        try:
            conn = get_db()
            events = conn.execute(
                "SELECT * FROM copy_events "
                "ORDER BY ts DESC LIMIT 30").fetchall()
            conn.close()
        except Exception:
            events = []
        self.copy_events_text.config(state='normal')
        self.copy_events_text.delete('1.0', 'end')
        for e in events:
            ts_str = fmt_ts(e['ts'])[:16]
            line = (f"[{ts_str}] {e['event_type']} "
                    f"M={e['master_user_id'] or '-'} "
                    f"S={e['slave_user_id'] or '-'} "
                    f"{e['symbol'] or '-'} {e['direction'] or '-'}\n")
            self.copy_events_text.insert('end', line)
        self.copy_events_text.config(state='disabled')
        # Tambem refresca a sub-aba de eventos+latencia se existir
        try:
            self._refresh_copy_events_tab()
        except Exception:
            pass

    def _on_copy_pair_add(self):
        """Adiciona um novo pair master->slave via API."""
        master = self.copy_master_var.get().strip()
        slave = self.copy_slave_var.get().strip()
        if not master or not slave:
            messagebox.showwarning(
                "COPY", "Selecione master e slave.")
            return
        if master == slave:
            messagebox.showwarning(
                "COPY", "Master e slave nao podem ser o mesmo user.")
            return
        notify = self.copy_notify_var.get()
        copy_mode = (self.copy_mode_var.get()
                     if hasattr(self, 'copy_mode_var') else 'real_only')
        show_badge = (self.copy_show_badge_var.get()
                      if hasattr(self, 'copy_show_badge_var') else False)
        try:
            import requests
            resp = requests.post(
                f"http://localhost:5000/api/admin/copy_pair/set",
                headers={'X-Admin-Token': self.admin_token,
                          'Content-Type': 'application/json'},
                json={'master_user_id': master,
                      'slave_user_id': slave,
                      'enabled': 1,
                      'notify_slave_on_error': 1 if notify else 0,
                      'copy_mode': copy_mode,
                      'show_status_badge': 1 if show_badge else 0},
                timeout=5)
            if resp.status_code == 200:
                self.copy_master_var.set('')
                self.copy_slave_var.set('')
                self.copy_notify_var.set(False)
                if hasattr(self, 'copy_mode_var'):
                    self.copy_mode_var.set('real_only')
                if hasattr(self, 'copy_show_badge_var'):
                    self.copy_show_badge_var.set(False)
                self._refresh_copy_tab()
            else:
                messagebox.showerror("COPY",
                                       f"Erro: {resp.status_code} "
                                       f"{resp.text[:200]}")
        except Exception as e:
            messagebox.showerror("COPY", f"Erro: {e}")

    def _on_copy_pair_remove(self):
        """Remove pair selecionado.

        Server bloqueia (HTTP 409 error='open_orders') se ha ordem COPY
        do master ainda aberta no slave. Admin pode forcar com 'Remover
        mesmo assim' (passa force=true), que dispara o delete porem
        deixa a(s) ordem(ns) aberta(s) sem mais sync de drag/close."""
        sel = self.copy_tree.selection()
        if not sel:
            messagebox.showwarning("COPY", "Selecione um pair primeiro.")
            return
        values = self.copy_tree.item(sel[0], 'values')
        if len(values) < 2:
            return
        master, slave = values[0], values[1]
        if not messagebox.askyesno(
                "Remover pair?",
                f"Remover:\n  Master: {master}\n  Slave: {slave}\n\n"
                f"Ordens futuras do master NAO serao mais copiadas "
                f"pra esse slave."):
            return
        try:
            import requests
            resp = requests.post(
                f"http://localhost:5000/api/admin/copy_pair/remove",
                headers={'X-Admin-Token': self.admin_token,
                          'Content-Type': 'application/json'},
                json={'master_user_id': master,
                      'slave_user_id': slave},
                timeout=5)
            if resp.status_code == 200:
                self._refresh_copy_tab()
                return
            if resp.status_code == 409:
                # Bloqueado por ordens abertas — oferece forcar.
                try:
                    body = resp.json() or {}
                except Exception:
                    body = {}
                msg = body.get(
                    'message',
                    'Slave tem ordens COPY do master ainda abertas.')
                if messagebox.askyesno(
                        "Ordens abertas",
                        f"{msg}\n\n"
                        f"Remover MESMO ASSIM? A(s) ordem(ns) ja "
                        f"aberta(s) ficam orfa(s) (drag de TP/SL e "
                        f"close do master nao replicam mais)."):
                    resp2 = requests.post(
                        f"http://localhost:5000/api/admin/copy_pair/remove",
                        headers={'X-Admin-Token': self.admin_token,
                                  'Content-Type': 'application/json'},
                        json={'master_user_id': master,
                              'slave_user_id': slave,
                              'force': True},
                        timeout=5)
                    if resp2.status_code == 200:
                        self._refresh_copy_tab()
                    else:
                        messagebox.showerror(
                            "COPY",
                            f"Erro forcando: {resp2.status_code} "
                            f"{resp2.text[:200]}")
                return
            messagebox.showerror(
                "COPY",
                f"Erro: {resp.status_code} {resp.text[:200]}")
        except Exception as e:
            messagebox.showerror("COPY", f"Erro: {e}")

    # ============================================================
    # TAB: Logs
    # ============================================================
    def _build_tab_logs(self, parent):
        f = tk.Frame(parent, bg='#0a0a14')
        tb = tk.Frame(f, bg='#0a0a14')
        tb.pack(fill='x', padx=4, pady=4)
        tk.Button(tb, text="LIMPAR", bg='#4a1a1a', fg='#ff6666',
                  relief='flat', padx=10,
                  command=self._clear_logs).pack(side='right', padx=4)

        self.log_text = tk.Text(f, bg='#000', fg='#cccccc',
                                 font=('Consolas', 9), wrap='word')
        scroll = tk.Scrollbar(f, orient='vertical', command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.log_text.pack(side='left', fill='both', expand=True, padx=(4, 0))
        return f

    def _clear_logs(self):
        self.log_text.delete('1.0', 'end')

    # ============================================================
    # Polling (status + log queue drain)
    # ============================================================
    def _poll_loop(self):
        # Drain log queue
        try:
            while True:
                msg = self.log_queue.get_nowait()
                self.log_text.insert('end', msg + '\n')
                self.log_text.see('end')
        except queue.Empty:
            pass
        # Update status indicator
        self._update_status()
        # Reschedule
        self.root.after(500, self._poll_loop)

    def _update_status(self):
        if self.runner.running:
            self.status_lbl.config(text="● ONLINE",
                                    bg=THEME['success_bg'],
                                    fg=THEME['success'])
        else:
            self.status_lbl.config(text="● OFFLINE",
                                    bg=THEME['neutral_bg'],
                                    fg=THEME['faint'])

    def _on_close(self):
        try:
            self.runner.stop()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


# ============================================================
# Dialogs
# ============================================================

class _LicenseDialogBase:
    """Base com helpers de form usados por New/Edit."""

    BG = THEME['bg']

    def _row(self, parent, label, var, **kw):
        r = tk.Frame(parent, bg=self.BG)
        r.pack(fill='x', padx=20, pady=4)
        tk.Label(r, text=label, bg=self.BG, fg='#888',
                 font=('Consolas', 9), width=18, anchor='w').pack(side='left')
        e = tk.Entry(r, textvariable=var,
                     bg='#1a1a2e', fg='#fff', insertbackground='#fff',
                     font=('Consolas', 10), relief='flat', **kw)
        e.pack(side='left', fill='x', expand=True)
        return e

    def _type_radios(self, parent, type_var, days_entry):
        """Radios TRIAL/FULL. Esconde campo dias quando FULL."""
        r = tk.Frame(parent, bg=self.BG)
        r.pack(fill='x', padx=20, pady=4)
        tk.Label(r, text="Tipo:", bg=self.BG, fg='#888',
                 font=('Consolas', 9), width=18, anchor='w').pack(side='left')

        def _toggle():
            if type_var.get() == 'TRIAL':
                days_entry.config(state='normal', bg='#1a1a2e')
            else:
                days_entry.config(state='disabled', bg='#222233')

        tk.Radiobutton(r, text="TRIAL (demo)", variable=type_var,
                        value='TRIAL', bg=self.BG, fg='#ffaa44',
                        selectcolor='#1a1a2e',
                        activebackground=self.BG, activeforeground='#ffaa44',
                        font=('Consolas', 9),
                        command=_toggle).pack(side='left', padx=4)
        tk.Radiobutton(r, text="FULL (eterna)", variable=type_var,
                        value='FULL', bg=self.BG, fg='#44ff88',
                        selectcolor='#1a1a2e',
                        activebackground=self.BG, activeforeground='#44ff88',
                        font=('Consolas', 9),
                        command=_toggle).pack(side='left', padx=4)
        # estado inicial
        _toggle()


class NewLicenseDialog(_LicenseDialogBase):
    """Form pra criar nova licenca."""
    def __init__(self, parent):
        self.result = None
        self.top = tk.Toplevel(parent)
        self.top.title("Nova Licenca")
        self.top.configure(bg=self.BG)
        self.top.geometry("520x440")
        self.top.transient(parent)
        self.top.grab_set()

        tk.Label(self.top, text="Criar Nova Licenca",
                 font=('Consolas', 12, 'bold'),
                 bg=self.BG, fg='#ffaa00').pack(pady=(10, 8))

        self.user_var = tk.StringVar()
        self.username_var = tk.StringVar()
        self.tier_var = tk.StringVar(value='pro')
        self.type_var = tk.StringVar(value='TRIAL')
        self.days_var = tk.StringVar(value='7')
        self.notes_var = tk.StringVar()

        self._row(self.top, "User ID:", self.user_var).focus_set()
        self._row(self.top, "Nome (display):", self.username_var)
        self._row(self.top, "Tier:", self.tier_var)
        days_entry = self._row(self.top, "Dias (so TRIAL):", self.days_var)
        self._type_radios(self.top, self.type_var, days_entry)
        self._row(self.top, "Notas (opc):", self.notes_var)

        info = (
            "(User ID = email/login unico. Nome aparece na UI do cliente.\n"
            " TRIAL = demo com X dias. FULL = licenca paga eterna.)")
        tk.Label(self.top, text=info,
                 font=('Consolas', 8), bg=self.BG, fg='#555',
                 justify='left').pack(pady=8, padx=20, anchor='w')

        bf = tk.Frame(self.top, bg=self.BG)
        bf.pack(pady=14)
        tk.Button(bf, text="GERAR LICENCA", bg='#1a4a1a', fg='#44ff44',
                  relief='flat', padx=14, pady=4,
                  font=('Consolas', 10, 'bold'),
                  command=self._on_ok).pack(side='left', padx=4)
        tk.Button(bf, text="Cancelar", bg='#1a1a2e', fg='#888',
                  relief='flat', padx=14, pady=4,
                  command=self._on_cancel).pack(side='left', padx=4)
        _polish_dialog_tree(self.top)

    def _on_ok(self):
        user = self.user_var.get().strip()
        if not user:
            messagebox.showwarning("Validacao", "User ID obrigatorio")
            return
        license_type = self.type_var.get()
        days = 0
        if license_type == 'TRIAL':
            try:
                days = int(self.days_var.get())
                if days <= 0:
                    raise ValueError()
            except Exception:
                messagebox.showwarning("Validacao",
                                        "Dias deve ser > 0 pra TRIAL")
                return
        username = self.username_var.get().strip()
        tier = self.tier_var.get().strip() or 'pro'
        notes = self.notes_var.get().strip()
        self.result = (user, username, tier, license_type, days, notes)
        self.top.destroy()

    def _on_cancel(self):
        self.top.destroy()


class EditLicenseDialog(_LicenseDialogBase):
    """Form pra editar licenca existente: muda tipo/dias/nome/tier/notas.
    User ID e key NAO podem ser editados (sao identificadores)."""

    def __init__(self, parent, lic_dict):
        self.result = None
        self.top = tk.Toplevel(parent)
        self.top.title(f"Editar Licenca #{lic_dict.get('id')}")
        self.top.configure(bg=self.BG)
        self.top.geometry("520x500")
        self.top.transient(parent)
        self.top.grab_set()

        tk.Label(self.top,
                 text=f"Editar Licenca #{lic_dict.get('id')}",
                 font=('Consolas', 12, 'bold'),
                 bg=self.BG, fg='#44ffcc').pack(pady=(10, 4))
        tk.Label(self.top,
                 text=f"User: {lic_dict.get('user_id')}",
                 font=('Consolas', 9), bg=self.BG, fg='#888').pack(pady=(0, 10))

        self.username_var = tk.StringVar(value=lic_dict.get('username') or '')
        self.tier_var = tk.StringVar(value=lic_dict.get('tier') or 'pro')
        self.type_var = tk.StringVar(
            value=lic_dict.get('license_type') or 'FULL')
        self.days_var = tk.StringVar(value='30')
        self.notes_var = tk.StringVar(value=lic_dict.get('notes') or '')

        self._row(self.top, "Nome (display):", self.username_var)
        self._row(self.top, "Tier:", self.tier_var)
        days_entry = self._row(self.top, "Dias (renovar):", self.days_var)
        self._type_radios(self.top, self.type_var, days_entry)
        self._row(self.top, "Notas:", self.notes_var)

        # Mostra expiracao atual
        cur_exp = lic_dict.get('expires_at')
        cur_exp_str = fmt_ts(cur_exp) if cur_exp else '-'
        tk.Label(self.top,
                 text=f"Expiracao atual: {cur_exp_str}",
                 font=('Consolas', 9), bg=self.BG, fg='#aaa').pack(pady=4)

        info = (
            "(Mudar pra FULL torna eterna. Mudar pra TRIAL: dias contam\n"
            " a partir de AGORA. Em TRIAL, deixe dias vazio pra manter\n"
            " expiracao atual.)")
        tk.Label(self.top, text=info,
                 font=('Consolas', 8), bg=self.BG, fg='#555',
                 justify='left').pack(pady=8, padx=20, anchor='w')

        bf = tk.Frame(self.top, bg=self.BG)
        bf.pack(pady=14)
        tk.Button(bf, text="SALVAR", bg='#1a4a4a', fg='#44ffcc',
                  relief='flat', padx=14, pady=4,
                  font=('Consolas', 10, 'bold'),
                  command=self._on_ok).pack(side='left', padx=4)
        tk.Button(bf, text="Cancelar", bg='#1a1a2e', fg='#888',
                  relief='flat', padx=14, pady=4,
                  command=self._on_cancel).pack(side='left', padx=4)
        _polish_dialog_tree(self.top)

    def _on_ok(self):
        license_type = self.type_var.get()
        days = 0
        if license_type == 'TRIAL':
            raw = self.days_var.get().strip()
            if raw:
                try:
                    days = int(raw)
                    if days <= 0:
                        raise ValueError()
                except Exception:
                    messagebox.showwarning("Validacao",
                                            "Dias deve ser > 0 pra TRIAL")
                    return
        username = self.username_var.get().strip()
        tier = self.tier_var.get().strip() or 'pro'
        notes = self.notes_var.get().strip()
        self.result = (username, license_type, days, tier, notes)
        self.top.destroy()

    def _on_cancel(self):
        self.top.destroy()


class KeyDisplayDialog:
    """Mostra a license key gerada pra copiar."""
    def __init__(self, parent, user_id, key, expires_ts,
                  license_type='FULL', username=''):
        self.top = tk.Toplevel(parent)
        self.top.title("License Key Gerada")
        self.top.configure(bg='#0a0a14')
        self.top.geometry("620x320")
        self.top.transient(parent)
        bg = '#0a0a14'
        tk.Label(self.top, text="✓ LICENCA CRIADA",
                 font=('Consolas', 13, 'bold'),
                 bg=bg, fg='#44ff44').pack(pady=(12, 6))
        # Linha 1: user + nome
        line1 = f"User: {user_id}"
        if username:
            line1 += f"   Nome: {username}"
        tk.Label(self.top, text=line1,
                 font=('Consolas', 10), bg=bg, fg='#aaa').pack()
        # Linha 2: tipo + expiracao
        if license_type == 'FULL':
            line2 = "Tipo: FULL (eterna)"
        else:
            line2 = f"Tipo: TRIAL   Expira: {fmt_ts(expires_ts)}"
        type_color = '#44ff88' if license_type == 'FULL' else '#ffaa44'
        tk.Label(self.top, text=line2,
                 font=('Consolas', 10, 'bold'),
                 bg=bg, fg=type_color).pack(pady=(2, 4))
        tk.Label(self.top,
                 text="\nManda essa key pro usuario:",
                 font=('Consolas', 9), bg=bg, fg='#888').pack()
        ent = tk.Entry(self.top, font=('Consolas', 11, 'bold'),
                        bg='#1a1a2e', fg='#ffd066', insertbackground='#fff',
                        relief='flat', justify='center', width=50)
        ent.pack(pady=8, padx=20, fill='x')
        ent.insert(0, key)
        ent.config(state='readonly')

        def _copy():
            self.top.clipboard_clear()
            self.top.clipboard_append(key)
            cp_lbl.config(text="(copiada!)")
            self.top.after(1500, lambda: cp_lbl.config(text=""))
        cp_lbl = tk.Label(self.top, text="", bg=bg, fg='#44ff44',
                           font=('Consolas', 9))
        cp_lbl.pack()

        bf = tk.Frame(self.top, bg=bg)
        bf.pack(pady=12)
        tk.Button(bf, text="📋 COPIAR KEY", bg='#1a3a5a', fg='#88ccff',
                  relief='flat', padx=14, pady=6,
                  font=('Consolas', 10, 'bold'),
                  command=_copy).pack(side='left', padx=4)
        tk.Button(bf, text="OK", bg='#1a1a2e', fg='#888',
                  relief='flat', padx=20, pady=6,
                  command=self.top.destroy).pack(side='left', padx=4)
        _polish_dialog_tree(self.top)


class TradeDetailDialog:
    """Janela com TODOS os detalhes de um trade.

    Mostra:
    - Resumo (ativo, dir, modo, MT5 server/conta, entry/tp/sl, result, pnl)
    - Conta MT5 (saldo no momento, equity, broker, leverage)
    - Cluster context (snapshot dos clusters envolvidos na entrada)
    - JSON completo (raw) numa aba

    Phase 2 (futura): botao 'Abrir no Inspector' que abre uma copia
    offline read-only do MetaCluster do user, com clusters + visual_settings
    + entry marcada no chart.
    """

    BG = THEME['bg']

    def __init__(self, parent, trade_dict):
        self.trade = trade_dict
        try:
            self.payload = json.loads(trade_dict.get('payload_json') or '{}')
        except Exception:
            self.payload = {}

        self.top = tk.Toplevel(parent)
        self.top.title(f"Trade Detalhes — {trade_dict.get('id', '?')}")
        self.top.configure(bg=self.BG)
        self.top.geometry("900x700")
        self.top.transient(parent)

        # Cabecalho com info principal
        self._build_header()

        # Notebook com abas (Resumo / Cluster Context / JSON Raw)
        nb = ttk.Notebook(self.top)
        nb.pack(fill='both', expand=True, padx=8, pady=4)

        nb.add(self._build_summary_tab(nb), text='  Resumo  ')
        nb.add(self._build_clusters_tab(nb), text='  Cluster Context  ')
        nb.add(self._build_raw_tab(nb), text='  JSON Raw  ')

        # Botoes rodape
        bf = tk.Frame(self.top, bg=self.BG)
        bf.pack(pady=8)
        tk.Button(bf, text="🔍 ABRIR NO INSPECTOR",
                  bg='#1a3a5a', fg='#88ccff', relief='flat',
                  padx=14, pady=6, font=('Consolas', 10, 'bold'),
                  command=self._on_open_inspector).pack(side='left', padx=4)
        tk.Button(bf, text="Fechar", bg='#1a1a2e', fg='#888',
                  relief='flat', padx=20, pady=6,
                  command=self.top.destroy).pack(side='left', padx=4)
        _polish_dialog_tree(self.top)

    def _build_header(self):
        t = self.trade
        result = (t.get('result') or 'OPEN').upper()
        color_map = {'WIN': '#44ff88', 'LOSS': '#ff4444', 'OPEN': '#ffaa44'}
        col = color_map.get(result, '#888')

        hdr = tk.Frame(self.top, bg='#11111c', pady=8)
        hdr.pack(fill='x', padx=8, pady=4)
        tk.Label(hdr,
                 text=f"{t.get('symbol', '?')}  {t.get('direction', '?')}  "
                      f"{t.get('mode', '?')}",
                 font=('Consolas', 14, 'bold'),
                 bg='#11111c', fg='#88ccff').pack(side='left', padx=10)
        tk.Label(hdr, text=f"  →  {result}",
                 font=('Consolas', 14, 'bold'),
                 bg='#11111c', fg=col).pack(side='left')
        pnl = t.get('pnl_usd')
        if pnl is not None:
            tk.Label(hdr, text=f"   PnL: ${pnl:+.2f}",
                     font=('Consolas', 12, 'bold'),
                     bg='#11111c', fg=col).pack(side='left', padx=8)
        tk.Label(hdr, text=f"id: {t.get('id', '?')}",
                 font=('Consolas', 8),
                 bg='#11111c', fg='#666').pack(side='right', padx=10)

    def _build_summary_tab(self, parent):
        f = tk.Frame(parent, bg=self.BG)
        t = self.trade
        p = self.payload

        def _row(parent, label, value, fg='#ccc'):
            r = tk.Frame(parent, bg=self.BG)
            r.pack(fill='x', padx=14, pady=2)
            tk.Label(r, text=label, bg=self.BG, fg='#888',
                     font=('Consolas', 10), width=22, anchor='w').pack(side='left')
            tk.Label(r, text=str(value), bg=self.BG, fg=fg,
                     font=('Consolas', 10, 'bold'),
                     anchor='w').pack(side='left', fill='x', expand=True)

        # Secao: ORDEM
        sec1 = tk.LabelFrame(f, text="  ORDEM  ", bg=self.BG,
                              fg='#88ccff', font=('Consolas', 10, 'bold'),
                              padx=4, pady=4)
        sec1.pack(fill='x', padx=10, pady=6)
        _row(sec1, "Estrategia:", t.get('strategy') or '-')
        _row(sec1, "Aberto em:", t.get('opened_at') or '-')
        _row(sec1, "Fechado em:", t.get('closed_at') or '-')
        _row(sec1, "Entry:", f"{t.get('entry'):.5f}" if t.get('entry') else '-')
        _row(sec1, "TP:", f"{t.get('tp'):.5f}" if t.get('tp') else '-')
        _row(sec1, "SL:", f"{t.get('sl'):.5f}" if t.get('sl') else '-')
        _row(sec1, "Saida:", f"{t.get('closed_price'):.5f}"
             if t.get('closed_price') else '-')
        if p.get('lot') is not None:
            _row(sec1, "Lote:", f"{p.get('lot'):.2f}")
        if p.get('spread_at_open') is not None:
            _row(sec1, "Spread na abertura:",
                 f"{p.get('spread_at_open'):.5f}")
        if p.get('bid_at_open') is not None:
            _row(sec1, "Bid/Ask na abertura:",
                 f"{p.get('bid_at_open'):.5f} / {p.get('ask_at_open'):.5f}")

        # Secao: METATRADER (qual broker/conta o user usava)
        sec2 = tk.LabelFrame(f, text="  METATRADER  ", bg=self.BG,
                              fg='#ffaa44', font=('Consolas', 10, 'bold'),
                              padx=4, pady=4)
        sec2.pack(fill='x', padx=10, pady=6)
        _row(sec2, "MT5 Server:", t.get('mt5_server') or '-', fg='#ffcc66')
        _row(sec2, "Login (conta):", t.get('mt5_login') or '-', fg='#ffcc66')
        _row(sec2, "Broker (company):", p.get('mt5_company') or '-')
        _row(sec2, "Currency:", p.get('mt5_currency') or '-')
        _row(sec2, "Saldo na abertura:",
             f"{p.get('mt5_balance', 0):,.2f} {p.get('mt5_currency', '')}"
             if p.get('mt5_balance') else '-')
        _row(sec2, "Equity:",
             f"{p.get('mt5_equity', 0):,.2f}" if p.get('mt5_equity') else '-')
        _row(sec2, "Leverage:",
             f"1:{p.get('mt5_leverage', 0)}" if p.get('mt5_leverage') else '-')
        _row(sec2, "Terminal path:", p.get('mt5_terminal_path') or '-')

        # Secao: ENGINE
        sec3 = tk.LabelFrame(f, text="  ENGINE  ", bg=self.BG,
                              fg='#88ccff', font=('Consolas', 10, 'bold'),
                              padx=4, pady=4)
        sec3.pack(fill='x', padx=10, pady=6)
        _row(sec3, "Price step:", p.get('price_step') or '-')
        _row(sec3, "Delta criterion:", p.get('delta_crit') or '-')
        _row(sec3, "Cluster idx C0:", p.get('cluster_idx') or '-')
        _row(sec3, "Day ID:", p.get('day_id') or '-')
        _row(sec3, "C0 time:", p.get('c0_time') or '-')

        return f

    def _build_clusters_tab(self, parent):
        f = tk.Frame(parent, bg=self.BG)
        clusters = self.payload.get('clusters') or []

        tk.Label(f,
                 text=f"Clusters envolvidos na entrada ({len(clusters)} no snapshot):",
                 bg=self.BG, fg='#88ccff',
                 font=('Consolas', 10, 'bold')).pack(anchor='w', padx=10, pady=8)

        cols = ('cn', 'idx', 'day_id', 'forming', 'time', 'open',
                 'close', 'high', 'low', 'ask', 'bid', 'delta',
                 'count', 'poc', 'ref')
        tree = ttk.Treeview(f, columns=cols, show='headings', height=15)
        widths = {'cn': 50, 'idx': 60, 'day_id': 60, 'forming': 60,
                  'time': 130, 'open': 80, 'close': 80, 'high': 80,
                  'low': 80, 'ask': 60, 'bid': 60, 'delta': 70,
                  'count': 60, 'poc': 80, 'ref': 60}
        for c in cols:
            tree.heading(c, text=c.upper())
            tree.column(c, width=widths[c], anchor='w')
        vsb = ttk.Scrollbar(f, orient='vertical', command=tree.yview)
        tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side='right', fill='y')
        tree.pack(fill='both', expand=True, padx=10, pady=4)

        for cl in clusters:
            tree.insert('', 'end', values=(
                cl.get('cn', '-'),
                cl.get('idx', '-'),
                cl.get('day_id', '-'),
                'SIM' if cl.get('is_forming') else '-',
                cl.get('time', '-'),
                f"{cl.get('open', 0):.3f}",
                f"{cl.get('close', 0):.3f}",
                f"{cl.get('high', 0):.3f}",
                f"{cl.get('low', 0):.3f}",
                cl.get('ask', '-'),
                cl.get('bid', '-'),
                cl.get('delta', '-'),
                cl.get('count', '-'),
                f"{cl.get('poc', 0):.3f}",
                cl.get('ref_type', '-'),
            ))
        return f

    def _build_raw_tab(self, parent):
        f = tk.Frame(parent, bg=self.BG)
        try:
            pretty = json.dumps(self.payload, indent=2, ensure_ascii=False)
        except Exception:
            pretty = self.trade.get('payload_json', '')

        txt = tk.Text(f, bg='#000', fg='#ccc', font=('Consolas', 9),
                       wrap='none')
        txt.insert('1.0', pretty)
        txt.config(state='disabled')
        ysb = tk.Scrollbar(f, orient='vertical', command=txt.yview)
        xsb = tk.Scrollbar(f, orient='horizontal', command=txt.xview)
        txt.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        ysb.pack(side='right', fill='y')
        xsb.pack(side='bottom', fill='x')
        txt.pack(side='left', fill='both', expand=True)
        return f

    def _on_open_inspector(self):
        """Exporta o trade pra arquivo JSON temp + dispara
        `python Engine_master.py --inspect <file>` em subprocess.
        Abre uma copia offline read-only do MetaCluster do user
        com clusters, visual_settings e entry marcada no chart.
        """
        import tempfile
        import subprocess
        import sys as _sys

        # Carrega visual_settings do user (ja salvo pelo /api/telemetry)
        user_id = self.trade.get('user_id')
        user_visual = None
        username = ''
        try:
            conn = get_db()
            row = conn.execute(
                "SELECT visual_settings_json FROM user_settings "
                "WHERE user_id=?", (user_id,)).fetchone()
            if row and row['visual_settings_json']:
                user_visual = json.loads(row['visual_settings_json'])
            # Username pra header
            row2 = conn.execute(
                "SELECT username FROM licenses "
                "WHERE user_id=? LIMIT 1", (user_id,)).fetchone()
            if row2:
                username = row2['username'] or ''
            conn.close()
        except Exception as e:
            print(f"[INSP] erro lendo visual_settings: {e}")

        # Monta payload completo
        export = {
            'trade': self.trade,
            'payload': self.payload,
            'visual_settings': user_visual or {},
            'username': username or user_id,
        }
        try:
            tmp = tempfile.NamedTemporaryFile(
                mode='w', suffix='_inspect.json',
                prefix='metacluster_', delete=False, encoding='utf-8')
            json.dump(export, tmp, ensure_ascii=False, indent=2)
            tmp.close()
            tmp_path = tmp.name
        except Exception as e:
            messagebox.showerror("Inspector",
                                  f"Erro criando arquivo temp: {e}")
            return

        # Encontra o Engine_master.py (esta um nivel acima de server/)
        engine_path = HERE.parent / 'Engine_master.py'
        if not engine_path.exists():
            messagebox.showerror(
                "Inspector",
                f"Engine_master.py nao encontrado em {engine_path}.\n"
                "Inspector requer fonte do MetaCluster acessivel.")
            return

        # Dispara subprocess. Usa pythonw se disponivel (sem console).
        py_exe = _sys.executable
        try:
            base = os.path.basename(py_exe).lower()
            if base.startswith('python') and 'w' not in base:
                cand = py_exe.replace('python.exe', 'pythonw.exe')
                if os.path.exists(cand):
                    py_exe = cand
        except Exception:
            pass
        try:
            subprocess.Popen(
                [py_exe, str(engine_path), '--inspect', tmp_path],
                cwd=str(HERE.parent),
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
                    if hasattr(subprocess, 'CREATE_NEW_PROCESS_GROUP')
                    else 0)
        except Exception as e:
            messagebox.showerror(
                "Inspector",
                f"Erro disparando Inspector:\n{e}\n\n"
                f"Tente rodar manual:\n"
                f'python "{engine_path}" --inspect "{tmp_path}"')
            return
        # Confirma + nao fecha o dialog (pode querer abrir outro)
        self.top.title(self.top.title() + "  [inspector aberto]")


def main():
    root = tk.Tk()
    # Tema escuro pro ttk (best-effort)
    try:
        style = ttk.Style()
        style.theme_use('clam')
        style.configure("Treeview", background='#11111c', fieldbackground='#11111c',
                        foreground='#ccc', font=('Consolas', 9))
        style.configure("Treeview.Heading", background='#1a1a2e',
                        foreground='#ffaa00', font=('Consolas', 9, 'bold'))
        style.map("Treeview", background=[('selected', '#3a3a5a')])
    except Exception:
        pass
    AdminUI(root)
    root.mainloop()


if __name__ == '__main__':
    main()
