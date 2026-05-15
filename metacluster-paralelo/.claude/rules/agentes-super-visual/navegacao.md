# Agente: Navegacao do Grafico

> Arquivo: Oraculo.py

## Controles

### Mouse wheel
- Scroll horizontal: rola clusters pra esquerda/direita
- Marca _user_scrolled = True (desativa auto-scroll)

### Arrastar no grafico (pan)
- Horizontal: move clusters (sensibilidade configuravel _sens_h)
- Vertical: desloca preco (sensibilidade configuravel _sens_v)
- Bloqueado se ancora respectiva ativa

### Arrastar na barra de precos (direita)
- Zoom vertical: cima = clusters maiores, baixo = menores
- Cursor: seta vertical dupla
- Reseta _fixed_price_range

### Arrastar na barra de tempo (inferior)
- Zoom horizontal: esquerda = clusters maiores, direita = menores
- Recentra view ao fazer zoom
- Cursor: seta horizontal dupla

### Duplo clique
- Reseta pan, carrega zoom do preset salvo, volta ao auto-scroll

## Botoes

### >> (ancora horizontal)
- Verde quando ativo: segue forming automaticamente
- Bloqueia pan horizontal
- Posiciona forming com margem configuravel

### Setas vertical (ancora vertical)
- Verde quando ativo: trava pan vertical (mantem zoom)
- Reseta offset vertical

### Engrenagem
- Abre configuracoes (abas PADRAO e CLUSTER)

### TERMINAL
- Abre janela do terminal de log

## Price Range

- Calculado uma vez e travado (_fixed_price_range)
- So recalcula em: zoom vertical, duplo clique reset
- Evita clusters mudarem de tamanho ao pan horizontal
- Margem de 20% adicionada ao range
