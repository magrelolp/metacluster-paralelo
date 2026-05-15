# Agente: Auto-Ajuste de Step/Delta

> Arquivo: Oraculo.py -> _maybe_auto_adjust,
> _update_market_metrics, _show_auto_adjust_toast
> Substitui o planejado delta-ideal.md (abordagem diferente)

## Visao geral

Sistema que ajusta automaticamente o Passo do Preco (price_step) e
o Delta (cluster_criterion) baseado na velocidade de fechamento dos
clusters. Mantém proporção fixa para preservar ~10-12 niveis/cluster.

## Diferenca do Delta Ideal (PYCLUSTER)

| Aspecto | PYCLUSTER (travava) | Nosso |
|---------|---------------------|-------|
| Quando calcula | A cada tick | So quando cluster fecha |
| Base | ATR M1 (fetch bars) | Timestamps em memoria |
| Cooldown | Nenhum | 60 segundos |
| Rebuild | Imediato (bloqueava) | Background thread |
| Fator maximo | Ilimitado | 0.5x - 3.0x |
| Protecao ordens | Nenhuma | 4 barreiras |

## Metricas de mercado (label no topo)

Calculadas em `_update_market_metrics()` a cada _update_ui (~250ms):

### S/P ratio (Spread / Price Step)
```python
spread = ask - bid
ratio = spread / price_step
```
- Verde (<0.5): step absorve spread
- Amarelo (0.5-1.2): borderline
- Vermelho (>1.2): spread contamina niveis

### Velocidade normalizada (seg/cluster)
```python
# Media dos ultimos 5 clusters
diffs = [t[i+1] - t[i] for i in range(len(times)-1)]
avg_speed = sum(diffs) / len(diffs)
# Normaliza para delta 1500
vel = avg_speed * (1500 / delta_atual)
```
Normalizacao permite comparar independente do delta.
- Verde (>60s): calmo
- Azul (15-60s): normal
- Amarelo (5-15s): rapido
- Vermelho (<5s): danger

### Delta por minuto (D/m)
```python
delta_per_min = |delta_forming| / (tempo_forming_seg / 60)
```
- Verde (<3K) | Azul (3-8K) | Amarelo (8-15K) | Vermelho (>15K)

## Logica do auto-ajuste

Chamado em `_update_ui` quando cluster fecha (antes de _check_strategies):

```python
def _maybe_auto_adjust():
    if not auto_adjust or not engine: return
    if has_any_open_order(): return     # NUNCA ajusta com ordem aberta
    if cooldown < 60s: return           # espera cooldown

    factor = target_speed / vel_normalizada
    factor = clamp(factor, 0.5, 3.0)
    if 0.8 < factor < 1.2: return      # dentro da faixa, nao ajusta

    new_step = cur_step * factor
    new_step = max(new_step, spread * 0.8)  # nunca < 80% do spread
    new_delta = new_step * ratio_fixo       # proporcao dos defaults

    _rebuilding = True                  # IMEDIATO (sincrono)
    root.after(100, _apply_top_step_delta)  # re-fetch completo
```

## Proporcao fixa step:delta

```python
ratio = default_delta / default_step  # ex: 1500/0.150 = 10000
new_delta = new_step * ratio
```

Garante ~10-12 niveis por cluster independente da escala:
- step 0.150 -> delta 1500 (~10-12 niveis)
- step 0.300 -> delta 3000 (~10-12 niveis)
- step 0.450 -> delta 4500 (~10-12 niveis)

O ratio muda se o usuario alterar os defaults (botao direito no DEF).

## Toast visual

Retangulo azul no centro do canvas por 5 segundos:
```
AUTO-AJUSTE ↑ AUMENTOU
Passo: 0.150 → 0.450
Delta: 1500 → 4500
Velocidade: 5.1s/cluster | Fator: 3.00x
```

## Label informativo (barra inferior)

Visivel quando Auto + Modo Real ativos:
```
Spread:0.280 S/P:0.9 Vel:25s | Step:0.450 Delta:4500
```
Amarelo se pausado por protecao de velocidade.

## Botao DEF (Default)

- Clique esquerdo: restaura step/delta para os defaults e aplica
- Clique direito: define valores ATUAIS como novo default
- Defaults salvos em visual_settings.json

## Zoom preservado

Salva _zoom_x, _zoom_y, view_count antes do rebuild.
Restaura apos rebuild completar.

## Parametros configuraveis (Menu Desenvolvedor)

| Parametro | Default | Descricao |
|-----------|---------|-----------|
| Alvo (seg) | 25 | Velocidade normalizada desejada |
| Thr.Vel (seg) | 8 | Abaixo = protecao pausa ordens |
| Thr.S/P | 1.5 | Acima = protecao pausa ordens |
| Pos.Reais (seg) | 0.5 | Intervalo de fetch posicoes MT5 |

## Performance

- _update_market_metrics: O(1), 3 contas sobre 5 timestamps - ~0.01ms
- _maybe_auto_adjust: O(1) quando nao ajusta (99.9% do tempo)
- Rebuild: 2-5s (raro, ~2-3x por dia em mercado volatil)
- Zero overhead no loop de 250ms

## Protecoes (ver protecao-ordens.md)

- NUNCA ajusta com ordem aberta
- _rebuilding = True IMEDIATO (sincrono, sem gap)
- Cooldown 3s pos-rebuild
- Fator limitado 0.5x-3.0x
- Step >= 80% do spread
- Delta minimo 500

## Arquivos relacionados

- `Oraculo.py` -> _maybe_auto_adjust
- `Oraculo.py` -> _update_market_metrics
- `Oraculo.py` -> _show_auto_adjust_toast
- `Oraculo.py` -> _apply_top_step_delta
- `Oraculo.py` -> _restore_default_step_delta
- `.claude/rules/agentes-super-visual/protecao-ordens.md`
- `.claude/rules/agentes-super-visual/integridade-clusters.md`
