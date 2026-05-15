# Proposta: Replay em janela separada (processo independente)

> Status: **NAO IMPLEMENTADO** — proposta arquivada para implementacao futura.
> Data da conversa: 2026-05-04.

## Pergunta original do usuario

> "ficou bom. Uma pergunta, seria possivel abrir o replay em uma outra
> janela enquanto no oraculo funcionaria em tempo real, ai enquanto o
> sistema atuasse no oraculo na real eu poderia ir testando estrategias
> em outra janela, tudo isso sem pesar em nada no sistema ou um
> atrapalhar o outro?"

## Resposta / Proposta

Sim, da pra fazer **e** o sistema ja tem 90% da infraestrutura — `_spawn_child_chart`
([Oraculo.py:27605-27631](../Oraculo.py#L27605-L27631)) ja abre instancias separadas
do Oraculo via `subprocess.Popen` com flags `--child` e `--slot N`. Cada uma e um
**processo independente**: interpretador Python proprio, conexao MT5 propria,
memoria/CPU isolados pelo OS. Live no original e replay no filho nao competem por
nada — maximo o S.O. faz scheduling.

## Plano

Criar um flag novo `--replay-window` que faz o child:

1. Inicializar normalmente (conexao MT5 separada, carrega historico curto, etc.)
2. **Pular o loop da engine live** — nao consome ticks em tempo real, nao roda
   estrategias automaticas. A janela existe so pra rodar replay.
3. **Abrir o dialogo de selecao de data automaticamente** ao terminar o init.
   O usuario escolhe data e roda.
4. Usar arquivos separados:
   - `replay_log_window.jsonl` (log das ordens virtuais do replay-window)
   - `visual_settings_replay.json` (preset de zoom do replay-window nao
     polui o do original)

E adicionar um botao **"REPLAY EM JANELA"** na UI principal do Oraculo. Click
spawna child com a flag.

## Comportamento operacional

- **Oraculo principal**: continua live, recebe ticks, dispara estrategias
  automaticas, executa ordens reais. **Nao muda nada.**
- **Janela de replay**: paralela, processo isolado. O usuario testa
  estrategias em qualquer dia. Pode trocar de data, salvar zoom, abrir/fechar
  quando quiser.
- **Sem peso no Oraculo**: cada processo e isolado pelo OS. Replay rodando
  100% CPU nao afeta latencia do main.
- **MT5**: cada child abre sua propria conexao MT5 (suportado nativamente —
  ja se roda 2+ MTs do mesmo computador).
- **Strategies.json**: ambos leem o mesmo arquivo. Se editar no main, o
  replay-window precisa apertar "RECARREGAR ESTRATEGIAS" pra ver (ja existe
  isso). Sem race condition porque replay-window nao escreve em
  strategies.json.

## Trade-offs

- Memoria: ~200-300 MB por janela de replay (Python + MT5 lib + Tkinter).
- Inicializacao: ~3-5s (cada child precisa carregar Python + se conectar ao
  MT5). Aceitavel.
- Quando fechar: precisa fechar manualmente cada janela. Se fechar o Oraculo
  principal, os filhos continuam rodando (independentes).

## O que NAO esta no escopo

- Sincronizacao de "marker no live -> mostrar no replay window". Cada janela e
  seu proprio mundo.
- Comunicacao entre processos (IPC, shared memory). Manter simples: arquivos
  compartilhados read-only.
- Replicar o estado de SIM/MODO REAL pro child — o child de replay nunca envia
  ordem real (force `_sim_real_mode = False` permanente).

## Implementacao concreta (passos)

1. `__init__` — detectar `'--replay-window' in sys.argv`. Salvar em
   `self._is_replay_window`.
2. Em `_pre_load_settings`, se `_is_replay_window`, usar
   `visual_settings_replay.json` em vez do padrao.
3. Em `_start_engine` (ou apos init), se `_is_replay_window`, **nao** rodar
   `_run_engine` (nao consome ticks live). Em vez disso, apos carregar
   historico minimo (1 dia), abrir `_open_replay_window` automaticamente.
4. Forcar `_sim_real_mode = False` permanentemente e desabilitar o botao.
5. Botao **REPLAY EM JANELA** na barra inferior do main que chama
   `_spawn_replay_window()` (subprocess com flag).

## Variante mais simples (alternativa)

Se for desejado simplificar:
- So um botao que abre child Oraculo normal (igual `--child` ja faz)
- Usuario aperta REPLAY manualmente dentro do child
- Trade-off: live engine roda no child tambem (consome MT5, processa ticks,
  mas se nao tiver SIM/MODO REAL ativo, nao gera ordens). Um pouco menos
  isolado mas mais simples de implementar.

## Esforco estimado

- **Versao completa** (todas as etapas acima): ~1h
- **Versao simples** (apenas botao spawn): ~30min

## Riscos

- Quebrar fluxo existente do `--child` / `--slot` se nao testar bem
- Caso o MT5 broker do usuario limite conexoes simultaneas, o child pode
  falhar ao conectar — precisa fallback gracioso
- Quando o user fechar o Oraculo principal, os filhos ficam orfaos — nao e
  problema funcional, mas pode confundir
