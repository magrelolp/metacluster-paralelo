# Retração Um Cluster — Novas Proteções (Overshoot + Trend Filter)

## Pergunta

> Me explique de forma mais simples como funcionam as novas features e
> por que são importantes e se realmente vão tornar as entradas mais
> seguras. E quando coloco a média de 10 clusters pro corpo, isso deixa
> a entrada mais lenta?

## As 2 novas proteções (explicação simples)

### 1. Overshoot Guard (`OvShoot<`)

**O problema que resolve**: entre um tick e outro (100ms), o preço pode
dar um salto grande. Se esse salto passar MUITO da zona de retrace, a
ordem abre tarde demais — o momento já estourou a zona e vai continuar.

**Como funciona**:

> "Se o forming passou da zona estimada por mais de X% do corpo de
> referência, **NÃO abre a ordem**."

**Analogia**: é como tentar pegar uma bola que está rolando morro
abaixo. Se você chega no ponto "onde ela devia parar" mas ela já passou
voando, não adianta mais pegar — ela está indo rápido demais.

### 2. Trend Filter (`Trend<`)

**O problema que resolve**: a estratégia é de **retrace** (preço bateu
na zona → espera voltar). Mas se o mercado está em **tendência forte**,
não tem retrace — tem continuação.

**Como funciona**:

> "Se o cluster ANTERIOR fechou na MESMA direção do forming com delta
> ≥ X% do criterion, **NÃO abre** — isso é tendência, não retrace."

**Analogia**: se 3 bolsas de Wall Street fecharam em alta forte seguida
e a 4ª também está subindo, isso é bull run, não exaustão. Apostar em
queda aqui é ir contra a maré.

## Vão tornar as entradas mais seguras?

**SIM, mas com trade-off**. Veja o que aconteceu nos 4 losses
históricos:

| Loss | Overshoot bloqueia? | Trend bloqueia? | Seria evitado? |
|------|---------------------|-----------------|----------------|
| 594  | Provável            | Não (C#0 oposta)| ✅             |
| 642  | Provável            | Não (C#0 oposta)| ✅             |
| 1751 | Não (entry na zona) | **SIM** (prev 107%) | ✅         |
| 1772 | Não (entry na zona) | **SIM** (prev 102%) | ✅         |

**Os 4 losses seriam evitados** com as 2 proteções combinadas.

**Custo**: algumas entradas WIN legítimas também podem ser bloqueadas.
Por exemplo:

- Se o cluster anterior foi MUITO forte e o forming também começa forte
  mas DE FATO reverte — o trend filter teria bloqueado uma entrada que
  daria WIN.
- Nada é grátis. Filtros mais rigorosos = menos trades = menos losses
  **e** menos wins.

Pra validar se vale a pena, use o **Morpheus (backtester)** com seus
dados históricos e compare:

- Configuração antiga (0 em ambos): X wins / Y losses
- Configuração nova (50/80): X' wins / Y' losses

Se a razão wins/losses melhorar (mesmo com menos trades totais), a
mudança vale.

## Media de 10 clusters deixa a entrada mais lenta?

**NÃO. Zero impacto em velocidade.** Explicação:

A média é calculada **em cima dos últimos 10 clusters já fechados** (que
estão em memória). É só somar 10 números e dividir por 10 — algoritmo
O(1), leva **microssegundos**.

O que a média de 10 MUDA é **qualidade do sinal**:

|                            | Media 3              | Media 5    | Media 10                     |
|----------------------------|----------------------|------------|------------------------------|
| Reatividade                | Alta (muda rápido)   | Média      | Baixa (suave)                |
| Sensibilidade a outliers   | Alta                 | Média      | Baixa (outliers diluídos)    |
| Bom pra                    | Mercado estável      | Balanceado | Mercado volátil, irregular   |

**Concreto**: se nos últimos 10 clusters, um deles foi 3x maior que os
outros (spike de notícia), com Media 3 essa distorção dominaria a
estimativa da zona. Com Media 10, o spike pesa só 10% — a zona fica
mais "razoável".

### Quando usar Media 10

- Volatilidade alta (notícias, abertura de sessão)
- Ativos voláteis (BTC, índices em rally)
- Quando você quer "zona de retrace mais estável"

### Quando usar Media 3-5

- Mercado lateral/calmo
- Quando quer reagir rápido a mudanças de regime
- Se clusters já são de tamanho similar

Em **não-retrace** (estratégias reativas), média grande pode fazer a
zona ficar "desatualizada" por 1-2 clusters. Mas pra retrace, que
depende de **regularidade**, média 10 geralmente é mais confiável.

## Recomendação para `RETRAÇÃO UM CLUSTER`

```
body_source:            Media 10    (mais estável)
delta_threshold_pct:    70          (reduzir de 80 - mais certeza)
overshoot_pct:          50          (novo)
trend_filter_pct:       80          (novo)
price_tolerance_steps:  0           (manter)
```

**Teste no Morpheus primeiro** com seus dados:

- Se 70/80 filtrar demais → sobe pra 75/90
- Se ainda tiver muito loss → desce pra 60/70

## Campos na UI (Linha 1 do forming condition)

```
Corpo:[Corpo ▼]  Ref:[Media 10 ▼]  Delta<:[70]%  Toler:[0]passos
OvShoot<:[50]% (0=off)  Trend<:[80]% (0=off)
```

## Resumo em 1 frase

- **Overshoot** = protege contra saltos de preço entre ticks que passam
  da zona antes do trigger.
- **Trend filter** = impede abrir retrace quando o mercado está em
  tendência forte na mesma direção.
- **Media 10** = estimativa de corpo mais estável, **sem custo de
  velocidade** (é aritmética simples).
