# MetaCluster Bridge pra NinjaTrader 8

Integracao do MetaCluster (Python) com NinjaTrader 8 via 2 componentes:

1. **`MetaClusterBridge.cs`** — AddOn que abre TCP server em `127.0.0.1:7777`
2. **`MetaClusterTickRelay.cs`** — Indicator que captura ticks e relaya pro AddOn

Os ticks chegam no MetaCluster Python via TCP. Ver [PROTOCOL.md](PROTOCOL.md) pro
protocolo de comunicacao.

## Pre-requisitos

- **NinjaTrader 8** (qualquer versao — Free, Lifetime, ou aluguel)
- **Sim101** (gratis com Kinetick) OU broker real conectado
- Sem internet necessaria — tudo roda em localhost

## Instalacao

### Passo 1 — Copiar os 2 arquivos pra pastas DIFERENTES

Localize a pasta do NinjaTrader 8 nos Documentos do Windows:
```
C:\Users\<seu_usuario>\Documents\NinjaTrader 8\bin\Custom\
```

Dentro dela tem subpastas. Copiar cada arquivo pra pasta CORRETA:

| Arquivo | Pasta de destino |
|---------|-----------------|
| `MetaClusterBridge.cs` | `bin\Custom\AddOns\` |
| `MetaClusterTickRelay.cs` | `bin\Custom\Indicators\` |

Caminhos finais esperados:
```
C:\Users\<seu_usuario>\Documents\NinjaTrader 8\bin\Custom\AddOns\MetaClusterBridge.cs
C:\Users\<seu_usuario>\Documents\NinjaTrader 8\bin\Custom\Indicators\MetaClusterTickRelay.cs
```

### Passo 2 — Compilar (automatico ao reiniciar NT)

1. **Feche** o NinjaTrader 8 completamente
2. **Reabra** o NT
3. NT compila ambos automaticamente
4. Verifique em **Tools → NinjaScript Editor → Errors** se compilou sem erros
5. Verifique no **Output Window** (Tools → Output Window) que aparece:
   ```
   [METACLUSTER-BRIDGE] Server listening on 127.0.0.1:7777
   ```

### Passo 3 — Adicionar o Indicator nos charts (CRITICO)

**Por que isso eh necessario:** O AddOn nao pode receber ticks individuais
sozinho (limitacao da API do NT8). Quem captura ticks eh o Indicator
`MetaClusterTickRelay`. **Sem o indicator no chart, nao chega tick algum.**

Pra cada symbol que voce quer streamar pro MetaCluster:

1. Abra um chart do symbol (ex: ES JUN26, NQ JUN26, EURUSD, etc)
2. Botao direito no chart → **Indicators...**
3. Procure "**MetaCluster Tick Relay**" na lista, selecione
4. Clique **Apply** (ou **OK**)
5. Confirme no Output Window que aparece:
   ```
   [METACLUSTER-RELAY] active on ES JUN26
   ```
6. Apos alguns segundos (ou imediatamente se o mercado esta ativo):
   ```
   [METACLUSTER-RELAY] FIRST tick captured on ES JUN26: type=Last price=...
   ```

**O indicator NAO desenha nada no chart** — eh invisivel. Apenas relaya
os ticks pro AddOn TCP.

### Passo 3.5 — Habilitar Tick Replay no chart (pra ter HISTORICO)

Sem Tick Replay, MetaCluster so recebe ticks LIVE — sem historico do dia.
Com Tick Replay habilitado, NT alimenta o indicator com os ticks
historicos do dia E live, em ordem cronologica.

**Como habilitar:**

1. **Pre-requisito**: baixar Tick Replay data do server.
   - Menu **Tools → Historical Data → Download...**
   - Seleciona o symbol (ex: ES JUN26)
   - Em "Type", marca **Tick Replay**
   - Range: o periodo que voce quer historico (ex: ultimas 24h)
   - Clica **Download**. Espera baixar (pode demorar minutos).

2. **No chart**, botao direito → **Data Series...**
   - Procure a opcao **Tick Replay**
   - Marque como **On** (ativada)
   - Clique OK
3. Chart vai recarregar. No **Output Window** vai aparecer:
   ```
   [METACLUSTER-RELAY] HISTORICO inicio em ES JUN26: type=Last ...
   [METACLUSTER-BRIDGE] sent N historic ticks for ES JUN26
   [METACLUSTER-RELAY] State=Realtime ... (Tick Replay ATIVO — OK)
   [METACLUSTER-RELAY] LIVE inicio em ES JUN26: ...
   ```

4. Quando voce abrir o MetaCluster (modo NT), ele vai receber todos os
   ticks historicos do Bridge ANTES de comecar live → forma todos os
   clusters do dia ate o forming, igual MetaTrader.

**Sem Tick Replay**: voce ainda tem cluster live, mas comeca do zero
ao abrir o app. O buffer interno do Bridge so acumula ticks DEPOIS que
o indicator foi anexado no chart.

### Passo 4 — (OPCIONAL) Default Template pra automatizar

Pra que todos os charts NOVOS ja venham com o indicator anexado
automaticamente:

1. No chart que voce ja adicionou o indicator
2. Botao direito → **Templates → Save**
3. No popup, marque **Default** e clique Save
4. Daqui pra frente, **todo chart novo** vem com o indicator ja anexado

## Validacao do setup

Teste rapido via PowerShell sem precisar do MetaCluster:

```powershell
$client = New-Object System.Net.Sockets.TcpClient
$client.Connect("127.0.0.1", 7777)
$stream = $client.GetStream()
$writer = New-Object System.IO.StreamWriter($stream)
$writer.WriteLine('{"id":1,"method":"Ping"}')
$writer.Flush()
Start-Sleep -Milliseconds 200
$reader = New-Object System.IO.StreamReader($stream)
$reader.ReadLine()
$client.Close()
```

Deve imprimir: `{"id":1,"result":{"pong":true}}`

Teste completo via Python:
```powershell
cd "ORACULO SETUP"
python ninjatrader/test_nt_adapter.py "ES JUN26"
```

Espera 30s coletando ticks. Se o indicator esta no chart e mercado ativo,
voce vera o buffer enchendo:
```
[ 3s] 47 ticks no buffer (47 novos)
[ 6s] 92 ticks no buffer (92 novos)
...
```

## Desinstalacao

1. Feche o NinjaTrader 8
2. Delete `MetaClusterBridge.cs` de `bin\Custom\AddOns\`
3. Delete `MetaClusterTickRelay.cs` de `bin\Custom\Indicators\`
4. Reabra o NT

## Troubleshooting

### "Server listening on 127.0.0.1:7777" NAO aparece

- AddOn nao compilou. Veja **Tools → NinjaScript Editor → Errors**.
- Outro processo esta usando a porta 7777. Feche todas as instancias do NT
  e reabra.

### "FIRST tick captured" NAO aparece

- Indicator nao foi adicionado no chart, ou foi removido.
- Symbol no chart eh diferente do que voce passou no `test_nt_adapter`.
- Mercado fechado / Playback nao esta tocando.
- Verifique no **Output Window** se aparece `[METACLUSTER-RELAY] active on <symbol>`.

### Indicator nao aparece na lista "Indicators..."

- Indicator nao compilou. Veja **Tools → NinjaScript Editor → Errors**.
- Arquivo `.cs` nao esta na pasta correta (`bin\Custom\Indicators\`).

### Buffer Python continua zero mesmo com ticks no NT

- Verifique que o `test_nt_adapter.py` esta passando o **nome exato** do
  symbol. NT mostra "ES JUN26" — voce passou "ES 06-26"? Confira no log
  do AddOn qual symbol o Subscribe esta registrando.
- TCP esta conectando: voce ve `client connected from ...` no Output Window?

## Arquitetura

```
NinjaTrader 8 (processo)
├── MetaClusterBridge (AddOnBase, singleton Instance)
│   ├── TcpListener (127.0.0.1:7777)
│   ├── ClientSession × N (TCP per cliente Python)
│   └── MarketDataSub × M (lista de listeners por symbol)
│
└── MetaClusterTickRelay × K (Indicator instances, 1 por chart)
    └── OnMarketData(e) → Bridge.Instance.PushTick(...)
                          ↓
                  MarketDataSub.BroadcastTick(...)
                          ↓
                  ClientSession.EnqueueSend(json)
                          ↓
                       TCP socket
                          ↓
                  Python NTAdapter (cliente)
```

## Limitacoes atuais (Fase 3)

- **Apenas leitura.** Order send/modify/close vem na Fase 4.
- **GetBars eh placeholder** — retorna vazio. `delta_ideal.py` usa
  e tem fallback.
- **Precisa de chart aberto por symbol** — limitacao do design Indicator.
  Pode-se contornar usando Default Template (ver Passo 4) ou Workspace
  salvo.

## Versao

`v0.2 (Fase 3)` — Indicator-based tick capture + AddOn TCP server
