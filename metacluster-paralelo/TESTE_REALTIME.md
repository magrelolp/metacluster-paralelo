# Teste em Tempo Real - Segunda 22h (2026-03-22)

## Objetivo
Comparar nosso EA (ClusterTerminal) com o indicador de referencia em tempo real,
processando os mesmos ticks ao vivo, para identificar a diferenca exata no calculo
de volume/deal que causa ~0.2% de divergencia nos volumes.

## Pre-requisitos
- Mercado XAUUSDm aberto (abre domingo ~22h horario do broker)
- MetaTrader 5 Exness rodando
- Indicador de referencia no grafico XAUUSDm H1
- EA ClusterTerminal compilado com ultima versao

## Configuracao do EA
| Parametro       | Valor     |
|-----------------|-----------|
| ClusterType     | DELTA     |
| Criterion       | 1500      |
| PriceStep       | 0.150     |
| FlagDay         | true      |
| FlagTimezone    | false     |
| HistoryDays     | 1         |
| PrintHistory    | true      |
| **DebugTicks**  | **200**   |
| **PrintLevels** | **true**  |

## Passo a passo

### 1. Preparar o ambiente
- Abrir grafico XAUUSDm H1
- Carregar o indicador de referencia com as mesmas configs:
  - Modelo: Delta, Criterio: 1500, Passo do preco: 150
  - Fonte: Ticks ponderados, Profundidade: 1, Filtro: Do inicio do dia
- Arrastar o EA ClusterTerminal no mesmo grafico (confirmar "Allow Algo Trading")
- Verificar na aba Experts que o EA iniciou corretamente

### 2. Esperar clusters se formarem (~5-10 min)
- Aguardar pelo menos 5-10 clusters fecharem no EA (ver aba Experts)
- O EA vai imprimir os primeiros 200 ticks no formato:
  ```
  [tick#1] time=22:00:01.234  bid=XXXX.XXX  nps=XXXX.XXX  vol=XX  BUY  prevBid=XXXX.XXX  clDelta=+XX  clCount=X
  ```

### 3. Capturar dados do EA
- Na aba Experts, copiar:
  - Os **ticks de debug** (linhas com [tick#...])
  - Os **clusters fechados** (linhas com Date=... Time=...)
- Salvar em um arquivo ou copiar para enviar

### 4. Capturar dados do indicador
- No indicador de referencia, anotar/capturar os mesmos clusters
  (mesmo periodo de tempo que os clusters do EA)
- Screenshots ou copiar os valores: Time, Open, Close, High, Low, ASK, BID, Delta, Count

### 5. Comparar

#### 5a. Comparar clusters
Alinhar clusters pelo Time e comparar:
| Campo | EA  | Indicador | Match? |
|-------|-----|-----------|--------|
| Time  |     |           |        |
| Open  |     |           |        |
| ASK   |     |           |        |
| BID   |     |           |        |
| Delta |     |           |        |
| Count |     |           |        |

#### 5b. Comparar volumes por nivel
Com PrintLevels=true, o EA imprime cada nivel:
```
  [4497.750] ASK=385  BID=130  Total=515  D=+255
  [4497.600] ASK=200  BID=447  Total=647  D=-247
```
Comparar com os numeros do indicador (screenshots por nivel).
Se um nivel especifico diverge, isso indica onde o volume extra surge.

#### 5c. Se clusters divergirem
Olhar os ticks de debug para o momento da divergencia:
- Qual tick causou o fechamento do cluster no EA?
- O indicador fechou no mesmo tick ou em outro?
- O volume calculado (vol=XX) esta correto?

## O que procurar
1. **Count identico mas volumes diferentes**: confirma formula de volume diferente
2. **Count diferente**: indica tick filtrado/processado diferentemente
3. **Primeiro cluster**: verificar se o EA e o indicador comecam no mesmo ponto
4. **Ticks de debug**: verificar se vol e deal fazem sentido para cada tick

## Hipoteses a testar
- [ ] O indicador calcula volume de forma diferente de `MathRound((bid - prevBid) / tickSize)`
- [ ] O indicador filtra/pula certos ticks que nos processamos (ou vice-versa)
- [ ] O indicador usa um prevPrice diferente (ex: NPS'd, ou ultimo close do cluster)
- [ ] Diferenca na fonte de dados (CopyTicks vs callback interno do indicador)

## Resultado esperado
Identificar a formula EXATA que o indicador usa para converter ticks CFD em
volume e deal, permitindo replicar 100% os valores.

## Notas
- Se o mercado estiver muito lento (poucos ticks), aumentar InpDebugTicks para 500
- Se quiser testar com criterio menor (clusters fecham mais rapido), mudar Criterion para 500
- Os dados de debug ficam na aba Experts do MT5 (nao no Journal)
