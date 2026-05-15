# Plano de Integracao: Delta Ideal (ATR) + Gamma Lines
**Data:** 2026-04-16
**Base:** EXPERIMENTAL.mq5 v31 (GammaDelta Advisor)
**Destino:** Oraculo.py + Morpheus.py

---

## 1. OBJETIVO

Portar duas funcionalidades do EXPERIMENTAL.mq5 para Python:

1. **Delta Ideal** — calculo de delta e step baseado em ATR, que preenche os campos
   Step e Delta existentes no Oraculo/Morpheus para definir a formacao dos clusters.
2. **Gamma Lines** — niveis de gamma exposure baixados do servidor faculdadetrader.com.br,
   plotados como linhas horizontais no canvas dos clusters.

---

## 2. FORMULA DO DELTA IDEAL (extraida do MQ5)

### 2.1 Fonte dos dados ATR

```
ATR_M1  = iATR(symbol, PERIOD_M1,  14)   // ATR de 1 minuto, periodo 14
ATR_M30 = iATR(symbol, PERIOD_M30, 14)   // ATR de 30 minutos, periodo 14
```

### 2.2 Conversao para pontos (CalculateMarketData, linhas 190-224 do MQ5)

```
pt    = SYMBOL_POINT                        // ex: 0.001 para XAU 3 digitos
dg    = SYMBOL_DIGITS                       // ex: 3 para XAU
pSize = (dg==3 || dg==5) ? 10*pt : pt      // ex: 0.01 para XAU
mult  = (dg==3 || dg==5) ? 10.0  : 1.0     // ex: 10.0 para XAU

rawScalp = (ATR_M1  / pSize) * mult
rawDay   = (ATR_M30 / pSize) * mult

f = 1850.0 / 2000.0    // = 0.925 (fator de correcao fixo)

scalpDelta = rawScalp * f
dayDelta   = rawDay   * f
```

### 2.3 Derivacao dos 4 modos (linhas 200-207 do MQ5)

| Modo           | Delta                       | Constante MQ5       |
|----------------|----------------------------|---------------------|
| Scalp          | scalpDelta                 | (base)              |
| Scalp Ansioso  | scalpDelta * 3.0           | x3                  |
| Micro Scalp    | scalpDelta * (1/3)         | MICRO_MULTIPLIER    |
| Day Trade      | dayDelta                   | (base ATR M30)      |

**Passo (Step) = Delta / 6.0** (SCALP_DIVISOR = 6.0, para todos os modos)

### 2.4 Multiplicadores dos 3 grupos (linha 767 do MQ5)

| Grupo    | Fator | Aplicacao                            |
|----------|-------|--------------------------------------|
| C1       | 1.5   | delta_final = delta_modo * 1.5       |
| Padrao   | 1.0   | delta_final = delta_modo * 1.0       |
| C3       | 2/3   | delta_final = delta_modo * (2/3)     |

### 2.5 Caso especial BTC

```
if asset == BTCUSD:
    scalpDelta *= 1.5    // BTC_SCALP_MULTIPLIER
```

### 2.6 Tabela completa: 12 combinacoes

| Grupo  | Modo           | Formula Delta                           |
|--------|----------------|-----------------------------------------|
| C1     | Scalp          | scalpDelta * 1.5                        |
| C1     | Scalp Ansioso  | scalpDelta * 1.5 * 3.0                  |
| C1     | Micro Scalp    | scalpDelta * 1.5 * (1/3)                |
| C1     | Day Trade      | dayDelta * 1.5                          |
| Padrao | Scalp          | scalpDelta * 1.0                        |
| Padrao | Scalp Ansioso  | scalpDelta * 1.0 * 3.0                  |
| Padrao | Micro Scalp    | scalpDelta * 1.0 * (1/3)                |
| Padrao | Day Trade      | dayDelta * 1.0                          |
| C3     | Scalp          | scalpDelta * (2/3)                      |
| C3     | Scalp Ansioso  | scalpDelta * (2/3) * 3.0                |
| C3     | Micro Scalp    | scalpDelta * (2/3) * (1/3)              |
| C3     | Day Trade      | dayDelta * (2/3)                        |

**Para todos:** step = delta_final / 6.0

**Default:** Padrao > Scalp

### 2.7 Auto-atualizacao (linhas 758-763 do MQ5)

```
threshold = 15%    // DI_PercentualAtualizacaoDelta = 15.0

if stable_delta == 0 OR |new_delta - stable_delta| > (stable_delta * 0.15):
    stable_delta = new_delta     // atualiza
    // recalcula todos os modos derivados
```

Logica: so atualiza os valores quando a variacao do ATR excede 15% do ultimo valor
estavel. Evita ficar recalculando a cada tick com micro-variacoes.

---

## 3. GAMMA LINES (extraido do MQ5)

### 3.1 URLs do servidor

```
NASDAQ: https://faculdadetrader.com.br/gamma/niveisNASDAQ.txt
XAUUSD: https://faculdadetrader.com.br/gamma/niveisXAU.txt
```

Sem autenticacao necessaria (acesso direto ao TXT).

### 3.1.1 Cache local (gamma_cache/)

Cada fetch do servidor salva automaticamente em `gamma_cache/ASSET_YYYY-MM-DD.json`.
Estrutura: `{asset, date, extraction_time, levels}`.

Para backtest no Morpheus (dados historicos sem servidor):
- `load_gamma_cache(asset, date)` — busca exata por data
- `load_gamma_cache_nearest(asset, date)` — busca a data mais proxima <= alvo

O cache acumula historico dia a dia conforme o Oraculo roda.

### 3.2 Formato do arquivo (ParseGamma, linhas 496-525 do MQ5)

```
HORARIO_EXTRACAO_LOCAL: 2026-04-16 09:30:00
---
CALL RESISTANCE MAX:21500.50
PUT SUPPORT:21200.25
KEY HVL:21350.00
GAMMA GEX:21400.75
GAMMA WALL:21450.00
FLIP:21300.00
MIN:21100.00
MAX:21600.00
```

- Linha 1: header com horario de extracao (opcional)
- Linha 2: separador "---" (opcional)
- Linhas seguintes: `NOME:PRECO` (ultimo `:` separa nome do preco)
- Niveis com preco <= 0 sao ignorados

### 3.3 Deteccao de ativo (DetectAssetType, linhas 471-477 do MQ5)

```python
symbol_upper = symbol.upper()
if "USTEC" in s or "NQ" in s or "NASDAQ" in s:  -> NASDAQ
if "XAU" in s or "GOLD" in s:                    -> XAUUSD
if "BTC" in s or "BITCOIN" in s or "XBT" in s:   -> BTCUSD (sem gamma URL)
```

### 3.4 Cores por tipo de nivel (GetColorByType, linhas 485-494 do MQ5)

| Keyword no nome | Cor MQ5              | Hex sugerido Python |
|-----------------|---------------------|---------------------|
| CALL            | clrRed              | #FF0000             |
| PUT             | clrGreen            | #00FF00             |
| KEY / HVL       | clrWhite            | #FFFFFF             |
| MIN / MAX       | clrOrange           | #FFA500             |
| FLIP            | clrMaroon           | #800000             |
| GAMMA / GEX     | clrDodgerBlue       | #1E90FF             |
| (default)       | clrYellow           | #FFFF00             |

### 3.5 Merge de niveis proximos (linhas 271-272 do MQ5)

```
if |price_A - price_B| <= merge_threshold * POINT:
    nome_merged = "nome_A & nome_B"
    // usa preco do primeiro
```

`InpMergeThreshold = 1.0` (pontos). Niveis muito proximos sao agrupados com "&".

---

## 4. PONTO DE VALIDACAO CRITICO (unidades)

### Problema identificado

No MQ5, o delta e o passo sao em **pontos do ativo** (unidade interna MT5).
No Python:
- `delta_criterion` = threshold de volume (ex: 1500) — **NAO e preco, e volume**
- `price_step` = incremento de preco (ex: 0.150) — **unidade de preco**

O calculo ATR do MQ5 produz valores como:
```
XAU (3 digitos, pt=0.001):
  ATR_M1 tipico ~= 1.5
  rawScalp = (1.5 / 0.01) * 10 = 1500
  scalpDelta = 1500 * 0.925 = 1387.5
  scalpPasso = 1387.5 / 6 = 231.25
```

O delta (1388) faz sentido como delta_criterion.
O passo (231) NAO faz sentido direto como price_step (que e 0.150).

### Conversao confirmada (validado 2026-04-16)

```
delta_ideal   -> preenche campo Delta diretamente (inteiro: 1388)
step_ideal    = (delta_ideal / 6.0) * SYMBOL_POINT -> preenche campo Step (float)

Exemplo XAU (3 digitos, SYMBOL_POINT=0.001):
  delta_ideal = 1388
  step_ideal  = (1388 / 6) * 0.001 = 0.231
```

**RESOLVIDO:** Conversao confirmada pelo usuario. Step em unidade de preco.

---

## 5. ARQUITETURA

### 5.1 Novo arquivo: `delta_ideal.py`

Modulo isolado, sem dependencia de UI. Importado pelo Oraculo e Morpheus.

```
delta_ideal.py
├── Constantes
│   ├── ATR_PERIOD = 14
│   ├── SCALP_DIVISOR = 6.0
│   ├── CORRECTION_FACTOR = 1850/2000  (0.925)
│   ├── BTC_SCALP_MULTIPLIER = 1.5
│   ├── AUTO_UPDATE_THRESHOLD = 0.15  (15%)
│   ├── GAMMA_URLS = { 'NASDAQ': '...', 'XAUUSD': '...' }
│   └── GAMMA_COLORS = { 'CALL': '#FF0000', ... }
│
├── calc_atr(highs, lows, closes, period=14) -> float
│   Calculo puro de ATR a partir de arrays numpy.
│   Formula: ATR = SMA(TrueRange, period)
│   TrueRange = max(H-L, |H-Close_prev|, |L-Close_prev|)
│
├── fetch_atr_mt5(symbol, timeframe, period=14) -> float
│   Busca candles via mt5.copy_rates_from() e calcula ATR.
│   Retorna valor bruto do ATR.
│   Timeframes: mt5.TIMEFRAME_M1, mt5.TIMEFRAME_M30
│
├── build_candles_from_ticks(ticks, timeframe_seconds) -> numpy array
│   Reconstroi candles OHLCV a partir de ticks.
│   Para Morpheus (CSV sem MT5 live).
│   timeframe_seconds: 60 para M1, 1800 para M30.
│
├── detect_asset_type(symbol) -> str
│   Retorna 'NASDAQ', 'XAUUSD', 'BTCUSD' ou 'UNKNOWN'.
│
├── get_symbol_info(symbol) -> dict
│   Retorna {point, digits, pSize, mult} do simbolo.
│   Usa mt5.symbol_info() se disponivel, senao defaults hardcoded.
│
├── calc_delta_ideal(atr_m1, atr_m30, symbol_info, mode, group) -> (delta, step)
│   Calculo completo:
│   1. Converte ATR para pontos (rawScalp, rawDay)
│   2. Aplica fator 0.925
│   3. Aplica multiplicador do modo (scalp/ansioso/micro/day)
│   4. Aplica multiplicador do grupo (C1/padrao/C3)
│   5. Calcula step = delta / 6.0
│   6. Retorna (delta_int, step_float)
│
├── should_auto_update(new_delta, stable_delta, threshold=0.15) -> bool
│   Retorna True se |new - stable| > stable * threshold.
│
├── fetch_gamma_levels(symbol) -> list[dict]
│   1. Detecta tipo de ativo
│   2. Baixa TXT via urllib/requests
│   3. Parseia formato NOME:PRECO
│   4. Aplica cores por tipo
│   5. Merge niveis proximos
│   6. Retorna [{ name, price, color, extraction_time }]
│
└── parse_gamma_text(raw_text, merge_threshold=1.0, point=0.001) -> list[dict]
    Parser puro do formato TXT (testavel sem rede).
```

### 5.2 Integracao no Oraculo.py

#### UI (toolbar, proximo aos campos Step/Delta existentes)

Posicao: APOS o botao DEF (linha ~2972), ANTES dos demais controles.

```
[Symbol] [IR] [Step] [Delta] [APL] [DEF] | [Dropdown Modo] [ATZ] [x Auto] | ...
```

Componentes:
- `ttk.Combobox` (readonly) com 12 opcoes: "C1 Scalp", "C1 Ansioso", ..., "Padrao Scalp", ...
- `tk.Button` "ATZ" (Atualizar) — cor cyan, estilo igual aos botoes existentes
- `tk.Checkbutton` "Auto" — ativa auto-atualizacao com threshold 15%

#### Logica

```python
# Botao ATZ clicado:
def _on_atz_click(self):
    atr_m1 = fetch_atr_mt5(self._symbol, mt5.TIMEFRAME_M1)
    atr_m30 = fetch_atr_mt5(self._symbol, mt5.TIMEFRAME_M30)
    sym_info = get_symbol_info(self._symbol)
    mode, group = parse_combo_selection(self._di_mode_var.get())
    delta, step = calc_delta_ideal(atr_m1, atr_m30, sym_info, mode, group)
    self._top_dc_var.set(str(delta))
    self._top_ps_var.set(f"{step:.3f}")
    self._apply_top_step_delta(silent=True)
```

```python
# Auto-update (chamado no timer/_update_ui, a cada ~5s):
def _auto_update_delta_ideal(self):
    if not self._di_auto_enabled:
        return
    atr_m1 = fetch_atr_mt5(self._symbol, mt5.TIMEFRAME_M1)
    atr_m30 = fetch_atr_mt5(self._symbol, mt5.TIMEFRAME_M30)
    sym_info = get_symbol_info(self._symbol)
    mode, group = parse_combo_selection(self._di_mode_var.get())
    new_delta, new_step = calc_delta_ideal(atr_m1, atr_m30, sym_info, mode, group)
    if should_auto_update(new_delta, self._di_stable_delta):
        self._di_stable_delta = new_delta
        self._top_dc_var.set(str(new_delta))
        self._top_ps_var.set(f"{new_step:.3f}")
        self._apply_top_step_delta(silent=True)
```

#### Gamma Lines no _draw()

Posicao no _draw(): APOS as grid lines (linha ~14952), ANTES dos clusters.

```python
# Dentro de _draw(), apos grid lines:
if self._gamma_levels:
    for level in self._gamma_levels:
        gy = price_to_y(level['price'])
        if margin_top < gy < h - margin_bot:
            c.create_line(margin_left, gy, w - margin_right, gy,
                         fill=level['color'], width=1, dash=(4, 2))
            c.create_text(margin_left + 5, gy - 8,
                         text=level['name'], font=('Consolas', 7),
                         fill=level['color'], anchor='w')
```

### 5.3 Integracao no Morpheus.py

#### UI (settings bar, proximo aos campos Step/Delta existentes)

Posicao: APOS os campos Passo/Delta existentes (linha ~1342).

Mesmos componentes: Dropdown + Botao ATZ + Checkbox Auto.

#### Logica ATR via ticks

```python
# Botao ATZ no Morpheus:
def _on_atz_click(self):
    if self._ticks is None:
        return
    candles_m1 = build_candles_from_ticks(self._ticks, 60)
    candles_m30 = build_candles_from_ticks(self._ticks, 1800)
    atr_m1 = calc_atr(candles_m1['high'], candles_m1['low'], candles_m1['close'])
    atr_m30 = calc_atr(candles_m30['high'], candles_m30['low'], candles_m30['close'])
    sym_info = get_symbol_info(self._symbol)  # pode usar defaults hardcoded
    mode, group = parse_combo_selection(self._di_mode_var.get())
    delta, step = calc_delta_ideal(atr_m1, atr_m30, sym_info, mode, group)
    self._delta_var.set(str(delta))
    self._step_var.set(f"{step:.3f}")
```

#### Gamma Lines no _draw() do Morpheus

Mesma logica do Oraculo, posicionado apos grid lines (linha ~3860).

---

## 6. ORDEM DE IMPLEMENTACAO

A ordem garante que nenhuma etapa quebra o codigo existente.

### Fase 1: Modulo isolado (sem tocar Oraculo/Morpheus)

| # | Tarefa                                           | Risco |
|---|--------------------------------------------------|-------|
| 1 | Criar `delta_ideal.py` com constantes            | Zero  |
| 2 | Implementar `calc_atr()` (ATR puro numpy)        | Zero  |
| 3 | Implementar `calc_delta_ideal()` (formula)        | Zero  |
| 4 | Implementar `should_auto_update()`                | Zero  |
| 5 | Implementar `detect_asset_type()`                 | Zero  |
| 6 | Implementar `get_symbol_info()`                   | Zero  |
| 7 | Implementar `fetch_atr_mt5()`                     | Zero  |
| 8 | Implementar `build_candles_from_ticks()`          | Zero  |
| 9 | Implementar `parse_gamma_text()` (parser puro)    | Zero  |
| 10| Implementar `fetch_gamma_levels()` (rede)         | Zero  |

**Validacao Fase 1:**
- Testar `calc_atr` contra valores conhecidos
- Testar `calc_delta_ideal` com ATR simulado e comparar com MQ5
- Testar `parse_gamma_text` com texto de exemplo
- **PONTO DE VALIDACAO:** Confirmar conversao de unidades (Secao 4)

### Fase 2: Integracao UI no Oraculo

| #  | Tarefa                                                | Risco  |
|----|-------------------------------------------------------|--------|
| 11 | Adicionar `import delta_ideal` no Oraculo.py          | Baixo  |
| 12 | Adicionar variaveis de estado (_di_mode_var, etc.)     | Baixo  |
| 13 | Criar widgets UI (dropdown, btn ATZ, checkbox Auto)    | Baixo  |
| 14 | Implementar `_on_atz_click()` (botao manual)           | Medio  |
| 15 | Implementar `_auto_update_delta_ideal()` no timer      | Medio  |
| 16 | Adicionar gamma_levels no estado e fetch no init       | Baixo  |
| 17 | Desenhar gamma lines no `_draw()`                      | Medio  |
| 18 | Adicionar botao para atualizar gamma manualmente       | Baixo  |

**Validacao Fase 2:**
- Abrir Oraculo, verificar que toolbar nao quebrou
- Clicar ATZ, verificar que campos Step/Delta mudam
- Ativar Auto, esperar variacao do ATR
- Verificar gamma lines no canvas com niveis conhecidos

### Fase 3: Integracao UI no Morpheus

| #  | Tarefa                                                | Risco  |
|----|-------------------------------------------------------|--------|
| 19 | Adicionar `import delta_ideal` no Morpheus.py          | Baixo  |
| 20 | Criar widgets UI (mesmos do Oraculo)                   | Baixo  |
| 21 | Implementar `_on_atz_click()` com candles de ticks     | Medio  |
| 22 | Desenhar gamma lines no `_draw()` do Morpheus          | Medio  |

**Validacao Fase 3:**
- Carregar CSV, clicar ATZ, verificar valores
- Verificar gamma lines no canvas do backtester

---

## 7. ARQUIVOS MODIFICADOS

| Arquivo                    | Tipo       | Alteracao                                    |
|----------------------------|------------|----------------------------------------------|
| `delta_ideal.py`           | **NOVO**   | Modulo completo (~250 linhas estimadas)       |
| `Oraculo.py`               | EDITAR     | Import + UI toolbar + _draw() + timer logic   |
| `Morpheus.py`              | EDITAR     | Import + UI toolbar + _draw()                 |

**Nenhum** outro arquivo e modificado. A engine de clusters (super_terminal.py),
o analisador (cluster_strategy.py) e o executor de ordens (order_executor.py)
permanecem intactos.

---

## 8. DEPENDENCIAS

### Existentes (ja usadas no projeto)
- `MetaTrader5` (mt5) — para copy_rates_from
- `numpy` — para calculo ATR
- `tkinter` / `ttk` — para UI

### Novas
- `urllib.request` (stdlib) — para baixar gamma TXT
  - Alternativa: `requests` se ja estiver no projeto

Nenhuma dependencia externa nova necessaria.

---

## 9. RISCOS E MITIGACOES

| Risco                                        | Mitigacao                                        |
|----------------------------------------------|--------------------------------------------------|
| Unidades delta/step incompativeis (Secao 4)  | Validar com usuario ANTES de implementar         |
| Servidor gamma offline                       | Timeout 5s + fallback para lista vazia           |
| ATR retorna None (MT5 desconectado)          | Verificar retorno, manter valores anteriores     |
| Auto-update conflita com auto-adjust existente | Desabilitar auto-adjust quando auto-ATR ativo  |
| Gamma lines fora do range de preco visivel   | Filtrar por price_min/price_max no _draw()       |
| Rebuild constante se ATR oscila perto de 15% | Cooldown minimo de 60s entre auto-updates        |
| Performance: fetch_atr_mt5 a cada 5s         | Cache de 30s no fetch + thread separada          |

---

## 10. API MT5 PYTHON CONFIRMADA

```python
# Buscar candles M1 (14 barras para ATR periodo 14)
rates = mt5.copy_rates_from(symbol, mt5.TIMEFRAME_M1, datetime.now(timezone.utc), 15)
# Retorna numpy array com colunas: time, open, high, low, close, tick_volume, spread, real_volume

# Buscar candles M30
rates = mt5.copy_rates_from(symbol, mt5.TIMEFRAME_M30, datetime.now(timezone.utc), 15)

# Info do simbolo
info = mt5.symbol_info(symbol)
# info.point = 0.001 (XAU)
# info.digits = 3
```

---

## 11. REFERENCIAS NO CODIGO MQ5

| Funcao MQ5              | Linhas  | Equivalente Python              |
|-------------------------|---------|---------------------------------|
| CalculateMarketData()   | 190-224 | calc_delta_ideal()              |
| UpdateValues()          | 757-784 | _auto_update_delta_ideal()      |
| ParseGamma()            | 496-525 | parse_gamma_text()              |
| GetColorByType()        | 485-494 | (dentro de parse_gamma_text)    |
| DetectAssetType()       | 471-477 | detect_asset_type()             |
| DownloadURL_DLL()       | 153-167 | fetch_gamma_levels()            |
| ReloadGammaLevels()     | 567-576 | fetch_gamma_levels()            |
| GetDataURL()            | 479-483 | (dict GAMMA_URLS)               |
| iATR + CopyBuffer       | 987-988 | fetch_atr_mt5()                 |

---

## 12. PROXIMOS PASSOS

1. ~~RESOLVER Secao 4~~ — RESOLVIDO (step = delta/6 * SYMBOL_POINT)
2. ~~Implementar Fase 1~~ — CONCLUIDO (delta_ideal.py criado + auditado)
3. Testar calculos contra valores reais do MQ5
4. ~~Implementar Fase 2~~ — CONCLUIDO (Oraculo.py integrado)
5. ~~Implementar Fase 3~~ — CONCLUIDO (Morpheus.py integrado)
