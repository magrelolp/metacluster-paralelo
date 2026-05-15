# Agente: Condicao Para Abrir Ordem SELL

> Toda alteracao nas condicoes de abertura de SELL DEVE respeitar estas regras.
> Arquivo: cluster_strategy.py → ORDER_OPEN_COND_SELL

## Regra geral

O Take Profit de uma ordem SELL NAO pode cair dentro da zona de perigo.
Zona = range [LOW, HIGH] dos clusters envolvidos (abertura, fechamento, maxima, minima).
TP acima da zona → OK. TP abaixo da zona → OK. TP dentro → BLOQUEAR.

## 1. Excesso que Sai no Fundo

- Zona = OHLC de 2 clusters: cluster de venda (pico) + cluster de compra (reversao)
- LOW da zona = min(low do pico, low da reversao)
- HIGH da zona = max(high do pico, high da reversao)
- Se TP esta entre LOW e HIGH → ordem NAO abre

## 2. Excesso de Compra

- Zona = OHLC do cluster com EC (excesso de compra)
- EC = dois clusters de compra consecutivos onde o atual tem volume MAIOR que o anterior
- Demanda = compradores. Volume de compra aumentou mas preco nao sustentou
- LOW da zona = low do cluster EC
- HIGH da zona = high do cluster EC
- Se TP esta entre LOW e HIGH → ordem NAO abre

## 3. Proximo Fundo

- Zona = OHLC do cluster que forma o proximo fundo detectado (swing low)
- LOW da zona = low do cluster do fundo
- HIGH da zona = high do cluster do fundo
- Se TP esta entre LOW e HIGH → ordem NAO abre

## 4. Ultimo Fundo

- Zona = OHLC do cluster do ultimo fundo valido (nao rompido)
- LOW da zona = low do cluster do fundo
- HIGH da zona = high do cluster do fundo
- Se TP esta entre LOW e HIGH → ordem NAO abre

## Aplica-se quando

- Direcao: SELL
- TP tipo: Close do Cluster N, High do Cluster N, Low do Cluster N, Pips fixos
- NAO se aplica a TP tipo "Proximo Fundo" ou "Ultimo Fundo" (ja sao dinamicos)

## Validacao

```
para cada condicao de abertura SELL:
    zona_low = min(OHLC dos clusters da zona)
    zona_high = max(OHLC dos clusters da zona)
    se tp_preco >= zona_low E tp_preco <= zona_high:
        BLOQUEAR ORDEM
```
