# Agente: Imbalance (Ratio Profissional por Nivel)

> Status: IMPLEMENTADO.
> Este agente documenta a feature de imbalance diagonal que deve substituir
> ou complementar o ratio simples atual (min/max do cluster inteiro).

## Contexto

O "ratio" atual do Oraculo.py calcula um unico valor por cluster
(min(ask_total, bid_total) / max(ask_total, bid_total)) e mostra acima/abaixo
do cluster quando cai dentro de uma faixa configurada.

**Problema identificado**: nao bate com os valores do YuClusters profissional.
Testes empiricos com 4 clusters do YuClusters mostraram que o ratio exibido
(0.45, 0.70, 0.20, 0.13) NAO pode ser calculado a partir dos totais ASK/BID/Delta
do cluster. O valor depende de dados dos NIVEIS INTERNOS, nao dos totais.

## Interpretacao do YuClusters

Analise do print "Limite de Proporcao" com valores `< 0.70 < NONE < 27.00 <`:

- **NAO** e um valor min/max normalizado (nunca passaria de 1.0)
- **SIM** e um filtro de faixa aplicado a alguma metrica calculada por nivel
- Os valores 0.70 e 27.00 sugerem um **multiplicador** (razao entre dois valores),
  onde 0.70 = lado forte apenas 0.70x o fraco (desprezivel) e 27.00 = lado forte
  27x o fraco (absurdo / outlier)

## Implementacao profissional (padrao usado pelo PYCLUSTER)

Referencia: `PYCLUSTER/5.py` linhas 1780-1850

### Formula

Para cada nivel N do cluster (ordenados do high para o low):

```python
k = 3.0  # multiplicador minimo (threshold de destaque)

# BUY imbalance: ASK do nivel N em relacao ao BID do nivel abaixo
if ask[N] >= k * bid[N-1]:
    marcar_como_buy_imbalance(N)

# SELL imbalance: BID do nivel N em relacao ao ASK do nivel acima
if bid[N] >= k * ask[N+1]:
    marcar_como_sell_imbalance(N)
```

### Semantica

- **Buy imbalance num nivel P**: compradores agrediram comprando no ASK de P
  muito mais do que os vendedores ofereciam no BID do nivel abaixo (P-1).
  Indica **agressao compradora** naquele preco especifico.

- **Sell imbalance num nivel P**: vendedores agrediram vendendo no BID de P
  muito mais do que os compradores ofereciam no ASK do nivel acima (P+1).
  Indica **agressao vendedora** naquele preco especifico.

### Visualizacao

- **Circulo verde** ao redor do valor ASK do nivel onde ha buy imbalance
- **Circulo vermelho** ao redor do valor BID do nivel onde ha sell imbalance
- Multiplicador configuravel (padrao 3.0x, pode ser 2.0 a 10.0)
- Cor e raio do circulo configuraveis

### Configuracao sugerida (PYCLUSTER)

```python
show_imbalance = True
imbalance_multiplier = 3.0
imbalance_buy_color = (50, 205, 50)     # verde
imbalance_sell_color = (255, 69, 69)    # vermelho
imbalance_circle_radius_factor = 0.40
imbalance_circle_min_radius = 6.0
imbalance_circle_pen_width = 1
```

## Diferenca vs ratio atual

| Aspecto | Ratio atual (Oraculo) | Imbalance (PYCLUSTER / YuClusters) |
|---------|-------------------------------------|-----------------------------------|
| Granularidade | 1 valor por cluster | 1 marcador por nivel |
| Comparacao | ASK_total vs BID_total do mesmo cluster | ASK[N] vs BID[N-1] (diagonal) |
| Threshold | Faixa `0.70 a 27.00` (padrao errado) | Multiplicador `>= 3.0x` |
| Visualizacao | Numero acima/abaixo do cluster | Circulo colorido no nivel |
| Significado | Equilibrio geral do cluster | Agressao pontual num preco |

## Como implementar no Oraculo.py

Quando for implementado:

1. **No `_draw()`**, dentro do loop de desenho de niveis (`for lv in levels:`):
   - Pegar o nivel anterior (abaixo) e posterior (acima) da lista
   - Calcular `ask[N] / bid[N-1]` e `bid[N] / ask[N+1]`
   - Se >= `imbalance_multiplier`, desenhar circulo ao redor do texto do ASK/BID

2. **Novo checkbox**: "Imbalance" ou "Desequilibrio" na barra de analise

3. **Settings**: valor do multiplicador (padrao 3.0), cores dos circulos

4. **Performance**: custo por cluster visivel e O(n_levels), muito barato

## Diferenca com o ratio "do canto"

O ratio que aparece no canto do cluster no YuClusters (0.45, 0.70, etc) **pode ser**:

- **Max imbalance encontrado** nos niveis internos do cluster
- **Proporcao no nivel da POC** especificamente
- Algum outro agregado derivado dos niveis

Nao foi possivel determinar empiricamente sem os dados por nivel. Quando
implementarmos, testar hipoteses comparando com o YuClusters rodando lado a lado.

## Status no codigo atual

- `Oraculo.py` tem variaveis `_show_ratio`, `_ratio_min`, `_ratio_max`
  e desenha no `_draw()` um valor `min(ask, bid) / max(ask, bid)`
- **Essa implementacao esta incorreta** para o objetivo (imitar YuClusters)
- Quando for substituir, preservar o ratio antigo atras de uma flag ou
  remover completamente e usar so o imbalance por nivel
