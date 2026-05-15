# Configuracao Minima e Ideal do PC para Rodar o Sistema

## Minimo (1 janela, funcional)

| Componente | Especificacao |
|-----------|--------------|
| CPU | Intel i5 8a gen / Ryzen 5 2600 (4 cores) |
| RAM | 8 GB |
| Disco | SSD (qualquer) |
| Internet | 10 Mbps, latencia < 100ms ao servidor da corretora |
| Windows | 10/11 |

## Recomendado (2-3 janelas + Morpheus + MT5)

| Componente | Especificacao |
|-----------|--------------|
| CPU | Intel i7 12a gen / Ryzen 7 5700X (8 cores) |
| RAM | 16 GB |
| Disco | SSD NVMe |
| Internet | 50 Mbps, latencia < 50ms |
| Monitor | 2 telas (Oraculo numa, MT5 na outra) |

## Ideal (4 janelas simultaneas, poll 50ms, zero perda)

| Componente | Especificacao |
|-----------|--------------|
| CPU | Intel i9 13a gen / Ryzen 9 7900X (12+ cores) |
| RAM | 32 GB |
| Disco | SSD NVMe Gen4 |
| Internet | 100 Mbps, latencia < 20ms |
| Monitor | 2-3 telas ultrawide |

## O que consome o que

| Processo | CPU | RAM |
|----------|-----|-----|
| MT5 | ~5-10% | ~300 MB |
| Oraculo (1 janela) | ~3-8% | ~150 MB |
| Cada janela extra | ~3-5% | ~100 MB |
| Morpheus (backtest) | ~15-40% (durante backtest) | ~200 MB |
| Python base | ~1% | ~50 MB |

**Total com 3 janelas + MT5**: ~25-35% CPU, ~800 MB RAM

## O gargalo real

Nao e o PC — e a **latencia de rede** ao servidor da corretora. Com poll de 100ms e latencia de 50ms, a ordem leva ~150ms para executar. Num PC fraco mas com internet rapida e proxima do servidor, o resultado e melhor que num PC top com internet lenta.

Para a Exness, os servidores ficam em **Amsterdam e Singapura**. Se voce esta no Brasil, a latencia tipica e ~150-200ms. Um VPS em Amsterdam com o MT5 rodando la reduziria para ~1-5ms.
