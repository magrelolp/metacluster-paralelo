# Agente: Modo Real MT5 (Ordens de Verdade)

> Arquivo: Oraculo.py + order_executor.py
> REGRA CRITICA: envolve dinheiro real. Ver protecao-ordens.md.

## Visao geral

Sistema que envia ordens REAIS ao MetaTrader 5 quando estrategias
disparam em modo automatico. Funciona em paralelo com ordens virtuais.

## Componentes

### OrderExecutor (order_executor.py)
- Classe separada com thread dedicada para BE/trailing
- `send_order()`: envio em DUAS ETAPAS (inspirado na Boleta MQ5)
- `close_position()`: fecha posicao a mercado
- `_manage_loop()`: thread que roda a cada 0.5s checando BE/trailing
- `_modify_sl()`: move SL via `TRADE_ACTION_SLTP`

### Envio em duas etapas (Boleta MQ5 style)

Inspirado no OrderSendAsync da Boleta Faculdade Trader:

**Etapa 1**: Entrada RAPIDA sem SL/TP
```python
request = {
    "action": TRADE_ACTION_DEAL,
    "sl": 0.0,   # sem SL (aplicado na etapa 2)
    "tp": 0.0,   # sem TP (aplicado na etapa 2)
}
mt5.order_send(request)  # executa mais rapido sem SL/TP
```

**Etapa 2 (HARDENED apos incidente abril/2026)**:
Aplica SL/TP sobre preco REAL de abertura com retry + fallback.

```python
stops_lvl = symbol_info(symbol).trade_stops_level
min_dist = stops_lvl * point
for attempt in 1..3:
    mult = 1.0 + 0.2 * (attempt - 1)
    sl_dist = max(sl_dist_req, min_dist * mult) if attempt > 1 else sl_dist_req
    final_sl = real_open +/- sl_dist
    res = mt5.order_send({"action": TRADE_ACTION_SLTP,
                          "sl": final_sl, "tp": final_tp, ...})
    # CONFIRMA persistencia — retcode DONE nao basta
    if res.retcode == DONE and positions_get(ticket).sl > 0:
        break
else:
    close_position(ticket)  # CAMADA 1 — nunca deixa orfa
    return (False, ticket, "stage2_failed_orphan_closed")
```

**Hardening chaves**:
- **Retry 3x** escalonando distancia 20% a cada tentativa (respeita
  `trade_stops_level` do broker)
- **Confirmacao via positions_get** — retcode=DONE nao basta
- **Fallback de fechamento** se retries falharem
- **Sinal explicito pro caller** via `(False, ticket, motivo)`

**Vantagens**:
- Entrada nunca rejeitada por SL/TP invalido (erro 10016 eliminado)
- SL/TP calculado sobre preco real (nao teorico)
- **Posicao NUNCA fica orfa sem SL** — ver `protecao-ordens.md` Camadas 1/2/3

### Thread separada para envio (_send_order_threaded)

O envio ao MT5 roda em thread daemon para NAO bloquear a UI:
```python
def _send_order_threaded(...):
    thread = Thread(target=_worker, daemon=True)
    thread.start()  # retorna imediatamente
    # _worker envia ordem e chama callback na thread principal
```

**Callback**: `_on_order_result()` via `root.after(0, ...)` atualiza:
- Log com ticket/status
- `_real_positions` dict
- entry_log.jsonl (real_ticket, real_sent)
- Popup de erro MT5 se falhou

**Usado em 2 locais**:
- `_check_strategies_on_close()` (estrategias regulares)
- `_check_forming_conditions()` (forming conditions)

### Pre-flight ao ativar MODO REAL
Ao clicar o botao, checa:
1. `terminal_info()` != None (MT5 conectado)
2. `trade_allowed` (AlgoTrading ligado)
3. `account_info().trade_allowed` (conta com permissao)
Se qualquer falhar, mostra erro e nao ativa.

## Popup de erro MT5

Quando ordem real falha, abre popup com:
- Codigo do erro (ex: 10019)
- Traducao (ex: "Saldo/margem insuficiente")
- Dica especifica (ex: "Deposite saldo ou reduza o lote")
- Auto-fecha em 10 segundos
- Sempre no topo (topmost)

Erros traduzidos: 10004, 10006, 10007, 10010-10021, 10024, 10026, 10027, 10030

## UI

### Grupo REAL (barra de analise, fundo vermelho #2a1010)
- Label "REAL" com triangulo de aviso
- Botao MODO REAL (com confirmacao dupla)
- Campo Lote (ex: 0.01)
- Checkbox Pos.Reais (overlay no grafico)
- Botoes TEST BUY / TEST SELL (debug)
- Checkbox Prot.Vel (protecao de velocidade)
- Checkbox Auto (auto-ajuste step/delta)
- Label de erro piscando

### Overlay de posicoes reais (Pos.Reais)
- Busca `mt5.positions_get()` a cada 0.5s (configuravel)
- Desenha no grafico:
  - Linha cyan: entry real
  - Linha vermelha: SL atual (dinamico com BE/trailing)
  - Linha verde: TP
  - Label: ticket + profit atual

### Conta MT5 (icone do olho)
- Icone 👁 no toolbar (toggle mostrar/ocultar)
- Mostra: saldo, P/L flutuante, numero da conta, alavancagem
- Atualiza a cada 5 segundos
- Clique no saldo abre historico de operacoes (ultimos 7 dias)
- Cores: verde (profit > 0), vermelho (profit < 0)

## Breakeven e Trailing Stop

Configurados por estrategia na janela de criar estrategia:
- Barra verde "GERENCIAMENTO (MODO REAL)"
- Campos em pips (mesma escala do TP "Pips fixos")
- Salvos em strategies.json: breakeven_pts, trailing_step_pts

### Breakeven
Quando lucro >= breakeven_pts:
- Move SL para entry + 1 ponto de folga
- Posicao nao pode mais dar prejuizo

### Trailing Stop
Mantem SL a trailing_step_pts de distancia do preco:
- So move na direcao de lucro (nunca recua)
- Atualizado a cada 0.5s na thread do executor

## Sons

Configurados por estrategia (barra rosa "SONS"):
- Som ao abrir: toca quando ordem virtual/real e criada
- Som WIN: toca quando ordem fecha com lucro
- Som LOSS: toca quando ordem fecha com prejuizo
- Som erro: toca quando ordem real falha (global, sempre ativo)
- Arquivos .wav na pasta SONS/
- Tocados em thread separada (zero impacto)

## Erros nao-bloqueantes

Quando ordem real falha:
- Popup com codigo + traducao + dica
- Label vermelho piscando no toolbar (6 segundos)
- Toast vermelho no canvas (5 segundos)
- Som erro.wav
- Log detalhado no Terminal

## Log distingue virtual vs real

- Campo `mode` no entry_log.jsonl: 'VIRTUAL' ou 'REAL'
- Coluna "Modo" no LogViewer
- Cores: real tem fundo vermelho escuro
- Stats separados na barra inferior:
  `Total: 45 | WR: 57% || REAL: 3 | W:1 L:1 | WR: 50%`

## Regras de seguranca

Ver `protecao-ordens.md` para o sistema completo de 4 barreiras.
Pontos criticos:
- MODO REAL sempre comeca DESLIGADO ao abrir programa
- ORDENS AUTOMATICAS precisa estar ligado pro real funcionar
- Maximo 1 ordem aberta por vez (virtual OU real)
- Clique no historico (Hist) NUNCA envia real

## Poll de 100ms

O loop de deteccao roda a cada 100ms (POLL_SEC = 0.10).
Detecta movimentos de mercado 2.5x mais rapido que o antigo 250ms.
Configuravel no Menu Desenvolvedor.

## Arquivos relacionados

- `order_executor.py` -> OrderExecutor (send_order 2 etapas, BE, trailing)
- `Oraculo.py` -> _send_order_threaded (thread separada)
- `Oraculo.py` -> _on_order_result (callback)
- `Oraculo.py` -> _show_mt5_error_popup (popup de erro)
- `Oraculo.py` -> _toggle_account_visibility, _show_trade_history
- `Oraculo.py` -> _toggle_real_mode, _send_test_order
- `Oraculo.py` -> _check_strategies_on_close (envio)
- `Oraculo.py` -> _check_forming_conditions (envio forming)
- `Oraculo.py` -> _refresh_real_positions (overlay)
- `.claude/rules/agentes-super-visual/protecao-ordens.md`
- `.claude/rules/boleta-faculdade-trader.md` (referencia)
