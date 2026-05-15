# Agente: Popup de Update em Tema Dark

> Toplevel customizado pra notificar update no boot. Substituiu o
> `messagebox.askyesno` nativo do tk (que e light) por janela dark.

## Arquivo: `MetaCluster.py`

## Funcao: `_ask_update_dark(current_ver, latest_ver, release_notes)`

Cria Toplevel com:
- BG `#0a0a14` (mesmo do app dark)
- Header `#1a1a2e` com titulo "Atualizacao Disponivel" em ciano
- Body com versao atual em cinza → versao nova em verde
- Notas da release em Text scrollavel (BG `#0e0e1c`)
- Botoes "ATUALIZAR AGORA" (verde) e "Depois" (cinza)
- Atalhos: Enter = atualizar, ESC = depois
- Modal: `attributes('-topmost', True)` + `mainloop()` proprio
- Fallback: `_ask_yes_no` nativo se algo falhar

## Quando dispara

`MetaCluster.py main()` STEP 1:
```python
if cfg.get('check_updates_on_start', True):
    _check_updates_blocking(cfg, version)
```

`_check_updates_blocking`:
```python
info = check_for_updates(...)
if info.available:
    if _ask_update_dark(info.current, info.latest, info.release_notes):
        ok, m = apply_update(info, ...)
        if ok:
            _show_message("Update", m + "\n\nFeche e abra o sistema novamente.")
            sys.exit(0)
```

`apply_update` baixa zip, valida assinatura RSA, extrai sobre
install_dir (preservando configs).

## Regras

### 1. NAO usar messagebox.askyesno

Mensagebox nativo do tk e branco/cinza padrao Windows — quebra
estetica do app dark. Sempre `_ask_update_dark` pra updates.

### 2. Cores do popup

```python
BG = '#0a0a14'         # body
HEADER = '#1a1a2e'     # cabecalho
TEXT = '#cccccc'       # corpo principal
ACCENT = '#88ccff'     # titulo + accent ciano
VER_ACTIVE = '#44ff88' # nova versao (verde — call to action)
VER_OLD = '#888'       # versao atual (cinza)
```

### 3. Tamanho

`520x440` — cabe sumario + notas scrollaveis. Centralizada
automaticamente:
```python
sw = win.winfo_screenwidth()
sh = win.winfo_screenheight()
x = (sw - 520) // 2
y = (sh - 440) // 2
```

### 4. Notas em Text scrollavel

`info.release_notes` e o body da release no GitHub — pode ser
longo. Widget Text com scrollbar:
```python
notes_text = tk.Text(notes_frame, bg='#0e0e1c', fg=TEXT, ...)
notes_text.insert('1.0', release_notes or 'sem notas')
notes_text.configure(state='disabled')  # readonly
```

### 5. Modal sem grab_set

`grab_set` exige master parent — no boot ainda nao temos VisualTerminal,
so o `tk.Tk()` proprio do popup. Em vez disso, `attributes('-topmost', True)`
pra ficar acima de tudo. Nao bloqueia interacao com OS, mas o user
ainda precisa responder o popup pra fechar.

### 6. Fallback grace

```python
try:
    return _ask_update_dark(...)
except Exception:
    return _ask_yes_no(...)  # messagebox nativo
```

Se a Toplevel der erro (bug em fonte, sem display, etc), cai pro
nativo. Update continua funcional.

## Sequencia de eventos no update

```
1. Boot do app
2. _check_updates_blocking
   ├─► check_for_updates → consulta GitHub Releases API
   ├─► info.available = True
   ├─► _ask_update_dark → user clica ATUALIZAR
   ├─► apply_update:
   │     ├─► baixa .zip
   │     ├─► baixa .zip.sig
   │     ├─► verifica RSA sig com public_key.pem
   │     ├─► backup install_dir → install_dir.bak.<ts>
   │     ├─► extrai zip (preservando PRESERVE_FILES + PRESERVE_DIRS)
   │     ├─► restaura configs preservadas
   │     ├─► atualiza VERSION.txt
   │     └─► remove tmp
   ├─► _show_message "Update aplicado. Feche e abra novamente."
   └─► sys.exit(0)
3. User reabre app → boot 2 com VERSION.txt nova → migrations rodam
```

## Historico

- Antes do 1.0.15: `_ask_yes_no` nativo (messagebox light)
- 1.0.15: `_ask_update_dark` introduzido — UI dark consistente
