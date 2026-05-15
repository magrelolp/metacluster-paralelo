# Agente: Barras de Volume (area inferior)

> Arquivo: Oraculo.py -> _draw() secao "Barras de volume"

## Localizacao na tela

Area inferior do grafico, abaixo da barra de delta e acima da barra de horarios.
Cada cluster (incluindo forming) tem duas barrinhas verticais lado a lado:
- ASK (esquerda) cresce de baixo pra cima
- BID (direita) cresce de baixo pra cima

## Cores configuraveis

- `bar_vol_ask` (azul default) - barra ASK
- `bar_vol_bid` (vermelho default) - barra BID
- `bar_vol_bg` - fundo solido da area
- `bar_text` (branco default) - cor dos numeros

Todas com slider de transparencia no menu Cores da Tela.

## Numero exibido (texto na base)

Mostra o volume do **lado dominante** baseado no delta do cluster:
- delta > 0 (compra): exibe ASK volume
- delta < 0 (venda): exibe BID volume
- delta == 0 (raro/inicio): exibe total

```python
if dv > 0:
    side_vol = ask_vol
elif dv < 0:
    side_vol = bid_vol
else:
    side_vol = ask_vol + bid_vol
```

## Forming em tempo real

Para o forming cluster, o numero acompanha a formacao:
- Se o forming esta verde (delta > 0): mostra ASK
- Se trocar pra vermelho (delta < 0): muda automaticamente para BID
- Quando o cluster fecha, fica gravado o lado dominante final

## Cor da fonte

Sempre branca (`cc['bar_text']`), nunca muda com a direcao.
A direcao e indicada visualmente pelas barras (azul/vermelho), nao pelo texto.

## Formato do numero

- Volume >= 1000: formato "1.5K"
- Volume < 1000: numero inteiro

## Altura das barras

Calculada proporcionalmente ao maior volume visivel:
```python
ask_bh = max(3, vol_bar_h * (ask_vol / max_vol))
bid_bh = max(3, vol_bar_h * (bid_vol / max_vol))
```
