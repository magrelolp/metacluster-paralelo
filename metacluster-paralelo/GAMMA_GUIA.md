# GAMMA GUIA - Biblioteca das Linhas Gamma

> Referencia tecnica das linhas Gamma exibidas no Oraculo e Morpheus.
> Fonte do feed: `faculdadetrader.com.br/gamma/niveisXAU.txt` (ouro)
> e `niveisNASDAQ.txt` (NASDAQ).
> Metodologia compativel com SpotGamma / MenthorQ (frameworks de
> referencia da industria).

---

## CONTEXTO: O que e Gamma Exposure (GEX)

GEX e a posicao agregada de **gamma** dos *market makers* (dealers de
opcoes) somada por strike e vencimento. Mede quanto de underlying eles
precisam comprar/vender a cada movimento de 1% no preco para ficarem
**delta-neutros** (sem direcional).

**Gamma** e a segunda derivada do preco da opcao em relacao ao preco
do ativo - ou seja, mede quao rapido o **delta** (sensibilidade
direcional) muda quando o ativo se move.

### Os dois regimes (a coisa mais importante)

| Sinal de GEX | Posicao do dealer | Comportamento que cria |
|---|---|---|
| **Positivo** | Long gamma | **Vende na alta, compra na baixa** -> volatilidade comprimida, mean-reversion, "pinning" |
| **Negativo** | Short gamma | **Compra na alta, vende na baixa** -> volatilidade amplificada, momentum, breakouts |

Saber em qual regime o mercado esta e a chave para escolher estrategia
(reversao a media vs momentum/breakout).

---

## ATIVOS BASE: GC vs GLD (XAUUSD)

O feed do ouro (`niveisXAU.txt`) traz dois conjuntos de niveis - um
calculado sobre **GC** e outro sobre **GLD**. Cada um vem com sufixo
no nome (ex: "Call Wall GC", "Call Wall GLD").

### GC - Gold Futures (CME COMEX)
- Mercado **institucional** (produtores, hedgers macro)
- Volume: ~250 mil contratos/dia (~25 milhoes de oz)
- Niveis derivados de GC definem **zonas estruturais** que valem por
  multiplas sessoes/semanas
- Reflete posicionamento institucional e demanda macro de hedging

### GLD - SPDR Gold Shares ETF
- Mercado **mais varejo + institucional**
- Volume: ~7 milhoes de acoes/dia (~0.7 milhao de oz)
- Niveis de GLD sao mais sensiveis a **acao intraday** e zonas de
  reacao curta
- Mais influente para movimentos do dia e scalp

### Como usar os dois juntos
Quando niveis de GC e GLD **se alinham** em precos proximos, a regiao
exerce **influencia fora da curva** sobre o ouro. O trader usa GC para
estrutura macro e GLD para timing intraday. Alinhamento = confianca
maior no nivel.

No feed da faculdadetrader, niveis proximos sao mesclados
automaticamente em uma so linha (ex: "Call Wall GC & Key Level GC")
quando estao a menos de 1 ponto de distancia.

---

## AS 11 CATEGORIAS DE LINHAS

Cada linha vem com cor padrao no codigo
([delta_ideal.py:28-39](delta_ideal.py#L28)). Resumo:

| Tipo | Cor | Significado funcional |
|---|---|---|
| Call Wall | Vermelho | Resistencia |
| Put Wall | Verde | Suporte |
| Gamma Flip | Marrom | Mudanca de regime |
| HVL | Branco | Mudanca de regime (variante) |
| Key Level | Branco | Nivel estrutural |
| Gamma 1-4 (GEX numerados) | Azul DodgerBlue | Pivots intraday |
| Max Gamma | Laranja | Iman de preco (peak GEX) |
| Min Gamma | Laranja | Zona de instabilidade |
| Max/Min Implied Move | Laranja | Range esperado do dia |
| 0DTE (sufixo) | Cor base | Versao "vence hoje" do nivel |

---

### 1. Call Wall

**Definicao**: Strike com a maior concentracao de gamma de calls (maior
GEX positivo concentrado em calls vendidas pelos dealers).

**Mecanica**: Quando o preco sobe rumo ao Call Wall, as calls vendidas
ficam mais "in-the-money", crescendo seu delta. Pra manter neutralidade,
dealers **vendem o underlying em quantidades crescentes** -> pressao
vendedora que freia a alta.

**Como usar**:
- **Resistencia estrutural**: rallies tendem a desacelerar/parar perto
- **Fade na aproximacao**: short na borda, com stop alem
- **Target de puts/short**
- **Romper = aceleracao**: se o nivel quebra, o "freio" some e o preco
  costuma acelerar ate a proxima resistencia

**Cor no Oraculo**: Vermelho (`#FF0000`)

---

### 2. Put Wall

**Definicao**: Strike com a maior concentracao de gamma de puts (maior
gamma proveniente de puts compradas por institucionais e vendidas por
dealers).

**Mecanica**: Quando o preco cai rumo ao Put Wall, dealers **compram o
underlying** pra hedgear suas puts vendidas que estao ficando mais
in-the-money -> pressao compradora natural.

**Como usar**:
- **Suporte estrutural**: quedas desaceleram, geram bounces
- **Long em dips na regiao**
- **Target de calls/long**
- **CUIDADO com a quebra**: ao romper pra baixo, o preco entra em zona
  de gamma negativa onde o hedging passa a **amplificar** a queda
  (assimetrico em relacao ao Call Wall)

**Cor no Oraculo**: Verde (`#008000`)

---

### 3. 0DTE (Zero Days To Expiration)

**Definicao**: Opcoes que **expiram no fechamento da sessao atual**.
Tem o **gamma mais alto** de qualquer opcao - decai a zero em horas
ao inves de dias. No SPX, ja representam ~40-50% do volume diario.

**Por que sao mais potentes**: mesmo com open interest menor, o gamma
elevadissimo amplifica o efeito do hedging. Pequenos movimentos no
underlying geram mudancas desproporcionais no delta dos dealers.

**Variantes no feed**:
- **Call Wall 0DTE GC/GLD** - Call Wall calculado so sobre opcoes de
  vencimento hoje. Resistencia mais aguda do dia.
- **Put Wall 0DTE GC/GLD** - mesmo conceito, suporte agudo do dia.
- **Key Level 0DTE GC/GLD** - nivel estrutural especifico do dia.

**Como usar**:
- Sao referencia **critica para day trading**
- Podem dominar a acao intraday mesmo quando seu OI e modesto
- Atuam como mais "magnetic" que os walls multi-dia
- Ao final do dia, perdem relevancia (gamma vai a zero)

---

### 4. Gamma Flip

**Definicao**: Preco onde o gamma agregado dos dealers cruza zero -
transicao entre regime positivo e negativo.

**Mudanca de comportamento**:
- **Acima do Flip**: dealers long gamma -> volatilidade comprimida,
  ambiente mean-reverting, "pinning" perto de strikes grandes
- **Abaixo do Flip**: dealers short gamma -> volatilidade amplificada,
  ambiente de momentum, breakouts violentos

**Magnitude**: cruzamento abaixo do flip costuma desencadear **expansao
de volatilidade de 2-4x o range intraday normal**.

**Como usar**:
- **O nivel mais importante do grafico** segundo a maioria dos
  praticantes de gamma trading
- **Acima**: vender topos, comprar fundos (mean-reversion)
- **Abaixo**: seguir momentum, breakouts validos, evitar fade
- Se o preco esta cruzando o Flip, **reduzir size** ate confirmar lado

**Cor no Oraculo**: Marrom (`#800000`)

---

### 5. HVL (High Volatility Level)

**Definicao**: Zona de transicao de regime gamma - derivada do **ponto
de inflexao na inclinacao da curva de exposicao**.

**Relacao com Gamma Flip**: ha desacordo entre fontes.
- **MenthorQ** trata HVL como sinonimo do Flip
- **SpotGamma** distingue: HVL = ponto matematico da curva de slope;
  Flip = cruzamento exato do GEX cumulativo por zero

Na pratica operacional, **ambos servem como divisor de regime**.

**Como usar**:
- **Acima do HVL**: regime positivo, dealers amortecem -> mean-reversion
- **Abaixo do HVL**: regime negativo, dealers amplificam -> momentum
- **Define qual estrategia usar**: fade extremos acima, momentum abaixo
- Tipicamente posicionado entre Call Wall e Put Wall

**Cor no Oraculo**: Branco (`#FFFFFF`)

---

### 6. Key Level

**Definicao**: Termo guarda-chuva para **pontos primarios de
concentracao de gamma exposure** que historicamente atuam como
suporte/resistencia. Engloba Call Wall, Put Wall, HVL e niveis GEX
relevantes.

**Como usar**:
- **Pontos de referencia** para entradas, saidas, stops
- Identificam zonas onde o hedging dos dealers se concentra
- Util como **target ou ponto de invalidacao** quando outros niveis
  nao estao aparentes

**Cor no Oraculo**: Branco (`#FFFFFF`)

---

### 7. Max Gamma

**Definicao**: Strike com a **maxima exposicao positiva de gamma**
(Peak GEX Strike). Onde a gamma dos dealers e mais positiva.

**Comportamento**: **iman de preco**. Em regime positivo (acima do
Flip), o preco tende a gravitar e ficar "preso" ao redor desse strike,
especialmente em sessoes calmas e perto da expiracao (efeito de
**pinning**).

**Como usar**:
- **Target de mean-reversion**: se o preco esta longe, tende a voltar
- **Zona de operacao lateral**: scalp em torno em sessoes calmas
- **Nao operar breakout** contra Max Gamma sem confirmacao forte

**Cor no Oraculo**: Laranja (`#FFA500`)

---

### 8. Min Gamma

**Definicao**: Strike com a **maxima exposicao negativa de gamma**.
Contraparte do Max Gamma - onde dealers tem maior concentracao
short gamma.

**Comportamento**: **zona de instabilidade e expansao de volatilidade**.
Quando o preco entra ao redor desse strike, o hedging amplifica os
movimentos -> reacoes rapidas, breakouts violentos.

**Como usar**:
- **Esperar volatilidade** ao se aproximar
- **Reduzir size**, alargar stops
- Pode ser ponto de breakout potente em qualquer direcao
- **Nao operar reversao a media** contra Min Gamma - movimentos
  costumam continuar

**Cor no Oraculo**: Laranja (`#FFA500`)

---

### 9. Max Implied Move / Min Implied Move

**Definicao**: Limite superior/inferior do range de movimento esperado
pelas opcoes para o dia (1 dia). Calculado a partir do **straddle ATM**
(call ATM + put ATM):

```
Expected Move ≈ (Call ATM + Put ATM) × 0.85
```

(O 0.85 aproxima 1 desvio-padrao, ~68% de probabilidade.)

Ou pela formula classica:
```
Expected Move = Preco × IV × sqrt(Dias / 365)
```

**Max Implied Move** = preco_atual + expected_move (teto esperado)
**Min Implied Move** = preco_atual - expected_move (piso esperado)

**Como usar**:
- **Sizing baseado em volatilidade**: ajusta posicao conforme range
- **Targets de profit** dentro do range
- **Stops alem** dos limites (movimento alem e estatisticamente raro)
- **Contexto de anomalia**: movimento que ultrapassa = sinal de regime
  novo (noticia, mudanca estrutural)
- **Particularmente util em dias de earnings/eventos**

**Cor no Oraculo**: Laranja (`#FFA500`)

---

### 10. Gamma 1, 2, 3, 4 (GEX Levels Numerados)

**Definicao**: Sistema da MenthorQ que **ranqueia secundariamente os
strikes** com maior Net GEX dentro do range do Expected Move do dia.
Sao numerados de 1 (mais relevante) ate 10.

- **Gamma 1**: strike com maior concentracao de Net GEX no range do dia
- **Gamma 2**: segunda maior
- **Gamma 3**: terceira
- **Gamma 4**: quarta

(O feed da faculdadetrader expoe so os 4 mais relevantes.)

**Comportamento**: **secundarios** em relacao a Call Wall, Put Wall e
HVL, mas funcionam como:
- **Pivots intraday**
- **Alvos de scalp**
- **Zonas de stop/exit**
- Podem causar **pausa momentanea**, reacao rapida ou pinning temporario

**Como usar**:
- **Day trade fino** entre walls
- **Scalpers** usam como ondas de movimento dentro da estrutura maior
- **Layered targets** (TP1=Gamma1, TP2=Gamma2, etc)

**Cor no Oraculo**: Azul DodgerBlue (`#1E90FF`)

---

### 11. Niveis Mesclados (& no nome)

Quando o feed encontra dois ou mais niveis a menos de **1 ponto de
distancia**, mescla em uma so linha com `&` no nome.

**Exemplos reais do dia 17/04/2026**:
- `Call Wall 0DTE GLD & Gamma 2 GLD` em 4899.47 - confluencia forte
- `Call Wall GC & Key Level GC` em 4978.22 - resistencia dupla
- `Min Implied Move GC & Min Implied Move GLD` em 4713.20 - piso de
  movimento esperado tanto em GC quanto GLD

**Significado pratico**: niveis mesclados sao **mais fortes** que
niveis isolados - multiplos motivos pra reagir naquele preco.

A logica de merge esta em
[delta_ideal.py:362-380](delta_ideal.py#L362).

---

## TABELA DE PRIORIDADE OPERACIONAL

Ordem de relevancia tipica (do mais importante pro menos):

1. **Gamma Flip** - define o regime (mais importante do dia)
2. **HVL** - reforca/define regime
3. **Call Wall + Put Wall** - resistencia/suporte estrutural
4. **0DTE walls** - dominam intraday no dia da expiracao
5. **Max Gamma** - iman se em regime positivo
6. **Min Gamma** - zona de volatilidade
7. **Max/Min Implied Move** - bordas do range esperado
8. **Key Levels** - referencias adicionais
9. **Gamma 1-4** - pivots finos para scalp

---

## FLUXO DE DECISAO RAPIDO

```
Onde o preco esta vs Gamma Flip?
├── ACIMA do Flip (regime positivo)
│   ├── Estrategia: MEAN-REVERSION (vender topos, comprar fundos)
│   ├── Aproxima Call Wall? -> SHORT (resistencia)
│   ├── Aproxima Put Wall? -> LONG (suporte)
│   ├── Em Max Gamma? -> scalp lateral
│   └── Range alvo: dentro de Min/Max Implied Move
│
└── ABAIXO do Flip (regime negativo)
    ├── Estrategia: MOMENTUM/BREAKOUT
    ├── Quebra Put Wall? -> SHORT continuacao (cuidado: pode cascatear)
    ├── Recupera acima do Flip? -> LONG forte
    ├── Em Min Gamma? -> espera volatilidade, nao opera reversao
    └── Stops largos, size menor
```

---

## INTEGRACAO NO PROJETO

### Como o sistema busca os niveis

1. **Tenta servidor remoto**:
   `delta_ideal.fetch_gamma_levels(symbol)` em
   [delta_ideal.py:487](delta_ideal.py#L487).

2. **Cache local**: salva em `gamma_cache/ATIVO_YYYY-MM-DD.json`
   apos download bem-sucedido.

3. **Fallback offline**: se servidor falhar, usa
   `delta_ideal.load_gamma_cache_nearest()` que pega o cache mais
   proximo da data.

### Como aparecem no Oraculo

- Linhas horizontais coloridas no grafico de clusters
- Label com nome do nivel a direita
- Cores conforme tabela acima
- Renderizado em `Oraculo.py:16799` (`_draw`)

### Como aparecem no Morpheus

- Mesmas linhas, mesma cor, mesmo desenho
- Renderizado em [Morpheus.py:4674](Morpheus.py#L4674)

### Modulo

Toda a logica de fetch/parse/cache/cor esta em
[delta_ideal.py](delta_ideal.py) (funcoes `fetch_gamma_levels`,
`parse_gamma_text`, `load_gamma_cache_nearest`,
`_get_gamma_color`).

---

## DESACORDOS E LIMITACOES

1. **HVL vs Gamma Flip**: definicoes ligeiramente divergentes entre
   SpotGamma e MenthorQ. Na pratica, ambos sinalizam regime.

2. **Multiplicador 0.85 do Implied Move**: alguns calculos usam IV ×
   sqrt(T) direto - valores proximos mas nao identicos.

3. **"Key Level"**: termo amplo, sem definicao rigida.

4. **Cache vs realtime**: o feed da faculdadetrader atualiza durante o
   dia (intra-day update). Se voce esta operando em tempo real e o
   servidor esta fora, o cache pode estar defasado em horas.

5. **Niveis de ouro nao aplicam direto a XAUUSDm Forex**: GC e GLD sao
   os subjacentes opcionais. XAUUSD Forex segue de perto, mas pode ter
   pequenos descolamentos (~$0.50). Usar como **referencia direcional**,
   nao como gatilho exato.

---

## FONTES

### Provedores de dados gamma (referencia)
- **SpotGamma**: [spotgamma.com](https://spotgamma.com/) - originador
  do conceito Call/Put Wall + suporte/glossario completo
- **MenthorQ**: [menthorq.com](https://menthorq.com/guide/) -
  framework Gamma 1-10, HVL, GEX numerados
- **GEXBoard**: [gexboard.com/guide](https://gexboard.com/guide/) -
  guia visual de GEX charts
- **Tier1 Alpha**, **Volland.ai**, **Cheddar Flow** - outros
  provedores reconhecidos

### Conceitos individuais
- [SpotGamma - GEX](https://spotgamma.com/gamma-exposure-gex/)
- [SpotGamma - Call Wall](https://support.spotgamma.com/hc/en-us/articles/15297391724179-Call-Wall)
- [SpotGamma - Put Wall](https://support.spotgamma.com/hc/en-us/articles/15297856056979-Put-Wall)
- [SpotGamma - Gamma Flip](https://support.spotgamma.com/hc/en-us/articles/15413261162387-Gamma-Flip)
- [SpotGamma - 0DTE Options](https://support.spotgamma.com/hc/en-us/articles/15298463039251-0DTE-Options-Explained-What-They-Are-and-How-to-Trade-Them)
- [MenthorQ - GEX Levels 1 to 10](https://menthorq.com/guide/gex-levels/)
- [MenthorQ - High Vol Level](https://menthorq.com/guide/high-vol-level/)
- [MenthorQ - Gold Futures and Gamma Levels](https://menthorq.com/guide/gold-futures-and-gamma-levels-explained/)
- [MenthorQ - 0DTE Gamma Levels](https://menthorq.com/guide/0dte-gamma-levels/)
- [Project Finance - Expected Move](https://www.projectfinance.com/expected-move/)

### Faculdade Trader (PT-BR)
- [YouTube - Gamma Levels: Aprenda a calcular](https://www.youtube.com/watch?v=Ee_UH28ElDc)
- Feed: `faculdadetrader.com.br/gamma/niveisXAU.txt` e `niveisNASDAQ.txt`

### Comparativo GC vs GLD
- [CME Group - Gold Futures vs ETFs](https://www.cmegroup.com/articles/whitepapers/gold-futures-vs-gold-etfs.html)
- [Barchart - GLD GEX](https://www.barchart.com/etfs-funds/quotes/GLD/gamma-exposure)
