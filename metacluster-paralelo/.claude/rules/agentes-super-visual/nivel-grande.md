# Agente: Condicoes "Nivel Grande" (intra-cluster vs POC referencia)

> Arquivo: Oraculo.py -> _eval_condition (bloco Nivel Grande)
> UI: monkey-patch em _rebuild_conditions_ui injeta campos Min % e POC do C#
> Tipos definidos em _EXTRA_COND_TYPES (lista global no topo do arquivo)

## Visao geral

Conjunto de 12 tipos de condicao que analisam NIVEIS DENTRO DE UM CLUSTER
procurando "niveis grandes" (barrinhas horizontais grandes) em relacao a
POC de um cluster de referencia.

Diferente de EC/EV/PC/PV que olham o cluster inteiro, essas condicoes olham
nivel a nivel dentro do cluster, o que permite detectar agressoes pontuais
em precos especificos.

## Os 12 tipos

### Variante base (Nivel Grande ... POC)

- `Nivel Grande Abaixo POC`         - qualquer direcao, abaixo da POC ref
- `Nivel Grande Acima POC`          - qualquer direcao, acima da POC ref
- `Nivel Grande Compra Abaixo POC`  - ASK > BID no nivel, abaixo da POC ref
- `Nivel Grande Compra Acima POC`   - ASK > BID no nivel, acima da POC ref
- `Nivel Grande Venda Abaixo POC`   - BID > ASK no nivel, abaixo da POC ref
- `Nivel Grande Venda Acima POC`    - BID > ASK no nivel, acima da POC ref

### Variante "OU POC" (Nivel Grande ... OU POC)

- `Nivel Grande Abaixo OU POC`
- `Nivel Grande Acima OU POC`
- `Nivel Grande Compra Abaixo OU POC`
- `Nivel Grande Compra Acima OU POC`
- `Nivel Grande Venda Abaixo OU POC`
- `Nivel Grande Venda Acima OU POC`

## Parametros (na UI)

Cada condicao "Nivel Grande" mostra 3 campos na linha:

- **C#**: cluster A (onde procurar os niveis grandes)
- **Min %**: largura minima da barrinha (default 50 = 50% da largura do cluster)
- **POC do C#**: cluster B (da POC de referencia)

## Largura da barrinha

**Importante**: a "largura" no chart e proporcional ao volume do nivel em relacao
ao nivel MAIS CHEIO do cluster (nao ao total do cluster).

```python
max_vol = max((lv.ask + lv.bid) for lv in levels)  # nivel mais cheio
width_frac = (lv.ask + lv.bid) / max_vol            # 0.0 a 1.0
```

Como o nivel mais cheio ocupa 100% da largura visual do cluster:
- `Min % = 100` -> so o nivel mais cheio (a POC visual do cluster)
- `Min % = 50`  -> niveis com barrinha >= metade da largura
- `Min % = 25`  -> quase qualquer nivel razoavel
- `Min % = 0`   -> qualquer nivel

## Logica de avaliacao

Para a variante BASE (sem "OU POC"), a condicao retorna True se existir
PELO MENOS UM nivel no cluster A (`cluster_num`) que satisfaca:

1. `volume >= Min % do max_vol do cluster`
2. Direcao correta:
   - `Compra`: ASK > BID no nivel
   - `Venda`: BID > ASK no nivel
   - sem especificar: qualquer direcao
3. Posicao vs POC do cluster B (`poc_ref_cluster`):
   - `Abaixo`: price_do_nivel < POC_B
   - `Acima`: price_do_nivel > POC_B

Se nenhum nivel satisfizer todas as 3 regras, retorna False.

## Logica da variante "OU POC"

Dispara se QUALQUER um dos dois casos for verdadeiro:

**Caso 1**: igual a variante base (tem nivel grande no cluster A na posicao)

**Caso 2**: a PROPRIA POC do cluster A esta na posicao desejada vs POC do B:
```python
if above and own_poc > ref_poc:
    return True
if not above and own_poc < ref_poc:
    return True
```
**Sem exigir nivel grande** - apenas comparacao direta de POCs.

Ordem de checagem: caso 2 primeiro (mais barato, 1 comparacao), depois caso 1
(loop pelos niveis).

## Semantica

**Uso tipico**: detectar que o mercado deixou um "block" grande de agressao
num preco especifico, longe da POC anterior. Indica zona de interesse futura.

Exemplo:
- `Nivel Grande Venda Abaixo POC` @ C0, POC do C2
- Dispara se houver agressao vendedora forte em algum preco do C0 que esta
  abaixo da POC do cluster 2 atras
- Interpretacao: vendedores ativos numa regiao onde antes havia concentracao
  de volume (POC do C2) - possivel quebra de suporte

## Level data

Os niveis vem em `cl['level_data']` via `adapt_clusters()`. Cada nivel tem:
```python
{'price': float, 'ask': int, 'bid': int}
```

O `adapt_clusters()` foi modificado para incluir `level_data` no formato
usado pelo analyzer (antes nao incluia).

## Performance

- Complexidade: O(n_levels) por avaliacao (loop pelos niveis do cluster alvo)
- n_levels tipico: 10-30 por cluster
- Custo por chamada: < 0.1ms
- So roda quando uma estrategia com esse tipo de condicao e avaliada
- Zero overhead no draw ou no polling

## Arquivos relacionados

- `Oraculo.py` -> `_eval_condition` (bloco `if ctype.startswith('Nivel Grande')`)
- `Oraculo.py` -> `adapt_clusters` (inclui level_data)
- `Oraculo.py` -> `_patched_rebuild_conditions_ui` (injeta UI)
