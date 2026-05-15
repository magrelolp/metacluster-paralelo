# Agente: Excesso de Compra (EC) e Ausencia de Compra (AC)

> Toda alteracao no codigo de excesso/ausencia de compra DEVE respeitar estas regras.
> Arquivo: cluster_strategy.py → ClusterAnalyzer._find_exc_aus()
> Filtro aplicado em: Oraculo.py → _filter_ec_ev_to_progression()

## Definicao

Compara volume entre dois clusters CONSECUTIVOS de COMPRA (ambos delta > 0).

## Excesso de Compra (EC)

Condicoes:
1. Cluster atual: delta > 0 (COMPRA)
2. Cluster anterior: delta > 0 (COMPRA)
3. Volume total do cluster atual > volume total do cluster anterior

Significado: compradores aumentaram forca em relacao ao cluster anterior

## Ausencia de Compra (AC)

Condicoes:
1. Cluster atual: delta > 0 (COMPRA)
2. Cluster anterior: delta > 0 (COMPRA)
3. Volume total do cluster atual < volume total do cluster anterior

Significado: compradores perderam forca em relacao ao cluster anterior

## Volume total

Volume total = ask_vol + bid_vol

## Visualizacao

- EC: texto amarelo (#ffcc00) acima do cluster
- AC: texto cinza (#666688) acima do cluster
- Posicao: 55px acima do high do cluster
- Controlado pelo checkbox "Exc/Aus Compra"

## NAO se aplica quando

- Cluster atual e de VENDA (delta < 0)
- Cluster anterior e de VENDA (delta < 0)
- Volumes sao iguais (sem marcacao)

## Promocao EC -> PC e AC -> RC (Oraculo.py)

Se o mesmo cluster tambem e identificado como Progressao/Regressao de Compra:
- EC + PC -> remove EC, fica so PC
- AC + RC -> remove AC, fica so RC

Condicoes para promocao EC -> PC:
1. Cluster e EC (ja satisfaz as regras de excesso)
2. Cluster e o MEIO de 3 compras consecutivas com volume MAIOR que vizinhos (PC)

Condicoes para promocao AC -> RC:
1. Cluster e AC (ja satisfaz as regras de ausencia)
2. Cluster e o MEIO de 3 compras consecutivas com volume MENOR que vizinhos (RC)

Implementado em _filter_ec_ev_to_progression() apos a construcao do analyzer.
Afeta:
- Visual: marker "EC"/"AC" nao aparece, so "PC"/"RC"
- Condicoes EC/AC em estrategias: nao batem mais nesses clusters
- Zona "Excesso de Compra" (order_conditions): nao considera esses clusters
- Condicoes PC/RC continuam funcionando normalmente
