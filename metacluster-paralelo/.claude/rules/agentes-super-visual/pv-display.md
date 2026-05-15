# Agente: Display de PVs e PCs (Ativas e Quebradas)

> Arquivo: Oraculo.py -> `_draw` secoes PVs/PCs Ativas e Quebradas
> State: `_show_pv_ativas`, `_show_pv_quebradas`,
> `_show_pc_ativas`, `_show_pc_quebradas`
> Persistencia: `visual_settings.json` -> `analysis.pv_ativas/pv_quebradas/pc_ativas/pc_quebradas`
> Checkboxes: barra de analise, segunda linha

## Visao geral

Quatro camadas de visualizacao das POCs de progressoes (PV e PC).
Espelham o matcher de Retracao POC PV/PC — linha visivel = matcher ativo.

| Camada | Cor | Dash | Quando |
|--------|-----|------|--------|
| PVs Ativas | rosa `#ff66cc` | `(4, 3)` | PV valida (close <= POC em todos posteriores) |
| PVs Quebradas | branco `#ffffff` | `(2, 4)` | PV invalidada (algum close > POC) |
| PCs Ativas | ciano-verde `#66ffcc` | `(4, 3)` | PC valida (close >= POC em todos posteriores) |
| PCs Quebradas | branco `#ffffff` | `(2, 4)` | PC invalidada (algum close < POC) |

## REGRA CRITICA: Quebradas sao SOMENTE VISUAL

Nao sao usadas por nenhuma estrategia. Existem so pra debug / historico.
A logica de matching (ver `retracao-poc-pv.md`) ignora
progressoes invalidadas.

Ativar checkbox de Quebradas NAO afeta execucao de ordens.

## Regra de invalidacao (espelhada)

- **PV** (resistencia): invalidada por `close > POC` em cluster posterior
- **PC** (suporte): invalidada por `close < POC` em cluster posterior

A regra **deve** bater com o matcher pra display e comportamento ficarem
em sync. Historico de bug: dessync causou ordens em "lugares sem linha".

## PVs/PCs Ativas

### Filtros aplicados (identicos para PV e PC, excluindo a invalidacao)
1. `idx < n_cl` (cluster existe)
2. `poc > 0`
3. `n_cl - idx <= 80` (limite MAX_PROG_DIST)
4. **Nao invalidada** (regra espelhada por tipo)
5. Nao consumida: `idx not in _used_pv_indices` ou `_used_pc_indices`

### Visual
- Linha horizontal do cluster de origem ate a borda direita
- Label: `PV#<idx> POC <preco>` acima (PV) ou `PC#<idx> POC <preco>` abaixo (PC)
- PV: rosa. PC: ciano-verde.

## PVs/PCs Quebradas

### Filtros aplicados
1. `idx < n_cl`
2. `poc > 0`
3. `n_cl - idx <= 80`
4. **INVALIDADA**: existe cluster posterior violando a regra
   - PV: `close > POC`
   - PC: `close < POC`
   - `break_idx` = primeiro cluster que rompeu

### Visual
- Linha horizontal do cluster de origem ate `break_idx`
- NAO se estende ate a borda (mostra onde a quebra aconteceu)
- Label: `PV#<idx> (quebrada)` ou `PC#<idx> (quebrada)` em branco
- Dash `(2, 4)` — mais pontilhada que as ativas

### Escolha da cor branca
Branco destaca visualmente que e "historico morto" vs ativas (rosa/ciano,
ainda em jogo). Nao polui com cor semantica (azul/vermelho) que ja tem
significado noutras features.

## State e persistencia

```python
self._show_pv_ativas = False
self._show_pv_quebradas = False
self._show_pc_ativas = False
self._show_pc_quebradas = False
```

Salvos em `visual_settings.json` dentro de `analysis`:
```json
{
  "analysis": {
    "pv_ativas": true,
    "pv_quebradas": false,
    "pc_ativas": true,
    "pc_quebradas": false,
    ...
  }
}
```

## Checkboxes (barra de analise, linha 2)

Todos no `analysis_checks` de `Oraculo.py`, linha 2 do painel
(`line2_checks = analysis_checks[6:]`).

Tooltips documentam:
- PVs Ativas: como sao invalidadas + uso pela Retracao POC PV e Quebra Liq PV
- PCs Ativas: como sao invalidadas + uso pela Retracao POC PC
- Ambas Quebradas: enfatizam que e SOMENTE VISUAL, nao afeta estrategias

## Performance

- O(n_prog * n_cl) worst case por draw para cada camada.
- n_prog tipico 10-30 por tipo, n_cl 500-2000.
- `n_cl - idx <= 80` early-cut limita ao ultimo bloco de clusters.
- Custo real ~1-2ms por camada, dentro do orcamento.

## Arquivos relacionados

- Oraculo.py -> `_draw` (secoes PVs/PCs Ativas/Quebradas ~linha 21512+)
- Oraculo.py -> `_show_pv_ativas/_quebradas`, `_show_pc_ativas/_quebradas` (init ~linha 5736)
- Oraculo.py -> `analysis_checks` (definicao dos checkboxes ~linha 7070)
- Oraculo.py -> `_save_settings_raw`, `_load_settings_raw` (persistencia)
- `.claude/rules/retracao-poc-pv.md` — matcher parametrizado (PV/PC)
- `.claude/rules/quebra-liq-pv.md` — condicao que CONSOME PVs via `_used_pv_indices`
