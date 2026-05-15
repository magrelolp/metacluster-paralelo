# AUTO RESTARTE — operação 24/7 do Oráculo

Discussão sobre como manter o sistema rodando 24h/dia sem
acumulo de memoria, e a solucao pratica via auto-restart agendado.

---

## Pergunta inicial

> Uma pergunta, supornhamos que crio um setup de instalação desse
> programa algum dia igual você me ajudou em muitos outros projetos,
> como funcionaria sobre o sistema fica 24hs ligado em um pc, falo
> do garbage da cache?

---

## Resposta — análise completa de acumulo de memoria

Pensar nisso AGORA é o jeito certo. Pra rodar 24/7 tem coisas que
crescem indefinidamente e podem virar problema. Vou mapear:

### O que ACUMULA sem limite (memoria)

#### 1. `self.clusters` — lista de clusters fechados
- Cada cluster ≈ 5KB (com `level_data`)
- XAUUSD: ~500 clusters/dia
- **Crescimento**: ~2.5 MB/dia → em 1 mes = 75 MB
- **Em 6 meses** = 450 MB so na lista de clusters

#### 2. `self._raw_ticks` — numpy array dos ticks
- Cada tick ~40 bytes
- ~3M ticks/dia × 40 bytes = ~120 MB/dia
- **Em 1 semana** = 840 MB
- **Maior risco** — vira gigabytes em poucos dias

#### 3. `_cluster_day_ids`, `_used_pv_indices`, `_used_pc_indices` — sets/listas paralelas
- Crescem junto com clusters
- ~MB/dia

#### 4. Logs em disco (`entry_log.jsonl`, `replay_log.jsonl`)
- Cresce sem rotacao
- Cada ordem ≈ 5-10 KB (com snapshot de clusters)
- 50 ordens/dia × 8 KB = 400 KB/dia → **150 MB/ano**

#### 5. `gamma_cache/` — cache de niveis Gamma
- Bounded por simbolo, ~bytes a KB. **OK**.

### O que esta LIMITADO (ja tem protecao)

- `_tick_stream` — deque com prune de 60s
- `_anomalous_cluster_idxs` — bounded pelo total de clusters carregados
- Canvas Tkinter — `delete('all')` antes de redraw, sem leak visual
- Threads daemon — finalizam rapido

### Riscos para 24/7

1. **OOM (out of memory)** apos 5-7 dias se nao houver pruning de `_raw_ticks`
2. **Slowdown progressivo** — `_draw()` itera `self.clusters` (com 50k+ vai ficar lento)
3. **MT5 disconnect** — pode acontecer, precisa reconnect
4. **Log de disco** — sem rotacao, vai exigir limpeza manual

### Solucoes / mitigacoes pra setup de instalacao

#### A. Pruning automatico em memoria (essencial)

```python
# A cada N clusters fechados, mantem so os ultimos M:
MAX_CLUSTERS_IN_MEMORY = 5000  # ~10 dias
if len(self.clusters) > MAX_CLUSTERS_IN_MEMORY:
    self.clusters = self.clusters[-MAX_CLUSTERS_IN_MEMORY:]
    self._cluster_day_ids = self._cluster_day_ids[-MAX_CLUSTERS_IN_MEMORY:]
    # Reset contadores que dependem de idx
```

#### B. Pruning de `_raw_ticks`

```python
# Apos N ticks, descarta os mais antigos
if len(self._raw_ticks) > 5_000_000:
    self._raw_ticks = self._raw_ticks[-5_000_000:]
```

#### C. Rotacao de logs

- Log diario: `entry_log_2026-04-27.jsonl`
- Ou rotaciona por tamanho (>50MB → arquiva)

#### D. GC manual periodico

```python
import gc
# A cada 1h:
gc.collect()
```

#### E. Auto-restart do programa (defensivo)

- Bat/script que reinicia o Oraculo todo dia as 03:00 (fora de janela de operacao)
- Garante estado limpo periodicamente
- No setup: criar uma Scheduled Task no Windows

#### F. Reconnect MT5

Ja existe `try/except sleep(1)` no `_run_engine`, mas pode adicionar
reconexao explicita apos N falhas.

#### G. Gerenciamento do replay_log

- Limite por tamanho ou numero de entradas
- Auto-arquivamento mensal

### Recomendacao pra setup 24/7

Pacote de instalacao inclui:
1. **Pruning automatico** integrado no codigo (A + B) — implementacao ~50 linhas
2. **Log rotation** com cap de tamanho
3. **Script de restart** agendado (Windows Task Scheduler) — restart 1x/dia
4. **Monitoramento basico** — log alarmes se memoria > X GB
5. **Auto-update** opcional via git pull

### Estimativa atual sem pruning

Rodando 24/7 hoje:
- **Dia 1-3**: tudo OK, < 1 GB
- **Dia 4-7**: 1-2 GB, comeca a engasgar no draw
- **Dia 8-14**: 3-5 GB, risco de OOM em PCs com 8GB
- **Dia 15+**: precisa restart obrigatorio

---

## Pergunta seguinte

> Talvez seria melhor de tudo apenas um auto restart em um horario de
> nao operacao, ja resolveria?

---

## Resposta — sim, resolve 95% dos problemas

**Auto-restart e a solucao pragmatica certeira.**

### O que o restart resolve

Mata o processo → libera **tudo** que estava em memoria:

- ✅ Clusters acumulados — zerados, reload do MT5
- ✅ `_raw_ticks` — fresco
- ✅ Estado dos analyzers, sets, dicts — reset
- ✅ Tkinter widgets / canvas — re-criados
- ✅ Threads daemon — todas finalizam
- ✅ Conexao MT5 stale — reconecta
- ✅ Slowdown progressivo — sumido
- ✅ Vazamento sutil em qualquer biblioteca — sumido

Em 30 segundos o Oraculo esta rodando "como novo".

### O que NAO resolve (e nem precisa)

- ❌ **Log files (`entry_log.jsonl`)** — fica no disco e cresce, mas:
  - ~400 KB/dia → 150 MB/ano → **2 GB em 13 anos**
  - HD/SSD aguenta tranquilo
  - Manutencao: limpar 1x ao ano (ou rotacionar manualmente)

- ❌ **Estado do replay em andamento** — se alguem tiver replay rodando
  as 03:00, morre. Mas pra uso 24/7 produtivo, replay e tarefa do dia,
  nao overnight.

### Hora ideal pra restart

Olhando as janelas operacionais (BRT):

```
04:00–08:30  Londres
09:00–13:00  Hora ouro
13:30–16:00  NY tarde
```

**Janela morta = entre 16:30 e 03:30 BRT** — overnight Asia, baixa
liquidez, voce nao opera.

**Recomendo restart as 03:00 BRT** — 1h antes da primeira janela.
Da tempo de:
- Processo morrer (~5s)
- MT5 estar pronto
- Oraculo subir e carregar historico (~30-60s)
- Sistema pronto pra Londres as 04:00 ✓

### Como implementar no Windows (sem codigo novo)

#### 1. Cria `restart_oraculo.bat` na pasta do projeto

```bat
@echo off
cd /d "C:\Users\NEXUS\Desktop\PYTHON 2025\PYCHAM\PROJETOS\PROJETOS REAIS\DADOS CLUSTERS TERMINAL"
taskkill /F /IM python.exe /FI "WINDOWTITLE eq Oraculo*" 2>nul
timeout /t 5 /nobreak
start "" python Oraculo.py
```

#### 2. Windows Task Scheduler

- Abre `taskschd.msc`
- Cria nova tarefa: "Restart Oraculo"
- Trigger: diario as 03:00
- Action: roda o `restart_oraculo.bat`
- Configuracoes: "Wake the computer to run this task" (se PC dorme)

Pronto. **Zero codigo adicional.**

### Versao mais robusta do .bat (verifica MT5 antes)

```bat
@echo off
cd /d "C:\caminho\do\projeto"

REM 1. Mata Oraculo se estiver rodando
taskkill /F /IM python.exe /FI "WINDOWTITLE eq Oraculo*" 2>nul

REM 2. Garante que MT5 esta rodando (inicia se nao estiver)
tasklist | find "terminal64.exe" >nul 2>&1
if errorlevel 1 (
    start "" "C:\Program Files\MetaTrader 5\terminal64.exe"
    timeout /t 30 /nobreak
)

REM 3. Aguarda 5s pra garantia
timeout /t 5 /nobreak

REM 4. Inicia Oraculo
start "" python Oraculo.py
```

### Conclusao

Setup recomendado pra 24/7:

| Item | Implementacao | Esforco |
|------|---------------|---------|
| Auto-restart 03:00 | Task Scheduler + .bat | 10 min |
| Limpeza anual de log | Crontab anual ou manual | 0-5 min/ano |
| Alarme de OOM (opcional) | Email se RAM > X GB | nice-to-have |

**Nao precisa de pruning interno, log rotation, nem outras
complicacoes no codigo.**

Pra um setup distribuido (varios PCs do cliente), inclua o `.bat` no
instalador e configure a Task automaticamente. Esse e o setup mais
simples e eficaz.

---

## Pergunta seguinte

> Uma pergunta, se todo sistema que existe precisa ser reiniciado em
> algum momento, como funciona sistemas que nunca podem ser desligados
> tipo de seguranca ou suporte de vida?

---

## Resposta — sistemas "nunca desligados"

E um dos classicos da engenharia de software. **A verdade**: nenhuma
maquina individual e "nunca desligada". O que existe e o **sistema
como um todo nunca desligar**, enquanto componentes individuais
reiniciam o tempo todo.

### O truque fundamental: redundancia

Sistemas criticos nao rodam em uma maquina so. Rodam em **2, 3, 5 ou
1000 maquinas**, e o software e desenhado pra que reiniciar uma delas
seja **invisivel** pro usuario final.

```
Sistema 24/7 nao e:                     E:

   [Maquina unica                       [Balanceador]
    invencivel]                            ↓     ↓     ↓
                                        [M1]  [M2]  [M3]
                                          ↑    ↓
                                       reinicia M1 → trafego vai pra M2/M3
                                       quando M1 voltar, divide de novo
```

### As 7 tecnicas principais

#### 1. Hot Standby (Failover)
Servidor primario rodando + servidor secundario em standby,
sincronizado em tempo real. Se primario cai, secundario assume em
milissegundos.

**Usado em**: bolsas de valores (NYSE tem datacenter backup em
Cermak), bancos, hospitais.

#### 2. Active-Active Cluster
Multiplas maquinas rodando ao mesmo tempo, cada uma processando
parte da carga. Reinicia uma → outras assumem a parte dela.

**Usado em**: Google, AWS, Netflix. Voce nunca percebeu mas Google
reinicia milhares de maquinas por segundo.

#### 3. Watchdog + processo filho
Um processo principal pequeno (watchdog) supervisiona o processo
trabalhador. Se trabalhador trava ou cresce demais, watchdog mata e
reinicia ele. Watchdog em si e tao simples que nao trava.

**Usado em**: sistemas embarcados, robos, satelites.

#### 4. Erlang-style Supervisor Trees ("Let it crash")
Filosofia oposta: deixa partes do sistema "morrerem" de proposito.
Tem uma arvore de supervisores que reinicia o que morreu.

**Usado em**: WhatsApp (servia 2 bilhoes de usuarios com ~50
engenheiros), telefonia, sistemas de mensageria.

#### 5. Rolling restart / Blue-Green deploy
Atualiza/reinicia 1 servidor por vez. Sistema sempre tem N-1
servidores rodando.

**Usado em**: praticamente toda empresa de tecnologia hoje em dia.

#### 6. State externalization
Processos sao **stateless** — nao guardam nada em memoria critica.
Estado fica num banco de dados / cache / disco. Reiniciar processo =
so perder cache (regeneravel). Estado importante NUNCA e perdido.

**Usado em**: web apps modernas, microsservicos, todos APIs grandes.

#### 7. Live patching
Atualizar o software (ate o kernel do Linux) **sem reiniciar**.
Tecnologia complexa que substitui funcoes na memoria em tempo de
execucao.

**Usado em**: Linux Kpatch/Kgraft, sistemas militares, mainframes IBM.

### Hardware tambem e redundante

Em sistemas de missao critica:
- **2-4 fontes de alimentacao** independentes
- **Fontes ininterruptas (UPS) + gerador**
- **Discos em RAID** (dados sobrevivem se 1-2 discos falharem)
- **Multiplos chips de CPU** votando em paralelo (avionica, espacial)
- **2 placas de rede** em redundancia
- **2 datacenters** geograficamente separados

### Exemplos reais de sistemas "nunca desligados"

#### Suporte de vida (UTI)
- **Watchdog hardware**: chip dedicado que reseta o processador se
  ele travar > 100ms
- **Bateria interna**: aguenta 30+ minutos sem energia externa
- **Modo seguro fallback**: se software trava, hardware sozinho
  mantem funcoes basicas
- **Manutencao**: paciente e trocado pra outra maquina, maquina
  antiga e resetada/atualizada
- **Avioes a jato e marca-passos** seguem o mesmo modelo

#### Bolsa de valores (NYSE)
- 2 datacenters em rede privada de altissima velocidade
- Failover testado mensalmente em horario fora do mercado
- Cada maquina REINICIA periodicamente, mas o **mercado nunca para**
  (durante horario pregao)
- Apos horario, todas as maquinas podem ser atualizadas

#### Sistemas espaciais (Voyager, ISS)
- **Tripla redundancia**: 3 computadores rodam o mesmo calculo,
  votam no resultado correto
- Se 1 discorda, e desligado
- Software pode ser atualizado por upload, com rollback automatico
  se travar
- A Voyager 1 esta ha 47 anos rodando — mas seus computadores sao
  resetados pelo Sol e raios cosmicos a cada poucos meses; o
  software foi escrito pra **se recuperar sozinho** dessas falhas

#### Defesa (NORAD, sistemas militares)
- Multiplos centros de comando geograficamente separados
- Comunicacao por satelite + fibra + radio (3 canais redundantes)
- Cada centro tem geradores proprios + bunker fortificado
- Treinamento constante em cenarios "centro X cai, centro Y assume"

### O paradoxo

> "O sistema nunca desliga"

…**e uma ilusao de cima**. Por baixo, **componentes reiniciam o tempo
todo**. A engenharia consiste em **fazer essas reinicializacoes
invisiveis** ao usuario/paciente/operacao.

### Aplicado ao Oraculo

Pra clientes que rodam 24/7 numa unica maquina (caso comum em retail
trading):

#### Opcao 1 — Solo (caso atual)
- Maquina unica + auto-restart 03:00 = perfeito pra trading que nao
  opera Asia
- 1 hora de janela morta = 0 prejuizo
- Custo: zero codigo novo, 10 min de Task Scheduler

#### Opcao 2 — Profissional (futuro)
Se algum dia o cliente fosse rodar 24/7 sem nenhuma janela morta (ex:
cripto):
- Watchdog: um script Python pequeno que monitora o Oraculo e
  reinicia se travar/RAM > X
- 2 instancias paralelas (uma observa a outra)
- Mais complexo, mas e o caminho

#### Opcao 3 — Empresarial (improvavel)
Multiplos PCs operando o mesmo broker em hot standby. Ja e
overengineering pra uso individual.

### Resumo curto

> "Sistemas nunca desligados" = ilusao criada por **redundancia** +
> **failover** + **componentes reiniciam silenciosamente**.

Ninguem nunca conseguiu fazer um software/hardware unico que rode
pra sempre sem travar. O segredo e desenhar o sistema pra
**sobreviver as falhas inevitaveis** dos componentes.

Pro caso retail trader solo: **auto-restart na janela morta resolve
perfeitamente**. Voce esta aplicando o mesmo principio dos pros, so
que num escopo menor. ✓
