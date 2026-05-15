# Agente: Forming Conditions (Condicoes para o Forming Cluster)

> Arquivo: Oraculo.py -> _check_forming_conditions,
> _eval_forming_condition, _calc_forming_tp_sl
> Backtester: Morpheus.py -> _eval_forming_condition_bt,
> _calc_forming_tp_sl_bt

## Visao geral

Sistema que abre ordens baseado no estado do forming cluster em tempo
real. Detecta quando o forming atinge a zona de fechamento estimada
(baseado em simetria de corpo com clusters passados) mas com delta
INSUFICIENTE, indicando retracao iminente.

## Conceito

Clusters tem simetria de corpo. Se criterion=1500 e step=0.150,
um cluster tipico tem ~10 niveis (1500/150). O corpo (|close-open|)
e previsivel baseado em clusters anteriores.

Quando o forming:
1. Atinge o preco onde deveria fechar (zona estimada)
2. Mas o delta ainda esta longe do criterion (ex: 60% de 1500)

O preco PRECISA retrair para acumular mais volume ate completar
o delta → abre ordem CONTRARIA para pegar a retracao.

## Estrutura de dados (strategies.json)

```json
"forming_conditions": [{
  "body_type": "Corpo",
  "body_source": "C#0",
  "delta_threshold_pct": 80,
  "price_tolerance_steps": 1,
  "direction": "Auto",
  "tp_value": 3,
  "tp_type": "Passos",
  "sl_value": 5,
  "sl_type": "Passos"
}]
```

## Campos

| Campo | Valores | Descricao |
|-------|---------|-----------|
| body_type | Corpo, Range | |close-open| ou high-low |
| body_source | C#0..C#3, Media 3/5/10 | Cluster ou media de referencia |
| delta_threshold_pct | 10-99 | Max % do criterion para disparar |
| price_tolerance_steps | 0-20 | Tolerancia em passos de preco |
| direction | Auto, BUY, SELL | Auto = contraria ao forming |
| tp_value | 1-100 | Magnitude do TP |
| tp_type | Passos, Pips fixos, Niveis | Unidade do TP |
| sl_value | 1-100 | Magnitude do SL |
| sl_type | Passos, Pips fixos, Niveis | Unidade do SL |

## Algoritmo de avaliacao

```python
def _eval_forming_condition(fc, forming, clusters, criterion, ps):
    # 1. Calcula corpo de referencia
    ref_body = corpo do cluster/media de referencia
    
    # 2. Estima zona de fechamento
    if forming BUY: estimated = open + ref_body
    if forming SELL: estimated = open - ref_body
    
    # 3. Preco atingiu a zona? (com tolerancia)
    if |forming.close - estimated| > tolerance: return False
    
    # 4. Delta insuficiente?
    delta_pct = |forming.delta| / criterion * 100
    if delta_pct >= threshold: return False
    
    return True  # retrace esperado
```

## Protecoes

- _is_orders_blocked() reutilizado (rebuild, cooldown, ordem aberta)
- Anti re-trigger: _forming_cond_last_id (1 trigger por forming)
- Reset quando cluster fecha (cluster_count_changed)
- ref_body <= 0 → skip
- criterion <= 0 → skip
- Conditions regulares devem bater em C0 antes de checar forming
- Danger zones checadas antes de abrir
- Max 1 ordem por vez (existente)

## Interacao com conditions regulares

Se a estrategia tem `conditions` (clusters fechados) E `forming_conditions`:
1. As conditions regulares devem bater em C0 (ultimo fechado)
2. SO ENTAO o forming e monitorado a cada 250ms
3. Se forming atinge a zona com delta insuficiente → abre ordem

Se a estrategia so tem `forming_conditions` (sem conditions regulares):
- O forming e monitorado sempre que SIM esta ligado
- Menos filtro = mais sinais (pode ser muito)

## Backtester

Abordagem APROXIMADA: trata cada cluster fechado como proxy do forming.
Usa os campos finais (open, close, delta) como se fossem o estado
do forming no momento que fechou. Limitacao documentada.

Metodos: _eval_forming_condition_bt, _calc_forming_tp_sl_bt

## UI no StrategyBuilder

Secao azul (#224488) entre CONDICOES e QUANDO FECHAR A ORDEM.
Identica no visual e no backtester (monkey-patches separados).
Botao "?" com popup explicativo.

## Performance

- _check_forming_conditions: O(n_strategies * n_forming_conds)
- Custo por chamada: < 0.1ms (so comparacoes numericas)
- Chamado a cada 250ms no _update_ui
- Zero overhead quando nenhuma estrategia tem forming_conditions

## Arquivos relacionados

- Oraculo.py -> _check_forming_conditions
- Oraculo.py -> _eval_forming_condition
- Oraculo.py -> _calc_forming_tp_sl
- Oraculo.py -> UI monkey-patch (secao FORMING)
- Morpheus.py -> _eval_forming_condition_bt
- Morpheus.py -> _calc_forming_tp_sl_bt
- Morpheus.py -> UI monkey-patch (secao FORMING)
- cluster_strategy.py -> StrategyBuilder (base)
