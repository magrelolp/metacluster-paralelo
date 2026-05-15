# Agente: Correção de Atalhos de Teclado (Maio 2026)

> Documenta os bugs corrigidos nos atalhos de teclado e zoom.
> Arquivo: Engine_master.py

## Bug 1: Teclas 1, 3, 4, X Não Funcionavam

### Sintoma
- Pressionar teclas 1, 3, 4 não mudava o modo de exibição (Delta/BID+ASK/ASK/BID)
- Pressionar X não ativava/desativava o crosshair
- Ctrl + Wheel funcionava normalmente (zoom vertical)

### Causa Raiz
O código usava `bind_all()` em vez de `bind()` para registrar os atalhos:

```python
# ANTES (bugado):
self.root.bind_all('<Key-1>', lambda e: self._safe_mode_shortcut(e, 'Delta'))
self.root.bind_all('<x>', self._on_x_key)
```

Problemas com `bind_all()`:
1. Cria bindings para TODOS os widgets, com prioridade/comportamento diferente
2. A função `_safe_mode_shortcut` tinha checagem de foco que bloqueava incorretamente
3. Inconsistente com o projeto Ricardo (que funciona)

### Correção
Usar `bind()` direto no root, igual ao projeto Ricardo:

```python
# DEPOIS (correto):
self.root.bind('<Key-1>', lambda e: self._apply_shortcut_mode('Delta'))
self.root.bind('<Key-3>', lambda e: self._apply_shortcut_mode('BID+ASK'))
self.root.bind('<Key-4>', lambda e: self._apply_shortcut_mode('ASK/BID'))
self.root.bind('<x>', lambda e: self._toggle_crosshair())
self.root.bind('<X>', lambda e: self._toggle_crosshair())
```

### Localização
Arquivo: `Engine_master.py` linhas ~9176-9191

---

## Bug 2: Shift + Roda do Mouse Não Fazia Zoom Horizontal

### Sintoma
- Shift + roda do mouse não alterava o zoom horizontal (quantidade de clusters visíveis)
- Ctrl + roda do mouse funcionava (zoom vertical)

### Causa Raiz
A função `_on_shift_mousewheel()` atualizava apenas `_zoom_x`, mas NÃO atualizava `view_count`:

```python
# ANTES (bugado):
def _on_shift_mousewheel(self, event):
    # ...
    self._zoom_x = max(0.1, min(20.0, new_zoom))
    # FALTAVA: self.view_count = ...
    self._draw()
```

O problema é que `view_count` é a variável que realmente controla quantos clusters são desenhados na tela. Sem atualizá-la, mudar `_zoom_x` não tinha efeito visual.

### Correção
Adicionar atualização de `view_count` e recentralização (igual ao projeto Ricardo):

```python
# DEPOIS (correto):
def _on_shift_mousewheel(self, event):
    old_count = self.view_count
    # ...
    self._zoom_x = max(0.1, min(20.0, new_zoom))
    # Atualiza view_count baseado no novo zoom
    self.view_count = max(5, int(getattr(self, '_base_view_count', 60) / self._zoom_x))
    # Recentrar: manter o meio da view no mesmo lugar
    mid = self.view_start + old_count // 2
    self.view_start = max(0, mid - self.view_count // 2)
    self._user_scrolled = True
    # ...
    self._draw()
```

### Localização
Arquivo: `Engine_master.py` linhas ~23896-23913

---

## Referência: Projeto Ricardo

O projeto `DADOS CLUSTER TERMINAL - RICARDO` tem a implementação correta em `Oraculo.py`:

- Atalhos de teclado: linhas 4839-4841 (usam `bind`, não `bind_all`)
- Shift + MouseWheel: linhas 14869-14878 (atualiza `view_count`)

Sempre comparar com o projeto Ricardo quando algo não funcionar no ORACULO SETUP.

---

## Atalhos Funcionais (após correção)

| Tecla | Função |
|-------|--------|
| 1 | Modo Delta (`|ASK - BID|`) |
| 3 | Modo BID+ASK (volume total) |
| 4 | Modo ASK/BID (níveis divididos) |
| X | Toggle crosshair (mira) |
| Ctrl + Wheel | Zoom vertical (tamanho dos clusters) |
| Shift + Wheel | Zoom horizontal (quantidade de clusters) |
| Wheel | Scroll horizontal (navegar clusters) |

---

## Bug 3: Barra de Tempo com Data Desnecessária

### Sintoma
- A barra de tempo mostrava hora (HH:MM) e data (DD/MM/YYYY) em duas linhas
- A data ocupava espaço visual desnecessário
- A hora não mostrava os segundos

### Correção
- Removida a linha da data (`d_str`)
- Alterado formato da hora de `'%H:%M'` para `'%H:%M:%S'` (com segundos)
- Centralizado o texto da hora na barra de tempo

```python
# ANTES:
t_str = t_open.strftime('%H:%M')
d_str = t_open.strftime('%d/%m/%Y')
# ... desenhava t_str em time_bar_top + 11
# ... desenhava d_str em time_bar_top + 28

# DEPOIS:
t_str = t_open.strftime('%H:%M:%S')
# ... desenha t_str em time_bar_top + 18 (centralizado)
```

### Localização
Arquivo: `Engine_master.py` linhas ~32179-32191

---

## Bug 4: Números Sobrepostos em Zoom Comprimido

### Sintoma
- Ao comprimir muito o zoom horizontal, os números dos níveis, delta, volume e IDs ficavam sobrepostos
- Apresentação visual confusa e ilegível

### Correção
Adicionada verificação `bar_w > 15` para esconder números quando o zoom está muito comprimido:

```python
# Texto do delta (linha ~32102):
if bar_w > 15:
    dt = f"{dv/1000:+.1f}K" if abs(dv) >= 1000 else f"{dv:+d}"
    c.create_text(...)

# Texto do volume (linha ~32131):
if bar_w > 15:
    vt = f"{side_vol/1000:.1f}K" if side_vol >= 1000 else str(side_vol)
    c.create_text(...)

# IDs dos clusters (linha ~32152):
if hasattr(self, '_day_id_draws') and self._day_id_draws and bar_w > 15:
    # desenha IDs
```

**Nota:** Os números dos níveis já tinham verificação em:
```python
show_text = (bw * 2 > 20 and step_h > 8)  # linha ~30882
```

### Localização
Arquivo: `Engine_master.py` linhas ~32102, ~32131, ~32152

---

## Bug 5: Cores dos Níveis Não Respeitavam Modo de Plotagem

### Sintoma
- No modo Delta (tecla 1), os níveis usavam as cores de `level_buy`/`level_sell`
- Deveria usar as cores específicas de delta: `delta_buy`/`delta_sell`

### Correção
Adicionada lógica condicional para usar cores corretas por modo:

```python
# ANTES:
if ask_ratio > 0.5:
    fill_c = cc['level_buy']
else:
    fill_c = cc['level_sell']

# DEPOIS:
if mode == 'Delta':
    if ask_ratio > 0.5:
        fill_c = cc['delta_buy']
    else:
        fill_c = cc['delta_sell']
else:
    if ask_ratio > 0.5:
        fill_c = cc['level_buy']
    else:
        fill_c = cc['level_sell']
```

### Cores por Modo

| Modo | Cores dos Níveis |
|------|------------------|
| Delta (tecla 1) | `delta_buy` / `delta_sell` |
| BID+ASK (tecla 3) | `level_buy` / `level_sell` |
| ASK/BID (tecla 4) | `level_buy` (ASK top) / `level_sell` (BID bottom) |

### Localização
Arquivo: `Engine_master.py` linhas ~30796-30808

---

## Resumo das Cores Configuráveis

| Chave | Uso |
|-------|-----|
| `delta_buy` | Níveis no modo Delta (compra dominou) |
| `delta_sell` | Níveis no modo Delta (venda dominou) |
| `level_buy` | Níveis nos modos BID+ASK e ASK/BID (compra dominou) |
| `level_sell` | Níveis nos modos BID+ASK e ASK/BID (venda dominou) |
| `bar_delta_buy` | Barra de delta inferior (delta positivo) |
| `bar_delta_sell` | Barra de delta inferior (delta negativo) |
| `poc_outline_buy` | Contorno da POC (nível com ASK > BID) |
| `poc_outline_sell` | Contorno da POC (nível com BID > ASK) |

---

## Bug 6: Números do Rodapé Ficavam Espremidos ao Dar Zoom Out

### Sintoma
- Ao dar zoom out (comprimir), os números de delta, volume e IDs ficavam espremidos/sobrepostos
- Em vez de sumir gradualmente, ficavam ilegíveis e embolados

### Correção
Implementada lógica de **fonte dinâmica + desaparecimento inteligente**:

1. **Fonte escala com largura do bloco** (maior zoom = fonte maior)
2. **Calcula largura estimada do texto** usando `len(texto) * font_size * 0.65`
3. **Só desenha se o texto CABE no bloco** - senão, simplesmente não desenha

```python
# Exemplo para delta (linha ~32676):
# Escala de fonte baseada na largura da barra
if bar_w >= 40:
    fsize = 11
elif bar_w >= 30:
    fsize = 10
elif bar_w >= 22:
    fsize = 9
elif bar_w >= 16:
    fsize = 8
else:
    fsize = 7

# Largura disponível no bloco
bloco_w = bw_v * 2

# Estima largura do texto: ~0.65 * font_size por caractere (Consolas)
texto_w_est = len(dt) * fsize * 0.65

# Só desenha se o texto cabe no bloco
if texto_w_est <= bloco_w:
    c.create_text(x, (d_top + d_bot) / 2, text=dt, ...)
```

### Aplicado em
- **Barra de delta** (linha ~32676): delta do cluster
- **Barra de volume** (linha ~32718): volume ask/bid
- **IDs dos clusters** (linha ~32761): day_id abaixo das barras

### Localização
Arquivo: `Engine_master.py` linhas ~32676, ~32718, ~32761

---

## Bug 7: Sinal "+" Desnecessário em Delta Positivo

### Sintoma
- Valores de delta positivos apareciam como "+1.5K" ou "+999"
- O sinal "+" ocupava espaço e era redundante (negativo já tem "-")

### Correção
Removido o sinal "+" do formato, mantendo apenas "-" para negativos:

```python
# ANTES:
dt = f"{dv/1000:+.1f}K" if abs(dv) >= 1000 else f"{dv:+d}"
# Resultado: "+1.5K", "-1.5K", "+999", "-999"

# DEPOIS:
dt = f"{dv/1000:.1f}K" if dv > 0 else f"{dv/1000:.1f}K"
# Para < 1000:
dt = str(dv)
# Resultado: "1.5K", "-1.5K", "999", "-999"
```

### Localização
Arquivo: `Engine_master.py` linha ~32676

---

## Bug 8: Labels de Horário Ficavam Emboladas

### Sintoma
- Ao dar zoom out, as labels de horário (HH:MM:SS) encostavam umas nas outras
- Ficava ilegível antes de sumirem completamente

### Correção
Implementado **sistema anti-overlap** que rastreia a última posição X desenhada:

```python
# Calcula largura estimada do texto de hora (8 caracteres "HH:MM:SS")
time_txt_w = 8 * time_fsize * 0.65
min_spacing = time_txt_w + 10  # folga de 10px

last_drawn_x = -9999  # inicializa fora da tela

for i, cl in enumerate(visible):
    x = idx_to_x(i)
    t_str = cl.t_open.strftime('%H:%M:%S')

    # Só desenha se tem espaçamento suficiente do último
    if x - last_drawn_x >= min_spacing:
        c.create_text(x, time_bar_top + 18, text=t_str, ...)
        last_drawn_x = x  # atualiza posição
```

### Resultado
- Labels somem ANTES de sobrepor
- Mantém espaçamento mínimo legível
- Funciona em qualquer nível de zoom

### Localização
Arquivo: `Engine_master.py` linha ~32803

---

## Bug 9: Modo DELTA/VOL Faltando em Menus

### Sintoma
- O modo DELTA/VOL (tecla 2) não aparecia em alguns menus
- Janela de configurações só tinha 3 modos (Delta, BID+ASK, ASK/BID)
- Dropdown de modo também estava incompleto

### Correção
Adicionado modo DELTA/VOL em todos os locais:

1. **Janela de Configurações** (radio buttons, linha ~20426):
```python
for mode, desc in [("Delta", "|ASK-BID| por nivel (atalho 1)"),
                   ("DELTA/VOL", "gradiente delta + volume (atalho 2)"),
                   ("BID+ASK", "ASK+BID por nivel (atalho 3)"),
                   ("ASK/BID", "niveis divididos (atalho 4)")]:
```

2. **Dropdown de Modo** (`_show_mode_dropdown`, linha ~24924):
```python
for mode, label in [('Delta', 'Delta |ASK-BID| (tecla 1)'),
                    ('DELTA/VOL', 'DELTA/VOL gradiente+vol (tecla 2)'),
                    ('BID+ASK', 'BID+ASK volume total (tecla 3)'),
                    ('ASK/BID', 'ASK/BID niveis divididos (tecla 4)')]:
```

### Locais com os 4 Modos (verificados)
| Local | Status |
|-------|--------|
| Atalhos de teclado (1, 2, 3, 4) | ✅ OK |
| Botões na toolbar (B+A, DLT, D/V, AB) | ✅ OK |
| Dropdown de modo | ✅ Corrigido |
| Janela de configurações | ✅ Corrigido |

### Localização
Arquivo: `Engine_master.py` linhas ~20426, ~24924

---

## Tabela Completa de Modos de Exibição

| Tecla | Modo | Descrição | Número Exibido | POC |
|-------|------|-----------|----------------|-----|
| 1 | Delta | \|ASK-BID\| por nível | Delta absoluto | max \|ASK-BID\| (override) |
| 2 | DELTA/VOL | Gradiente delta + volume | % delta + volume | max ASK+BID (engine) |
| 3 | BID+ASK | Volume total por nível | ASK + BID | max ASK+BID (engine) |
| 4 | ASK/BID | Níveis divididos top/bottom | ASK + BID | max ASK+BID (engine) |

---

## Bug 10: Popup Abria ao Clicar no Cluster (Atrapalhava Navegação)

### Sintoma
- Ao clicar no cluster para navegar no gráfico, o popup de informações abria
- Isso atrapalhava a navegação ao analisar o gráfico
- O usuário queria clicar apenas para selecionar, não para abrir popup

### Correção
Separada a lógica de clique:
- **Clique no cluster**: apenas seleciona (contorno destacado), NÃO abre popup
- **Clique no ID numérico** (abaixo das barras de volume): abre popup

1. **Armazenar posições clicáveis dos IDs** (linha ~9279):
```python
self._day_id_click_positions = []  # posicoes clicaveis dos IDs
```

2. **Salvar posições durante o draw** (linha ~32764):
```python
# Ao desenhar cada ID, salva sua área clicável
for gi, (ddx, _, ddid) in enumerate(self._day_id_draws):
    if ddx == dx and ddid == did:
        global_idx = start + gi
        half_w = max(bar_w / 2, 10)
        half_h = 8
        self._day_id_click_positions.append(
            (global_idx, dx - half_w, dx + half_w,
             gap_mid_y - half_h, gap_mid_y + half_h))
```

3. **Verificar clique no ID primeiro** (linha ~23962):
```python
# Verificar se clicou no ID do cluster (abaixo das barras de volume)
if hasattr(self, '_day_id_click_positions'):
    for idx, x1, x2, y1, y2 in self._day_id_click_positions:
        if x1 <= event.x <= x2 and y1 <= event.y <= y2:
            self.selected_idx = idx
            self._show_cluster_popup(idx)  # SÓ AQUI abre popup
            self._draw()
            return

# Clique no cluster: apenas seleciona, NÃO abre popup
for idx, x1, x2, y1, y2 in self._bar_positions:
    if x1 <= event.x <= x2 and y1 <= event.y <= y2:
        self.selected_idx = idx
        self._draw()  # Só desenha contorno de seleção
        return
```

### Localização
Arquivo: `Engine_master.py` linhas ~9279, ~23962, ~32764

---

## Bug 11: Popup Não Podia Ser Movido e Abria no Local Errado

### Sintoma
- Janela de popup do cluster não podia ser movida/arrastada
- Popup abria na parte inferior da tela (perto do mouse)
- Deveria abrir sobre o gráfico, em posição visível

### Correção
1. **Permitir movimentar a janela** (linha ~24025):
```python
# ANTES:
pop.resizable(False, False)

# DEPOIS:
pop.resizable(True, True)  # permite redimensionar e mover
```

2. **Posicionar sobre o gráfico** (linhas ~24031-24039):
```python
# ANTES (relativo ao mouse):
popup_x = self.root.winfo_pointerx() - 10
popup_y = self.root.winfo_pointery() - 10

# DEPOIS (centro da janela principal):
root_x = self.root.winfo_rootx()
root_y = self.root.winfo_rooty()
root_w = self.root.winfo_width()
popup_x = root_x + root_w // 2 - 100
popup_y = root_y + 150
pop.geometry(f"220x320+{popup_x}+{popup_y}")
```

### Resultado
- Popup abre no centro superior do gráfico (150px abaixo do topo)
- Pode ser arrastado para qualquer posição
- Pode ser redimensionado se necessário

### Localização
Arquivo: `Engine_master.py` linhas ~24025, ~24031-24039

---

## TEMPORÁRIO: Bypass de Licença e Update (DEV MODE)

> **ATENÇÃO:** Este bypass é TEMPORÁRIO para desenvolvimento.
> Deve ser DESFEITO antes de qualquer release!

### O que foi comentado

**Arquivo:** `MetaCluster.py`

#### 1. STEP 1 - Update Check (linhas ~1606-1609)
```python
# COMENTADO:
# if cfg.get('check_updates_on_start', True):
#     _boot_log("STEP 1: checking updates")
#     _check_updates_blocking(cfg, version)

# ADICIONADO:
_boot_log("STEP 1: update check PULADO (dev mode)")
```

#### 2. STEP 3 - License Check (linhas ~1640-1700)
```python
# COMENTADO: todo o bloco de retry loop de licença

# ADICIONADO (DEV MODE bypass):
from license import LicenseStatus
class _DummyClient:
    hardware_hash = 'dev_hash_000'
    last_token = None
    def start_heartbeat(self, on_status_change=None): pass
    def stop_heartbeat(self): pass
    def get_username(self): return 'Developer'
    def get_license_type(self): return 'FULL'
    def get_license_expires_at(self): return 0
client = _DummyClient()
token = None
user_id = 'dev_user'
username = 'Developer'
license_type = 'FULL'
license_expires_at = 0
```

### Como DESFAZER (restaurar travas)

1. Abrir `MetaCluster.py`
2. Procurar por `# COMENTADO TEMPORARIAMENTE PARA DEV (Herbert)`
3. **STEP 1:** Descomentar as 3 linhas do update check e remover a linha de log "PULADO"
4. **STEP 3:** Descomentar todo o bloco de licença e REMOVER o bloco `# DEV MODE: bypass licenca` inteiro (incluindo a classe `_DummyClient`)

### Marcadores para busca rápida
- `# COMENTADO TEMPORARIAMENTE PARA DEV (Herbert)` - marca início de cada bloco comentado
- `# DEV MODE: bypass licenca` - marca o código de bypass que deve ser REMOVIDO

---

## Feature 12: Opção "None" para Cores (Esconder Elementos)

### Solicitação
- O usuário pediu a opção de esconder elementos (como números dos níveis) definindo a cor como "none"
- Diferente de alpha 0% que blenda com o background, cor "none" simplesmente não desenha o elemento

### Implementação

1. **Modificado `_get_color()`** (linha ~7089):
```python
def _get_color(self, key):
    """Retorna cor com alpha aplicado (blended com bg).

    Se a cor for 'none' (case insensitive), retorna None para indicar
    que o elemento nao deve ser desenhado.
    """
    color_val = self._colors.get(key, '#ffffff')
    # Suporte para cor 'none' - nao desenha o elemento
    if isinstance(color_val, str) and color_val.lower() == 'none':
        return None
    alpha = self._alphas.get(key, 100)
    if alpha >= 100:
        return color_val
    return self._blend_color(color_val, alpha)
```

2. **Modificado código de desenho dos números dos níveis** (linhas ~31438-31482):
- Adicionada verificação `if text_num_color is not None:` antes de cada `create_text`
- Se a cor for None, o elemento simplesmente não é desenhado

3. **Adicionado botão "✕" na UI de cores** (linha ~21082):
- Novo botão vermelho "✕" ao lado do botão "..." do color picker
- Ao clicar, define a cor como "none"
- Preview mostra "X" em vermelho com fundo cinza quando cor é "none"

### Como Usar
1. Abrir Configurações → CORES GERAIS
2. Localizar a cor que deseja esconder (ex: "Numeros dos niveis")
3. Clicar no botão "✕" ao lado do color picker
4. O preview vai mostrar "X" vermelho
5. Clicar "Aplicar"

### Cores que podem ser "none"
Qualquer cor pode ser definida como "none", mas faz mais sentido para:
- `text_numbers` - números dos níveis (ASK+BID, delta, etc)
- `text_bid` - texto BID
- `text_ask` - texto ASK
- Outras cores de texto

**NOTA:** Não definir `bg` (fundo) como "none" - isso não faz sentido e é ignorado.

### Localização
Arquivo: `Engine_master.py` linhas ~7089, ~21062-21096, ~31438-31482

---

## Feature 13: Otimização de Fluidez do Zoom

### Solicitação
- O gráfico apresentava pequenos lags ao dar zoom máximo quando tinha muitos clusters
- Com poucos clusters ficava bom, mas com muitos clusters ampliados o zoom ficava travado
- Similar à otimização feita no crosshair que ficou muito boa

### Problema
Os handlers de zoom (`_on_ctrl_mousewheel` e `_on_shift_mousewheel`) chamavam `_draw()` diretamente a cada evento do scroll do mouse. Em zoom rápido, isso causava múltiplos redesenhos completos do canvas.

### Solução Implementada

#### 1. Debounce Adaptativo para Zoom (linha ~30808)
Criado novo método `_schedule_zoom_draw()` com debounce adaptativo:

```python
def _schedule_zoom_draw(self):
    """Debounce adaptativo para zoom: mais fluido durante zoom rapido."""
    import time
    now = time.time()

    if not hasattr(self, '_zoom_last_time'):
        self._zoom_last_time = 0
        self._zoom_draw_pending = None
        self._zoom_consecutive_count = 0

    interval = now - self._zoom_last_time
    self._zoom_last_time = now

    # Conta eventos consecutivos (rápidos)
    if interval < 0.1:
        self._zoom_consecutive_count = min(self._zoom_consecutive_count + 1, 10)
    else:
        self._zoom_consecutive_count = max(0, self._zoom_consecutive_count - 2)

    # Debounce adaptativo baseado na velocidade
    if self._zoom_consecutive_count <= 2:
        zoom_debounce = 16   # ~60fps para zoom lento
    elif self._zoom_consecutive_count <= 5:
        zoom_debounce = 32   # ~30fps para zoom médio
    else:
        zoom_debounce = 50   # ~20fps para zoom muito rápido

    # Cancela pending anterior
    if self._zoom_draw_pending is not None:
        try:
            self.root.after_cancel(self._zoom_draw_pending)
        except Exception:
            pass

    self._zoom_draw_pending = self.root.after(zoom_debounce, self._do_zoom_draw)

def _do_zoom_draw(self):
    """Executa o draw após o debounce do zoom."""
    self._zoom_draw_pending = None
    self._draw()
```

#### 2. Handlers de Zoom Modificados (linhas ~24776 e ~24802)

```python
# ANTES (em _on_ctrl_mousewheel e _on_shift_mousewheel):
self._draw()

# DEPOIS:
self._schedule_zoom_draw()
```

#### 3. Culling de Níveis Fora da Área Visível (linha ~31967)

```python
# Limites visíveis para culling de níveis
y_visible_top = margin_top
y_visible_bot = h - margin_bot

for lv in levels:
    lv_y = price_to_y(lv['price'])
    lv_top = lv_y - step_h * 0.5
    lv_bot = lv_y + step_h * 0.5

    # Culling: pula níveis completamente fora da área visível
    if lv_bot < y_visible_top or lv_top > y_visible_bot:
        continue

    # ... resto do código de desenho do nível
```

### Como Funciona o Debounce Adaptativo

| Velocidade do Zoom | Eventos Consecutivos | Debounce | FPS Efetivo |
|--------------------|---------------------|----------|-------------|
| Lento/Ocasional | 0-2 | 16ms | ~60fps |
| Médio | 3-5 | 32ms | ~30fps |
| Muito Rápido | 6+ | 50ms | ~20fps |

O sistema detecta automaticamente a velocidade do scroll e ajusta o debounce:
- **Zoom lento**: resposta imediata (~60fps)
- **Zoom rápido**: reduz redesenhos para manter fluidez

### Benefícios

1. **Menos lags**: Eventos consecutivos de zoom não geram múltiplos draws
2. **Culling**: Níveis fora da tela não são desenhados (economia de CPU)
3. **Adaptativo**: Ajusta automaticamente baseado na velocidade do usuário
4. **Consistente**: Mesmo padrão usado na otimização bem-sucedida do crosshair

### Localização
Arquivo: `Engine_master.py`:
- `_schedule_zoom_draw()` e `_do_zoom_draw()`: linha ~30808
- `_on_ctrl_mousewheel`: linha ~24776
- `_on_shift_mousewheel`: linha ~24802
- Culling de níveis: linha ~31967

---

## Feature 14: Autocomplete de Símbolos no Input

### Solicitação
- O input de par de moeda deveria fazer pesquisa prévia conforme digita
- A cada caractere digitado, mostrar sugestões abaixo do campo
- Facilitar a escolha de símbolos sem precisar digitar o nome completo

### Implementação

#### 1. Cache de símbolos MT5 (`_fetch_mt5_symbols`)

Busca lista de símbolos disponíveis no MT5 com cache de 60 segundos:

```python
def _fetch_mt5_symbols(self, force_refresh=False):
    """Busca lista de símbolos disponíveis no MT5 (com cache 60s)."""
    now = time.time()
    if not force_refresh and hasattr(self, '_mt5_symbols_cache'):
        if now - self._mt5_symbols_cache_time < 60:
            return self._mt5_symbols_cache

    try:
        import MetaTrader5 as mt5
        symbols = mt5.symbols_get()
        if symbols:
            self._mt5_symbols_cache = [s.name for s in symbols]
        else:
            self._mt5_symbols_cache = []
    except Exception:
        self._mt5_symbols_cache = []

    self._mt5_symbols_cache_time = now
    return self._mt5_symbols_cache
```

#### 2. Callback de filtragem (`_on_symbol_keyrelease`)

Filtra símbolos conforme usuário digita, usando 2 critérios:
- Primeiro: símbolos que **começam** com o texto (prioridade)
- Depois: símbolos que **contêm** o texto em qualquer posição

```python
def _on_symbol_keyrelease(self, event):
    """Callback para KeyRelease - filtra e mostra sugestões."""
    # Ignora teclas de navegação
    if event.keysym in ('Up', 'Down', 'Left', 'Right', 'Return',
                        'Escape', 'Tab', 'Shift_L', 'Shift_R'):
        return

    typed = self._sym_var.get().strip().upper()
    if len(typed) < 1:
        self._hide_symbol_suggestions()
        return

    all_syms = self._fetch_mt5_symbols()
    if not all_syms:
        self._hide_symbol_suggestions()
        return

    # Primeiro: começam com o texto (prioridade)
    starts_with = [s for s in all_syms if s.upper().startswith(typed)]
    # Depois: contém o texto
    contains = [s for s in all_syms
                if typed in s.upper() and s not in starts_with]
    suggestions = starts_with[:10] + contains[:5]  # max 15

    if suggestions:
        self._show_symbol_suggestions(suggestions)
    else:
        self._hide_symbol_suggestions()
```

#### 3. Dropdown de sugestões (`_show_symbol_suggestions`)

Cria/atualiza Listbox popup abaixo do combobox:

```python
def _show_symbol_suggestions(self, suggestions):
    """Mostra dropdown com sugestões de símbolos."""
    if not hasattr(self, '_sym_suggest_popup') or self._sym_suggest_popup is None:
        self._sym_suggest_popup = tk.Toplevel(self.root)
        self._sym_suggest_popup.overrideredirect(True)
        self._sym_suggest_popup.attributes('-topmost', True)

        self._sym_suggest_lb = tk.Listbox(
            self._sym_suggest_popup,
            bg='#1a1a2e', fg='#cccccc',
            selectbackground='#3a3a5e', selectforeground='#ffffff',
            font=('Consolas', 10), height=min(10, len(suggestions)),
            activestyle='none', highlightthickness=0, bd=1,
            relief='solid')
        self._sym_suggest_lb.pack(fill='both', expand=True)

        # Bindings
        self._sym_suggest_lb.bind('<<ListboxSelect>>', self._select_symbol_suggestion)
        self._sym_suggest_lb.bind('<Double-1>', self._select_symbol_and_go)
        self._sym_suggest_lb.bind('<Return>', self._select_symbol_and_go)
        self._sym_suggest_lb.bind('<Escape>', lambda e: self._hide_symbol_suggestions())
        self._sym_suggest_lb.bind('<Up>', self._on_suggest_up)

    # Atualiza conteúdo
    self._sym_suggest_lb.delete(0, 'end')
    for s in suggestions:
        self._sym_suggest_lb.insert('end', s)
    self._sym_suggest_lb.config(height=min(10, len(suggestions)))

    # Posiciona abaixo do combobox
    x = self._sym_combo.winfo_rootx()
    y = self._sym_combo.winfo_rooty() + self._sym_combo.winfo_height()
    w = max(self._sym_combo.winfo_width(), 150)
    self._sym_suggest_popup.geometry(f"{w}x{min(200, len(suggestions)*20)}+{x}+{y}")
    self._sym_suggest_popup.deiconify()
```

#### 4. Navegação por teclado

- **Down** no combo: entra na lista de sugestões
- **Up** no primeiro item: volta foco pro combo
- **Enter**: seleciona e troca símbolo
- **Escape**: fecha sugestões

```python
def _on_suggest_up(self, event):
    """Up no primeiro item volta foco pro combo."""
    if self._sym_suggest_lb.curselection() == (0,):
        self._sym_combo.focus_set()
        return 'break'
```

#### 5. Bindings no Combobox (linha ~7265)

```python
self._sym_combo.bind('<Return>', lambda e: (
    self._hide_symbol_suggestions(), self._change_symbol()))
self._sym_combo.bind('<KeyRelease>', self._on_symbol_keyrelease)
self._sym_combo.bind('<FocusOut>',
    lambda e: self.root.after(200, self._hide_symbol_suggestions))
self._sym_combo.bind('<Down>', self._on_sym_combo_down)
```

### Como Usar

1. Clicar no campo de símbolo (ou focar via Tab)
2. Digitar letras do símbolo desejado (ex: "XAU", "EUR", "BTC")
3. Lista aparece automaticamente com matches
4. Navegar com setas Up/Down
5. Enter ou duplo clique seleciona e troca o símbolo

### Performance

- Cache de 60 segundos evita chamadas repetidas ao MT5
- Filtragem local instantânea (< 1ms)
- Máximo 15 sugestões exibidas (10 startswith + 5 contains)
- Popup leve usando Listbox nativo do Tk

### Localização

Arquivo: `Engine_master.py`:
- `_fetch_mt5_symbols()`: linha ~18096
- `_on_symbol_keyrelease()`: linha ~18115
- `_show_symbol_suggestions()`: linha ~18145
- `_hide_symbol_suggestions()`: linha ~18195
- `_select_symbol_suggestion()`: linha ~18205
- `_select_symbol_and_go()`: linha ~18215
- `_on_suggest_up()`: linha ~18225
- Bindings do combobox: linha ~7265

---

## Bug 15: Cálculo de Clusters Divergia do MQL5

### Sintoma
- Os clusters calculados pelo Python divergiam dos clusters do indicador MQL5 (Boleta_Faculdade_Trader.mq5)
- Delta acumulado ficava diferente
- Quantidade de ticks processados era menor no Python
- Clusters fechavam em momentos diferentes

### Causa Raiz

Duas diferenças críticas entre a implementação Python e MQL5:

#### Diferença 1: Guard `diff_nonzero` pulava ticks

O Python tinha um guard que pulava ticks quando `va=0` e `vb=0`:

```python
# ANTES (Python - bugado):
diff_nonzero = (va != 0 or vb != 0)
if not diff_nonzero:
    # Tentava usar volume real, senão...
    self.total_ticks_pulados += 1
    continue  # PULAVA O TICK!
```

O MQL5 SEMPRE processava o tick com volume mínimo de 1:

```mql5
// MQL5 (correto):
long volume = (long)MathMax(1, MathMax(MathAbs((double)va), MathAbs((double)vb)));
// SEMPRE processa, nunca pula
```

#### Diferença 2: Primeiro tick chamava add_tick

O Python chamava `add_tick(volume=0)` no primeiro tick:

```python
# ANTES (Python):
if self._prev_price_cfd == 0:
    self._prev_price_cfd = price
    self._prev_ask_cfd = ask
    self._prev_bid_cfd = bid
    if self._first_tick:
        self.add_tick(price, 0, ...)  # CHAMAVA add_tick
    continue
```

O MQL5 apenas armazenava a referência e retornava:

```mql5
// MQL5 (correto):
if(g_CluPrevAsk == 0 && g_CluPrevBid == 0)
{
   g_CluPrevAsk = current.ask;
   g_CluPrevBid = current.bid;
   return;  // SÓ armazena, NÃO processa
}
```

### Correção

#### Correção 1: Remover guard `diff_nonzero`

```python
# DEPOIS (correto):
# O volume já é calculado como max(1, max(|va|, |vb|)) - sempre >= 1
# Removido o bloco que pulava ticks
volume = max(1, max(abs(va), abs(vb)))  # Linha 1070
# Agora vai direto pro add_tick sem verificação
```

#### Correção 2: Primeiro tick só armazena referência

```python
# DEPOIS (correto):
# Primeiro tick: apenas armazena referencia (MQL5 compat)
# NAO chama add_tick - igual ao MQL5 que so faz return apos setar prev
if self._prev_price_cfd == 0:
    self._prev_price_cfd = price
    self._prev_ask_cfd = ask
    self._prev_bid_cfd = bid
    continue  # Sem add_tick
```

### Comparação Antes/Depois

| Aspecto | ANTES (Python bugado) | DEPOIS (Python correto) | MQL5 (referência) |
|---------|----------------------|------------------------|-------------------|
| Ticks va=0, vb=0 | PULADOS | Processados vol=1 | Processados vol=1 |
| Primeiro tick | add_tick(vol=0) | Só armazena ref | Só armazena ref |
| Count de ticks | Menor | Correto | Referência |
| Delta acumulado | Divergia | Bate | Referência |

### Impacto

- **OHLC**: Continua 100% idêntico (usa NPS, não afetado)
- **Volume ASK/BID**: Agora ~99.9% match (antes ~99.7%)
- **Delta**: Agora bate corretamente
- **Count**: Agora bate corretamente
- **Timing de fechamento**: Clusters fecham no mesmo momento

### Fórmula de Volume (inalterada, já estava correta)

```python
d_ask = ask - prev_ask
d_bid = prev_bid - bid
va = int(d_ask / tick_size)  # trunc via int()
vb = int(d_bid / tick_size)  # trunc via int()
volume = max(1, max(abs(va), abs(vb)))  # piso 1
```

### Localização

Arquivo: `super_terminal.py`:
- Primeiro tick (linhas 1040-1046): apenas armazena referência
- Cálculo de volume (linha 1070): `max(1, max(abs(va), abs(vb)))`
- Guard removido (linhas 1086-1088): comentário explicativo
- add_tick chamado diretamente (linha 1109)

### Referência MQL5

Arquivo: `Boleta_Faculdade_Trader.mq5` função `ProcessClusterTick()`:
- Primeiro tick: linhas que setam `g_CluPrevAsk/Bid` e fazem `return`
- Volume: `MathMax(1, MathMax(MathAbs(va), MathAbs(vb)))`
- Sempre processa: não tem guard que pula ticks

