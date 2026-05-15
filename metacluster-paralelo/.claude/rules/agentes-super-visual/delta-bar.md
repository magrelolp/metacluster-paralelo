# Agente: Barra de Delta (area inferior)

> Arquivo: Oraculo.py -> _draw() secao "Barra de delta"

## Localizacao na tela

Logo abaixo do grafico de clusters, acima das barras de volume.
Cada cluster (incluindo forming) tem uma barra vertical unica representando
o delta absoluto, crescendo de baixo pra cima.

## Cores configuraveis

- `bar_delta_buy` (azul default) - barra quando delta > 0 (compra)
- `bar_delta_sell` (vermelho default) - barra quando delta < 0 (venda)
- `bar_delta_bg` - fundo solido da area
- `bar_text` (branco default) - cor do numero do delta

Todas com slider de transparencia no menu Cores da Tela.

## Numero exibido

Centro da barra mostra o valor do delta com sinal:
- Delta >= 1000: "+1.5K" / "-1.5K"
- Delta < 1000: "+999" / "-999"

```python
dt = f"{dv/1000:+.1f}K" if abs(dv) >= 1000 else f"{dv:+d}"
```

## Altura da barra

Proporcional ao maior delta absoluto entre os clusters visiveis:
```python
d_h = max(4, delta_bar_h * (abs(dv) / max_delta))
```

Altura minima de 4px para clusters com delta muito pequeno.

## Cor escolhida pela direcao

```python
d_color = cc['bar_delta_buy'] if dv > 0 else cc['bar_delta_sell']
```

Para forming, atualiza em tempo real conforme o delta troca de sinal:
- Comeca azul (compra), se vai pra venda muda pra vermelho instantaneamente
- A direcao no momento exato do tick e refletida visualmente

## Fundo solido

Retangulo de fundo (`bar_delta_bg`) cobre toda a area da barra de delta,
garantindo contraste com o restante do grafico mesmo se a transparencia
das barras for reduzida.

## Cor da fonte

Sempre branca (`cc['bar_text']`), nunca muda com a direcao.
A direcao e indicada pela cor da barra, nao pelo texto.

## Largura

```python
bw_v = bar_w * 0.4   # 40% da largura do cluster
```

A barra de delta ocupa o centro da coluna do cluster, mais larga que as
duas barrinhas de volume (que ficam lado a lado).
