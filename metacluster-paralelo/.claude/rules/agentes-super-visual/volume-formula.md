# Agente: Formula de Volume CFD

> Arquivo: super_terminal.py -> ClusterEngine.feed() modo CFD
> Configurada via constante VOLUME_FORMULA no topo do super_terminal.py

## Formulas disponiveis

### "faculdade" (atual padrao - Herbert / Faculdade Trader)

Origem: passada por amigo do criador do YuClusters.

```python
d_ask = ask - prev_ask
d_bid = prev_bid - bid
va = int(d_ask / tick_size)   # trunc
vb = int(d_bid / tick_size)   # trunc
volume = max(1, max(abs(va), abs(vb)))   # piso 1, nunca pula tick

# Deal direction:
if flags & 32 (TICK_FLAG_BUY):  deal = 1
elif flags & 64 (TICK_FLAG_SELL): deal = 0
else:
    if abs(d_ask_raw) >= abs(d_bid_raw):
        deal = 1 if d_ask_raw >= 0 else 0
    else:
        deal = 1 if d_bid_raw >= 0 else 0
```

Caracteristicas:
- Usa bid E ask separadamente (nao apenas bid)
- Trunc (cast int) ao inves de round
- Pega o maior deslocamento entre os dois lados
- Piso de 1: nunca tem volume zero, todo tick conta
- Para CFD onde flags BUY/SELL nao existem, infere por maior deslocamento

### "hash_bit3" (formula anterior, ~99.7%)

```python
raw = (price - prev_price) / tick_size
r = round(raw)
t = math.trunc(raw)
if r == t:
    diff = r
else:
    # Bit 3 do IEEE 754 do preco anterior decide round vs trunc
    n = int.from_bytes(struct.pack('d', prev_price), 'little')
    diff = r if (n >> 3) & 1 else t
volume = abs(diff)
deal = 1 if diff > 0 else 0
```

## Estado persistente entre batches

- `_prev_price_cfd` - preco anterior (ambas formulas)
- `_prev_ask_cfd` - ask anterior (so faculdade)
- `_prev_bid_cfd` - bid anterior (so faculdade)

Resetados para 0 na transicao historico->live para evitar delta fantasma.

## Historico de evolucao

| Metodo | Erro (5 clusters) |
|--------|-------------------|
| MathRound puro | 145 |
| Frac Trunc + Reset | 29 |
| Hash prev bit 3 | 13 |
| Faculdade Trader (Herbert) | a validar em tempo real |

## OHLC e Count

- OHLC: 100% perfeito (usa NPS, nao afetado pela formula de volume)
- Count: depende da formula
  - hash_bit3: pula ticks com diff=0 (count menor)
  - faculdade: piso 1, todo tick conta (count maior)
- Volume: depende da formula
