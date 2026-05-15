# Relatório: Problemas de Perda e Duplicação de Ticks

## 1. Problema Original — Perda de ~24% dos Ticks (Python/MT5)

**Commit:** `f1323728` — *"Fix tick capture: use copy_ticks_from and time_msc for accurate data"*

**Causa raiz:** O método `symbol_info_tick()` do MT5 retornava apenas o **último tick disponível** a cada polling. Como o loop principal fazia sleep entre iterações, múltiplos ticks que chegavam dentro do mesmo intervalo eram descartados.

Agravante: os timestamps usavam resolução de **segundos** (`tick['time']`). A auditoria mostrou que **91.6% dos ticks compartilhavam o mesmo timestamp em segundos**, tornando impossível distinguir ticks individuais e causando descarte por deduplicação.

**Correções aplicadas:**

| Mudança | Antes | Depois |
|---------|-------|--------|
| Método de captura | `symbol_info_tick()` (1 tick por chamada) | `copy_ticks_from()` (batch de todos ticks desde último timestamp) |
| Resolução temporal | `tick['time']` (segundos) | `tick['time_msc']` (milissegundos) |
| Controle de duplicatas | Sem controle | `last_time_msc` — pula ticks com `time_msc <= last_time_msc` |
| Resultado | ~24% de perda | 100% de captura |

---

## 2. Problema de Duplicação de Ticks (Python/MT5)

**No mesmo commit** `f1323728`, foi adicionado o filtro `TICK_FLAG_LAST`:

```python
TICK_FLAG_LAST = 8
if not (int(tick['flags']) & TICK_FLAG_LAST):
    continue
```

**Causa:** `copy_ticks_from()` com `COPY_TICKS_ALL` retorna **todos** os tipos de eventos: trades (Last), mudanças de Bid e mudanças de Ask. Sem filtro, um mesmo momento de mercado gerava 2-3 chamadas a `ProcessTick()` — uma para o trade, outra para a atualização de bid, outra para ask — **duplicando ou triplicando o volume**.

**Correção:** Processar apenas ticks com flag `TICK_FLAG_LAST` (trades reais). Ticks bid-only/ask-only são pulados.

---

## 3. Assimetria de Volume Live vs Histórico (NinjaTrader + Python)

**Commit:** `0b60a7d3` — *"Add NinjaTrader 8 DeltaClusterEngine port and fix volume asymmetry"*

**Causa:** No modo histórico, só existe o preço Last — bid/ask são estimados como `Last ± halfTick`. No modo real-time, usavam-se as quotes L1 reais (bid/ask do book). Essa diferença gerava **clusters com volumes assimétricos** entre histórico e tempo real.

**Correção (aplicada em ambas plataformas):**

```python
# Python (delta_cluster.py:518-521)
half_tick = tick_size * 0.5
cur_ask = tick['last'] + half_tick
cur_bid = tick['last'] - half_tick
```

```csharp
// NinjaTrader (DeltaClusterEngine.cs:1058-1060)
double halfTick = _tickSize * 0.5;
double curAsk = e.Price + halfTick;
double curBid = e.Price - halfTick;
```

Ambos modos agora usam `Last ± halfTick`, eliminando a assimetria.

---

## 4. Double Tick Processing (NinjaTrader)

**Documentado no PLANO_EXECUCAO.md, seção "Fixes Aplicados na Compilação".**

**Causa:** `OnBarUpdate()` e `OnMarketData()` podiam ambos processar o mesmo tick, gerando duplicação.

**Correção:** `OnBarUpdate()` processa **apenas** `State == State.Historical`; `OnMarketData()` processa **apenas** real-time. Separação clara de responsabilidades.

---

## 5. Delta Fantasma na Transição Histórico → Real-time

**Python:** Ao transitar de histórico para real-time, os valores `last_prev_ask`/`last_prev_bid` são resetados (`= 0.0`). O primeiro tick real-time re-inicializa os prev sem gerar ProcessTick (linhas 523-527).

**NinjaTrader:** Flag `_prevDataInitialized = false` é resetada em `State.Realtime` (linha 468-471), impedindo que o primeiro tick real-time gere delta contra as estimativas sintéticas do histórico.

---

## 6. Ferramentas de Auditoria Criadas

**Commit:** `51904516` — 4 ferramentas (1,362 linhas):

| Ferramenta | Função |
|------------|--------|
| `audit_live_ticks.py` | Analisa resolução de timestamps, densidade de ticks, estimativa de perda |
| `audit_tick_processing.py` | Simulação detalhada do processamento com estatísticas |
| `audit_realtime_monitor.py` | Monitor visual em tempo real da taxa de captura |
| `test_tick_fix.py` | Teste rápido de verificação do fix |

---

## Resumo

Os problemas centrais eram:

1. `symbol_info_tick()` perdia ticks entre pollings
2. Resolução em segundos impedia deduplicação correta
3. Processar ticks bid/ask além de trades duplicava volume
4. Usar L1 quotes reais vs estimativas sintéticas gerava assimetria histórico/real-time

Todos foram corrigidos com cobertura em Python e NinjaTrader.
