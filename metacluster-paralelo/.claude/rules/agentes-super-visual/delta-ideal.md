# Agente: Delta Ideal (auto-ajuste via ATR M1)

> Status: SUBSTITUIDO pelo auto-ajuste-step-delta.md
> A abordagem do PYCLUSTER (ATR M1) foi substituida por uma solucao
> baseada na velocidade de fechamento dos clusters, que e mais simples,
> nao trava, e usa dados ja em memoria. Ver auto-ajuste-step-delta.md.
>
> Este arquivo mantem a documentacao original como referencia historica.
> Feature descoberta no projeto PYCLUSTER. Permite ajustar automaticamente
> o delta target e price step baseado na volatilidade atual do mercado
> (ATR do timeframe M1).

## Contexto

Hoje o `Oraculo.py` usa `CLUSTER_CRITERION = 1500` fixo e
`PRICE_STEP = 0.150` fixo. Isso tem um problema:

- **Mercado volatil** (ATR alto): 1500 de delta fecha muito rapido → clusters
  fracos, muita granularidade inutil, noise visual
- **Mercado calmo** (ATR baixo): 1500 de delta pode nunca fechar → clusters
  gigantes, perda de informacao, forming demora muito

O **Delta Ideal** adapta automaticamente esses parametros conforme a volatilidade
do momento, mantendo a "densidade" de clusters constante em relacao ao movimento
real do mercado.

## Referencia

Arquivo: `PYCLUSTER/PYCLUSTER com delta ideal mas travando.py`
Metodo: `_maybe_auto_update_delta(self, atr_vals: dict)` (linha ~5196)
Helper: `_infer_atr_display_scale(self)` (linha ~5158)

**Aviso**: o nome do arquivo contem "mas travando" - a implementacao no PYCLUSTER
travava em producao (provavelmente porque recalcular ATR a cada tick + aplicar
rebuild de clusters causa loop). Na portabilidade para Oraculo.py,
adicionar throttle (ex: so recalcular a cada 30-60 segundos).

## Formula

### Passo 1: Detectar escala do simbolo

Baseado no numero de casas decimais do `price_step`:

```python
def _infer_atr_display_scale(price_step):
    # Ativos de 2 ou 4 digitos -> multiplicar por 100
    # Ativos de 3 ou 5 digitos -> multiplicar por 1000
    dec = int(round(-log10(price_step)))
    if dec in (2, 4):
        return 100.0
    if dec in (3, 5):
        return 1000.0
    return 1.0
```

### Passo 2: Calcular ATR M1

Usa a funcao nativa do MT5 ou calcula a partir de barras M1:

```python
bars_m1 = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M1, 0, 14)
# ATR = media dos true ranges das ultimas 14 barras M1
atr_m1_raw = calcular_true_range_media(bars_m1)
atr_m1_escalado = atr_m1_raw * scale
```

### Passo 3: Calcular valores ideais

```python
delta_ideal = round(atr_m1_escalado)
price_step_ideal = atr_m1_escalado / 10.0
```

### Passo 4: Checar se precisa aplicar

Threshold: so dispara se o ATR atual sair da faixa `[cur/1.15, cur*1.15]`
(i.e., mais de 15% de diferenca do valor atual). Evita ajustes constantes.

```python
thr_pct = 115.0  # 115% = 1.15x
thr = thr_pct / 100.0
lower = cur_target / thr
upper = cur_target * thr

if atr_m1_escalado < lower or atr_m1_escalado > upper:
    # Dispara update
    aplicar_delta(delta_ideal)
    aplicar_price_step(price_step_ideal)
```

## Modos de operacao

O PYCLUSTER suporta dois modos:

### 1. Modo `apply` (automatico)

Sem pergunta, aplica direto quando ATR sai da faixa.

**Prós**: zero interacao, sempre adapta.
**Contras**: pode rebuild clusters no meio da analise, trocando o contexto.

### 2. Modo `prompt` (confirmacao)

Mostra messagebox perguntando:

```
ATR M1 (escalado) = 3210

Delta alvo: 1500 -> 3210
Passo (agregacao): 150 -> 321

Deseja aplicar estas alteracoes?
```

**Prós**: usuario mantem controle.
**Contras**: interrompe o fluxo.

Salvar `last_prompt_target` e `last_prompt_k` para nao repetir o mesmo popup.

## Configuracoes sugeridas

Adicionar no dev menu ou no settings principal:

- **Checkbox**: `Ativar Delta Ideal (ATR auto)`
- **Combo**: `Modo` (`Apply` / `Prompt`)
- **Spinbox**: `Threshold %` (100-200, padrao 115)
- **Intervalo de verificacao**: 30-60 segundos (para evitar travamento)

## Persistencia

Em `visual_settings.json`:

```json
{
  "delta_ideal": {
    "enabled": false,
    "mode": "prompt",
    "threshold_pct": 115.0,
    "check_interval_sec": 60
  }
}
```

## Integracao no Oraculo.py

Quando for implementar:

1. **Fetch de ATR periodicamente**: usar `root.after` com intervalo configurado
2. **Dentro do callback**:
   - Chamar `mt5.copy_rates_from_pos(sym, TIMEFRAME_M1, 0, 14)`
   - Calcular true range medio
   - Aplicar escala
   - Comparar com delta atual
   - Se fora da faixa, disparar apply ou prompt
3. **Ao aplicar**: chamar `_rebuild_with_params(new_ps, new_crit)` (funcao ja
   existente) que re-feed todos os ticks com novos parametros
4. **Log**: registrar no terminal quando auto-ajuste acontece

## Precaucoes contra travamento

O motivo do travamento original no PYCLUSTER provavelmente foi:

1. ATR recalculado a cada tick (custo alto)
2. Rebuild disparado imediatamente apos detectar mudanca
3. Rebuild reprocessa todos os ticks, demora alguns segundos
4. Durante o rebuild, novos ticks chegam e disparam outro ATR
5. Loop

**Mitigacao**:
- Usar `root.after(60000, ...)` para checar apenas a cada 60s
- Flag `self._delta_ideal_rebuilding = True` durante o rebuild
- Ignorar callbacks enquanto rebuild esta em andamento
- Cooldown pos-rebuild de pelo menos 30s antes de checar de novo

## Diferenca vs Delta Target fixo

| Aspecto | Delta fixo (atual) | Delta Ideal (ATR auto) |
|---------|--------------------|-----------------------|
| Config | Manual via UI | Automatico via ATR |
| Adapta volatilidade | Nao | Sim |
| Consistencia de clusters | Muda conforme mercado | Fica constante relativa |
| Risco de cluster muito fraco | Alto em mercado volatil | Baixo |
| Risco de cluster nunca fechar | Alto em mercado calmo | Baixo |
| Overhead | Zero | ~1-2ms por check |

## Status no codigo atual

- **Nao implementado**.
- Existe `CLUSTER_CRITERION = 1500` fixo em `super_terminal.py`.
- O `_apply_top_step_delta()` permite mudar manualmente via UI.
- O `_rebuild_with_params()` ja sabe reprocessar ticks com novos parametros -
  seria o ponto de integracao.

## Referencias

- `PYCLUSTER/PYCLUSTER com delta ideal mas travando.py` linhas 5158-5310
- Documentacao MT5 sobre `copy_rates_from_pos` e `TIMEFRAME_M1`
- ATR classic formula: `ATR = media(max(high-low, |high-close_prev|, |low-close_prev|), 14)`
