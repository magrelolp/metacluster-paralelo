# Agente: Condicao Para Abrir Ordem BUY

> Toda alteracao nas condicoes de abertura de BUY DEVE respeitar estas regras.
> Arquivo: cluster_strategy.py → ORDER_OPEN_COND_BUY

## Regra geral

O Take Profit de uma ordem BUY NAO pode cair dentro da zona de perigo.
Zona = range [LOW, HIGH] dos clusters envolvidos (abertura, fechamento, maxima, minima).
TP acima da zona → OK. TP abaixo da zona → OK. TP dentro → BLOQUEAR.

## 1. Excesso que Sai no Topo

- Zona = OHLC de 2 clusters: cluster de compra (pico) + cluster de venda (reversao)
- LOW da zona = min(low do pico, low da reversao)
- HIGH da zona = max(high do pico, high da reversao)
- Se TP esta entre LOW e HIGH → ordem NAO abre

## 2. Excesso de Oferta

- Zona = OHLC do cluster com EV (excesso de venda)
- EV = dois clusters de venda consecutivos onde o atual tem volume MAIOR que o anterior
- Oferta = vendedores. Volume de venda aumentou mas preco nao sustentou
- LOW da zona = low do cluster EV
- HIGH da zona = high do cluster EV
- Se TP esta entre LOW e HIGH → ordem NAO abre

## 3. Proximo Topo

- Zona = OHLC do cluster que forma o proximo topo detectado (swing high)
- LOW da zona = low do cluster do topo
- HIGH da zona = high do cluster do topo
- Se TP esta entre LOW e HIGH → ordem NAO abre

## 4. Ultimo Topo

- Zona = OHLC do cluster do ultimo topo valido (nao rompido)
- LOW da zona = low do cluster do topo
- HIGH da zona = high do cluster do topo
- Se TP esta entre LOW e HIGH → ordem NAO abre

## Aplica-se quando

- Direcao: BUY
- TP tipo: Close do Cluster N, High do Cluster N, Low do Cluster N, Pips fixos
- NAO se aplica a TP tipo "Proximo Topo" ou "Ultimo Topo" (ja sao dinamicos)

## Validacao

```
para cada condicao de abertura BUY:
    zona_low = min(OHLC dos clusters da zona)
    zona_high = max(OHLC dos clusters da zona)
    se tp_preco >= zona_low E tp_preco <= zona_high:
        BLOQUEAR ORDEM
```
