# Agente: Retracao POC PV/PC (condicao + eval_mode + dedup)

> Arquivo: Oraculo.py -> `_retracao_poc_match` (helper unico parametrizado
> por `prog_type='PV'|'PC'`), `_retracao_poc_pv_match` (alias compat),
> `_check_retracao_forming`, `_eval_condition`, `_get_retracao_eval_mode`
> Backtester: Morpheus.py -> logica inline parametrizada por prog_type
> Display sincronizado: ver agente `pv-display.md` (cobre PV e PC)

## Duas condicoes espelhadas

| Condicao | Papel | C0 tipico | Direcao ordem | Invalida se |
|----------|-------|-----------|---------------|-------------|
| Retracao POC PV | retracao a RESISTENCIA | compra (subindo) | SELL | close > POC |
| Retracao POC PC | retracao a SUPORTE | venda (descendo) | BUY | close < POC |

O mesmo helper serve os dois via parametro `prog_type`. Os state dicts
sao separados (PV vs PC) e nao devem ser misturados.

## Visao geral

Condicao de estrategia que dispara quando o C0 (cluster atual ou forming)
se aproxima/toca/rompe a POC de uma PV (Progressao de Venda) passada ainda
nao invalidada. Usa-se em setups de retracao onde a POC da PV age como
resistencia/alvo.

Historicamente a condicao so avaliava cluster fechado. Foi estendida pra
avaliar forming em tempo real via dois caminhos sincronizados por
`fire_counts + max_triggers`.

## Parametros da condicao (JSON)

```json
{
  "type": "Retracao POC PV",
  "cluster_num": 0,
  "mode_aproximar": true,
  "aproximar_levels": 3,
  "aproximar_forming_levels": 3,
  "mode_tocar": true,
  "mode_romper": true,
  "romper_levels": 1,
  "min_pct": 1,
  "c0_dir": "compra",
  "buy_type": "qualquer",
  "eval_mode": "both",
  "max_triggers": 1
}
```

Para PC, `type: "Retracao POC PC"` e `c0_dir` default vira `venda`. Os
demais campos sao identicos — UI compartilha o mesmo bloco de rendering.

| Campo | Valores | Descricao |
|-------|---------|-----------|
| mode_aproximar | bool | C0 ficou a 1..N niveis da POC (sem tocar) |
| aproximar_levels | int >= 1 | N passos abaixo da POC (fechado) |
| aproximar_forming_levels | int >= 1 | N passos abaixo da POC (forming) |
| mode_tocar | bool | C0 chegou no POC (+/- meio passo) |
| mode_romper | bool | C0 passou a POC por >= M niveis |
| romper_levels | int >= 1 | M passos alem da POC |
| min_pct | int >= 1 | niveis do C0 no/acima da POC |
| c0_dir | compra / venda / ambos | direcao exigida no C0 |
| buy_type | qualquer / ec / ac / ambos | filtro extra se c0_dir=compra |
| eval_mode | closed / forming / both | quando dispara (ver abaixo) |
| max_triggers | int >= 1 | quantas vezes pode disparar por PV |
| forming_delta_block_pct | int 0-100 | filtro anti-breakout (0 = off) |

Legado: se `eval_mode` ausente mas `use_forming=true`, interpreta como `both`.

## eval_mode: os 3 modos

| Modo | Close (cluster fechado) | Forming (tempo real) |
|------|-------------------------|----------------------|
| closed | avalia | NAO avalia |
| forming | NAO avalia | avalia a cada poll (100-250ms) |
| both | avalia (rede de seguranca) | avalia a cada poll |

Default: `closed`. Resolvido por `_get_retracao_eval_mode(cond)`.

### Por que `both`?
Se o delta flutua no forming e bate a regra numa oscilacao rapida, o path
forming dispara. Se nao bate no forming mas o cluster fecha bateu, o path
close funciona como rede de seguranca.

`max_triggers + fire_counts` impedem disparo duplicado entre paths.

## Dual-path

### Path close — `_eval_condition`
```python
if ctype == 'Retracao POC PV':
    em = _get_retracao_eval_mode(cond)
    if em == 'forming':
        return False
    pv = self._retracao_poc_pv_match(cond, cl, target, clusters_adapted)
    if pv is None:
        return False
    self._pending_retracao_pv = pv
    return True
```
Chamado em `_check_strategies_on_close` quando count de clusters muda.

### Path forming — `_check_retracao_forming`
Chamado a cada `_update_ui` (~100-250ms). Fluxo:
1. Early return se simulador off, sem forming, ou ordens bloqueadas
2. Filtra strategies com conditions Retracao POC PV + eval_mode in (forming, both)
3. Outras conditions (nao Retracao POC PV) devem bater no ultimo cluster fechado
4. Avalia cada Retracao POC PV contra o forming adaptado
5. Se bate: calcula entry/tp/sl, checa danger zones, dispara ordem
6. Incrementa `_retracao_pv_fire_counts`, marca `_retracao_pv_last_cluster`
7. Se fire_count >= max_triggers: adiciona em `_used_pv_indices`

`target = len(self.clusters)` (forming nao tem indice ainda). O helper
adapta pra comparacao como se fosse um cluster regular.

## Logica de matching (`_retracao_poc_pv_match`)

```python
MAX_PV_DIST = 80  # so PVs dentro dos 80 clusters anteriores
ps = engine.price_step
half = 0.5 * ps

def _match(ref, poc, buy_side):
    if buy_side:
        if mode_aprox:
            if poc - (aprox_n + 0.5) * ps <= ref < poc - half: return True
        if mode_tocar:
            if poc - half <= ref <= poc + half: return True
        if mode_romper:
            if ref >= poc + (romper_m - 0.5) * ps: return True
    else:  # sell side (simetrico)
        ...
    return False
```

Para cada PV candidata (mais recente primeiro):
1. Skip se `pv_idx in _used_pv_indices`
2. Skip se `fire_counts[pv_idx] >= max_triggers`
3. Skip se `last_fired[pv_idx] == target` (anti-refire no mesmo cluster)
4. **Invalidacao**: skip se algum `clusters[j].close > pv_poc` para `j > pv_idx`
5. Roda `_match(ref, pv_poc, is_buy)`
   - BUY: ref = C0.high (cluster) ou forming.high
   - SELL: ref = C0.close
6. Conta niveis do C0 com `price >= pv_poc - (aprox_n + 0.5) * ps`. Se < min_levels, skip.
7. Se `buy_type != 'qualquer'` e `is_buy`: filtra por EC/AC.
8. Retorna `pv_idx` do match; None se nenhum.

## Filtro anti-breakout (forming_delta_block_pct)

Campo opcional pra bloquear fade em impulsos fortes. Ativado por
`forming_delta_block_pct > 0` (% do `CLUSTER_CRITERION`).

- **PV** (resistencia): bloqueia se `c0.delta >= pct% * criterion`
  (compra forte = breakout ao inves de retrace — nao fade)
- **PC** (suporte): bloqueia se `c0.delta <= -pct% * criterion`
  (venda forte = breakdown — nao fade)

Exemplo: `criterion=1500, pct=70`. Bloqueia PV se `delta >= 1050`, PC
se `delta <= -1050`.

Funciona em ambos paths (closed + forming). Motivacao: analise das 22
losses das ORDEM RAPIDA mostrou que 36% batiam SL em <10s — padrao
classico de fade no meio de um impulso. Filtro esperado reduzir esses
casos em 60-80%.

## Invalidacao (CRITICA — sincroniza com display)

**Regra (espelhada por tipo):**
- **PV** (resistencia): invalidada se algum cluster posterior fechou
  **ACIMA** do POC.
- **PC** (suporte): invalidada se algum cluster posterior fechou
  **ABAIXO** do POC.

**Por que:** a linha visual (ver `pv-display.md`) some quando invalidada.
O matcher tem que respeitar a mesma regra pra nao disparar em PVs/PCs
que o usuario nao ve mais.

**Historico:** foi removida do matcher durante refatoracao do dual-path.
Resultado: ordens disparavam em "lugares nada a ver" sem linha visivel.
Fix: restaurada nos 3 pontos (helper Oraculo, display Oraculo, helper
Morpheus).

**NOTA:** Quebra Liq PV (agente separado) usa regra OPOSTA pra PV —
a quebra e o gatilho, nao a invalidacao. Nao confundir.

## Chave 'price' vs 'p' no level_data (BUG HISTORICO)

Engine armazena levels com chave `'price'` (super_terminal.py linha 466).
Codigo legado e adapters usam `'p'`. O contador de niveis faz fallback:
```python
lv.get('price', lv.get('p', 0))
```

Sem o fallback: `cnt = 0` sempre, `min_levels >= 1` sempre falha, condicao
NUNCA dispara. Fix no commit 6bb553b.

**ATENCAO:** outras condicoes em `_eval_condition` ainda usam so `lv.get('p', 0)`
(POC Vol >= X%, POC <= POC do C#, POC Compra/Venda no Terco, etc).
Se aparecerem falhas silenciosas nelas, investigar essa chave primeiro.

## Dedup (fire_counts + max_triggers + last_fired)

State dicts SEPARADOS por tipo (PV e PC nao compartilham consumo):

### PV
| Estrutura | Tipo | Proposito |
|-----------|------|-----------|
| `_used_pv_indices` | set[int] | PVs consumidas (nunca mais matcha). Compartilhado com Quebra Liq PV |
| `_retracao_pv_fire_counts` | dict[pv_idx, int] | quantas vezes ja disparou |
| `_retracao_pv_last_cluster` | dict[pv_idx, int] | ultimo target que disparou |

### PC
| Estrutura | Tipo | Proposito |
|-----------|------|-----------|
| `_used_pc_indices` | set[int] | PCs consumidas |
| `_retracao_pc_fire_counts` | dict[pc_idx, int] | quantas vezes ja disparou |
| `_retracao_pc_last_cluster` | dict[pc_idx, int] | ultimo target que disparou |

Ciclo de vida:
- Ordem dispara (close ou forming) -> incrementa `fire_counts[pv]`, seta `last_fired[pv] = target`
- Se `fire_counts[pv] >= max_triggers` -> adiciona em `_used_pv_indices`
- Ao consumir no close: via `_pending_retracao_pv` / `_pending_pv_use`
- Ao consumir no forming: direto em `_check_retracao_forming`

`last_fired == target` impede que no mesmo forming/cluster o matcher
dispare de novo (p.ex. forming bateu, cluster fechou e bateu de novo).

## Entry type compativel

`entry_type: "Fechamento do Cluster N"` (recomendado). Evita ordens em
"lugares nada a ver" quando C0 esta longe do POC.

Tipos especificos de entry usam o POC referenciado pela condicao:
- PV: `POC da PV (Retracao)`, `POC da PV + N passos`, `POC da PV - N passos`
- PC: `POC da PC (Retracao)`, `POC da PC + N passos`, `POC da PC - N passos`

Esses usam `_pending_retracao_pv` / `_pending_retracao_pc` setados pela
condicao que bateu. Use com cuidado — abrem ordens exatamente na POC,
o que pode ser longe do preco atual em retracoes largas.

Suporta tambem os tipos padrao do StrategyBuilder (Close/High/Low do
Cluster N, Pips fixos, POC, etc).

## Paridade Morpheus (backtester)

`Morpheus.py` tem helper equivalente com a mesma logica incluindo
invalidacao. Qualquer mudanca no matcher DEVE ser replicada em ambos.

## Arquivos relacionados

- Oraculo.py -> `_retracao_poc_pv_match` (~linha 11428)
- Oraculo.py -> `_check_retracao_forming` (~linha 13873)
- Oraculo.py -> `_eval_condition` bloco Retracao POC PV (~linha 12260)
- Oraculo.py -> `_get_retracao_eval_mode` (~linha 116)
- Morpheus.py -> helper equivalente (~linha 1507)
- `.claude/rules/pv-display.md` — linhas visuais
- `.claude/rules/quebra-liq-pv.md` — condicao irma (regra de invalidacao oposta)
