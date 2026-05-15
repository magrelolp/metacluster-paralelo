# Agente: Niveis dos Clusters

> Arquivo: Oraculo.py → _draw() secao levels

## Definicao

Cada cluster tem N niveis de preco, espacados por price_step (0.150).
Cada nivel tem: ask (volume compra), bid (volume venda), nask, nbid.

## Cores

- AZUL (level_buy): ask > bid no nivel (compra dominou)
- ROSA (level_sell): bid > ask no nivel (venda dominou)
- As cores sao configuraveis no menu Configuracoes > aba CLUSTER

## Barras

- Barras crescem da esquerda pra direita, proporcionais ao volume
- Largura maxima = largura do cluster (bw)
- Barras ficam DENTRO do contorno do cluster

## Numeros

Dois modos de exibicao (configuravel):
1. BID+ASK: volume total centralizado no nivel
2. BID,ASK: BID rosa a esquerda, ASK azul a direita

## Contorno do cluster

- Verde (border_buy) para compra, vermelho (border_sell) para venda
- Desenhado POR CIMA dos niveis (sobresai a POC)
- Fundo sutil: verde escuro (bg_buy) ou rosa escuro (bg_sell)

## Pavios

- Linhas finas do body (open-close) ate high/low
- Cor: wick_buy (compra) ou wick_sell (venda)
