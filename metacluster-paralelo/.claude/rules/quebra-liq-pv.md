# Agente: Quebra Liq PV (Quebra de Liquidez da PV)

> Arquivo: Oraculo.py -> `_eval_condition` bloco Quebra Liq PV (~linha 12157)
> Tipo definido em `_EXTRA_COND_TYPES` / lista de types da UI

## Visao geral

Condicao de setup onde:
1. Uma PV passada teve sua POC varrida (quebra de liquidez vendedora).
2. O cluster subsequente de COMPRA abre acima da referencia da PV (abertura
   ou pavio) + N passos — confirmando o sweep.
3. POC do C0 no terco do meio ou acima (estrutura forte).
4. Direcao e distribuicao da POC conforme filtros.

Diferente da Retracao POC PV, a quebra do POC NAO invalida a PV — e
justamente o gatilho do setup. A PV fica ativa ate ser CONSUMIDA
(`_used_pv_indices`) ou expirar por `MAX_PV_DIST = 80` clusters.

## REGRA CRITICA: invalidacao OPOSTA da Retracao POC PV

| Feature | Close > POC da PV |
|---------|-------------------|
| Retracao POC PV | INVALIDA a PV (some do matcher e do display ativa) |
| Quebra Liq PV | E O GATILHO (confirma sweep de liquidez) |

Nao confundir as duas. Mexer num dos lados sem entender pode quebrar
o outro.

## Parametros da condicao (JSON)

```json
{
  "type": "Quebra Liq PV",
  "pv_ref_point": "abertura",
  "pv_offset_steps": 0,
  "poc_dir": "qualquer",
  "after_poc_dir": "qualquer"
}
```

| Campo | Valores | Descricao |
|-------|---------|-----------|
| pv_ref_point | abertura / pavio | referencia da PV (open ou high) |
| pv_offset_steps | int >= 0 | passos alem da ref que C0 deve abrir |
| poc_dir | compra / venda / qualquer | direcao do nivel da POC do C0 |
| after_poc_dir | compra / venda / qualquer | maioria dos niveis acima da POC |

## Logica de avaliacao (7 regras)

1. **Procura PV valida**: iter em `analyzer.progressions` filtrando `tp=='PV'`,
   dentro dos ultimos 80 clusters, NAO em `_used_pv_indices`. Mais recente
   primeiro.
2. **C0 e BUY**: `delta > 0`.
3. **Abertura acima da ref**:
   - ref_price = `pv.high` (se pv_ref_point='pavio') ou `pv.open`
   - required_open = ref_price + offset_steps * price_step
   - `cl.open >= required_open`
4. **POC no terco do meio/superior**: `(poc - low) / (high - low) >= 0.33`
5. **Direcao da POC** (se `poc_dir != 'qualquer'`):
   - compra: `ask > bid` no nivel da POC
   - venda: `bid > ask` no nivel da POC
6. **Distribuicao pos-POC** (se `after_poc_dir != 'qualquer'`):
   - niveis com `price > poc + 0.5*ps` sao classificados buy/sell
   - compra: `buy_cnt > sell_cnt`
   - venda: `sell_cnt > buy_cnt`
7. **Match** -> seta `_pending_pv_use = valid_pv_idx`.

## Consumo (`_pending_pv_use`)

Diferente da Retracao (max_triggers), Quebra Liq PV queima a PV DE UMA VEZ
quando a estrategia dispara. Em `_check_strategies_on_close`:

```python
pending_pv = getattr(self, '_pending_pv_use', None)
if pending_pv is not None:
    self._used_pv_indices.add(pending_pv)
    self._pending_pv_use = None
```

Compartilha o mesmo set `_used_pv_indices` da Retracao POC PV (uma PV
consumida por qualquer uma das duas some pra ambas).

## UI

A condicao tem 4 campos customizados na linha de conditions (alem do
cluster_num padrao):
- `PV+ steps` — pv_offset_steps
- `Ref` — pv_ref_point (abertura/pavio)
- `POC dir` — poc_dir
- `Apos POC` — after_poc_dir

Todos demonstrados visualmente em demos animados (modulo ESTUDO NA PRATICA):
- `[CAMPO] Quebra Liq PV (visao geral)`
- `[CAMPO] Quebra Liq PV - PV+ steps`
- `[CAMPO] Quebra Liq PV - Ref (abertura/pavio)`
- `[CAMPO] Quebra Liq PV - POC dir`
- `[CAMPO] Quebra Liq PV - Apos POC`

## Performance

- O(n_pvs) por avaliacao, onde n_pvs ~ clusters/10 tipicamente
- So chamada quando cluster fecha (count muda)
- Zero custo por tick

## Arquivos relacionados

- Oraculo.py -> `_eval_condition` bloco Quebra Liq PV (~linha 12157)
- Oraculo.py -> `_check_strategies_on_close` (consome `_pending_pv_use`)
- `.claude/rules/retracao-poc-pv.md` — condicao irma (regra oposta)
- `.claude/rules/pv-display.md` — visualizacao das PVs ativas
