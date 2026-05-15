# Agente: Configuracoes e Presets

> Arquivo: Oraculo.py -> _open_settings()

## Arquivo de persistencia

visual_settings.json: salva zoom, sensibilidade, margem, cores, modo exibicao,
presets de zoom, presets de cores, shortcuts, auto-ajuste, protecao.

## Aba PADRAO

Menu lateral com secoes:

### Zoom
- Horizontal (_zoom_x): afeta view_count (clusters visiveis)
- Vertical (_zoom_y): afeta price_range (tamanho dos clusters)
- Presets de zoom: salvar/carregar combinacoes nomeadas

### Margem
- _forming_margin: % da tela vazia a direita do forming (0-90)
- Controla posicao do forming quando ancora H ativa

### Sensibilidade
- _sens_h: sensibilidade horizontal do pan (default 0.04)
- _sens_v: sensibilidade vertical do pan (default 0.5)

### Tamanho Fontes
- Markers (EC, AV, etc): default 7
- Niveis (numeros dentro do cluster): default 8

### Cores Gerais (renomeado de "Cores da Tela")
Todas as cores num so lugar, com 3 secoes separadas:

**CORES DA TELA**: bg, grid, grid_text, time_bar_bg/text,
bar_delta_buy/sell, bar_vol_ask/bid, bar_delta_bg, bar_vol_bg,
bar_gap_bg, bar_text

**CORES DOS CLUSTERS**: level_buy/sell, poc_outline_buy/sell,
border_buy/sell, bg_buy/sell, wick_buy/sell, text_numbers/bid/ask,
delta_buy/sell

**CORES DOS MARKERS**: marker_ec/ac/ev/av, marker_extopo/exfundo,
marker_pc/rc/pv/rv

Cada cor com: preview colorido, campo hex, color picker (...),
slider de alpha (transparencia 0-100%).

**PRESETS DE CORES**: salva TODAS as cores + alphas num preset nomeado.
Lista mostra preview da cor de fundo, nome, n cores, botao X.

## Aba CLUSTER

### Modo de exibicao
- BID+ASK: volume total centralizado
- BID,ASK: BID esquerda, ASK direita

### Passo e Delta
- Passo do preco (price_step): espacamento dos niveis
- Delta criterio (CLUSTER_CRITERION): quando cluster fecha
- Botao Aplicar: recalcula todos os clusters

## Atalhos rapidos (toolbar central)

### Presets de zoom: Z1/Z2/Z3
- Clique esquerdo: aplica preset atribuido
- Clique direito: menu pra escolher qual preset
- Salvos em visual_settings.json > shortcuts.presets

### Modo de exibicao: B+A / B,A
- Alterna instantaneamente sem abrir configuracoes
- Modo atual destacado em azul

### Presets de cores: C1/C2/C3
- Clique esquerdo: aplica preset de cores atribuido
- Clique direito: menu pra escolher qual preset
- Salvos em visual_settings.json > shortcuts.colors

### Busca rapida
- Campo + botao IR
- Formatos: 42 (day_id), 14:30 (hora), 10/04 14:30 (dia+hora)

### Botao DEF (default step/delta)
- Clique esquerdo: restaura defaults e aplica
- Clique direito: define atuais como novo default

## Menu do Desenvolvedor

Acesso: clique na engrenagem 3x rapidamente (ou atalho secreto).

### Secoes:
1. POLL_SEC: intervalo do loop de ticks (default 0.250s)
2. DRAW DEBOUNCE: intervalo minimo entre redraws (default 50ms)
3. DIRECT DRAW: pula debounce (experimental)
4. POPUP REAL-TIME: atualiza popup do cluster ao vivo
5. AUTO-AJUSTE: alvo velocidade, thresholds, pos.reais interval

## Modo Ajuda (?)

- Botao amarelo "?" na barra inferior
- Ao clicar: cursor vira interrogacao
- Clique em qualquer controle: popup modal com explicacao
- Nao executa a acao do controle
- ESC ou clique no "?" de novo desativa
- Todos os controles tem tooltips detalhados via _add_tooltip

## Arquivos relacionados

- `Oraculo.py` -> _open_settings, _show_tab_padrao,
  _show_tab_cluster, _show_settings_screen_colors
- `Oraculo.py` -> _save_preset, _load_preset,
  _save_color_preset, _load_color_preset
- `Oraculo.py` -> _toggle_help_mode, _help_click
- `visual_settings.json` (persistencia)
