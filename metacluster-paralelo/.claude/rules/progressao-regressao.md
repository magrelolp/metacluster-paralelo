# Agente: Progressao e Regressao

> Toda alteracao no codigo de progressao/regressao DEVE respeitar estas regras.
> Arquivo: cluster_strategy.py → ClusterAnalyzer._find_progression()
> Filtro aplicado em: Oraculo.py → _filter_ec_ev_to_progression()

## Prioridade sobre EC/EV/AC/AV

Progressoes e Regressoes tem PRIORIDADE sobre Excessos e Ausencias:
- EC + PC -> aparece apenas como PC (EC e removido de exc_aus)
- EV + PV -> aparece apenas como PV (EV e removido de exc_aus)
- AC + RC -> aparece apenas como RC (AC e removido de exc_aus)
- AV + RV -> aparece apenas como RV (AV e removido de exc_aus)

Isso ocorre porque um cluster que e o PICO/VALE de 3 clusters consecutivos
(com volume maior/menor que os dois vizinhos) ja carrega a informacao de
EC/EV/AC/AV implicitamente - a sigla PC/PV/RC/RV e mais informativa pois
descreve o contexto dos vizinhos (nao so o cluster anterior).

## Definicao

Analisa sequencias de 3 clusters CONSECUTIVOS da MESMA direcao (todos compra ou todos venda).
O cluster do MEIO e comparado em volume com o anterior e o posterior.

## Progressao de COMPRA (P.C)

Condicoes (TODAS obrigatorias):
1. Clusters i-1, i, i+1: todos delta > 0 (COMPRA)
2. Volume do cluster i (meio) > volume do cluster i-1 (anterior)
3. Volume do cluster i (meio) > volume do cluster i+1 (posterior)

Significado: compradores ganharam forca no meio da sequencia, climax de atividade

## Regressao de COMPRA (R.C)

Condicoes (TODAS obrigatorias):
1. Clusters i-1, i, i+1: todos delta > 0 (COMPRA)
2. Volume do cluster i (meio) < volume do cluster i-1 (anterior)
3. Volume do cluster i (meio) < volume do cluster i+1 (posterior)

Significado: compradores perderam forca momentaneamente no meio da sequencia

## Progressao de VENDA (P.V)

Condicoes (TODAS obrigatorias):
1. Clusters i-1, i, i+1: todos delta < 0 (VENDA)
2. Volume do cluster i (meio) > volume do cluster i-1 (anterior)
3. Volume do cluster i (meio) > volume do cluster i+1 (posterior)

Significado: vendedores ganharam forca no meio da sequencia, climax de atividade

## Regressao de VENDA (R.V)

Condicoes (TODAS obrigatorias):
1. Clusters i-1, i, i+1: todos delta < 0 (VENDA)
2. Volume do cluster i (meio) < volume do cluster i-1 (anterior)
3. Volume do cluster i (meio) < volume do cluster i+1 (posterior)

Significado: vendedores perderam forca momentaneamente no meio da sequencia

## Volume total

Volume total = ask_vol + bid_vol

## Marcacao visual

- P.C: texto "P.C" cor verde forte (#00ff88) no cluster do MEIO
- R.C: texto "R.C" cor verde escuro (#448866) no cluster do MEIO
- P.V: texto "P.V" cor vermelho forte (#ff4466) no cluster do MEIO
- R.V: texto "R.V" cor vermelho escuro (#884444) no cluster do MEIO
- Posicao: acima do high (compra) ou abaixo do low (venda)
- Controlado pelo checkbox "Prog/Reg" na barra de filtros
