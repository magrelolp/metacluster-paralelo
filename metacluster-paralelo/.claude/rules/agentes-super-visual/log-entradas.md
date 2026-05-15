# Agente: Log de Entradas (entry_log.jsonl)

> Arquivo: Oraculo.py -> metodos _log_append, _log_update_by_id,
> _make_log_entry, _open_log_viewer, _refresh_log_viewer,
> _on_log_row_click, _jump_to_log_entry, _add_replay_order,
> _check_load_log_for_current_view, _toggle_log_favorite, _toggle_fav_filter,
> _export_log_csv, _import_log_csv, _export_log_json, _import_log_json,
> _retrofit_log_day_ids

## Visao geral

Sistema de log persistente para todas as ordens abertas pelo simulador em
MODO AUTOMATICO (real-time). Permite revisar ordens passadas, ver detalhes
dos clusters envolvidos e reproduzir visualmente a entrada no chart.

## Arquivo

- Path: `entry_log.jsonl` na raiz do projeto
- Formato: JSON Lines (uma linha = um dict JSON)
- Append-only para abertura, com rewrite in-place quando uma ordem fecha
- Persiste entre sessoes do programa

## Estrutura de cada entrada

```json
{
  "id": "1738123456789_42",       // unique id (timestamp_clusterIdx)
  "ts": "2026-04-08 14:32:15",    // quando a ordem foi aberta
  "symbol": "XAUUSDm",
  "strategy": "EXCESSO QUE SAI NO TOPO",
  "direction": "SELL",
  "entry": 4741.350,
  "tp": 4740.150,
  "sl": 4745.150,
  "result": "OPEN" | "WIN" | "LOSS",
  "closed_at": "2026-04-08 14:35:42",  // null se ainda aberta
  "closed_price": 4740.150,             // null se ainda aberta
  "c0_time": "2026-04-08 14:32:15",     // datetime ISO do cluster C0 (para busca cross-day)
  "cluster_idx": 42,                     // indice no momento da abertura
  "clusters": [                          // snapshot dos clusters envolvidos
    {"cn": 0, "idx": 42, "time": "...", "open": ..., "close": ...,
     "high": ..., "low": ..., "ask": ..., "bid": ..., "delta": ...,
     "count": ..., "poc": ...},
    {"cn": 1, "idx": 41, ...},
    {"cn": 2, "idx": 40, ...}
  ],
  "price_step": 0.150,
  "delta_crit": 1500
}
```

`clusters[]` contem snapshot dos clusters referenciados pela estrategia
(via `cluster_num` nas conditions + `entry_cluster`). Cada cluster traz
OHLC + volume (ask/bid) + delta + count + POC.

## Restricao critica: SOMENTE ordens automaticas

Ordens abertas via clique no historico (modo Hist) NAO sao logadas. Apenas
o modo automatico em `_check_strategies_on_close()` chama `_log_append`.

Justificativa: o clique e teste exploratorio, pode disparar centenas de
ordens, e nao representa performance real da estrategia.

## Atualizacao in-place

Quando uma ordem virtual atinge TP ou SL em `_check_virtual_orders_hit()`,
o codigo procura o `log_id` da ordem e chama `_log_update_by_id()` que:
1. Le o arquivo inteiro
2. Acha a entrada com aquele id
3. Atualiza `result`, `closed_at`, `closed_price`
4. Reescreve o arquivo

Custo: ~5-20ms por update (raro - so quando uma ordem fecha).

## LogViewer (janela)

Aberta via botao **LOG** no top bar. Toplevel preto com Treeview customizado.

### UI

- Botoes: **Atualizar**, **Exportar CSV**, **Excluir selecionado**, **LIMPAR TUDO**
- Colunas: ID, Modo, Aberto em, Ativo, Estrategia, Dir, Entry, TP, SL, Resultado, Fechado em
- Coluna Modo: VIRTUAL ou REAL (distingue ordens simuladas de reais)
- Cores por resultado: cinza (OPEN), verde (WIN), vermelho (LOSS)
- Cores ordens reais: fundo vermelho escuro (#1a0a0a) para destacar
- Status na base: `Total | Wins | Losses | Open | WinRate %`
- Se houver ordens reais, adiciona: `|| REAL: N | W:X L:Y | WR: Z%`
- Suporta selecao multipla
- Mais recentes no topo

### ttk.Style customizado

`Log.Treeview` com `background='#000000'`, `fieldbackground='#000000'`,
`foreground='#cccccc'`. Header com fundo `#1a1a1a` e texto amarelo.

## Click-to-Jump (double-click numa linha)

Fluxo:

1. `_on_log_row_click()` pega o `id` da linha selecionada
2. `_jump_to_log_entry(entry)` extrai `c0_time` e converte para datetime UTC
3. `_find_cluster_by_time(c0_dt)` procura cluster com `t_open` matching
   (tolerancia de 1 segundo)
4. **Se encontrado** (cluster esta no historico carregado):
   - `_scroll_to_cluster(idx)` centraliza a view no cluster
   - `_add_replay_order(entry, idx)` adiciona ao `_replay_orders[]`
5. **Se NAO encontrado** (cluster e de outro dia):
   - Popup com 3 opcoes:
     - SIM: carrega APENAS aquele dia (`start = dia, end = dia + 1`)
     - NAO: carrega de aquele dia ate hoje (`start = dia, end = None`)
     - CANCELAR: aborta
   - Salva `self._pending_log_jump = entry`
   - Reinicia engine via `_start_engine()`
   - Quando o historico termina de carregar, o codigo verifica
     `_pending_log_jump` e executa o jump automaticamente

## Replay orders (visualizacao)

Lista separada `self._replay_orders` (NAO conta nos stats do simulador).
Desenhada em `_draw()` com cores DIFERENTES das sim orders normais:

- Linha de entrada: ciano `#00ddff` tracejada `(8, 4)`
- Marker da entrada: prefixo "R" antes de B/S
- Texto: "REPLAY: nome_estrategia"
- TP: verde-ciano `#44ffaa` tracejado
- SL: rosa `#ff66aa` tracejado
- Bolinha de WIN/LOSS com contorno ciano (em vez de branco)

Isso distingue visualmente uma replay (do log) de uma sim order ativa.

## Botoes do LogViewer

### LIMPAR TUDO
Remove o arquivo `entry_log.jsonl` do disco. Pede confirmacao.

### Excluir selecionado
Suporta selecao multipla (extended). Remove as linhas selecionadas via
filtro `r.get('id') not in ids_to_remove` e reescreve o arquivo.

### Exportar CSV
Diologo de salvar arquivo. Exporta as colunas planas (sem o snapshot dos
clusters - so os campos principais). Util para analise no Excel/Sheets.

### Atualizar
Re-le o arquivo do disco e refresca o Treeview. Util se o log for
modificado externamente ou se novas ordens foram abertas enquanto o
viewer estava aberto.

## Performance

- Append por ordem aberta: ~1ms (raro - so quando uma estrategia dispara)
- Update por ordem fechada: ~5-20ms (rewrite do arquivo, raro)
- LogViewer fechado: ZERO overhead
- LogViewer aberto: nada acontece automaticamente, so quando user clica
  Atualizar ou faz uma acao
- `_replay_orders[]` desenho: O(n_replays) em `_draw()`, geralmente 0-1
  itens, custo desprezivel

## Features expandidas

### day_id no log

Cada entrada tem um campo `day_id` (na raiz e em cada cluster do snapshot)
que corresponde ao ID sequencial do cluster no seu dia. Permite referencia
direta "esta ordem abriu no cluster 42 do dia X".

Retrofit automatico ao abrir o LogViewer: `_retrofit_log_day_ids()` tenta
preencher day_id para entradas antigas cujo cluster esteja carregado.
Limitacao: so funciona para clusters no range carregado atualmente.

Ver agente `day-id-e-contador.md` para detalhes.

### Favoritos (estrela)

Coluna `fav` com estrela `★` no Treeview. Entradas favoritadas recebem:
- Campo `starred: true` na entrada do log
- Texto em amarelo dourado `#ffd700`
- Fundo marrom escuro `#2a2400`
- Persistido no JSON automaticamente

**Como favoritar**:
1. **Double-click na coluna da estrela** (coluna `#2`) - toggla uma entrada
2. **Botao "★ Favoritar selecionado"** - toggla todas as selecionadas (bulk)

**Filtro "★ Favoritos"**: botao que quando ativo mostra so as entradas
favoritadas (via `self._log_show_fav_only`). Botao amarelo quando ativo.

### Auto-load ao abrir LogViewer

`_check_load_log_for_current_view()`: ao abrir o LogViewer, verifica se ha
entradas no log matching com clusters atualmente carregados (mesmo simbolo,
c0_time dentro do range `clusters[0].t_open` a `clusters[-1].t_open`).

Se houver matches, popup:
> "Encontradas N entradas do log para o periodo carregado (SYMBOL).
>  Deseja carregar todas no grafico?"

- **SIM**: limpa replays anteriores, adiciona todas via `_add_replay_order()`
- **NAO**: abre a janela normalmente sem carregar

Util para revisar varias ordens de uma vez sem precisar clicar em cada uma.

### Status do replay no chart

Quando uma ordem e reproduzida no chart, o texto acima da linha de entrada
mostra o resultado:
- `REPLAY [WIN]: nome_estrategia` em verde `#44ff44`
- `REPLAY [LOSS]: nome_estrategia` em vermelho `#ff4444`
- `REPLAY [OPEN]: nome_estrategia` em laranja `#ffaa00`

Alem da bolinha colorida no preco de fechamento, o texto de status
garante que o resultado e visivel mesmo em zoom pequeno.

### Linhas curtas no replay

Linhas do replay (entry/TP/SL) tem comprimento fixo de `max(bar_w*4, 30)`
pixels centralizado no cluster, ao inves de se estender ate a borda direita
como as sim orders. Evita poluicao visual quando ha muitas replays.

### Import/Export

**CSV** (formato plano para Excel):
- `_export_log_csv`: exporta campos planos (ts, symbol, strategy, direction,
  entry, tp, sl, result, etc + day_id). NAO inclui o snapshot de clusters.
- `_import_log_csv`: le CSV, gera IDs novos (`imp_<timestamp>_<i>`), aceita
  modo mesclar ou substituir.

**JSON** (formato completo para backup):
- `_export_log_json`: exporta lista inteira com snapshots dos clusters
  (pretty print com indent=2).
- `_import_log_json`: le lista, detecta duplicatas por id em modo mesclar,
  aceita mesclar/substituir/cancelar.

4 botoes na barra do LogViewer: Exportar CSV, Importar CSV, Exportar JSON,
Importar JSON.

## Limitacoes conhecidas

- Reescrever o arquivo inteiro a cada update e O(n_log_entries). Para
  centenas de entradas e instantaneo. Para milhares pode ficar lento.
  Solucao futura: usar SQLite ou append-only de events (open/close)
  com merge na leitura.
- Cross-day jump exige reload completo do historico (pode demorar para
  ativos pesados como BTCUSDm).
- O snapshot de clusters em cada entrada usa formato `_analysis_clusters`
  (ask_vol/bid_vol). Nao confundir com formato da engine (ask_total/bid_total).
- day_id retrofit so funciona para clusters carregados. Clusters de outros
  dias ficam com day_id ausente ate o usuario recarregar aqueles dias.
- CSV nao preserva snapshot de clusters nem favoritos (`starred`). Use JSON
  para backup completo.
