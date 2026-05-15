# Velocidade Segura para Estrategia de Retracao

## Formula

A retrace acontece quando o preco percorre o corpo do cluster (ida) e volta (volta).
O Oraculo precisa capturar esse movimento dentro de 2 ciclos de poll.

```
corpo_estimado = (delta / (step / tick_size)) * step
tempo_retrace = 2 * corpo_estimado / velocidade_mercado
condicao_segura = tempo_retrace > 2 * POLL_SEC

velocidade_maxima_segura = corpo_estimado / (4 * POLL_SEC)
```

Onde:
- `corpo_estimado`: altura em preco do corpo medio do cluster
- `velocidade_mercado`: preco/segundo (movimento medio por tick * ticks/segundo)
- `POLL_SEC`: intervalo de polling do Oraculo (0.100s = 100ms)
- Fator 4 = 2 (ida+volta) * 2 (garantir 2 polls dentro da janela)

## Dados reais XAUUSDm (medido 2026-04-13)

| Metrica | Valor |
|---------|-------|
| Ticks/segundo | 26.9 |
| Movimento medio/tick | 0.118 |
| Movimento/segundo | 3.169 preco/s |
| Spread medio | 0.345 |

## Tabela de seguranca por configuracao (Poll 100ms)

| Step | Delta | Corpo | T.Retrace | Margem | Status |
|------|-------|-------|-----------|--------|--------|
| 0.150 | 1500 | 1.500 | 0.9s | 4.7x | OK |
| 0.100 | 1000 | 1.000 | 0.6s | 3.2x | OK |
| 0.035 | 500 | 0.500 | 0.3s | 1.6x | OK (limite) |
| 0.300 | 3000 | 3.000 | 1.9s | 9.5x | OK |

## Velocidade limite por configuracao (Poll 100ms)

| Step | Delta | Vel.Max Segura | Vel.Atual | Folga |
|------|-------|----------------|-----------|-------|
| 0.150 | 1500 | 3.750/s | 3.169/s | 1.2x |
| 0.100 | 1000 | 2.500/s | 3.169/s | 0.8x RISCO |
| 0.035 | 500 | 1.250/s | 3.169/s | 0.4x RISCO |
| 0.300 | 3000 | 7.500/s | 3.169/s | 2.4x |

## Interpretacao

- **Folga > 2x**: Muito seguro. Pode perder velocidade de internet e ainda funciona.
- **Folga 1-2x**: Seguro no momento. Em alta volatilidade (noticias) pode perder.
- **Folga < 1x**: RISCO. O mercado e mais rapido que o sistema consegue detectar.

## Recomendacoes

### Para step 0.150 / delta 1500 (default):
- Com poll 100ms: **SEGURO** (folga 1.2x no momento atual)
- Em alta volatilidade: pode precisar poll 50ms
- Margem confortavel: step 0.300 / delta 3000 (folga 2.4x)

### Para Auto S/D (step dinamico):
- Se auto reduz para 0.035/500: **RISCO** com poll 100ms
- Solucao: configurar step minimo no auto-ajuste >= 0.100
- Ou reduzir poll para 50ms quando step < 0.100

### Regra geral:
- `step >= 0.150` com poll 100ms: sempre seguro para XAUUSDm
- `step < 0.100`: considerar poll 50ms
- `step < 0.050`: poll 50ms obrigatorio

## Como recalcular

Rode no terminal:
```python
import MetaTrader5 as mt5
import numpy as np
from datetime import datetime, timedelta

mt5.initialize()
ticks = mt5.copy_ticks_from('XAUUSDm', datetime.now() - timedelta(minutes=5), 50000, mt5.COPY_TICKS_ALL)
bids = ticks['bid'].astype(float)
avg_move = np.mean(np.abs(np.diff(bids)))
tps = len(ticks) / ((ticks[-1]['time_msc'] - ticks[0]['time_msc']) / 1000.0)
speed = avg_move * tps
print(f'Velocidade: {speed:.3f} preco/s ({tps:.0f} tps)')

# Para seu step/delta:
step, delta, poll = 0.150, 1500, 0.100
body = (delta / (step / 0.001)) * step
max_safe = body / (4 * poll)
print(f'Max seguro: {max_safe:.3f}/s | Folga: {max_safe/speed:.1f}x')
mt5.shutdown()
```
