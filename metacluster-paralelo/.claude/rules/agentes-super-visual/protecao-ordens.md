# Agente: Protecao de Ordens (Seguranca Critica)

> REGRA CRITICA: ordens reais envolvem dinheiro real. As protecoes
> documentadas neste agente NUNCA podem ser removidas ou enfraquecidas.
> Arquivo: Oraculo.py

## Visao geral

Sistema de 4 barreiras que impedem abertura de ordens duplicadas,
ordens durante rebuild, e ordens em condicoes de mercado perigosas.
Todas as barreiras precisam ser ultrapassadas pra uma ordem real sair.

## As 4 barreiras (em ordem de execucao)

### Barreira 1: _is_orders_blocked() (inicio da avaliacao)

Chamada no inicio de `_check_strategies_on_close`. Retorna True se
QUALQUER condicao abaixo for verdadeira:

1. `_rebuilding == True` - auto-ajuste step/delta em andamento
2. `time() < _rebuild_cooldown_until` - cooldown 3s pos-rebuild
3. `_loading == True` - carregando historico
4. `_has_any_open_order() == True` - ja tem ordem aberta

Se retorna True, `_check_strategies_on_close` retorna imediatamente
sem avaliar NENHUMA estrategia.

### Barreira 2: _has_any_open_order() (dupla verificacao)

Checa em 2 camadas:
1. Cache local `_real_positions_cache` (atualizado a cada 0.5s) - 0ms
2. `mt5.positions_get()` direto como fallback - 2-5ms

Tambem checa ordens virtuais: `any(o['status'] == 'OPEN')`.

### Barreira 3: Flags de estado (antes de enviar real)

Mesmo apos a Barreira 1 passar, checa novamente:
- `_sim_real_mode` desligado -> pula envio real
- `_speed_protect_paused` -> pula (protecao de velocidade)
- `_order_executor is None` -> pula (bug)
- `_rebuilding` -> pula (redundancia)

### Barreira 4: MT5 direto antes do send_order (ultima barreira)

IMEDIATAMENTE antes de chamar `send_order()`, faz
`mt5.positions_get(symbol)` FRESCO e procura `magic == 1100`.
Se encontra, BLOQUEIA com log dos tickets.

Isso e a camada mais critica: mesmo que todas as outras falharem
por algum bug, essa impede a duplicacao no MT5.

## Flag _rebuilding

### Onde e setada True:
- `_maybe_auto_adjust`: IMEDIATAMENTE ao decidir ajustar (ANTES do after)
- `_apply_top_step_delta`: no inicio da funcao

### Onde e setada False:
- `_run_engine`: quando historico termina de carregar (`_loading = False`)
- `_rebuild_with_params`: apos reprocessar ticks

### REGRA: _rebuilding = True DEVE ser sincrono
Nunca setar via `root.after()` ou em callback. Deve ser na mesma
chamada que decide ajustar, sem gap temporal.

## Cooldown pos-rebuild

- Flag `_pending_rebuild_cooldown` setada em `_maybe_auto_adjust`
- Cooldown real aplicado em `_run_engine` QUANDO rebuild termina:
  `_rebuild_cooldown_until = time() + 3.0`
- Os 3 segundos comecam quando o rebuild DE FATO termina
- Evita ordens espurias disparadas por clusters recem-reconstruidos

## Limite de 1 ordem por vez

- `_has_any_open_order()` retorna True se:
  - Qualquer `_virtual_orders[i]['status'] == 'OPEN'`
  - Qualquer posicao no MT5 com `magic == 1100`
- Resultado: NUNCA abre uma segunda ordem enquanto a primeira esta aberta
- Vale tanto pra virtual quanto pra real

## Protecao de velocidade

- Checkbox "Prot.Vel" no grupo REAL
- Pausa envio de ordens reais quando:
  - Velocidade normalizada < `_speed_threshold` (default 8s)
  - OU spread/step ratio > `_spread_threshold` (default 1.5)
- Ordens virtuais continuam (preserva backtest)
- Retoma automaticamente quando mercado desacelera
- Configuravel no Menu Desenvolvedor

## Auto-ajuste e ordens

- `_maybe_auto_adjust` NUNCA ajusta se `_has_any_open_order()` True
- Espera a ordem fechar antes de considerar rebuild
- Apos rebuild: cooldown de 3 segundos

## Defesa em 3 camadas contra POSICAO ORFA (sem SL)

> Incidente historico (abril/2026): ORDEM RAPIDA SELL entrou com slippage,
> distancia do SL ficou abaixo do `stops_level` do broker, Etapa 2 (SLTP)
> foi rejeitada com retcode != DONE. Codigo so logou warning e retornou
> `(True, ticket, "OK")`. Tracker virtual marcou LOSS quando high teorico
> bateu — mas MT5 seguiu com a posicao aberta sem SL perdendo dinheiro.

### Camada 1 — OrderExecutor enforcement
Em `send_order` apos Etapa 2 falhar:
1. Le `trade_stops_level` do simbolo.
2. Retry ate 3x ampliando SL em +20% a cada tentativa (respeita stops_level).
3. Confirma via `positions_get` que o SL/TP PERSISTIU (retcode DONE nao basta).
4. Se todos falharem: `close_position()` imediato. Retorna
   `(False, ticket, "stage2_failed_orphan_closed")`.
5. Se close tambem falhar: retorna
   `(False, ticket, "stage2_failed_ORPHAN_ALIVE")` — caller dispara alarme.

### Camada 2 — Tracker safety net (Oraculo)
No `_check_virtual_orders_hit`, antes de marcar WIN/LOSS de ordem REAL:
1. `mt5.positions_get(ticket=real_ticket)` verifica se MT5 ainda ve aberta.
2. Se aberta: dispara `close_position` em thread (nao trava o poll).
3. Se o close falhar: toast persistente avisando pro usuario fechar manual.

### Camada 3 — Audit thread (OrderExecutor)
No `_manage_loop` (ja rodando a 0.5s), roda `_audit_orphan_positions`:
1. Lista positions com magic=1100 E `ticket in _sent_tickets` (so orders
   desta sessao; NAO mexe em posicoes pre-existentes ou manuais).
2. Para cada com `sl == 0`: calcula SL seguro (preco atual +/- stops_level*pt*mult).
3. Tenta aplicar. Incrementa contador `_orphan_retries[ticket]`.
4. Apos 5 falhas consecutivas: FECHA a posicao.

### Por que 3 camadas?
Redundancia. Cada uma sozinha pegaria 99% dos casos.
- Camada 1 e a defesa primaria (raiz, no ponto de falha).
- Camada 2 pega casos onde executor crashou ou retornou tarde demais.
- Camada 3 pega tudo que escapou (edge cases: desconexao, broker mudando
  regras, SL removido externamente, crash apos Camada 1).

### Cuidado critico: `_sent_tickets`
Set mantido pelo `OrderExecutor` com tickets enviados NESTA SESSAO.
Camada 3 SO audita posicoes neste set. Posicoes antigas/manuais com
magic=1100 sao preservadas. Limpa automaticamente quando posicao fecha.

## O que NUNCA pode ser alterado

1. A ordem das 4 barreiras (1->2->3->4)
2. A Barreira 4 (MT5 direto antes do send) - ultima linha de defesa
3. O `_rebuilding = True` sincrono no _maybe_auto_adjust
4. O cooldown de 3 segundos pos-rebuild
5. A checagem de `magic == 1100` nas posicoes do MT5
6. O limite de 1 ordem aberta por vez
7. As 3 camadas de defesa contra orfas. Todas sao redundantes de
   proposito. Nunca remover por "estar funcionando".
8. O filtro `_sent_tickets` na Camada 3 — sem ele, audit fecharia
   posicoes antigas/manuais do usuario.

## Fluxo completo

```
_check_strategies_on_close() / _check_forming_conditions()
  |-- _is_orders_blocked()? --> rebuilding/cooldown/loading/open --> RETURN
  |-- cluster count mudou? / forming condition? --> nao --> RETURN
  |-- condicoes AND da estrategia? --> alguma falhou --> CONTINUE (prox strat)
  |-- entry/tp/sl calculados? --> invalido --> CONTINUE
  |-- danger zones? --> bloqueado --> CONTINUE
  |-- cria ordem VIRTUAL (sempre, mesmo em modo real)
  |-- _sim_real_mode? --> off --> PULA real
  |-- _speed_protect_paused? --> True --> PULA real
  |-- _order_executor? --> None --> PULA real
  |-- _rebuilding? --> True --> PULA real
  |-- mt5.positions_get() magic=1100? --> tem --> BLOQUEADO
  \-- _send_order_threaded() --> THREAD SEPARADA
        |-- Etapa 1: TRADE_ACTION_DEAL sem SL/TP (rapido)
        |-- Etapa 2: TRADE_ACTION_SLTP sobre preco real
        \-- _on_order_result() callback na thread principal
```

## Arquivos relacionados

- `Oraculo.py` -> _has_any_open_order
- `Oraculo.py` -> _is_orders_blocked
- `Oraculo.py` -> _check_strategies_on_close
- `Oraculo.py` -> _check_forming_conditions
- `Oraculo.py` -> _send_order_threaded (thread separada)
- `Oraculo.py` -> _on_order_result (callback)
- `Oraculo.py` -> _show_mt5_error_popup
- `Oraculo.py` -> _maybe_auto_adjust
- `Oraculo.py` -> _apply_top_step_delta
- `order_executor.py` -> send_order (2 etapas: DEAL + SLTP)
