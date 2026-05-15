# Claude vs Resultados de Backtests

> Documento sobre como usar resultados de backtest para aprimorar
> entradas com losses, criando novas condicoes quando necessario.

## Pergunta original

> "Se eu te mandar o resultado dos backtests voce consegue aprimorar as
> entradas de loss, mesmo que tenhamos que criar novas condicoes para
> tornar mais preciso?"

## Resposta resumida

**Sim**, e essa e uma abordagem poderosa.

## O que preciso dos backtests

Para cada ordem (WIN e LOSS), idealmente:

1. **Dados basicos**: direcao, entry, TP, SL, resultado
2. **Cluster C0 + 4 anteriores**: delta, open/close/high/low, POC,
   volume, niveis preenchidos
3. **Contexto do forming (se retrace)**: delta parcial no momento do
   trigger, velocidade, spread
4. **Qual estrategia disparou**

O **LogViewer do Morpheus** ja exporta isso para CSV/JSON. Basta exportar
e me mandar.

## O que vou fazer com os dados

### Analise comparativa WIN vs LOSS

```
Pergunta 1: "O que os LOSSes tem em comum que os WINs nao tem?"
  - Delta% no C0 alto/baixo?
  - POC position diferente?
  - Direcao do cluster anterior?
  - Range expandindo/contraindo?
  - Spread no momento?

Pergunta 2: "Qual filtro extra eliminaria os LOSSes mas preservaria
             os WINs?"
```

## Tipos de aprimoramento que posso criar

### 1. Ajuste de parametros existentes

- Mudar `min_pct` de condicoes (ex: 30 -> 50)
- Mudar `overshoot_pct`, `trend_filter_pct`
- Ajustar TP/SL para melhorar ratio

Tudo isso **sem criar codigo novo**.

### 2. Novas condicoes baseadas em padrao observado

Se achar um padrao que separa bem WIN de LOSS e o sistema atual nao
captura, crio uma nova condicao.

Exemplos possiveis:

- **"Reversao Brusca Detectada"** - cluster anterior >95% criterion +
  forming direcao oposta
- **"Velocidade de Delta Alta"** - delta acumula mais rapido que X
  por tick
- **"Range Expandindo N Clusters"** - range crescendo 3+ clusters
  seguidos
- **"POC Anterior Distante"** - POC do C#1 > X% do range atual
- **"Volume Crescente Ininterrupto"** - volume subindo 4+ clusters

### 3. Filtros de contexto

Caracteristicas do mercado no momento:

- Spread anormal
- Hora especifica do dia
- Velocidade do mercado
- Dia da semana (news days vs calm)

## Metodo que uso

1. **Separar**: WINs vs LOSSes em dois grupos
2. **Estatistica descritiva**: media/mediana/desvio de cada feature
   em cada grupo
3. **Features discriminantes**: onde WIN e LOSS mais diferem
4. **Proposta de filtro**: "se condicao X acontece, 80% e LOSS ->
   bloquear"
5. **Simulacao no dataset**: aplicando o novo filtro, quantos WINs
   e LOSSes sao eliminados?
6. **Trade-off visivel**: "ganha 5% de win rate mas perde 20% das
   entradas"

## Limitacoes honestas

- Backtest nao e perfeito - mercado muda. Overfit existe.
- Preciso de **quantidade suficiente**: minimo 30-50 ordens
  (idealmente 100+) para estatistica ter significado
- Nem todo padrao encontrado e REAL - alguns sao ruido
- **Vou ser critico** com o que encontrar - so sugiro fix se evidencia
  for forte

## Formato ideal de envio

- **Opcao A (melhor)**: exportar `entry_log.jsonl` completo + filtrar
  por estrategia especifica
- **Opcao B**: rodar backtest no Morpheus, exportar o JSON/CSV com
  todas as ordens
- **Opcao C**: mandar prints dos casos LOSS + WIN com contexto (se
  forem poucos)

## Workflow sugerido

1. Voce roda backtests em cada estrategia (30+ dias)
2. Me manda os dados (prefiro JSON do Morpheus)
3. Analiso cluster por cluster, feature por feature
4. Te mostro **3-5 padroes** que diferenciam WIN de LOSS
5. Propomos juntos quais filtros implementar
6. Eu implemento (pode incluir novas condicoes se necessario)
7. Roda backtest de novo para validar ganho

## Como comecar

Manda os dados de **uma estrategia por vez** - comeca pela que tem
mais LOSSes para eu ter uma amostra melhor.

## Arquivos relevantes

- `entry_log.jsonl` - log de ordens (com features ja salvas)
- `Oraculo.py` - `_eval_condition` (onde adicionar novas condicoes)
- `_EXTRA_COND_TYPES` (no topo de Oraculo.py) - registry de tipos
- `_COND_DEMOS` - demos visuais (precisa criar 1 por nova condicao)

## Workflow de implementacao apos analise

Para cada nova condicao aprovada:

1. Adicionar nome em `_EXTRA_COND_TYPES`
2. Adicionar logica em `_eval_condition` no Oraculo.py
3. Replicar em `Morpheus.py` se for usada em backtest
4. Criar demo visual em `_COND_DEMOS`
5. Adicionar nome em `DEMO_CONDITIONS` (com prefixo apropriado se
   for de menu especifico)
6. Testar no Morpheus com a estrategia atualizada
7. Comparar antes/depois (WR, profit, drawdown)
