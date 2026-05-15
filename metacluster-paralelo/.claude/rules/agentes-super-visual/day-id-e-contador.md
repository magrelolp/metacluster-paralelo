# Agente: Day ID e Contador de Clusters do Dia

> Arquivo: Oraculo.py
> Metodos: _rebuild_day_ids, _update_ui (label), _draw (ID + data)

## Visao geral

Sistema que atribui um **ID numerico sequencial por dia** a cada cluster
fechado. O ID reinicia em 0 a cada novo dia do historico. Usado para:

1. Identificar visualmente cada cluster no chart (embaixo das barras de volume)
2. Mostrar o total de clusters do dia no topo da tela
3. Referenciar clusters no log de ordens (campo `day_id`)
4. Marcar a data embaixo da hora na time bar

## Estrutura de dados

```python
self._cluster_day_ids = []  # lista paralela a self.clusters
self._day_id_last_count = -1  # ultimo n checado para cache
```

A lista tem **o mesmo tamanho** que `self.clusters`, onde cada elemento
e o ID do cluster correspondente no dia dele.

Exemplo:
```python
self.clusters = [cl_d1_0, cl_d1_1, cl_d1_2, cl_d2_0, cl_d2_1, cl_d2_2, cl_d2_3]
self._cluster_day_ids = [0, 1, 2, 0, 1, 2, 3]
```

## `_rebuild_day_ids` (incremental)

Funcao O(1) quando nada mudou, O(n_new) quando ha clusters novos:

```python
def _rebuild_day_ids(self):
    n = len(self.clusters)
    # Se diminuiu (reload/troca ativo), reinicia cache
    if len(self._cluster_day_ids) > n:
        self._cluster_day_ids = []
        self._day_id_last_count = -1
    # Ja atualizado? no-op
    if n == self._day_id_last_count and len(self._cluster_day_ids) == n:
        return
    # Reconstrucao incremental a partir de onde parou
    start_i = len(self._cluster_day_ids)
    prev_day = self.clusters[start_i - 1].t_open.date() if start_i > 0 else None
    last_id = self._cluster_day_ids[-1] if start_i > 0 else -1
    for i in range(start_i, n):
        cur_day = self.clusters[i].t_open.date()
        if cur_day != prev_day:
            last_id = 0
        else:
            last_id += 1
        self._cluster_day_ids.append(last_id)
        prev_day = cur_day
    self._day_id_last_count = n
```

## Quando e chamado

- Dentro de `_update_analysis()` (a cada novo cluster fechado)
- No inicio de `_draw()` (defensivo, garante cache antes de acessar)
- Reset automatico quando `len(clusters)` diminui (troca de ativo, reload
  de datas, change_symbol)

## Contador no topo da tela

Label `lbl_day_count` ao lado do spread:

```python
if self.clusters and self._cluster_day_ids:
    last_id = self._cluster_day_ids[-1]
    total_day = last_id + 1  # ID comeca em 0
    day_str = self.clusters[-1].t_open.strftime('%d/%m/%Y')
    self.lbl_day_count.config(
        text=f"Clusters hoje ({day_str}): {total_day}")
```

Mostra sempre o dia do **ULTIMO cluster fechado** (se tem multiplos dias
carregados, mostra o contador do dia mais recente).

## Visualizacao do ID no chart

Abaixo das barras de volume, centralizado no gap entre as barras e a time bar:

- Fonte: Consolas 7 bold
- Cor: branco (`#ffffff`)
- Y: `(vol_bar_bottom + time_bar_top) / 2` (centralizado no gap)

### Importante: ordem de desenho

Os IDs sao **acumulados em lista** `self._day_id_draws` durante o loop de
desenho das barras de volume, mas so sao **efetivamente desenhados** APOS
o retangulo de fundo do gap ser desenhado. Isso evita que o retangulo
cubra os numeros.

```python
# Durante loop das barras:
self._day_id_draws.append((dx, vol_bot, day_id))

# Depois de desenhar o retangulo de fundo do gap:
for (dx, _, did) in self._day_id_draws:
    c.create_text(dx, gap_mid_y, text=str(did), ...)
self._day_id_draws = []
```

## Data abaixo da hora na time bar

A time bar tem `time_bar_top = h - 40` (aumentada de 32 pra caber a data).
Na funcao de desenho:

```python
if i % step == 0 and t_str:
    # Hora (fonte 9 bold)
    c.create_text(x, time_bar_top + 11, text=t_str,
                 font=('Consolas', 9, 'bold'), fill=cc['time_bar_text'])
    # Data (fonte 8, menor)
    c.create_text(x, time_bar_top + 28, text=d_str,
                 font=('Consolas', 8), fill=cc['time_bar_text'])
```

Formato da data: `dd/mm/yyyy` (strftime `'%d/%m/%Y'`)

Aparece apenas nas posicoes onde ja aparece label de hora (a cada `step`
clusters, tipicamente a cada ~25 quando ha 500 visiveis).

## Uso no log de entradas

`_make_log_entry` inclui o `day_id` em duas camadas:

1. **Nivel raiz**: `day_id` do cluster C0 (onde a ordem abriu)
2. **Por cluster no snapshot**: cada cluster em `clusters[]` tem seu proprio `day_id`

Permite ao usuario ver no LogViewer "esta ordem abriu no cluster 42 do dia X".

### Retrofit

Para entradas antigas do log que foram criadas antes desta feature, existe
`_retrofit_log_day_ids()` que:
1. Carrega o log
2. Para cada entrada sem `day_id`, procura o cluster pelo `c0_time`
3. Se o cluster esta carregado, preenche o `day_id`
4. Salva se houve mudanca

Chamado automaticamente quando o LogViewer abre.

**Limitacao**: so preenche entradas cujo cluster esta ATUALMENTE carregado.
Para entradas de outros dias, usuario precisa carregar aqueles dias via
calendario (botao Datas) antes de reabrir o log.

## Coluna ID no LogViewer

O Treeview do log tem coluna `day_id` (width 50) entre o id interno (oculto)
e o timestamp. Mostra `-` quando nao ha day_id.

## Popup de info do cluster

A janelinha que abre clicando num cluster mostra campo `ID`:
- Para clusters fechados: numero do day_id
- Para forming: "forming"
- Cor amarela destacada (`#ffcc66`)

## Performance

- `_rebuild_day_ids`: O(1) no caso comum (cache), O(n_novos) em novos clusters
- Desenho no chart: O(n_visiveis) por frame, custo insignificante
- Data na time bar: O(n_visiveis) mas so a cada `step`, ~20 labels por frame
- Contador no topo: O(1) por `_update_ui`

## Arquivos relacionados

- `Oraculo.py` -> `_rebuild_day_ids`
- `Oraculo.py` -> `_update_analysis` (chama rebuild)
- `Oraculo.py` -> `_draw` (acumula draws, desenha apos fundo)
- `Oraculo.py` -> `_make_log_entry` (inclui day_id)
- `Oraculo.py` -> `_retrofit_log_day_ids` (fill retroativo)
