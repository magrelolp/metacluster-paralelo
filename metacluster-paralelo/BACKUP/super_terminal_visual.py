"""
Super Terminal Visual - Clusters em tempo real com UI grafica.
Combina a engine do super_terminal.py com visualizacao tipo cluster_strategy.py.
Mostra clusters formados em tempo real + terminal de log.
"""
import tkinter as tk
from tkinter import ttk
import threading
import time
import os
import sys

# Importar a engine do super_terminal
sys.path.insert(0, os.path.dirname(__file__))
from super_terminal import (
    ClusterEngine, init_mt5, autodetect_symbol, ensure_symbol,
    day_start_utc, print_cluster, fmt_progress,
    MT5_PATH, SYMBOL_CANDIDATES, PRICE_STEP, CLUSTER_CRITERION,
    CLUSTER_TYPE, PRINT_HISTORY, HISTORY_START, HISTORY_END,
    POLL_SEC, SHOW_PROGRESS_REALTIME
)
import MetaTrader5 as mt5
from datetime import datetime, timezone, timedelta
import numpy as np


class VisualTerminal:
    def __init__(self, root):
        self.root = root
        self.root.title("Super Terminal Visual - Clusters em Tempo Real")
        self.root.configure(bg='#1a1a2e')
        self.root.geometry("1400x750")

        self.clusters = []       # clusters fechados [{dict}]
        self.forming = None      # cluster em formacao
        self.engine = None
        self.running = False
        self.view_count = 60
        self._loading = True     # nao mostra grafico ate terminar de carregar

        self._build_ui()
        self._start_engine()

    def _build_ui(self):
        # === TOP: Info bar ===
        top = tk.Frame(self.root, bg='#16213e', padx=10, pady=4)
        top.pack(fill='x')

        self.lbl_status = tk.Label(top, text="Inicializando...",
                                    font=('Consolas', 11, 'bold'),
                                    bg='#16213e', fg='#ffaa00', anchor='w')
        self.lbl_status.pack(fill='x')

        self.lbl_info = tk.Label(top, text="",
                                  font=('Consolas', 10),
                                  bg='#16213e', fg='#e0e0e0', anchor='w')
        self.lbl_info.pack(fill='x')

        # === MIDDLE: Chart + Terminal side by side ===
        mid = tk.PanedWindow(self.root, orient='horizontal', bg='#1a1a2e',
                              sashwidth=4, sashrelief='flat')
        mid.pack(fill='both', expand=True, padx=5, pady=5)

        # Chart canvas (left)
        chart_frame = tk.Frame(mid, bg='#0f0f23')
        self.canvas = tk.Canvas(chart_frame, bg='#0f0f23', highlightthickness=0)
        self.canvas.pack(fill='both', expand=True)
        mid.add(chart_frame, width=900)

        # Terminal log (right)
        term_frame = tk.Frame(mid, bg='#0a0a1a')
        tk.Label(term_frame, text="TERMINAL", font=('Consolas', 10, 'bold'),
                 bg='#0a0a1a', fg='#666').pack(fill='x', padx=5, pady=(5, 2))
        self.terminal = tk.Text(term_frame, bg='#0a0a1a', fg='#cccccc',
                                 font=('Consolas', 9), relief='flat',
                                 highlightthickness=0, wrap='word',
                                 state='disabled')
        scroll = tk.Scrollbar(term_frame, command=self.terminal.yview)
        self.terminal.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y', padx=(0, 5), pady=5)
        self.terminal.pack(fill='both', expand=True, padx=5, pady=5)
        mid.add(term_frame, width=400)

        # Tags para cores no terminal
        self.terminal.tag_configure('buy', foreground='#44ff44')
        self.terminal.tag_configure('sell', foreground='#ff4444')
        self.terminal.tag_configure('info', foreground='#888888')
        self.terminal.tag_configure('warn', foreground='#ffaa00')
        self.terminal.tag_configure('header', foreground='#88ccff', font=('Consolas', 9, 'bold'))

        # === BOTTOM: Controls ===
        bot = tk.Frame(self.root, bg='#1a1a2e', pady=4)
        bot.pack(fill='x')

        self.lbl_clusters = tk.Label(bot, text="Clusters: 0",
                                      font=('Consolas', 10),
                                      bg='#1a1a2e', fg='#888')
        self.lbl_clusters.pack(side='left', padx=10)

        self.lbl_forming = tk.Label(bot, text="",
                                     font=('Consolas', 10),
                                     bg='#1a1a2e', fg='#ffaa00')
        self.lbl_forming.pack(side='left', padx=10)

        # Bind
        self.canvas.bind('<Configure>', lambda e: self._draw())
        self.root.bind('<MouseWheel>', self._on_mousewheel)
        self.canvas.bind('<Button-1>', self._on_click)

        self.view_start = 0
        self.selected_idx = None
        self._bar_positions = []

    def _on_click(self, event):
        for idx, x1, x2 in self._bar_positions:
            if x1 <= event.x <= x2:
                self.selected_idx = idx
                self._draw()
                self._show_cluster_popup(idx)
                return

    def _show_cluster_popup(self, idx):
        """Mostra popup com dados do cluster clicado."""
        all_cl = list(self.clusters)
        if self.forming and self.forming['count'] > 0:
            all_cl.append({
                'delta': self.forming['delta'],
                'ask_total': self.forming['ask'],
                'bid_total': self.forming['bid'],
                'open': self.forming['open'],
                'close': self.forming['close'],
                'high': self.forming['high'],
                'low': self.forming['low'],
                'count': self.forming['count'],
                't_open': None,
                'side': 'BUY' if self.forming['delta'] > 0 else 'SELL',
                '_forming': True,
            })

        if idx < 0 or idx >= len(all_cl):
            return

        cl = all_cl[idx]

        # Fechar popup anterior
        if hasattr(self, '_popup') and self._popup:
            try:
                self._popup.destroy()
            except Exception:
                pass

        pop = tk.Toplevel(self.root)
        pop.title("Dados do cluster")
        pop.configure(bg='#2a2a2a')
        pop.resizable(False, False)
        self._popup = pop

        # Posicionar perto do mouse
        pop.geometry(f"+{self.root.winfo_pointerx()+20}+{self.root.winfo_pointery()-100}")

        # Dados
        t_open = cl.get('t_open')
        date_str = t_open.strftime('%Y.%m.%d') if t_open else ''
        time_str = t_open.strftime('%H:%M:%S') if t_open else ''
        is_forming = cl.get('_forming', False)

        fields = [
            ('Date', date_str),
            ('Time', time_str),
            ('Open', f"{cl['open']:.3f}"),
            ('Close', f"{cl['close']:.3f}"),
            ('High', f"{cl['high']:.3f}"),
            ('Low', f"{cl['low']:.3f}"),
            ('ASK', str(cl.get('ask_total', 0))),
            ('BID', str(cl.get('bid_total', 0))),
            ('Delta', f"{cl.get('delta', 0):+d}"),
            ('Count', str(cl.get('count', 0))),
        ]

        if is_forming:
            fields.insert(0, ('Status', 'FORMING'))

        for i, (label, value) in enumerate(fields):
            tk.Label(pop, text=label, font=('Consolas', 10),
                     bg='#2a2a2a', fg='#888', anchor='e', padx=8
                     ).grid(row=i, column=0, sticky='e', pady=1)

            # Cor especial para Delta
            fg = '#ccc'
            if label == 'Delta':
                fg = '#44ff44' if cl.get('delta', 0) > 0 else '#ff4444'
            elif label == 'Status':
                fg = '#ffaa00'

            tk.Label(pop, text=value, font=('Consolas', 11, 'bold'),
                     bg='#2a2a2a', fg=fg, anchor='w', padx=8
                     ).grid(row=i, column=1, sticky='w', pady=1)

    def _on_mousewheel(self, event):
        delta = -3 if event.delta > 0 else 3
        max_start = max(0, len(self.clusters) - self.view_count)
        self.view_start = max(0, min(max_start, self.view_start + delta))
        self._draw()

    def _log(self, text, tag='info'):
        self.terminal.configure(state='normal')
        self.terminal.insert('end', text + '\n', tag)
        self.terminal.see('end')
        self.terminal.configure(state='disabled')

    def _start_engine(self):
        """Inicia a engine em background thread."""
        self.running = True
        t = threading.Thread(target=self._engine_thread, daemon=True)
        t.start()

    def _engine_thread(self):
        """Thread que roda a engine MT5."""
        try:
            self._run_engine()
        except Exception as e:
            self.root.after(0, lambda: self._log(f"ERRO: {e}", 'warn'))
            self.root.after(0, lambda: self.lbl_status.config(
                text=f"ERRO: {e}", fg='#ff4444'))

    def _run_engine(self):
        # Init MT5
        self.root.after(0, lambda: self.lbl_status.config(text="Conectando MT5..."))
        self.root.after(0, lambda: self._log("Inicializando MT5...", 'header'))

        init_mt5()
        sym = autodetect_symbol()
        if not sym:
            self.root.after(0, lambda: self._log("Simbolo nao encontrado!", 'warn'))
            return

        si = ensure_symbol(sym)
        ts = si.trade_tick_size
        ps = PRICE_STEP if PRICE_STEP else ts

        self.root.after(0, lambda: self._log(
            f"Simbolo: {sym} | tick_size={ts} | price_step={ps} | criterion={CLUSTER_CRITERION}", 'header'))

        eng = ClusterEngine(ts, si.point, ps)
        self.engine = eng

        # Historico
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

        self.root.after(0, lambda: self._log(f"Carregando historico {start.strftime('%Y-%m-%d %H:%M')} -> {end.strftime('%Y-%m-%d %H:%M')}...", 'info'))
        self.root.after(0, lambda: self.lbl_status.config(text=f"Carregando historico..."))

        arr = mt5.copy_ticks_range(sym, start, end, mt5.COPY_TICKS_ALL)

        if arr is None or len(arr) == 0:
            self.root.after(0, lambda: self._log("Sem ticks no historico.", 'warn'))
            last_msc = int(datetime.now(timezone.utc).timestamp() * 1000)
            self._loading = False
            self.root.after(0, self._draw)
        else:
            if len(arr) > 1:
                arr = arr[1:]  # ignorar primeiro tick
            self.root.after(0, lambda n=len(arr): self._log(f"Processando {n} ticks...", 'info'))

            closed = eng.feed(arr)
            last_msc = int(arr[-1]["time_msc"])

            for c in closed:
                self.clusters.append(c)

            n_closed = len(closed)
            self.root.after(0, lambda: self._log(f"Historico: {n_closed} clusters carregados", 'header'))

            # Mostrar apenas os ultimos 5 no terminal (nao lotar)
            if closed:
                last_few = closed[-5:]
                self.root.after(0, lambda: self._log(f"  ... (mostrando ultimos {len(last_few)})", 'info'))
                for c in last_few:
                    self.root.after(0, lambda cl=c: self._log_cluster(cl))

            # Mostrar forming do historico
            cf = eng.current
            if cf.count > 0:
                self.forming = {
                    'delta': cf.delta,
                    'ask': cf.sum_ask, 'bid': cf.sum_bid,
                    'count': cf.count,
                    'high': cf.high, 'low': cf.low,
                    'open': cf.open, 'close': cf.close,
                    'remainder': eng.remainder,
                }

            # Ancorar no ultimo cluster e mostrar
            self.view_start = max(0, len(self.clusters) - self.view_count)
            self._loading = False
            self.root.after(0, self._update_ui)

        # Tempo real
        eng._prev_price_cfd = 0.0
        eng._frac_remainder = 0.0

        self.root.after(0, lambda: self._log("\n=== TEMPO REAL ===", 'header'))
        self.root.after(0, lambda: self.lbl_status.config(text=f"Tempo Real - {sym}", fg='#44ff44'))

        seen_keys = set()

        def _tick_key(t):
            return (int(t["time_msc"]), float(t["bid"]), float(t["ask"]),
                    float(t["last"]), int(t["flags"]))

        if arr is not None and len(arr) > 0:
            for t in arr:
                if int(t["time_msc"]) == last_msc:
                    seen_keys.add(_tick_key(t))

        while self.running:
            try:
                arr = mt5.copy_ticks_from(sym,
                    datetime.fromtimestamp(last_msc / 1000.0, tz=timezone.utc),
                    1000, mt5.COPY_TICKS_ALL)

                if arr is not None and len(arr) > 0:
                    new_ticks = []
                    for t in arr:
                        tmsc = int(t["time_msc"])
                        if tmsc > last_msc:
                            new_ticks.append(t)
                        elif tmsc == last_msc:
                            if _tick_key(t) not in seen_keys:
                                new_ticks.append(t)

                    if new_ticks:
                        new_arr = np.array(new_ticks, dtype=arr.dtype)
                        new_last_msc = int(new_arr[-1]["time_msc"])

                        closed = eng.feed(new_arr)

                        if new_last_msc > last_msc:
                            seen_keys = set()
                            for t in new_arr:
                                if int(t["time_msc"]) == new_last_msc:
                                    seen_keys.add(_tick_key(t))
                        else:
                            for t in new_arr:
                                seen_keys.add(_tick_key(t))

                        last_msc = new_last_msc

                        for c in closed:
                            self.clusters.append(c)
                            self.root.after(0, lambda cl=c: self._log_cluster(cl))

                        # Atualizar forming
                        cf = eng.current
                        self.forming = {
                            'delta': cf.delta,
                            'ask': cf.sum_ask,
                            'bid': cf.sum_bid,
                            'count': cf.count,
                            'high': cf.high,
                            'low': cf.low,
                            'open': cf.open,
                            'close': cf.close,
                            'remainder': eng.remainder,
                        }
                        self.root.after(0, self._update_ui)

                # Sempre atualizar forming (mesmo sem ticks novos)
                cf = eng.current
                if cf.count > 0:
                    self.forming = {
                        'delta': cf.delta,
                        'ask': cf.sum_ask, 'bid': cf.sum_bid,
                        'count': cf.count,
                        'high': cf.high, 'low': cf.low,
                        'open': cf.open, 'close': cf.close,
                        'remainder': eng.remainder,
                    }
                    self.root.after(0, self._update_ui)

                time.sleep(POLL_SEC)

            except Exception as e:
                self.root.after(0, lambda err=str(e): self._log(f"[warn] {err}", 'warn'))
                time.sleep(1)

    def _log_cluster(self, cl):
        side = cl.get('side', 'BUY')
        tag = 'buy' if side == 'BUY' else 'sell'
        t_str = cl['t_open'].strftime('%H:%M:%S') if 't_open' in cl else ''
        self._log(
            f"  {t_str} {side:4s} D={cl['delta']:+6d} "
            f"A={cl['ask_total']:6d} B={cl['bid_total']:6d} "
            f"O={cl['open']:.3f} C={cl['close']:.3f} "
            f"H={cl['high']:.3f} L={cl['low']:.3f} "
            f"Cnt={cl['count']}", tag)

    def _update_ui(self):
        n = len(self.clusters)
        # Total inclui forming
        total = n + (1 if self.forming and self.forming['count'] > 0 else 0)
        self.lbl_clusters.config(text=f"Clusters: {n} (+forming)" if self.forming and self.forming['count'] > 0 else f"Clusters: {n}")

        if self.forming and self.forming['count'] > 0:
            f = self.forming
            side = "BUY" if f['delta'] > 0 else "SELL"
            self.lbl_forming.config(
                text=f"Formando: {side} D={f['delta']:+d} "
                     f"A={f['ask']} B={f['bid']} "
                     f"Cnt={f['count']} Rem={f['remainder']}",
                fg='#44ff44' if f['delta'] > 0 else '#ff4444')
        else:
            self.lbl_forming.config(text="", fg='#888')

        # Auto-scroll para o final (incluindo forming)
        if total > self.view_count:
            self.view_start = total - self.view_count
        else:
            self.view_start = 0

        self._draw()

    def _draw(self):
        c = self.canvas
        c.delete('all')
        w = c.winfo_width()
        h = c.winfo_height()
        if w < 50 or h < 50:
            return

        if self._loading:
            c.create_text(w//2, h//2, text="Carregando clusters...",
                         font=('Consolas', 16, 'bold'), fill='#ffaa00')
            return

        all_cl = list(self.clusters)
        # Adicionar forming como ultimo
        if self.forming and self.forming['count'] > 0:
            all_cl.append({
                'delta': self.forming['delta'],
                'ask_total': self.forming['ask'],
                'bid_total': self.forming['bid'],
                'open': self.forming['open'],
                'close': self.forming['close'],
                'high': self.forming['high'],
                'low': self.forming['low'],
                'count': self.forming['count'],
                'remainder': self.forming.get('remainder', 0),
                'side': 'BUY' if self.forming['delta'] > 0 else 'SELL',
                '_forming': True,
            })

        end = min(self.view_start + self.view_count, len(all_cl))
        start = self.view_start
        visible = all_cl[start:end]
        n = len(visible)
        if n == 0:
            return

        # Price range
        price_max = max(cl['high'] for cl in visible)
        price_min = min(cl['low'] for cl in visible)
        price_range = price_max - price_min
        if price_range < 0.001:
            price_range = 1.0

        margin_top = 25
        margin_bot = 80
        margin_left = 70
        margin_right = 15
        chart_w = w - margin_left - margin_right
        chart_h = h - margin_top - margin_bot

        def price_to_y(price):
            return margin_top + chart_h * (1 - (price - price_min) / price_range)

        def idx_to_x(i):
            return margin_left + (i + 0.5) * chart_w / n

        bar_w = max(2, chart_w / n - 2)
        bw = bar_w * 0.4

        # Grid
        for i in range(9):
            p = price_min + price_range * i / 8
            y = price_to_y(p)
            c.create_line(margin_left, y, w - margin_right, y,
                         fill='#1a1a3e', dash=(2, 4))
            c.create_text(margin_left - 5, y, text=f"{p:.3f}",
                         font=('Consolas', 8), fill='#555', anchor='e')

        # Clusters
        self._bar_positions = []
        for i, cl in enumerate(visible):
            global_idx = start + i
            x = idx_to_x(i)
            y_high = price_to_y(cl['high'])
            y_low = price_to_y(cl['low'])
            y_open = price_to_y(cl['open'])
            y_close = price_to_y(cl['close'])

            is_bull = cl.get('delta', 0) > 0
            is_forming = cl.get('_forming', False)

            # Selection highlight
            if self.selected_idx == global_idx:
                c.create_rectangle(x - bw - 3, margin_top, x + bw + 3,
                                  h - margin_bot, fill='#1a1a3e', outline='#4488ff')

            if is_forming:
                # Forming: cores vivas com borda pulsante
                body_color = '#22cc44' if is_bull else '#ee3333'
                wick_color = '#44ff66' if is_bull else '#ff4444'
                outline = '#44ff88' if is_bull else '#ff6666'
            else:
                body_color = '#22aa44' if is_bull else '#cc3333'
                wick_color = '#338844' if is_bull else '#883333'
                outline = body_color

            # Wick
            c.create_line(x, y_high, x, y_low, fill=wick_color,
                         width=2 if is_forming else 1)

            # Body
            y_top = min(y_open, y_close)
            y_bot = max(y_open, y_close)
            if y_bot - y_top < 1:
                y_bot = y_top + 1
            c.create_rectangle(x - bw, y_top, x + bw, y_bot,
                              fill=body_color, outline=outline)

            self._bar_positions.append((global_idx, x - bw - 3, x + bw + 3))

            # Delta label no topo do cluster
            dv = cl.get('delta', 0)
            dc = '#55cc77' if dv > 0 else '#cc5555'
            dt = f"{dv/1000:+.1f}K" if abs(dv) >= 1000 else f"{dv:+d}"
            c.create_text(x, y_high - 10, text=dt, font=('Consolas', 7, 'bold'),
                         fill=dc)

            # Forming label e borda
            if is_forming:
                c.create_rectangle(x - bw - 2, y_high - 2, x + bw + 2, y_low + 2,
                                  fill='', outline=outline, width=2, dash=(3, 2))
                rem = cl.get('remainder', 0)
                c.create_text(x, y_high - 22, text="FORMING",
                             font=('Consolas', 7, 'bold'), fill='#ffaa00')
                c.create_text(x, y_high - 12, text=f"rem:{rem}",
                             font=('Consolas', 6), fill='#888')

        # --- Area inferior: Delta labels + Volume labels ---
        vol_area_top = h - margin_bot + 5

        # Linha separadora
        c.create_line(margin_left, vol_area_top, w - margin_right,
                     vol_area_top, fill='#333')

        # Delta row (logo abaixo do grafico)
        delta_y = vol_area_top + 10
        for i, cl in enumerate(visible):
            x = idx_to_x(i)
            dv = cl.get('delta', 0)
            dc = '#55cc77' if dv > 0 else '#cc5555'
            dt = f"{dv/1000:+.1f}K" if abs(dv) >= 1000 else f"{dv:+d}"
            c.create_text(x, delta_y, text=dt, font=('Consolas', 7, 'bold'),
                         fill=dc)

        # Volume row (abaixo do delta) - ASK se compra, BID se venda
        vol_y = vol_area_top + 24
        for i, cl in enumerate(visible):
            x = idx_to_x(i)
            is_buy = cl.get('delta', 0) > 0
            vol = cl.get('ask_total', 0) if is_buy else cl.get('bid_total', 0)
            vc = '#55cc77' if is_buy else '#cc5555'
            vt = f"{vol/1000:.1f}K" if vol >= 1000 else str(vol)
            c.create_text(x, vol_y, text=vt, font=('Consolas', 7),
                         fill=vc)

        # Volume bars (mini barras)
        bar_y_top = vol_area_top + 36
        bar_y_bot = h - 5
        bar_h = bar_y_bot - bar_y_top
        if bar_h > 5 and visible:
            max_vol = max((cl.get('ask_total', 0) + cl.get('bid_total', 0)) for cl in visible)
            if max_vol < 1:
                max_vol = 1
            for i, cl in enumerate(visible):
                x = idx_to_x(i)
                bw_v = bar_w * 0.35
                ask_vol = cl.get('ask_total', 0)
                bid_vol = cl.get('bid_total', 0)
                ask_h = bar_h * ask_vol / max_vol
                bid_h = bar_h * bid_vol / max_vol
                y_bid_top = bar_y_bot - bid_h
                if bid_h > 0.5:
                    c.create_rectangle(x - bw_v, y_bid_top, x + bw_v, bar_y_bot,
                                      fill='#992222', outline='')
                y_ask_top = y_bid_top - ask_h
                if ask_h > 0.5:
                    c.create_rectangle(x - bw_v, y_ask_top, x + bw_v, y_bid_top,
                                      fill='#229944', outline='')

    def on_close(self):
        self.running = False
        try:
            mt5.shutdown()
        except Exception:
            pass
        self.root.destroy()


def main():
    root = tk.Tk()
    root.minsize(900, 500)
    app = VisualTerminal(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
