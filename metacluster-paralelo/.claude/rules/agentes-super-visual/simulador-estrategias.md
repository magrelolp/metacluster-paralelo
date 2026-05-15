# Agente: Simulador de Estrategias

> Arquivo: Oraculo.py -> metodos _test_strategy_at(),
> _check_strategies_on_close(), _get_danger_zone(), _eval_condition(),
> _calc_entry_price(), _calc_tp_sl(), _check_order_conditions()

## Visao geral

Porta a logica de simulacao do cluster_strategy.py para o terminal em tempo real.
Usa o mesmo formato de strategies.json e reutiliza o ClusterAnalyzer.

## UI (linha dedicada no topo)

- Checkbox **SIM**: ativa o simulador
- Combo de estrategias (sempre visivel): lista as `enabled: true` de strategies.json
- Checkbox **Hist (clique=testar)**: modo de clique para testar no historico
- Labels de condicoes da estrategia selecionada (verde = bate, vermelho = nao bate)
- Status `OP:N W:N L:N (XX%)`: ordens abertas / wins / losses / win rate
- Botao **X LIMPAR**: limpa todas as ordens virtuais

## Modos de operacao

### Modo clique (Hist ativo)
Clicar num cluster fechado testa a estrategia selecionada nesse cluster como se
fosse C0 daquele momento. Se disparar, cria ordem virtual e faz walk-forward
pelos clusters seguintes para verificar TP/SL. Se nao disparar, mostra popup
com o motivo (qual condicao falhou).

### Modo automatico (Hist desligado)
Quando um novo cluster fecha, avalia automaticamente todas as estrategias
(ou a selecionada) no novo cluster. Se alguma disparar, abre ordem virtual.
O forming cluster em tempo real e usado para verificar TP/SL conforme o preco
se move (high/low do forming).

## Fluxo de avaliacao

1. **Conditions**: todas devem ser verdadeiras (AND)
2. **Entry price**: calculado via `_calc_entry_price()` - suporta todos os 9 tipos
   do cluster_strategy.py (POC, Abertura, Fechamento, +/- N passos, etc)
3. **TP/SL**: `_calc_tp_sl()` - multiplas condicoes, pega o primeiro a atingir
   (BUY: min TP / max SL, SELL: max TP / min SL)
4. **Danger zones**: `_check_order_conditions()` - bloqueia ordem se TP cair
   dentro de zona ativa (EX.SAI, EC, EV, Ultimo Topo/Fundo)

## Feedback visual

### Ordem aberta
- Linha branca horizontal: entrada (com letra B/S na ponta)
- Linha verde tracejada: TP (com label de preco)
- Linha vermelha tracejada: SL (com label)
- Linhas se estendem do cluster de abertura ate cluster de fechamento ou borda

### Ordem fechada
- Bolinha verde (WIN) ou vermelha (LOSS) no cluster/preco de fechamento
- Linhas ate o ponto de fechamento (nao continuam)

### Popup de falha (modo clique)
Aparece perto do mouse quando nenhuma estrategia dispara.
Lista cada estrategia testada e o motivo:
- Condicao falhou: `AV @ C#0 (% 75 < min 76)`
- TP invalido: `TP invalido`
- Zona de perigo: `BLOQUEADO: TP 4358.5 dentro de EX.SAI Topo #45`

## Performance

- `_check_strategies_on_close()` so roda quando count de clusters muda (~1x por
  cluster fechado, nao a cada tick)
- `_get_danger_zone()` so roda no momento da avaliacao de estrategia (click ou
  novo close), nunca dentro de `_draw()`
- `_build_zones()` e cacheado em `self._cached_zones`, invalidado apenas no
  `_update_analysis()` (novo cluster)
- `_refresh_sim_cond_status()` so atualiza labels quando novo cluster fecha
  (nao a cada 250ms do poll da engine)
- Ordens virtuais tem verificacao O(n_orders) no forming, rapida

## Arquivos de estrategia

- `strategies.json`: formato JSON com lista de estrategias
- Botoes EXP/IMP na barra inferior (e dentro da janela ESTRATEGIAS) permitem
  exportar/importar. Importacao oferece MESCLAR (manter + adicionar por nome)
  ou SUBSTITUIR.
- Recarga automatica: callback monkey-patchado em `_toggle_strategy` garante
  que ligar/desligar estrategias na janela atualiza o combo imediatamente.

## Tipos de condicao suportados

### Tipos base (do cluster_strategy.py)

| Tipo | Origem |
|------|--------|
| Cluster Direcao/Compra/Venda | direto via delta |
| Excesso Compra (EC), Ausencia Compra (AC) | analyzer.exc_aus + filtro min_pct |
| Excesso Venda (EV), Ausencia Venda (AV) | analyzer.exc_aus + filtro min_pct |
| Progressao Compra (PC), Regressao (RC) | analyzer.progressions |
| Progressao Venda (PV), Regressao (RV) | analyzer.progressions |
| EX.SAI Topo / Fundo | analyzer.excess_top / excess_bottom |
| POC Cross UP / DOWN | analyzer.poc_crossings (com poc_ref_cluster opcional) |
| Delta > / Delta < | valor direto |
| Volume > / Volume < | valor direto |
| Preco > Ultimo Topo / Preco < Ultimo Fundo | analyzer.get_top/bottom_segments |

### Tipos combinados OR (via `_EXTRA_COND_TYPES`)

Ver agente `condicoes-combinadas-or.md`.

Duplos (2 conceitos em OR):
- EC ou PC, AC ou RC, EV ou PV, AV ou RV (por direcao)
- EC ou EV, AC ou AV, PC ou PV, RC ou RV (qualquer direcao)

Quadruplos (4 conceitos em OR):
- AC ou RC ou EC ou PC (qualquer evento de compra)
- AV ou RV ou EV ou PV (qualquer evento de venda)

Aceitam sintaxe `X/Y` ou `a/b/c/d` no campo `Min %` para thresholds
individuais por elemento do OR.

### Tipos Nivel Grande (via `_EXTRA_COND_TYPES`)

Ver agente `nivel-grande.md`.

12 tipos que avaliam niveis internos do cluster vs POC de outro cluster:
- Nivel Grande [Compra/Venda/] [Acima/Abaixo] POC (6 tipos base)
- Nivel Grande [Compra/Venda/] [Acima/Abaixo] OU POC (6 variantes com
  fallback para POC do proprio cluster)

### Order conditions adicionais (via `_EXTRA_ORDER_COND_*`)

Ver agente `swings-ativos.md`.

- Proximo Swing pra Cima - bloqueio de TP em swing high ativo
- Proximo Swing pra Baixo - bloqueio de TP em swing low ativo

### Tipos PV/PC (Progressoes como gatilho)

Tres condicoes que consomem progressoes. PV (resistencia) e PC (suporte)
tem state dicts separados (`_used_pv_indices` vs `_used_pc_indices`).

- **Retracao POC PV** — C0 se aproxima/toca/rompe POC de PV ativa
  (resistencia). Dispara ordens SELL. Helper `_retracao_poc_match`
  com `prog_type='PV'`. Suporta `eval_mode` (closed/forming/both) e
  `max_triggers`. Invalida se close > POC.
  Ver agente `retracao-poc-pv.md`.

- **Retracao POC PC** — espelho do anterior. C0 se aproxima/toca/rompe
  POC de PC ativa (suporte). Dispara ordens BUY. Mesmo helper com
  `prog_type='PC'`. Invalida se close < POC.
  Ver agente `retracao-poc-pv.md` (cobre ambos).

- **Quebra Liq PV** — C0 de compra abre acima da ref da PV apos sweep
  (close > POC da PV acontece ANTES, e o gatilho e nao a invalidacao).
  Compartilha `_used_pv_indices` com Retracao POC PV.
  Ver agente `quebra-liq-pv.md`.

**REGRA CRITICA**: Retracao POC PV invalida por close > POC. Quebra Liq
PV usa a mesma quebra como GATILHO. Retracao POC PC invalida por close
< POC (espelhada). Nao confundir regras.

## min_pct (tolerancia de porcentagem)

Para EC/AC/EV/AV o campo `min_pct` filtra por magnitude minima de mudanca de
volume. Comparacao usa `round(abs(pct))` para bater com o valor mostrado na UI
(que arredonda para inteiro).

Para tipos combinados OR, o campo aceita sintaxe `X/Y` (duplos) ou
`a/b/c/d` (quadruplos) com thresholds individuais por elemento.

Para tipos Nivel Grande, o `min_pct` representa a % minima da largura da
barrinha do nivel em relacao ao nivel mais cheio do cluster.

## TP/SL Real (modo de fechamento)

Checkbox "TP/SL Real" ao lado do botao ORDENS AUTOMATICAS. Controla como
ordens virtuais sao fechadas:

**OFF (default)**: usa `forming['high']` e `forming['low']` (o high/low do
cluster em formacao). Mais sensivel - captura wicks rapidos. Fluxo:
```python
if self.forming and self.forming['count'] > 0:
    self._check_virtual_orders_hit(forming['high'], forming['low'])
```

**ON**: usa o bid/ask atual do MT5 (mid point). Mais fiel a ordens reais
do broker. Perde hits muito rapidos entre dois polls (raros em 250ms).
```python
if self._last_tick_bid is not None:
    mid = (self._last_tick_bid + self._last_tick_ask) / 2.0
    self._check_virtual_orders_hit(mid, mid)
```

O `_last_tick_bid/ask` e atualizado a cada poll do loop real-time via
`mt5.symbol_info_tick()`.

Persistido em `visual_settings.json -> sim_realtime_tpsl`.

## Status visual do replay

Quando uma ordem e reproduzida no chart via clique no LogViewer, o label
acima da linha de entrada mostra o status:

- `REPLAY [WIN]: nome_estrategia` em verde `#44ff44`
- `REPLAY [LOSS]: nome_estrategia` em vermelho `#ff4444`
- `REPLAY [OPEN]: nome_estrategia` em laranja `#ffaa00`

Alem da bolinha de WIN/LOSS no preco de fechamento. O status vem do campo
`result` da entrada do log, entao persiste entre sessoes.

## Diferenca vs cluster_strategy.py

- Ordens rastreadas ao longo do tempo (WIN/LOSS), nao apenas projecao one-shot
- Modo automatico real-time (fora do click)
- UI integrada na mesma janela do terminal (nao e uma janela separada)
- Danger zone check funciona em ambos modos (clique e tempo real)

## Integracao com o Log (entry_log.jsonl)

Toda ordem aberta no MODO AUTOMATICO (nao no clique) e logada via
`_make_log_entry()` + `_log_append()`. A ordem recebe um `log_id`.

Quando a ordem fecha (TP ou SL bate em `_check_virtual_orders_hit`), o log
e atualizado in-place via `_log_update_by_id()` mudando `result` de OPEN
para WIN/LOSS + `closed_at` + `closed_price`.

O log NUNCA registra ordens abertas via clique no historico (modo Hist) -
essas sao apenas para teste visual e nao devem poluir o historico de
performance da estrategia.

Veja `log-entradas.md` para detalhes do sistema de log.

## Protecao de ordens

Ver `protecao-ordens.md` para o sistema completo de 4 barreiras.
Resumo:
- Maximo 1 ordem aberta por vez (checa virtual + MT5 real)
- Bloqueio durante rebuild (auto-ajuste step/delta)
- Cooldown 3s pos-rebuild
- Ultima barreira: mt5.positions_get() direto antes do send_order

## Modo Real

Ver `modo-real-mt5.md` para detalhes de ordens reais no MT5.

## Auto-ajuste step/delta

Ver `auto-ajuste-step-delta.md` para o sistema de ajuste automatico
que adapta passo e delta conforme velocidade do mercado.
