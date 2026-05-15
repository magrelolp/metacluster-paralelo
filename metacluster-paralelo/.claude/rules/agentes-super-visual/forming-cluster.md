# Agente: Forming Cluster

> Arquivo: Oraculo.py → _make_forming(), _update_ui()

## Definicao

O forming cluster e o cluster em formacao (ainda nao fechou).
Atualiza em tempo real a cada 250ms com dados da engine.

## Dados

Coletados de eng.current via _make_forming():
- delta, ask, bid, count, high, low, open, close
- poc (calculada de imax)
- level_data (todos os niveis com ask/bid)
- remainder (quanto falta para fechar)

## Visualizacao

- Cores mais vivas que clusters fechados
- Borda tracejada
- Wick mais grosso (2px)
- Label "FORMING" + remainder
- Niveis mostrados em tempo real (atualizando volumes)

## Posicao na tela

- Configuravel via Margem (% da tela vazia a direita)
- Botao ">>" ancora no forming
- Auto-scroll mantem forming visivel quando anchor H ativo
- Padding com clusters None (placeholders) a direita

## Terminal

- Dados do forming logados em tempo real (sobrescreve ultima linha)
- Quando fecha: aparece como cluster fechado no terminal
