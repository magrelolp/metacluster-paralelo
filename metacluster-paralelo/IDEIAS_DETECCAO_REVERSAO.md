# Ideias para Distinguir Retrace Real vs Reversão Brusca

Discussão sobre como melhorar os filtros do sistema para evitar losses
em casos de reversão brusca disfarçada de retrace. Motivo: a ordem 1051
(BUY apos cluster BUY forte, mas forming era reversao SELL real).

## Ideia do usuario: Blacklist de comportamentos

### Proposta original

> "Criar uma blacklist de comportamentos de cada entrada. Quando der um
> loss, o sistema salva as informacoes na blacklist. Quando um comportamento
> similar ocorrer no futuro com aquela estrategia especifica, ele nao abre
> a ordem mas marca a entrada com SL/TP normalmente mas com linhas da
> mesma cor roxa e avisa: COMPORTAMENTO LISTA NEGRA."

### Pontos fortes

- **Auto-aprendizado** do sistema com perdas reais
- **Visivel** - usuario ve o que seria bloqueado
- **Conservador** - erra pelo lado de nao abrir

### Riscos identificados

1. **Overfitting**: cada LOSS e unico. Blacklistar 1 cenario especifico
   pode bloquear 10 cenarios parecidos que seriam WINs.
2. **Cold start**: primeiros meses a blacklist e vazia - zero protecao.
3. **Desbalanceamento**: so salva LOSSES. Mas muitos WINs tem padroes
   IDENTICOS aos LOSSES. Sem ver os wins, bloqueia entradas legitimas.
4. **Regime muda**: blacklist de ha 2 meses pode nao servir hoje.
5. **Problema de "similaridade"**: o que conta como "comportamento
   similar"? Precisa de 15-20 features e ainda assim arbitrario.

### Versao v2 mais robusta (proposta de melhoria)

```
- Salva features de CADA ordem (WIN e LOSS), nao so loss
- Ao avaliar nova ordem, busca padroes similares (top 20 mais parecidos)
- Calcula % de LOSS entre os similares
- Se > 70%, bloqueia com cor roxa + aviso
- Se entre 40-70%, abre mas com lote REDUZIDO
- Se < 40%, abre normal
```

## Ideias alternativas (filtros deterministicos)

### 1. Filtro "reversao brusca" (pega o caso 1051)

```
Se:
  C#0 delta >= 95% do criterion (cluster forte)
  E forming direcao != C#0 direcao (reversao)
  E forming delta ja >= 30% criterion (movimento real)
Entao:
  BLOQUEIA (provavel reversao genuina, nao retrace)
```

Simples, rapido, 3 condicoes. Pegaria exatamente o 1051.

### 2. Velocidade do delta no forming

Mede delta por tick no forming:
- Delta 50% em 20 ticks = exaustao (lento, bom pra retrace)
- Delta 50% em 5 ticks = momentum (ruim pra retrace)

Threshold: `delta_pct / ticks` acima de X = bloqueia.

### 3. Posicao da POC no forming

- POC no meio do forming = preco consolidou -> BOM pra retrace
- POC no extremo (topo do BUY ou fundo do SELL) = preco nao consolidou,
  foi disparado -> RUIM pra retrace

### 4. Score de momentum multi-cluster

Soma deltas dos ultimos 3-5 clusters:
- Alta + mesma direcao do forming -> continuacao (trend filter atual pega)
- Alta + direcao OPOSTA ao forming -> REVERSAO BRUSCA iminente

### 5. Range expandindo

Compara range do forming vs media dos ultimos 10. Se forming com range
2x+ a media -> volatilidade aumentando -> evitar retrace bet.

### 6. Imbalance acelerando

ASK/BID ratio mudando rapidamente = um lado dominando. Retrace precisa
equilibrio.

### 7. Quebra de swing recente

Se o forming acabou de cruzar o ultimo swing low (SELL) ou swing high
(BUY) -> quebra estrutural -> continuacao mais provavel que retrace.

## Recomendacao: abordagem hibrida em 3 fases

### Fase 1 (agora) - Filtros deterministicos

Implementar as 3 ideias mais fortes:
- **Reversao brusca** (#1) - pega o 1051
- **Velocidade delta** (#2) - pega spikes
- **POC no extremo** (#3) - pega momentum

Todos sao simples, rapidos, deterministicos. Faceis de entender e
desligar se nao funcionar.

### Fase 2 (depois de 100+ ordens) - Registro detalhado

Comecar a salvar **features de TODAS as ordens** (WIN e LOSS):
- direcao
- C#0 direction/delta%
- forming delta% quando disparou
- velocidade
- POC position
- spread
- etc (15-20 features)

### Fase 3 (depois de 500+ ordens) - Classificador estatistico

Com dataset balanceado (wins + losses), implementar sistema tipo
"blacklist inteligente":
- Compara feature vector da ordem nova com TODAS as passadas
- Se 70%+ dos padroes similares foram LOSS -> bloqueia
- Se 50/50 ou inconclusivo -> deixa abrir (benefit of doubt)

Essa versao resolve os 3 problemas da blacklist pura:
- Ve wins tambem (nao so losses)
- Usa frequencia (precisa N matches, nao 1)
- Pondera (nao e absoluto)

## Performance

Todas as ideias (do usuario + alternativas) sao **zero impacto**:
- Filtros deterministicos: 3-5 comparacoes extras por avaliacao = microsegundos
- Blacklist: 20 features x 500 ordens = 10k comparacoes = ~0.5ms por ordem
- Avaliacao de ordem ocorre 1-5 vezes por dia -> totalmente imperceptivel

## Aplicacao futura

Quando for implementar, comecar por:
1. **Fase 1** - 3 filtros deterministicos com toggle on/off por estrategia
2. **Feature logging** em paralelo (Fase 2 comeca desde o primeiro dia)
3. **Fase 3 classificador** depois de acumular dataset suficiente

Arquivos relevantes:
- Oraculo.py -> `_eval_forming_condition` e `_check_strategies_on_close`
- entry_log.jsonl -> ja tem muita feature logada, ampliar se precisar
