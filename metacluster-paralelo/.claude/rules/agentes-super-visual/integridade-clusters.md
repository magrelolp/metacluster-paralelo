# Agente: Integridade da Criacao de Clusters

> REGRA CRITICA: nenhuma alteracao pode mudar a forma como clusters sao criados.
> Este agente protege a integridade dos dados do ClusterEngine.

## Arquivos protegidos

- `super_terminal.py` -> `ClusterEngine` (classe inteira)
- `super_terminal.py` -> `ClusterEngine.feed()` (processamento de ticks)
- `super_terminal.py` -> `ClusterEngine.add_tick()` (acumulo de volumes)
- `super_terminal.py` -> `ClusterEngine._finalize_cluster()` (fechamento)
- `super_terminal.py` -> `ClusterEngine._make_forming()` (forming)

## O que NUNCA pode ser alterado

### 1. Formula de volume CFD
```python
d_ask = ask - prev_ask
d_bid = prev_bid - bid
va = int(d_ask / tick_size)   # trunc
vb = int(d_bid / tick_size)   # trunc
volume = max(1, max(abs(va), abs(vb)))
```
Esta formula foi validada contra o indicador YuClusters com ~99.7% de precisao.
Qualquer alteracao invalida TODOS os dados historicos.

### 2. NPS (Normalize Price Step)
```python
price_pts = round(price / tick_size)
step_pts = round(price_step / tick_size)
idx = (price_pts + step_pts // 2) // step_pts
nps = idx * price_step
```
Aritmetica inteira para evitar erros de float em 0.5.

### 3. Criterio de fechamento DELTA
```python
if abs(delta) >= criterion:
    # Cluster fecha ANTES de adicionar o tick que triggerou
    # O tick triggerou vai para o NOVO cluster
```
O tick que causa o fechamento NAO fica no cluster que fechou.

### 4. Primeiro tick (incl1st)
```python
# arr[0] descartado; arr[1] (segundo tick original) vira referencia
# com vol=0. arr[2] em diante gera volume/delta real.
if self._prev_price_cfd == 0:
    self._prev_price_cfd = price
    if self._first_tick:
        self.add_tick(price, 0, ...)  # incl1st
    continue
```

### 5. Transicao historico -> real-time
```python
# NUNCA resetar _prev_price_cfd, _prev_ask_cfd, _prev_bid_cfd
# na transicao. O primeiro tick live DEVE computar o diff contra
# o ultimo tick historico. Reset causa perda de volume.
eng._frac_remainder = 0.0  # so este pode ser resetado
```
Ver agente `transicao-historico-realtime.md` para detalhes completos.

### 6. POC (Point of Control)
Sempre recalculada por completo (loop por TODOS os niveis) no
`_finalize_cluster`. NAO usar imax incremental para POC final.

### 7. Dedup de ticks
Chave composta: `(time_msc, bid, ask, last, flags)`.
NUNCA usar apenas `time_msc` (91.6% dos ticks compartilham o mesmo segundo).

## O que PODE ser alterado com seguranca

- `price_step` (passo do preco): muda granularidade dos niveis, NAO afeta
  volume/delta. Clusters ficam com mais ou menos niveis.
- `CLUSTER_CRITERION` (delta criterio): muda quando o cluster fecha, NAO
  afeta como os volumes sao calculados. Clusters ficam maiores ou menores.
- Ambos exigem REBUILD completo (re-feed de todos os ticks).

### Regra de proporcao step:delta

Ao alterar step e delta (manual ou auto), SEMPRE manter a proporcao:
```
ratio = default_delta / default_step
new_delta = new_step * ratio
```
Exemplo com defaults 0.150 / 1500 (ratio = 10000):
- step 0.150 -> delta 1500 (~10-12 niveis/cluster)
- step 0.300 -> delta 3000 (~10-12 niveis/cluster)
- step 0.234 -> delta 2340 (~10-12 niveis/cluster)

A proporcao garante que o numero de niveis por cluster permanece
constante (~10-12) independente da escala. Clusters com 3 niveis
indicam proporcao quebrada.

## Auto-ajuste de step/delta

O sistema de auto-ajuste (`_maybe_auto_adjust`) pode mudar step e delta
em tempo real. Regras de seguranca:

1. SEMPRE usa `_apply_top_step_delta(silent=True)` que faz re-fetch
   completo do MT5 (para engine, limpa, re-carrega tudo). NUNCA usa
   `_rebuild_with_params` que perde ticks real-time.
2. Cooldown de 60 segundos entre ajustes (impede loop).
3. Fator limitado a 0.5x-3.0x (sem mudancas drasticas).
4. Threshold de 20%: so ajusta se diferenca significativa.
5. Step nunca menor que 80% do spread atual.
6. Delta minimo: 500.

## Validacao

Para confirmar integridade apos qualquer alteracao no projeto:

1. Rodar com mercado aberto, deixar clusters formarem
2. Fechar o programa
3. Reabrir
4. Clusters historicos devem ser IDENTICOS aos que foram vistos em
   real-time (nenhuma "correcao magica" ao reabrir)
5. Comparar com YuClusters rodando lado a lado: OHLC deve ser 100%
   identico, volumes ~99.7%

Se apos uma alteracao os clusters mudam ao reabrir, a integridade
foi comprometida — reverter imediatamente.

## Arquivos relacionados

- `super_terminal.py` -> ClusterEngine (protegido)
- `Oraculo.py` -> _apply_top_step_delta (rebuild seguro)
- `Oraculo.py` -> _maybe_auto_adjust (auto-ajuste)
- `Oraculo.py` -> _run_engine (transicao hist->RT)
- `.claude/rules/agentes-super-visual/engine-cfd.md`
- `.claude/rules/agentes-super-visual/volume-formula.md`
- `.claude/rules/agentes-super-visual/transicao-historico-realtime.md`
- `CLAUDE.md` -> secoes de formula e transicao
