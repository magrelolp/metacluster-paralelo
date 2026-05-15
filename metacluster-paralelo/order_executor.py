"""
OrderExecutor - modulo de execucao de ordens reais no MT5.

Encapsula o envio de ordens (BUY/SELL) com SL/TP inicial, modificacao
pos-abertura, breakeven e trailing stop. Desenhado para ser usado pelo
Oraculo.py sem poluir o arquivo principal.

Baseado na logica do boleta_simples.py / captura_tela_mt5_visuais_5nT.py
do projeto ROBO VISUAL v2.
"""
import threading
import time
import MetaTrader5 as mt5


_FILLING_FOK = getattr(mt5, 'ORDER_FILLING_FOK', 0)
_FILLING_IOC = getattr(mt5, 'ORDER_FILLING_IOC', 1)
_FILLING_RETURN = getattr(mt5, 'ORDER_FILLING_RETURN', 2)
_SYM_FILL_FOK = 1       # SYMBOL_FILLING_FOK (bitmask)
_SYM_FILL_IOC = 2       # SYMBOL_FILLING_IOC (bitmask)


def _get_filling_mode(symbol):
    """Detecta o filling mode suportado pelo simbolo.
    Cada broker/simbolo aceita modos diferentes. Retorna o primeiro suportado."""
    info = mt5.symbol_info(symbol)
    if info is None:
        return _FILLING_IOC
    modes = info.filling_mode
    if modes & _SYM_FILL_FOK:
        return _FILLING_FOK
    if modes & _SYM_FILL_IOC:
        return _FILLING_IOC
    return _FILLING_RETURN


class OrderExecutor:
    """Envia e gerencia ordens reais no MT5.

    Uso basico:
        ex = OrderExecutor(logger=print)
        ex.start()
        ex.send_order(symbol='XAUUSDm', direction='BUY',
                      volume=0.01, entry=4700.0, tp=4705.0, sl=4695.0,
                      magic=1234, strategy_name='minha_estrategia',
                      breakeven_pts=2000, trailing_step_pts=1500)
        # ...
        ex.stop()
    """

    def __init__(self, logger=None, magic_base=1100, deviation=10):
        self._logger = logger or (lambda msg, tag='info': None)
        self._magic_base = magic_base
        self._deviation = deviation
        # Mapa de position_ticket -> config de gerenciamento
        # {ticket: {'entry', 'direction', 'breakeven_pts', 'trailing_step_pts',
        #           'be_active': False, 'trail_active': False, 'last_sl'}}
        self._managed = {}
        # Tickets enviados POR ESTA SESSAO (Camada 3 so audita estes —
        # posicoes antigas/manuais magic=1100 NAO sao tocadas).
        self._sent_tickets = set()
        self._orphan_retries = {}  # ticket -> attempts na Camada 3
        # Pending orders aguardando fill (BUY_LIMIT/SELL_LIMIT).
        # ticket -> {'symbol', 'direction', 'breakeven_pts', 'trailing_step_pts'}
        # Quando o pending vira posicao, transferimos pra _managed (se BE/trail).
        self._pending = {}
        self._lock = threading.Lock()
        self._running = False
        self._thread = None

    # ================================================================
    # API publica
    # ================================================================

    def start(self):
        """Inicia a thread de gerenciamento (BE + trailing)."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._manage_loop, daemon=True)
        self._thread.start()

    def stop(self):
        """Para a thread de gerenciamento."""
        self._running = False

    def send_order(self, symbol, direction, volume, entry, tp=None, sl=None,
                   magic=None, strategy_name='', comment='',
                   breakeven_pts=0, trailing_step_pts=0,
                   execution_mode='MARKET', limit_expiration_sec=60):
        """Envia uma ordem a mercado OU pending limit. Retorna (success, ticket|None, msg).

        Args:
            symbol: simbolo (ex: 'XAUUSDm')
            direction: 'BUY' ou 'SELL'
            volume: lote (ex: 0.01)
            entry: preco de entrada. Em MARKET e teorico (real usa bid/ask atual).
                   Em LIMIT e o preco EXATO em que a ordem espera (BUY_LIMIT/SELL_LIMIT).
            tp: take profit em preco
            sl: stop loss em preco
            magic: magic number da ordem (None = auto)
            strategy_name: nome da estrategia (usado no comment e no management)
            comment: comment adicional
            breakeven_pts: se > 0, ativa breakeven apos esse n de pontos de lucro
            trailing_step_pts: se > 0, ativa trailing stop com esse step
            execution_mode: 'MARKET' (default) ou 'LIMIT'
                - MARKET: TRADE_ACTION_DEAL imediato + SLTP em 2a etapa
                - LIMIT: TRADE_ACTION_PENDING aguarda preco tocar `entry`. SL/TP
                  ja vao no mesmo request (preco de fill e conhecido).
            limit_expiration_sec: tempo (segundos) ate o pending expirar no
                broker se nao for tocado. Default 60s.
        """
        if magic is None:
            magic = self._magic_base

        # Garante que o simbolo esta selecionado no Market Watch
        if not mt5.symbol_select(symbol, True):
            err = f"Nao foi possivel selecionar {symbol}"
            self._log(err, 'warn')
            return False, None, err

        # === LIMIT: ordem pendente ===
        # Branch separado pra nao misturar com a logica market 2-stage.
        if str(execution_mode).upper() == 'LIMIT':
            return self._send_limit_order(
                symbol, direction, volume, entry, tp, sl, magic,
                strategy_name, comment, breakeven_pts, trailing_step_pts,
                limit_expiration_sec)

        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return False, None, "symbol_info_tick retornou None"

        # Preco de mercado atual conforme direcao
        if direction == 'BUY':
            order_type = mt5.ORDER_TYPE_BUY
            price = float(tick.ask)
        else:
            order_type = mt5.ORDER_TYPE_SELL
            price = float(tick.bid)

        # SL/TP pre-calculados como fallback (usados na etapa 2)
        sl_price = round(float(sl), 5) if sl is not None else 0.0
        tp_price = round(float(tp), 5) if tp is not None else 0.0

        # === ETAPA 1: Entrada RAPIDA sem SL/TP (inspirado na Boleta MQ5) ===
        # Envia ordem a mercado sem SL/TP para execucao mais rapida.
        # SL/TP serao aplicados na etapa 2 (TRADE_ACTION_SLTP) sobre preco real.
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": float(volume),
            "type": order_type,
            "price": round(price, 5),
            "sl": 0.0,   # sem SL (aplicado depois)
            "tp": 0.0,   # sem TP (aplicado depois)
            "deviation": self._deviation,
            "magic": int(magic),
            "comment": (comment or strategy_name or "Oraculo")[:31],
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": _get_filling_mode(symbol),
        }

        self._log(
            f"[EXEC] ETAPA1: enviando {direction} {symbol} vol={volume} "
            f"entry_teorica={float(entry):.3f} price_real={price:.3f} "
            f"(SL/TP aplicados na etapa 2)", 'header')

        result = mt5.order_send(request)
        if result is None:
            err = f"order_send retornou None. last_error={mt5.last_error()}"
            self._log(err, 'warn')
            return False, None, err

        if result.retcode != mt5.TRADE_RETCODE_DONE:
            err = f"order_send retcode={result.retcode} {result.comment}"
            self._log(err, 'warn')
            return False, None, err

        # Ordem executada - descobre o ticket da posicao
        ticket = int(result.order)
        time.sleep(0.1)
        position_ticket = self._find_position_ticket(symbol, int(magic), ticket)
        # Registra ticket como "enviado por nos" pra Camada 3 auditar
        if position_ticket:
            with self._lock:
                self._sent_tickets.add(int(position_ticket))

        # === ETAPA 2: Aplica SL/TP sobre preco REAL de abertura ===
        # CAMADA 1 DE DEFESA (Posicao Orfa): se a SLTP falhar (broker
        # rejeita por stops_level, freeze_level, etc), tentamos ate 3x
        # ampliando a distancia do SL. Se ainda falhar, FECHAMOS a
        # posicao imediatamente — nunca deixar orfa sem SL.
        stage2_ok = True  # assume sucesso ate provar o contrario
        stage2_reason = 'OK'
        if position_ticket and (sl_price > 0 or tp_price > 0):
            stage2_ok = False  # agora precisa provar sucesso
            try:
                pos = mt5.positions_get(ticket=position_ticket)
                if not pos:
                    stage2_reason = 'position_not_found_for_sltp'
                    self._log(
                        f"[EXEC] ETAPA2: posicao {position_ticket} "
                        f"nao encontrada pra aplicar SL/TP", 'warn')
                else:
                    real_open = pos[0].price_open
                    sinfo = mt5.symbol_info(symbol)
                    pt = sinfo.point if sinfo else 0.01
                    stops_lvl = int(sinfo.trade_stops_level) if sinfo else 0
                    # distancia minima exigida pelo broker (em preco)
                    min_dist = stops_lvl * pt
                    # Recalcula SL/TP sobre preco real (nao teorico)
                    if entry is not None and float(entry) > 0:
                        if direction == 'BUY':
                            tp_dist_req = float(tp) - float(entry) if tp else 0
                            sl_dist_req = float(entry) - float(sl) if sl else 0
                        else:
                            tp_dist_req = float(entry) - float(tp) if tp else 0
                            sl_dist_req = float(sl) - float(entry) if sl else 0
                    else:
                        if direction == 'BUY':
                            tp_dist_req = (tp_price - real_open) if tp_price > 0 else 0
                            sl_dist_req = (real_open - sl_price) if sl_price > 0 else 0
                        else:
                            tp_dist_req = (real_open - tp_price) if tp_price > 0 else 0
                            sl_dist_req = (sl_price - real_open) if sl_price > 0 else 0

                    # Retry loop: se rejeitar por stops/freeze level,
                    # amplia ate respeitar min_dist (com 20% de folga)
                    max_retries = 3
                    for attempt in range(1, max_retries + 1):
                        # Garante distancia >= min_dist em cada retry
                        # (expande 20% a cada tentativa). min_dist=0 no 1o.
                        mult = 1.0 + 0.2 * (attempt - 1)
                        need_dist = (min_dist * mult) if attempt > 1 else 0.0
                        sl_dist = max(sl_dist_req, need_dist)
                        tp_dist = max(tp_dist_req, need_dist)
                        if direction == 'BUY':
                            final_sl = round(real_open - sl_dist, 5) if sl_dist > 0 else 0.0
                            final_tp = round(real_open + tp_dist, 5) if tp_dist > 0 else 0.0
                        else:
                            final_sl = round(real_open + sl_dist, 5) if sl_dist > 0 else 0.0
                            final_tp = round(real_open - tp_dist, 5) if tp_dist > 0 else 0.0

                        sltp_req = {
                            "action": mt5.TRADE_ACTION_SLTP,
                            "symbol": symbol,
                            "position": position_ticket,
                            "sl": final_sl,
                            "tp": final_tp,
                        }
                        sltp_result = mt5.order_send(sltp_req)
                        if sltp_result and sltp_result.retcode == mt5.TRADE_RETCODE_DONE:
                            # Confirma via positions_get que SL/TP estao la
                            confirm = mt5.positions_get(ticket=position_ticket)
                            applied_sl = confirm[0].sl if confirm else 0
                            applied_tp = confirm[0].tp if confirm else 0
                            if (sl_dist <= 0 or applied_sl > 0) and \
                               (tp_dist <= 0 or applied_tp > 0):
                                stage2_ok = True
                                stage2_reason = 'OK'
                                self._log(
                                    f"[EXEC] ETAPA2: SL/TP aplicados "
                                    f"(tentativa {attempt}) "
                                    f"sl={applied_sl:.3f} tp={applied_tp:.3f} "
                                    f"(open={real_open:.3f} "
                                    f"stops_lvl={stops_lvl})", 'info')
                                break
                            else:
                                self._log(
                                    f"[EXEC] ETAPA2: retcode=DONE mas "
                                    f"SL/TP nao persistiram "
                                    f"(sl={applied_sl} tp={applied_tp}) "
                                    f"— retry", 'warn')
                        else:
                            rc = sltp_result.retcode if sltp_result else '?'
                            cm = sltp_result.comment if sltp_result else ''
                            stage2_reason = f'retcode={rc} {cm}'
                            self._log(
                                f"[EXEC] ETAPA2: FALHA (tentativa {attempt}/"
                                f"{max_retries}) retcode={rc} "
                                f"sl_dist={sl_dist:.3f} min={min_dist:.3f} "
                                f"comment={cm}", 'warn')
                        time.sleep(0.15)  # breve pausa entre retries
            except Exception as e:
                stage2_reason = f'exception: {e}'
                self._log(f"[EXEC] ETAPA2: excecao SL/TP: {e}", 'warn')

            # Se ainda nao deu certo apos os retries, FECHA a posicao.
            # Melhor pequena perda controlada do que posicao sem SL.
            if not stage2_ok and position_ticket:
                self._log(
                    f"[EXEC] ETAPA2 FALHOU 3x — FECHANDO posicao orfa "
                    f"{position_ticket} razao={stage2_reason}", 'error')
                ok_close, close_msg = self.close_position(position_ticket)
                if ok_close:
                    return (False, position_ticket,
                            f"stage2_failed_orphan_closed: {stage2_reason}")
                else:
                    # Situacao critica: SLTP falhou E close falhou.
                    # Registra no log, retorna False pra caller disparar
                    # alarme sonoro persistente.
                    self._log(
                        f"[EXEC] CRITICO: orfa {position_ticket} NAO fechou! "
                        f"close_msg={close_msg}", 'error')
                    return (False, position_ticket,
                            f"stage2_failed_ORPHAN_ALIVE: {stage2_reason} | "
                            f"close_err: {close_msg}")

        if position_ticket is None:
            self._log(
                f"[EXEC] ordem executada mas position nao encontrada "
                f"(ticket={ticket})", 'warn')
            return True, ticket, "ordem executada"

        self._log(
            f"[EXEC] ordem executada! position_ticket={position_ticket}",
            'info')

        # Registra para gerenciamento se tem BE ou trailing
        if breakeven_pts > 0 or trailing_step_pts > 0:
            with self._lock:
                self._managed[position_ticket] = {
                    'symbol': symbol,
                    'direction': direction,
                    'entry': float(price),
                    'initial_sl': sl_price,
                    'breakeven_pts': int(breakeven_pts),
                    'trailing_step_pts': int(trailing_step_pts),
                    'be_active': False,
                    'trail_active': trailing_step_pts > 0,
                    'last_sl': sl_price,
                }

        return True, position_ticket, "OK"

    def _send_limit_order(self, symbol, direction, volume, entry, tp, sl,
                          magic, strategy_name, comment,
                          breakeven_pts, trailing_step_pts,
                          expiration_sec):
        """Envia BUY_LIMIT ou SELL_LIMIT pendente.
        Diferente de market: SL/TP ja vao no MESMO request (preco de fill
        e conhecido = `entry`). Nao tem 2-stage. Retorna o ticket do PENDING
        ORDER (nao posicao — ainda nao houve fill).

        Caso o preco tenha passado pelo nivel: broker rejeita com codigo
        de invalid_price/invalid_stops. Retornamos False sem barulho —
        e o equivalente a "perdemos a oportunidade", mesmo efeito que se
        a ordem tivesse expirado.
        """
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return False, None, "symbol_info_tick retornou None"

        if entry is None or float(entry) <= 0:
            return False, None, "entry invalido pra LIMIT"
        entry_price = round(float(entry), 5)

        if direction == 'BUY':
            order_type = mt5.ORDER_TYPE_BUY_LIMIT
            cur = float(tick.ask)
            # BUY_LIMIT requer entry < ASK atual. Se ja passou, reject.
            if entry_price >= cur:
                err = (f"BUY_LIMIT entry {entry_price:.3f} >= ASK atual "
                       f"{cur:.3f} — preco ja passou, ordem nao enviada")
                self._log(f"[EXEC-LIMIT] {err}", 'warn')
                return False, None, err
        else:
            order_type = mt5.ORDER_TYPE_SELL_LIMIT
            cur = float(tick.bid)
            # SELL_LIMIT requer entry > BID atual.
            if entry_price <= cur:
                err = (f"SELL_LIMIT entry {entry_price:.3f} <= BID atual "
                       f"{cur:.3f} — preco ja passou, ordem nao enviada")
                self._log(f"[EXEC-LIMIT] {err}", 'warn')
                return False, None, err

        sl_price = round(float(sl), 5) if sl is not None else 0.0
        tp_price = round(float(tp), 5) if tp is not None else 0.0

        # Expiracao: ORDER_TIME_SPECIFIED com timestamp absoluto.
        # Em alguns brokers usar ORDER_TIME_GTC e cancelar manualmente.
        # Tentamos SPECIFIED primeiro (broker cancela sozinho).
        exp_ts = int(time.time()) + max(5, int(expiration_sec))
        # Fallback chain de type_filling. Comeca com o detectado pelo simbolo;
        # se broker rejeitar com REJECT generico (10006), tenta os outros.
        # Pra PENDING orders, RETURN e o padrao oficial (FOK/IOC sao pra
        # MARKET). Alguns brokers (ex: Exness) aceitam FOK/IOC pra MARKET
        # mas as vezes rejeitam pendings com FOK.
        detected_fill = _get_filling_mode(symbol)
        fill_chain = [detected_fill]
        for f in (_FILLING_RETURN, _FILLING_FOK, _FILLING_IOC):
            if f != detected_fill and f not in fill_chain:
                fill_chain.append(f)

        request = {
            "action": mt5.TRADE_ACTION_PENDING,
            "symbol": symbol,
            "volume": float(volume),
            "type": order_type,
            "price": entry_price,
            "sl": sl_price,
            "tp": tp_price,
            "deviation": self._deviation,
            "magic": int(magic),
            "comment": (comment or strategy_name or "Oraculo")[:31],
        }

        self._log(
            f"[EXEC-LIMIT] enviando {direction}_LIMIT {symbol} vol={volume} "
            f"@ {entry_price:.3f} sl={sl_price:.3f} tp={tp_price:.3f} "
            f"exp={expiration_sec}s (cur={cur:.3f})", 'header')

        result = None
        last_err = ""
        gtc_logged = False
        for attempt_idx, fill_mode in enumerate(fill_chain):
            request["type_filling"] = fill_mode
            request["type_time"] = mt5.ORDER_TIME_SPECIFIED
            request["expiration"] = exp_ts
            if attempt_idx > 0:
                self._log(
                    f"[EXEC-LIMIT] retry {attempt_idx + 1}/{len(fill_chain)} "
                    f"com type_filling={fill_mode}", 'warn')

            result = mt5.order_send(request)
            if result is None:
                last_err = (f"order_send None. "
                            f"last_error={mt5.last_error()}")
                continue

            # Alguns brokers nao aceitam ORDER_TIME_SPECIFIED — fallback GTC
            # (cancelamos manualmente do lado Python).
            if result.retcode == mt5.TRADE_RETCODE_INVALID_EXPIRATION:
                request["type_time"] = mt5.ORDER_TIME_GTC
                request.pop("expiration", None)
                if not gtc_logged:
                    self._log(
                        f"[EXEC-LIMIT] broker rejeitou expiration; "
                        f"reenviando GTC (cancel manual ao fechar cluster)",
                        'warn')
                    gtc_logged = True
                result = mt5.order_send(request)
                if result is None:
                    last_err = (f"order_send (gtc) None. "
                                f"last_error={mt5.last_error()}")
                    continue

            if result.retcode == mt5.TRADE_RETCODE_DONE:
                # Sucesso — sai do loop
                break

            # Falhou — guarda diagnostico
            last_err = (f"retcode={result.retcode} {result.comment} "
                        f"last_error={mt5.last_error()}")
            # So tenta proxima fill_mode se foi REJECT generico (10006).
            # Outros codigos (volume invalido, conta restrita, etc) — nao
            # adianta retry com fill diferente.
            if result.retcode != mt5.TRADE_RETCODE_REJECT:
                break

        if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
            err = f"pending order_send {last_err}"
            self._log(f"[EXEC-LIMIT] FALHA: {err}", 'warn')
            return False, None, err

        order_ticket = int(result.order)
        self._log(
            f"[EXEC-LIMIT] pending criado ticket={order_ticket} "
            f"@ {entry_price:.3f}", 'info')

        # Registra em _pending pra:
        # 1. Camada 3 nao tratar como orfa (nao ha posicao)
        # 2. _manage_loop detectar quando virar posicao e migrar pra _managed
        #    se tiver BE/trailing
        with self._lock:
            self._pending[order_ticket] = {
                'symbol': symbol,
                'direction': direction,
                'entry': entry_price,
                'breakeven_pts': int(breakeven_pts),
                'trailing_step_pts': int(trailing_step_pts),
                'magic': int(magic),
                'submitted_at': time.time(),
            }

        return True, order_ticket, "OK"

    def cancel_pending(self, ticket):
        """Cancela uma ordem pendente. Retorna (ok, msg)."""
        try:
            ticket = int(ticket)
        except (ValueError, TypeError):
            return False, "ticket invalido"
        req = {
            "action": mt5.TRADE_ACTION_REMOVE,
            "order": ticket,
        }
        try:
            res = mt5.order_send(req)
        except Exception as e:
            return False, f"exception: {e}"
        with self._lock:
            self._pending.pop(ticket, None)
        if res is None:
            return False, "order_send None"
        if res.retcode != mt5.TRADE_RETCODE_DONE:
            return False, f"retcode={res.retcode} {res.comment}"
        return True, "OK"

    def cancel_all_pending_with_magic(self, magic=None, symbol=None):
        """Cancela todos os pending orders com magic dado (default = magic_base).
        Util quando cluster fecha e setup expira. Retorna n cancelados."""
        if magic is None:
            magic = self._magic_base
        try:
            orders = mt5.orders_get(symbol=symbol) if symbol \
                else mt5.orders_get()
        except Exception:
            return 0
        if not orders:
            return 0
        n = 0
        for o in orders:
            if o.magic != magic:
                continue
            # So pendings (BUY_LIMIT/SELL_LIMIT/BUY_STOP/SELL_STOP)
            if o.type not in (mt5.ORDER_TYPE_BUY_LIMIT,
                              mt5.ORDER_TYPE_SELL_LIMIT,
                              mt5.ORDER_TYPE_BUY_STOP,
                              mt5.ORDER_TYPE_SELL_STOP):
                continue
            ok, msg = self.cancel_pending(o.ticket)
            if ok:
                n += 1
                self._log(
                    f"[EXEC-LIMIT] cancelado pending ticket={o.ticket} "
                    f"@ {o.price_open:.3f}", 'info')
            else:
                self._log(
                    f"[EXEC-LIMIT] falha cancel ticket={o.ticket}: {msg}",
                    'warn')
        return n

    def has_pending_with_magic(self, magic=None, symbol=None):
        """True se existe pending order com o magic dado (orders_get direto)."""
        if magic is None:
            magic = self._magic_base
        try:
            orders = mt5.orders_get(symbol=symbol) if symbol \
                else mt5.orders_get()
        except Exception:
            return False
        if not orders:
            return False
        for o in orders:
            if o.magic == magic and o.type in (
                    mt5.ORDER_TYPE_BUY_LIMIT,
                    mt5.ORDER_TYPE_SELL_LIMIT,
                    mt5.ORDER_TYPE_BUY_STOP,
                    mt5.ORDER_TYPE_SELL_STOP):
                return True
        return False

    def close_position(self, ticket):
        """Fecha uma posicao aberta a mercado."""
        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            return False, "posicao nao encontrada"
        pos = positions[0]
        symbol = pos.symbol
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return False, "tick indisponivel"
        if pos.type == mt5.ORDER_TYPE_BUY:
            close_type = mt5.ORDER_TYPE_SELL
            price = float(tick.bid)
        else:
            close_type = mt5.ORDER_TYPE_BUY
            price = float(tick.ask)
        req = {
            "action": mt5.TRADE_ACTION_DEAL,
            "position": int(ticket),
            "symbol": symbol,
            "volume": pos.volume,
            "type": close_type,
            "price": round(price, 5),
            "deviation": self._deviation,
            "magic": int(pos.magic),
            "comment": "fechamento manual",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": _get_filling_mode(symbol),
        }
        res = mt5.order_send(req)
        with self._lock:
            self._managed.pop(int(ticket), None)
        if res is None or res.retcode != mt5.TRADE_RETCODE_DONE:
            return False, f"retcode={res.retcode if res else 'None'}"
        return True, "OK"

    # ================================================================
    # Internos
    # ================================================================

    def _log(self, msg, tag='info'):
        try:
            self._logger(msg, tag)
        except Exception:
            pass

    def _find_position_ticket(self, symbol, magic, order_ticket):
        """Procura a posicao aberta que corresponde a essa ordem.

        Em contas hedging: position.ticket == result.order (mesmo numero).
        Em contas netting: position.identifier == result.order da abertura.
        Bug historico: ignorava order_ticket e retornava a 1a posicao com
        magic, fazendo a 2a+ ordem da boleta ficar sem SL/TP enquanto a
        ETAPA 2 sobrescrevia o SL/TP da posicao antiga.

        Estrategia em 3 fases:
          1. Match exato por p.ticket == order_ticket (hedging).
          2. Match por p.identifier == order_ticket (netting, caso o
             ticket da posicao tenha sido sobrescrito por reversal/swap).
          3. Fallback: posicao com magic mais RECENTE (maior p.time)
             ainda nao registrada em _sent_tickets. Preferir a mais
             recente reduz o risco do edge case "crash + restart" onde
             posicoes antigas magic=1100 ainda existem mas _sent_tickets
             esta vazio — a recem-aberta e quase sempre a de maior time.
        """
        positions = mt5.positions_get(symbol=symbol)
        if not positions:
            return None
        order_ticket = int(order_ticket) if order_ticket else 0
        if order_ticket > 0:
            for p in positions:
                if p.magic == magic and int(p.ticket) == order_ticket:
                    return int(p.ticket)
            for p in positions:
                if p.magic == magic and \
                        int(getattr(p, 'identifier', 0)) == order_ticket:
                    return int(p.ticket)
        with self._lock:
            sent = set(self._sent_tickets)
        # Fallback: candidatas com magic ainda nao registradas em _sent_tickets,
        # ordenadas por p.time DESC (mais recente primeiro). Em caso de empate
        # de time (1s de granularidade), desempata por ticket DESC.
        candidates = [p for p in positions
                      if p.magic == magic and int(p.ticket) not in sent]
        if not candidates:
            return None
        candidates.sort(
            key=lambda p: (int(getattr(p, 'time', 0)), int(p.ticket)),
            reverse=True)
        return int(candidates[0].ticket)

    def _modify_sl(self, symbol, ticket, new_sl, tp=0.0):
        """Modifica o SL de uma posicao via TRADE_ACTION_SLTP."""
        req = {
            "action": mt5.TRADE_ACTION_SLTP,
            "position": int(ticket),
            "symbol": symbol,
            "sl": round(float(new_sl), 5),
            "tp": round(float(tp), 5),
        }
        res = mt5.order_send(req)
        if res is None:
            return False
        return res.retcode == mt5.TRADE_RETCODE_DONE

    def _manage_loop(self):
        """Thread que gerencia posicoes com BE e trailing + audita orfas
        + detecta pending orders que viraram posicao (fill)."""
        while self._running:
            try:
                self._check_pending_fills()
            except Exception as e:
                self._log(f"[EXEC] erro no check_pending_fills: {e}", 'warn')
            try:
                self._check_managed_positions()
            except Exception as e:
                self._log(f"[EXEC] erro no manage_loop: {e}", 'warn')
            try:
                self._audit_orphan_positions()
            except Exception as e:
                self._log(f"[EXEC] erro no audit_orphan: {e}", 'warn')
            time.sleep(0.5)

    def _check_pending_fills(self):
        """Detecta pending orders que sumiram (filled ou expired). Se virou
        posicao, registra em _sent_tickets e _managed (se BE/trail). Senao,
        so remove do tracking."""
        with self._lock:
            pending_snap = dict(self._pending)
        if not pending_snap:
            return
        for p_ticket, cfg in pending_snap.items():
            try:
                orders = mt5.orders_get(ticket=p_ticket)
            except Exception:
                orders = None
            if orders:
                continue  # ainda pending
            # Sumiu de orders: filled, cancelled ou expirado.
            # Procura posicao do nosso magic com price_open proximo do entry.
            symbol = cfg.get('symbol')
            magic = cfg.get('magic', self._magic_base)
            entry = float(cfg.get('entry', 0))
            try:
                positions = mt5.positions_get(symbol=symbol)
            except Exception:
                positions = None
            matched_pos = None
            if positions:
                for pos in positions:
                    if pos.magic != magic:
                        continue
                    if int(pos.ticket) in self._sent_tickets:
                        continue  # ja contabilizada em outro pending
                    # Tolerancia: 1 ponto (point) do simbolo, fallback 0.01
                    sinfo = mt5.symbol_info(symbol)
                    pt = sinfo.point if sinfo else 0.01
                    if abs(pos.price_open - entry) <= max(0.001, pt * 5):
                        matched_pos = pos
                        break
            with self._lock:
                self._pending.pop(p_ticket, None)
            if matched_pos is not None:
                pticket = int(matched_pos.ticket)
                with self._lock:
                    self._sent_tickets.add(pticket)
                    if cfg.get('breakeven_pts', 0) > 0 or \
                            cfg.get('trailing_step_pts', 0) > 0:
                        self._managed[pticket] = {
                            'symbol': symbol,
                            'direction': cfg['direction'],
                            'entry': float(matched_pos.price_open),
                            'initial_sl': float(matched_pos.sl) if matched_pos.sl else 0.0,
                            'breakeven_pts': int(cfg.get('breakeven_pts', 0)),
                            'trailing_step_pts': int(cfg.get('trailing_step_pts', 0)),
                            'be_active': False,
                            'trail_active': cfg.get('trailing_step_pts', 0) > 0,
                            'last_sl': float(matched_pos.sl) if matched_pos.sl else 0.0,
                        }
                self._log(
                    f"[EXEC-LIMIT] FILL detectado: pending #{p_ticket} -> "
                    f"position #{pticket} @ {matched_pos.price_open:.3f}",
                    'info')
            else:
                self._log(
                    f"[EXEC-LIMIT] pending #{p_ticket} sumiu sem fill "
                    f"(expirado/cancelado)", 'info')

    def _audit_orphan_positions(self):
        """CAMADA 3 DE DEFESA (Posicao Orfa): patrulha posicoes magic=1100
        sem SL. Tenta aplicar SL de emergencia respeitando stops_level.
        Se falhar 5x consecutivas em uma mesma posicao, FECHA a posicao
        pra evitar perda infinita."""
        positions = mt5.positions_get()
        if not positions:
            return
        active_tickets = set()
        for p in positions:
            if p.magic != self._magic_base:
                continue
            pticket = int(p.ticket)
            active_tickets.add(pticket)
            # SEGURANCA: so audita tickets enviados POR ESTA SESSAO.
            # Posicoes antigas/manuais magic=1100 sao preservadas.
            with self._lock:
                is_ours = pticket in self._sent_tickets
            if not is_ours:
                continue
            # Orfa = sem SL. TP=0 tolerado (so SL e critico).
            if p.sl != 0.0:
                # Tem SL, limpa contador se existia
                self._orphan_retries.pop(int(p.ticket), None)
                continue
            ticket = int(p.ticket)
            attempts = self._orphan_retries.get(ticket, 0)
            # Descobre parametros do simbolo
            sinfo = mt5.symbol_info(p.symbol)
            if sinfo is None:
                continue
            pt = sinfo.point
            stops_lvl = int(sinfo.trade_stops_level)
            # Distancia minima segura: stops_level * 2 (20% de folga)
            # OU fallback 100 pontos se broker reporta 0.
            base_dist_pts = stops_lvl if stops_lvl > 0 else 100
            # Amplia 20% a cada tentativa
            mult = 1.0 + 0.2 * attempts
            sl_dist = base_dist_pts * pt * mult
            tick = mt5.symbol_info_tick(p.symbol)
            if tick is None:
                continue
            # Novo SL baseado no PRECO ATUAL (nao entry) — sempre seguro
            if p.type == mt5.ORDER_TYPE_BUY:
                cur_price = float(tick.bid)
                new_sl = round(cur_price - sl_dist, 5)
            else:
                cur_price = float(tick.ask)
                new_sl = round(cur_price + sl_dist, 5)
            # Mantem TP existente (0 = sem TP, aceitavel)
            req = {
                "action": mt5.TRADE_ACTION_SLTP,
                "position": ticket,
                "symbol": p.symbol,
                "sl": new_sl,
                "tp": p.tp,
            }
            res = mt5.order_send(req)
            if res and res.retcode == mt5.TRADE_RETCODE_DONE:
                # Confirma
                confirm = mt5.positions_get(ticket=ticket)
                if confirm and confirm[0].sl > 0:
                    self._log(
                        f"[ORFA-AUDIT] SL de emergencia aplicado "
                        f"ticket={ticket} sl={new_sl:.3f} "
                        f"(tentativa {attempts + 1})", 'info')
                    self._orphan_retries.pop(ticket, None)
                    continue
            # Falhou — incrementa contador
            attempts += 1
            self._orphan_retries[ticket] = attempts
            rc = res.retcode if res else '?'
            self._log(
                f"[ORFA-AUDIT] falha tentativa {attempts}/5 "
                f"ticket={ticket} retcode={rc}", 'warn')
            # Apos 5 tentativas, FECHA a posicao pra estancar perda
            if attempts >= 5:
                self._log(
                    f"[ORFA-AUDIT] 5 tentativas falharam — FECHANDO "
                    f"orfa ticket={ticket}", 'error')
                ok, msg = self.close_position(ticket)
                if ok:
                    self._log(
                        f"[ORFA-AUDIT] orfa {ticket} fechada com sucesso",
                        'info')
                    self._orphan_retries.pop(ticket, None)
                else:
                    self._log(
                        f"[ORFA-AUDIT] CRITICO: orfa {ticket} NAO fechou. "
                        f"msg={msg}. Feche MANUAL no MT5!", 'error')
        # Limpa caches de tickets que nao existem mais
        for t in list(self._orphan_retries.keys()):
            if t not in active_tickets:
                self._orphan_retries.pop(t, None)
        with self._lock:
            for t in list(self._sent_tickets):
                if t not in active_tickets:
                    self._sent_tickets.discard(t)

    def _check_managed_positions(self):
        with self._lock:
            tickets = list(self._managed.keys())
        if not tickets:
            return

        for ticket in tickets:
            with self._lock:
                cfg = self._managed.get(ticket)
            if not cfg:
                continue

            positions = mt5.positions_get(ticket=ticket)
            if not positions:
                # Posicao foi fechada (TP/SL bateu ou fechamento manual)
                with self._lock:
                    self._managed.pop(ticket, None)
                continue

            pos = positions[0]
            symbol = pos.symbol
            tick = mt5.symbol_info_tick(symbol)
            if tick is None:
                continue

            direction = cfg['direction']
            entry = cfg['entry']
            be_pts = cfg['breakeven_pts']
            tr_step_pts = cfg['trailing_step_pts']

            # Pega info do simbolo para converter pontos -> preco
            sinfo = mt5.symbol_info(symbol)
            if sinfo is None:
                continue
            pt = sinfo.point  # tamanho de 1 ponto em preco

            if direction == 'BUY':
                cur_price = float(tick.bid)  # preco que sairia
                profit_pts = (cur_price - entry) / pt
            else:
                cur_price = float(tick.ask)
                profit_pts = (entry - cur_price) / pt

            # ===== Breakeven =====
            if be_pts > 0 and not cfg['be_active']:
                if profit_pts >= be_pts:
                    # Move SL para entry (+1 ponto de folga)
                    new_sl = entry + (pt if direction == 'BUY' else -pt)
                    if self._modify_sl(symbol, ticket, new_sl, pos.tp):
                        with self._lock:
                            cfg['be_active'] = True
                            cfg['last_sl'] = new_sl
                        self._log(
                            f"[EXEC] BE ativado ticket={ticket} "
                            f"SL={new_sl:.3f}", 'info')

            # ===== Trailing Stop =====
            if tr_step_pts > 0:
                trail_step_price = tr_step_pts * pt
                if direction == 'BUY':
                    new_sl = cur_price - trail_step_price
                    # So move se for MAIOR que o SL atual (direcao de lucro)
                    cur_sl = pos.sl if pos.sl > 0 else cfg['last_sl']
                    if new_sl > cur_sl:
                        if self._modify_sl(symbol, ticket, new_sl, pos.tp):
                            with self._lock:
                                cfg['last_sl'] = new_sl
                else:
                    new_sl = cur_price + trail_step_price
                    cur_sl = pos.sl if pos.sl > 0 else cfg['last_sl']
                    if new_sl < cur_sl or cur_sl == 0:
                        if self._modify_sl(symbol, ticket, new_sl, pos.tp):
                            with self._lock:
                                cfg['last_sl'] = new_sl
