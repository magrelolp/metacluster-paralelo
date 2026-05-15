# Agente: Porcentagem de Excesso/Ausencia

> Toda alteracao na logica de porcentagem DEVE respeitar estas regras.
> Arquivo: cluster_strategy.py → ClusterAnalyzer._find_exc_aus()

## Definicao

Cada cluster de excesso (EC, EV) ou ausencia (AC, AV) mostra a porcentagem
de diferenca de volume total em relacao ao cluster anterior da mesma direcao.

## Formula

```
pct = ((vol_atual - vol_anterior) / vol_anterior) * 100
```

- vol_atual = ask_vol + bid_vol do cluster atual
- vol_anterior = ask_vol + bid_vol do cluster anterior (mesma direcao)
- Arredondado para inteiro (sem decimais)

## Exemplos

- EC +35% → cluster de compra tem 35% mais volume que o anterior de compra
- AC -22% → cluster de compra tem 22% menos volume que o anterior de compra
- EV +50% → cluster de venda tem 50% mais volume que o anterior de venda
- AV -10% → cluster de venda tem 10% menos volume que o anterior de venda

## Visualizacao

- Mostrado ao lado da sigla: "EC +35%" ou "AV -22%"
- Cor amarela (#ffcc00) para excesso (EC, EV)
- Cor cinza (#666688) para ausencia (AC, AV)
- Posicao: 55px acima do high (compra) ou abaixo do low (venda)
- Fonte: Consolas 8 bold

## Dados armazenados

A tupla no analyzer e: (cluster_idx, tipo, porcentagem)
- tipo: 'EC', 'AC', 'EV', 'AV'
- porcentagem: float com 1 decimal (ex: 35.2)
