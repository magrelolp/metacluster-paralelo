# Agente: MASTER (Guardiao de Integridade do Sistema)

> REGRA SUPREMA: este agente tem prioridade sobre todos os outros.
> Qualquer alteracao no codigo DEVE respeitar estas regras.

## Principio fundamental

NUNCA fazer uma alteracao que quebre algo que ja esta funcionando.
Se uma mudanca solicitada pelo usuario pode afetar o funcionamento
de uma feature existente, o assistente DEVE:

1. AVISAR o usuario antes de fazer a alteracao
2. EXPLICAR o que pode quebrar
3. PEDIR confirmacao antes de prosseguir
4. Se o usuario confirmar, fazer a alteracao com protecao

## Regras de protecao

### 1. Variaveis de estado NAO podem ser sobrescritas acidentalmente

Quando widgets sao criados em frames ocultos ou duplicados,
as variaveis `self.xxx` que ja foram atribuidas a widgets
visiveis NAO podem ser redefinidas. Usar nomes locais (`_h_xxx`)
para widgets em frames ocultos/dummy.

Variaveis criticas que ja causaram bugs por sobrescrita:
- self.btn_anchor_h, self.btn_anchor_v (ancoras)
- self.btn_crosshair, self.btn_info (navegacao)
- self._search_var (busca)
- self._imbalance_var, self._imb_mult_var (imbalance)
- self._ratio_var (ratio)
- self.lbl_metrics (metricas)
- self._sym_var, self._top_ps_var, self._top_dc_var
- self._sim_real_lot_var, self._show_real_positions_var
- self._speed_protect_var, self._auto_adjust_var
- self._shortcut_preset_btns, self._shortcut_mode_btns, self._shortcut_color_btns
- self._sim_realtime_tpsl_var, self._sim_hist_var
- self._forming_cond_last_id
- self._show_pv_ativas, self._show_pv_quebradas (display de PVs)
- self._show_pc_ativas, self._show_pc_quebradas (display de PCs)
- self._used_pv_indices, self._retracao_pv_fire_counts,
  self._retracao_pv_last_cluster (estado de consumo de PVs —
  compartilhado entre Retracao POC PV e Quebra Liq PV)
- self._used_pc_indices, self._retracao_pc_fire_counts,
  self._retracao_pc_last_cluster (estado de consumo de PCs —
  so Retracao POC PC; NAO compartilhar com PV)
- self._pending_retracao_pv, self._pending_pv_use (flags de consumo PV)
- self._pending_retracao_pc (flag de consumo PC)

### 2. Features que DEVEM continuar funcionando apos qualquer mudanca

Lista de features que TEM agentes documentando seu funcionamento.
Se uma alteracao pode afetar qualquer uma, AVISAR antes:

| Feature | Agente | Arquivo |
|---------|--------|---------|
| Criacao de clusters | integridade-clusters.md | super_terminal.py |
| Formula de volume | volume-formula.md | super_terminal.py |
| Transicao hist->RT | transicao-historico-realtime.md | super_terminal.py |
| POC | poc.md | super_terminal.py |
| Swings (por close) | swings-ativos.md | cluster_strategy.py |
| EC/AC/EV/AV | excesso-compra.md / excesso-venda.md | cluster_strategy.py |
| Progressao/Regressao | progressao-regressao.md | cluster_strategy.py |
| EX.SAI Topo/Fundo | excess-topo.md / excess-fundo.md | Oraculo.py |
| Invalidacao zonas | invalidacao-*.md | Oraculo.py |
| POC Crossing | poc-crossing.md | cluster_strategy.py |
| Simulador estrategias | simulador-estrategias.md | Oraculo.py |
| Protecao de ordens | protecao-ordens.md | Oraculo.py |
| Modo Real MT5 | modo-real-mt5.md | Oraculo.py + order_executor.py |
| Auto-ajuste S/D | auto-ajuste-step-delta.md | Oraculo.py |
| Log de entradas | log-entradas.md | Oraculo.py |
| Day ID | day-id-e-contador.md | Oraculo.py |
| Imbalance | imbalance.md | Oraculo.py |
| Plotagem BID+ASK (tecla 3) | plotagem-bid-mais-ask.md | Engine_master.py |
| Plotagem Delta (tecla 1) | plotagem-delta.md | Engine_master.py |
| Plotagem ASK/BID (tecla 4) | plotagem-ask-bid.md | Engine_master.py |
| Niveis Grande | nivel-grande.md | Oraculo.py |
| Condicoes OR | condicoes-combinadas-or.md | Oraculo.py |
| Close conditions | (inline) | Oraculo.py |
| Forming conditions | forming-conditions.md | Oraculo.py + Morpheus.py |
| Backtester | backtester.md | Morpheus.py |
| Velocidade segura | velocidade-segura.md | Oraculo.py |
| Configuracoes | configuracoes.md | Oraculo.py |
| Retracao POC PV/PC | retracao-poc-pv.md | Oraculo.py + Morpheus.py |
| Quebra Liq PV | quebra-liq-pv.md | Oraculo.py |
| Display PVs/PCs (Ativas/Quebradas) | pv-display.md | Oraculo.py |

### 3. Checklist antes de qualquer alteracao

Antes de editar um arquivo, verificar:

1. A alteracao muda alguma variavel `self.xxx` que e usada em outro lugar?
   → Se sim, grep por todas as ocorrencias antes de renomear/remover.

2. A alteracao remove ou move um widget que e referenciado por um metodo?
   → Se sim, garantir que a referencia continua valida.

3. A alteracao muda a logica de `_draw()`?
   → Testar que imbalance, niveis, POC, swings, ordens continuam aparecendo.

4. A alteracao muda `_eval_condition`, `_calc_entry_price`, `_calc_tp_sl`?
   → Garantir que o backtester tambem e atualizado (logica identica).

5. A alteracao muda `_check_strategies_on_close`?
   → Verificar as 5 barreiras de protecao de ordens.

6. A alteracao muda `ClusterEngine.feed()` ou `add_tick()`?
   → PROIBIDO sem aprovacao explicita do usuario.

7. A alteracao muda `_run_engine` ou `_run_engine_offline`?
   → Verificar transicao hist->RT e modo offline.

### 4. Quando o usuario pede uma mudanca visual/UI

- Verificar se os botoes/widgets referenciados por toggles
  (ancoras, crosshair, speedometer) continuam sendo os mesmos
- Verificar se variaveis de estado (BooleanVar, StringVar) nao
  sao sobrescritas por widgets em frames ocultos
- Testar que dropdown menus referenciam as variaveis corretas

### 5. Quando o usuario pede uma mudanca na logica de ordens

- SEMPRE verificar as 5 barreiras de protecao (protecao-ordens.md)
- NUNCA remover checagens de seguranca sem perguntar
- Manter limite de 1 ordem por vez
- Manter bloqueio durante rebuild

### 6. Quando o usuario pede integracao com backtester

- Qualquer mudanca em _eval_condition DEVE ser replicada no backtester
- Qualquer nova condicao DEVE funcionar em ambos (visual + backtest)
- StrategyBuilder DEVE ser identico em ambos

## Como aplicar

Ao receber uma solicitacao de alteracao:

1. Ler a solicitacao
2. Identificar quais features podem ser afetadas
3. Consultar os agentes relevantes
4. Se ha risco: AVISAR o usuario com uma frase como:
   "Essa alteracao pode afetar [feature X] que esta funcionando.
    Posso prosseguir tomando cuidado para nao quebrar, ou prefere
    que eu faca de outra forma?"
5. Se nao ha risco: prosseguir normalmente

## Historico de bugs causados por falta deste agente

1. Imbalance parou de funcionar apos refatorar header
   → Causa: _imbalance_var sobrescrita pelo frame oculto
2. Ancoras nao mudavam de cor
   → Causa: btn_anchor_h/v sobrescritos pelo frame oculto
3. Busca nao funcionava
   → Causa: _search_var sobrescrita pelo frame oculto
4. Auto-ajuste nao mudava delta (so step)
   → Causa: CLUSTER_CRITERION resetado ao iniciar engine
5. Ordens duplicadas durante rebuild
   → Causa: _rebuilding flag setada com delay
6. Ordens virtuais travadas em awaiting_real_fill (Fix B regressao)
   → Causa: flag setada sem clear nos paths de falha/bloqueio
   → Lição: ao adicionar flag de estado em hot path, SEMPRE mapear
     TODOS os caminhos que podem sair antes do clear:
       a) Sucesso (clear no callback)
       b) Falha MT5 (ok=False)
       c) Bloqueio pre-envio (speed_protect, rebuild, etc)
       d) Exception silenciosa (thread morta)
       e) Timeout
     Cada caminho precisa clear explicito OU fallback no startup.
7. Retracao POC PV nunca disparava (commit 6bb553b)
   → Causa: `lv.get('p', 0)` — engine usa chave 'price', nao 'p'.
     Contador de niveis sempre retornava 0, min_levels>=1 sempre falhava.
   → Lição: ao acessar level_data, usar fallback `lv.get('price', lv.get('p', 0))`.
     Outras condicoes em _eval_condition ainda usam so 'p' e podem ter
     o mesmo bug latente.
8. Retracao POC PV abrindo em "lugares nada a ver" apos eval_mode
   → Causa: helper `_retracao_poc_pv_match` nao checava invalidacao de PV
     (close > POC). Display ja pulava PVs invalidadas — dessync.
     Matcher disparava em PVs sem linha visivel.
   → Lição: quando matcher e display compartilham regra (aqui: invalidacao
     close > POC), ambos precisam da MESMA verificacao. Sync obrigatorio
     em Oraculo (matcher + display) e Morpheus (matcher backtester).
9. Posicao orfa sem SL perdendo dinheiro (abril/2026, ticket 324327714)
   → Causa: SLTP (Etapa 2 do send_order) rejeitada pelo broker (SL muito
     proximo apos slippage do DEAL). Codigo so logou warning e retornou
     (True, ticket, "OK"). Tracker virtual marcou LOSS quando high teorico
     bateu — mas MT5 ficou com posicao aberta sem SL.
   → Fix: 3 camadas de defesa.
     Camada 1 (OrderExecutor): retry 3x ampliando SL por stops_level;
       se falhar, close_position imediato.
     Camada 2 (Oraculo _check_virtual_orders_hit): antes de marcar
       WIN/LOSS de ordem real, verifica MT5; se aberta, dispara close.
     Camada 3 (_manage_loop): audita posicoes magic=1100 E
       ticket in _sent_tickets sem SL; aplica emergencia ou fecha apos 5 falhas.
     `_sent_tickets` protege posicoes pre-existentes/manuais.
   → Lição: (a) retcode=DONE nao prova que a acao persistiu — confirmar
     via positions_get sempre; (b) falha silenciosa retornando OK e bug
     critico em codigo de dinheiro real — sempre sinalizar com False +
     motivo; (c) redundancia em 3 camadas e barata e salva vidas.

## Checklist antes de adicionar flag de estado

1. Liste TODOS os paths que podem ATIVAR a flag
2. Liste TODOS os paths que podem DESATIVAR a flag
3. Existe correspondencia 1:1? Se flag eh ativada em N locais,
   eh desativada em N locais?
4. E caminhos de falha? Exceções? Timeouts? Processos que morrem?
5. Se o processo reiniciar, a flag pode ficar travada? Precisa cleanup
   na inicializacao?
6. Qual o impacto de flag travada? Ordem nunca fecha? Sistema trava?
7. Documentar no codigo o ciclo de vida da flag em comentario.
