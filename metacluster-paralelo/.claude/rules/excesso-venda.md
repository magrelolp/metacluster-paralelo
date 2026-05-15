# Agente: Excesso de Venda (EV) e Ausencia de Venda (AV)

> Toda alteracao no codigo de excesso/ausencia de venda DEVE respeitar estas regras.
> Arquivo: cluster_strategy.py → ClusterAnalyzer._find_exc_aus()
> Filtro aplicado em: Oraculo.py → _filter_ec_ev_to_progression()

## Definicao

Compara volume entre dois clusters CONSECUTIVOS de VENDA (ambos delta < 0).

## Excesso de Venda (EV)

Condicoes:
1. Cluster atual: delta < 0 (VENDA)
2. Cluster anterior: delta < 0 (VENDA)
3. Volume total do cluster atual > volume total do cluster anterior

Significado: vendedores aumentaram forca em relacao ao cluster anterior

## Ausencia de Venda (AV)

Condicoes:
1. Cluster atual: delta < 0 (VENDA)
2. Cluster anterior: delta < 0 (VENDA)
3. Volume total do cluster atual < volume total do cluster anterior

Significado: vendedores perderam forca em relacao ao cluster anterior

## Volume total

Volume total = ask_vol + bid_vol

## Visualizacao

- EV: texto amarelo (#ffcc00) abaixo do cluster
- AV: texto cinza (#666688) abaixo do cluster
- Posicao: 55px abaixo do low do cluster
- Controlado pelo checkbox "Exc/Aus Venda"

## NAO se aplica quando

- Cluster atual e de COMPRA (delta > 0)
- Cluster anterior e de COMPRA (delta > 0)
- Volumes sao iguais (sem marcacao)

## Promocao EV -> PV e AV -> RV (Oraculo.py)

Se o mesmo cluster tambem e identificado como Progressao/Regressao de Venda:
- EV + PV -> remove EV, fica so PV
- AV + RV -> remove AV, fica so RV

Condicoes para promocao EV -> PV:
1. Cluster e EV (ja satisfaz as regras de excesso)
2. Cluster e o MEIO de 3 vendas consecutivas com volume MAIOR que vizinhos (PV)

Condicoes para promocao AV -> RV:
1. Cluster e AV (ja satisfaz as regras de ausencia)
2. Cluster e o MEIO de 3 vendas consecutivas com volume MENOR que vizinhos (RV)

Implementado em _filter_ec_ev_to_progression() apos a construcao do analyzer.
Afeta:
- Visual: marker "EV"/"AV" nao aparece, so "PV"/"RV"
- Condicoes EV/AV em estrategias: nao batem mais nesses clusters
- Zona "Excesso de Oferta" (order_conditions): nao considera esses clusters
- Condicoes PV/RV continuam funcionando normalmente
