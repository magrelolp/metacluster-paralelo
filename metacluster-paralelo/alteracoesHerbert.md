# Alteracoes Herbert - Registro de Modificacoes

> **IMPORTANTE:** Este arquivo documenta TODAS as alteracoes propostas e aprovadas no codigo.
> Outros terminais/programadores devem ler este arquivo antes de fazer qualquer modificacao.
>
> **Fluxo de trabalho:**
> 1. Proposta documentada aqui
> 2. Herbert autoriza
> 3. Herbert testa
> 4. Alteracao gravada no codigo
> 5. Status atualizado para APROVADO/IMPLEMENTADO

---

## Programadores Ativos
- **Herbert** (terminal principal)
- Terminal 2: (aguardando identificacao)
- Terminal 3: (aguardando identificacao)

---

## Indice de Alteracoes

| # | Data | Arquivo | Status | Descricao |
|---|------|---------|--------|-----------|
| 001 | 2026-05-14 | config.json | IMPLEMENTADO | Adicionado license_server e configs do servidor |
| 002 | 2026-05-14 | Engine_master.py | PROPOSTO | Zoom horizontal com Shift + Mouse Wheel |
| 003 | 2026-05-14 | Engine_master.py | PROPOSTO | Atalho X para crosshair + otimizacao de fluidez |

---

## Alteracao 001 - Config do License Server

**Data:** 2026-05-14 08:48
**Arquivo:** `ORACULO SETUP/config.json`
**Status:** IMPLEMENTADO
**Solicitante:** Herbert

### Antes:
```json
{
  "platform": "MT5",
  "platform_choice_remembered": false
}
```

### Depois:
```json
{
  "platform": "MT5",
  "platform_choice_remembered": false,
  "license_server": "https://license.blackfraudscore.com.br",
  "github_repo": "DevMaverick42/metacluster_release",
  "update_asset_pattern": "MetaCluster_",
  "check_updates_on_start": true,
  "grace_minutes": 30,
  "telemetry_interval_sec": 30,
  "allow_dev_mode": true,
  "dev_force_blocked": null
}
```

### Motivo:
Configuracao necessaria para conectar ao servidor de licencas e ativar a chave `lEqfC3ccnnyup1kBk7q3OA`.

### Resultado:
Licenca ativada com sucesso. Usuario: Herbert, Tipo: FULL.

---

## Alteracao 002 - Zoom Horizontal com Shift + Mouse Wheel

**Data:** 2026-05-14 09:05
**Arquivo:** `ORACULO SETUP/Engine_master.py`
**Status:** PROPOSTO - AGUARDANDO AUTORIZACAO
**Solicitante:** Herbert

### Situacao Atual:
- `Ctrl + Mouse Wheel` = Zoom VERTICAL (funciona, linha 23817-23840)
- `Shift + Mouse Wheel` = NAO IMPLEMENTADO

### Proposta:
Adicionar handler `_on_shift_mousewheel` para zoom horizontal, seguindo a mesma logica do vertical.

### Codigo a Adicionar (apos linha 23840):

```python
def _on_shift_mousewheel(self, event):
    """Shift + roda do mouse: zoom horizontal (quantidade de clusters visiveis).
    Wheel up = menos clusters (zoom in), down = mais clusters (zoom out)."""
    if event.delta > 0:
        factor = 1.08
    else:
        factor = 1 / 1.08
    new_zoom = self._zoom_x * factor
    self._zoom_x = max(0.1, min(20.0, new_zoom))
    self._user_scrolled = True
    # Debounce do save
    try:
        if getattr(self, '_zoom_save_after_id', None) is not None:
            self.root.after_cancel(self._zoom_save_after_id)
    except Exception:
        pass
    self._zoom_save_after_id = self.root.after(400, self._save_settings)
    self._draw()
```

### Binding a Adicionar (na secao de bindings, ~linha 9149):

```python
self.root.bind('<Shift-MouseWheel>', self._on_shift_mousewheel)
```

### Resumo:
| Acao | Resultado |
|------|-----------|
| Ctrl + Wheel Up | Zoom vertical IN (clusters maiores) |
| Ctrl + Wheel Down | Zoom vertical OUT (clusters menores) |
| Shift + Wheel Up | Zoom horizontal IN (menos clusters, maiores) |
| Shift + Wheel Down | Zoom horizontal OUT (mais clusters, menores) |

---

## Alteracao 003 - Atalho X para Crosshair + Otimizacao de Fluidez

**Data:** 2026-05-14 09:05
**Arquivo:** `ORACULO SETUP/Engine_master.py`
**Status:** PROPOSTO - AGUARDANDO AUTORIZACAO
**Solicitante:** Herbert

### Problema 1: Atalho X nao existe
Atualmente o crosshair so e ativado clicando no botao "+". Precisa do atalho de teclado "X".

### Problema 2: Crosshair lento
O `_on_mouse_move` chama `_draw()` a cada movimento do mouse, o que redesenha TODO o grafico.
Isso causa lentidao porque `_draw()` e uma funcao pesada (~2000 linhas de renderizacao).

### Proposta - Parte A (Atalho X):

Adicionar binding de teclado (na secao de bindings):
```python
self.root.bind('<x>', self._on_x_key)
self.root.bind('<X>', self._on_x_key)
```

Adicionar handler:
```python
def _on_x_key(self, event):
    """Tecla X: toggle crosshair (mesmo que clicar no botao +)."""
    # Ignora se foco esta em campo de texto
    w = self.root.focus_get()
    if w and w.winfo_class() in ('Entry', 'Text', 'TCombobox', 'Spinbox'):
        return
    self._toggle_crosshair()
```

### Proposta - Parte B (Otimizacao de Fluidez):

Substituir o `_on_mouse_move` atual por versao otimizada que desenha APENAS o crosshair,
sem redesenhar todo o grafico:

```python
def _on_mouse_move(self, event):
    if not self._crosshair:
        return
    self._mouse_x = event.x
    self._mouse_y = event.y
    self._draw_crosshair_only()

def _draw_crosshair_only(self):
    """Desenha apenas o crosshair sem redesenhar todo o grafico.
    Usa canvas.delete com tag especifica + canvas.create com mesma tag."""
    c = self.canvas
    # Remove crosshair anterior
    c.delete('crosshair')

    if not self._crosshair or not hasattr(self, '_mouse_x'):
        return

    mx = self._mouse_x
    my = self._mouse_y
    w = c.winfo_width()
    h = c.winfo_height()

    _chc = getattr(self, '_crosshair_color', '#ffff00')
    _chw = getattr(self, '_crosshair_width', 1)

    # Linha vertical
    c.create_line(mx, 0, mx, h, fill=_chc, width=_chw, dash=(3, 3), tags='crosshair')
    # Linha horizontal
    c.create_line(0, my, w, my, fill=_chc, width=_chw, dash=(3, 3), tags='crosshair')

    # Preco no crosshair (lado direito)
    margin_top = getattr(self, '_margin_top', 60)
    margin_bot = getattr(self, '_margin_bot', 120)
    margin_right = getattr(self, '_margin_right', 60)
    chart_h = h - margin_top - margin_bot
    price_range = getattr(self, '_last_price_range', 0)
    price_min = getattr(self, '_last_price_min', 0)

    if margin_top < my < h - margin_bot and price_range > 0:
        price_at = price_min + (1 - (my - margin_top) / chart_h) * price_range
        c.create_rectangle(w - margin_right, my - 8, w, my + 8,
                          fill='#333', outline='#888', tags='crosshair')
        c.create_text(w - margin_right + 5, my, text=f"{price_at:.3f}",
                     font=('Consolas', 8, 'bold'), fill='#fff', anchor='w', tags='crosshair')
```

### Tambem necessario:
No `_draw()` principal, salvar variaveis para uso no crosshair otimizado:
```python
# Adicionar no final do _draw(), antes do crosshair atual:
self._last_price_range = price_range
self._last_price_min = price_min
```

E remover o bloco de crosshair do `_draw()` (linhas 32120-32136), ja que agora e desenhado separadamente.

### Beneficio Esperado:
- Crosshair fluido (desenha apenas 2 linhas + 1 retangulo + 1 texto)
- Sem redesenhar ~2000 linhas de codigo do grafico a cada movimento do mouse
- Resposta instantanea ao movimento

---

## Proximas Alteracoes Pendentes

| # | Descricao | Status |
|---|-----------|--------|
| 002 | Zoom horizontal Shift+Wheel | AGUARDANDO AUTORIZACAO |
| 003 | Atalho X + Crosshair fluido | AGUARDANDO AUTORIZACAO |

---

## Notas para Outros Programadores

1. **SEMPRE** leia este arquivo antes de fazer alteracoes
2. **NUNCA** modifique codigo sem documentar aqui primeiro
3. **AGUARDE** autorizacao do Herbert antes de implementar
4. Arquivos protegidos (ver `.claude/rules/agente-master.md`):
   - `super_terminal.py` - ClusterEngine (formula de volume)
   - `order_executor.py` - Execucao de ordens reais
   - Qualquer alteracao em `_eval_condition`, `_calc_entry_price`, `_calc_tp_sl`

---

*Ultima atualizacao: 2026-05-14 09:05*
