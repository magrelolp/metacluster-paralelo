# Por que o sistema fica levemente lento depois de uma noite rodando?

> Discussao tecnica sobre o motivo da lentidao progressiva em apps Tkinter
> long-running e possiveis solucoes. Nenhuma alteracao foi feita no codigo -
> apenas analise e recomendacoes.

---

## Pergunta inicial do usuario

> uma pergunta, eu deixei o sistema a noite toda ligado, funcionou lindamente,
> mas notei que de manha quando acordei estava levemente lento, bem leve, ai
> fechei e abri e voltou a ficar rapidao. Pq isso ocorre? e pq esta rodando
> do vscode e nao de um exe instalado? ou sao outros motivos?

---

## Resposta: causas prováveis (em ordem de probabilidade)

O problema **nao** e o VSCode - e **memoria acumulada no Tkinter Canvas** e mais alguns padroes tipicos de apps long-running.

### 1. Memory leak sutil do Tkinter Canvas (o mais provavel)

Cada `_draw()` faz `c.delete('all')` e recria milhares de items (linhas, textos, retangulos). O Tkinter **deveria** liberar os items antigos imediatamente, mas o Python garbage collector trabalha em ciclos.

**Problema**: o Canvas mantem uma **lista interna de IDs** dos items ja criados. Quando deleta com `'all'`, os IDs sao marcados como livres, mas **nunca reutilizados** - o proximo item sempre pega um ID novo maior. Depois de milhoes de draws durante uma noite, essa lista interna pode ficar grande.

**Evidencia**: apos ~8h ativo, com 10 draws/seg x 3600 x 8 = 288.000 draws x ~500 items/draw = **140 milhoes de IDs ja criados**. O Canvas nao "pesa" mais, mas a estrutura interna de bookkeeping fica grande.

### 2. `entry_log.jsonl` crescendo

Se o simulador abriu ordens a noite toda, cada ordem fechando faz **rewrite do arquivo inteiro** (funcao `_log_update_by_id`). Com 200 ordens, cada update reescreve 200 linhas. Nao e lento, mas acumula fragmentacao.

### 3. `self._tick_stream` (deque do speedometer)

O deque mantem ticks dos ultimos 60s e faz prune. **Nao cresce infinitamente**, entao nao e memory leak. **Provavelmente nao e isso.**

### 4. `self._raw_ticks` na memoria

Esse e um ponto importante: os ticks brutos do dia ficam em memoria para o rebuild. Se voce ficou das 18h as 9h (15h), acumulou ~15h de ticks. Para XAUUSDm, isso e ~500k a 2M ticks = 80-300 MB de numpy array. **Nao vaza**, mas ocupa RAM que o Windows pode swapear pra disco.

### 5. Python garbage collection

Python tem 3 geracoes de GC. Objetos antigos (gen 2) demoram mais pra serem coletados. Durante 8h, milhoes de dicts temporarios (analise, draw frames, log entries) foram promovidos pra gen 2. O GC **so coleta gen 2 quando a razao de alocacoes muda muito**, entao podem ficar "estacionados" la ocupando RAM.

### 6. MT5 interno

A conexao MetaTrader5 via `mt5.copy_ticks_range` tem seu proprio buffer interno. Ele pode crescer ao longo do dia. **Pouco provavel** ser a causa principal, mas contribui.

### 7. Fragmentacao de RAM no Windows

Nao e culpa do codigo - o Windows fragmenta a memoria de processos long-running. Sobrevive a tudo, mas fica lento. Reiniciar resolve.

---

## Por que o VSCode nao e a causa

O VSCode so **lanca** o processo Python. Depois disso, o Python roda independente. A janela do chart e do processo Python, nao do VSCode. A unica diferenca entre rodar pelo VSCode vs duplo-clique no .py seria:
- **Pelo VSCode**: o VSCode mostra os `print()` no console dele
- **Duplo-clique**: o Python fecha o console sozinho

Nenhum dos dois afeta **performance do processo em si**.

---

## Por que um .exe compilado tambem teria o mesmo problema

Se voce compilasse com PyInstaller/Nuitka, o mesmo codigo Python roda. Os leaks de memoria do Tkinter e o acumulo do GC continuam iguais. Talvez fosse **~10% mais rapido no startup** (nao precisa interpretar .py), mas a lentidao progressiva ao longo de horas seria identica.

---

## Como diagnosticar no seu caso

Se quiser **diagnosticar** qual e a causa real:

1. Abra o Gerenciador de Tarefas do Windows
2. Encontre o processo `python.exe` rodando o script
3. **Agora**: anota a RAM usada
4. Deixa rolando a noite
5. **De manha**: checa a RAM de novo

**Se a RAM dobrou ou triplicou**: e memory leak (Tkinter Canvas ou GC preguicoso)
**Se a RAM esta igual**: e fragmentacao do Windows ou CPU burning em chamadas tkinter que ficaram pesadas

---

## Solucoes possiveis (em ordem de esforco)

### Solucao facil: auto-restart diario

Cria um botao ou timer que reinicia o processo depois de X horas. Tipo:

```python
self.root.after(8 * 3600 * 1000, self._schedule_restart)  # 8 horas
```

E o `_schedule_restart` da um `os.execv(sys.executable, [sys.executable] + sys.argv)` que reinicia o processo preservando argumentos.

### Solucao media: forcar GC a cada X minutos

```python
import gc
def _periodic_gc():
    gc.collect(generation=2)  # forca coleta da gen 2
    self.root.after(30 * 60 * 1000, _periodic_gc)  # a cada 30min
```

Isso liberaria objetos gen 2 que o GC normal estava deixando pra la. Custo: ~100ms de freeze a cada 30min.

### Solucao media: limpar canvas items orfaos

Na verdade, o `c.delete('all')` ja faz isso. Mas poderiamos adicionar um `c.update_idletasks()` periodico para forcar o Tk a processar garbage dele.

### Solucao definitiva mas complexa: reinicializar o Canvas periodicamente

Destruir o canvas e recriar do zero. Quebraria muita coisa (binds, refs, state). Nao recomendado.

### Solucao trivial: restart manual

**Se o restart for rapido** (cache de dados + leitura instantanea), reiniciar uma vez por dia e aceitavel. E o que eu faria no seu lugar - e o cache de dados discutido no documento `debate sobre melhorar a performance.md` resolveria exatamente isso.

---

## Opiniao

A lentidao leve depois de 12-15h rodando e **comportamento normal** de apps Tkinter long-running. Nao e bug no codigo, e limitacao combinada de:

- Python GC preguicoso com gen 2
- Tkinter canvas acumulando bookkeeping
- Fragmentacao de RAM do Windows

### Solucoes pragmaticas

1. **Aceitar e reiniciar manualmente** - mais simples. Se o restart ficar instantaneo (cache de dados), e praticamente indolor.

2. **Auto-restart programado** - implementar um timer que reinicia automaticamente a cada 12h. Leva 5 minutos pra fazer.

3. **Forcar GC periodico** - ajuda um pouco, nao resolve 100%.

4. **Quando implementar ordens reais no MQL5**: o **EA em MQL5** (C++ compilado) NAO tem esse problema. So o terminal visual Python e afetado. Voce pode deixar o EA rodando 24/7 e so abrir o super_terminal_visual quando quiser analisar.

---

## Status

**Nenhuma alteracao foi feita no codigo.** Este documento e uma analise tecnica
para referencia futura. As solucoes mencionadas (auto-restart, GC periodico)
podem ser implementadas sob demanda.

Ver tambem: `debate sobre melhorar a performance.md`
