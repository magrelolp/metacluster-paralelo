# MetaClusterBridge — Protocolo TCP

## Visao geral

O AddOn `MetaClusterBridge.cs` expoe um TCP server em `127.0.0.1:7777`.
Clientes (Python `NTAdapter` etc) conectam via socket TCP e trocam
mensagens **JSON delimitadas por newline (`\n`)**.

**Por que TCP cru e nao WebSocket:** localhost, sem necessidade de
handshake HTTP. Mais simples, menos dependencias, mesma performance.

**Seguranca:** bind APENAS em loopback (127.0.0.1). Sem auth. NAO expor
na rede.

## Formato das mensagens

Cada mensagem eh **1 linha de texto JSON** seguida de `\n`.

### Request (client → server)

```json
{"id": 42, "method": "GetTick", "params": {"symbol": "EURUSD"}}
```

- `id`: inteiro, identificador unico do request. Server ecoa no response.
- `method`: nome do metodo (lista abaixo).
- `params`: objeto opcional com argumentos do metodo.

### Response (server → client)

Sucesso:
```json
{"id": 42, "result": {"bid": 1.0850, "ask": 1.0852, ...}}
```

Erro:
```json
{"id": 42, "error": "unknown symbol"}
```

### Notification (server → client, sem id)

Stream contínuo, nao eh resposta de request:
```json
{"method": "OnTick", "params": {"symbol": "EURUSD", "bid": 1.0850, ...}}
```

## Metodos disponiveis (Fase 2)

### Ping

Heartbeat. Retorna `{"pong": true}`. Client deve enviar a cada 30s
pra manter conexao viva.

**Request:** `{"id": 1, "method": "Ping"}`
**Response:** `{"id": 1, "result": {"pong": true}}`

### Subscribe

Inscreve em market data updates de um symbol. Server passa a enviar
**notifications `OnTick`** continuamente pra esse symbol.

**Request:** `{"id": 2, "method": "Subscribe", "params": {"symbol": "EURUSD"}}`
**Response:** `{"id": 2, "result": {"subscribed": true, "symbol": "EURUSD"}}`

Subsequente:
```
{"method": "OnTick", "params": {
  "symbol": "EURUSD",
  "time_msc": 1715620800123,
  "bid": 1.0850,
  "ask": 1.0852,
  "last": 1.0851,
  "volume": 0,
  "flags": 2
}}
```

### Unsubscribe

Cancela subscription.

**Request:** `{"id": 3, "method": "Unsubscribe", "params": {"symbol": "EURUSD"}}`
**Response:** `{"id": 3, "result": {"unsubscribed": true, "symbol": "EURUSD"}}`

### GetTick

Snapshot atual de bid/ask do symbol (nao stream).

**Request:** `{"id": 4, "method": "GetTick", "params": {"symbol": "EURUSD"}}`
**Response:**
```json
{"id": 4, "result": {
  "symbol": "EURUSD",
  "time_msc": 1715620800123,
  "bid": 1.0850,
  "ask": 1.0852,
  "last": 1.0851
}}
```

### GetSymbolInfo

Metadados do symbol (digits, point, tick_size, etc).

**Request:** `{"id": 5, "method": "GetSymbolInfo", "params": {"symbol": "EURUSD"}}`
**Response:**
```json
{"id": 5, "result": {
  "symbol": "EURUSD",
  "digits": 5,
  "point": 0.00001,
  "tick_size": 0.00001,
  "tick_value": 1.0,
  "volume_min": 0.01,
  "volume_max": 100.0,
  "volume_step": 0.01,
  "trade_stops_level": 0,
  "trade_contract_size": 100000.0,
  "bid": 1.0850,
  "ask": 1.0852
}}
```

### GetAccountInfo

Snapshot da conta ativa.

**Request:** `{"id": 6, "method": "GetAccountInfo"}`
**Response:**
```json
{"id": 6, "result": {
  "login": 0,
  "server": "Sim101",
  "balance": 100000.0,
  "equity": 100250.50,
  "profit": 250.50,
  "currency": "USD",
  "leverage": 100,
  "trade_allowed": true,
  "name": "Sim101"
}}
```

NT nao tem `login` numerico — sempre retorna 0 nesse field.

### GetTerminalInfo

Estado do NinjaTrader.

**Request:** `{"id": 7, "method": "GetTerminalInfo"}`
**Response:**
```json
{"id": 7, "result": {
  "connected": true,
  "trade_allowed": true,
  "name": "NinjaTrader 8",
  "company": "NinjaTrader",
  "path": ""
}}
```

### GetBars (placeholder)

Historico OHLC. **Ainda nao implementado** — vai retornar `{"bars": [], "note": "GetBars pending"}`. Sera implementado quando o
Engine_master.py refatorar `copy_rates_from`. Por agora `Bars.AddBarsToHistoricalDataAsync`
do NT precisa de threading cuidadoso.

## Metodos de trade (Fase 4c)

### OrderSend

Envia ordem a mercado ou pendente. `action` segue numeracao do MT5
(`TRADE_ACTION_DEAL=1`, `TRADE_ACTION_PENDING=5`, `TRADE_ACTION_SLTP=6`,
`TRADE_ACTION_REMOVE=8`, `TRADE_ACTION_CLOSE_BY=10`). `type` segue
`ORDER_TYPE_BUY=0`, `ORDER_TYPE_SELL=1`, `BUY_LIMIT=2`, `SELL_LIMIT=3`,
`BUY_STOP=4`, `SELL_STOP=5`.

**Request:**
```json
{"id": 10, "method": "OrderSend", "params": {
  "action": 1,
  "symbol": "ES JUN26",
  "volume": 1.0,
  "type": 0,
  "price": 0.0,
  "sl": 4795.0,
  "tp": 4815.0,
  "deviation": 10,
  "magic": 1100,
  "comment": "test",
  "position": 0,
  "order": 0
}}
```

**Response:**
```json
{"id": 10, "result": {
  "ok": true,
  "retcode": 10009,
  "deal": 0,
  "order": 1234567,
  "position": 1234567,
  "volume": 1.0,
  "price": 4800.25,
  "comment": "filled"
}}
```

Retcodes seguem MT5 (`10009=DONE`, `10008=PLACED`, `10010=PARTIAL`).
NT nao tem deal ticket separado — `deal=0`. `position=order` apos fill.

### GetPositions

Lista posicoes abertas. `symbol` e `ticket` sao filtros opcionais.

**Request:** `{"id": 11, "method": "GetPositions", "params": {"symbol": "ES JUN26"}}`

**Response:**
```json
{"id": 11, "result": {"positions": [
  {"ticket": 1234567, "symbol": "ES JUN26", "type": 0,
   "volume": 1.0, "price_open": 4800.25, "sl": 4795.0, "tp": 4815.0,
   "profit": 250.0, "swap": 0.0, "commission": -1.5,
   "time_msc": 1715620800123, "magic": 1100, "comment": "test",
   "price_current": 4805.25}
]}}
```

### GetOrders

Lista pending orders. Mesma assinatura do `GetPositions`.

**Request:** `{"id": 12, "method": "GetOrders", "params": {}}`

**Response:**
```json
{"id": 12, "result": {"orders": [
  {"ticket": 222333, "symbol": "ES JUN26", "type": 2,
   "volume_initial": 1.0, "volume_current": 1.0,
   "price_open": 4790.0, "sl": 4785.0, "tp": 4810.0,
   "state": 1, "time_setup_msc": 1715620800123,
   "magic": 1100, "comment": ""}
]}}
```

### ClosePosition

Fecha posicao a mercado. Use `OrderSend` com `action=1, type=oposto` ou
este atalho que faz isso internamente.

**Request:** `{"id": 13, "method": "ClosePosition", "params": {"ticket": 1234567, "volume": 0}}`

`volume=0` = fecha tudo. Caso contrario fecha partial.

**Response:** mesmo formato de `OrderSend.result`.

### ModifySLTP

Atalho pra alterar SL/TP de posicao aberta. Equivalente a `OrderSend`
com `action=6 (SLTP)`.

**Request:** `{"id": 14, "method": "ModifySLTP", "params": {"ticket": 1234567, "sl": 4798.0, "tp": 4820.0}}`

**Response:**
```json
{"id": 14, "result": {"ok": true, "retcode": 10009, "comment": "modified"}}
```

### GetHistoryDeals

Historico de execucoes em janela de tempo. `date_from` e `date_to` em
epoch milliseconds.

**Request:** `{"id": 15, "method": "GetHistoryDeals", "params": {"date_from": 1715000000000, "date_to": 1715620800000}}`

**Response:**
```json
{"id": 15, "result": {"deals": [
  {"ticket": 999, "order": 1234567, "position_id": 1234567,
   "symbol": "ES JUN26", "type": 0, "entry": 0,
   "volume": 1.0, "price": 4800.25, "profit": 250.0,
   "swap": 0.0, "commission": -1.5, "time_msc": 1715620800123,
   "magic": 1100, "comment": ""}
]}}
```

## Flags de tick (compativel com MT5)

Bit flags compostos via OR no field `flags`:
- `2` = BID mudou
- `4` = ASK mudou
- `8` = LAST mudou
- `32` = agressor BUY
- `64` = agressor SELL

NT mapeia `MarketDataType` pra esses bits. Quando ASK aumenta, agressor
foi compra (deduzido). Detalhes em `MetaClusterBridge.cs:MapFlags`.

## Reconnect

Se a conexao TCP cair (NT reiniciado, etc):
1. Client recebe `null` no `recv`
2. Client deve fechar socket e tentar reconectar a cada 2s
3. Apos reconectar, **re-subscribe** em todos os symbols anteriores
   (server nao persiste subscriptions entre conexoes)

## Heartbeat

Recomendado: client envia `Ping` a cada 30s. Server responde `pong: true`
se vivo. Sem resposta em 5s → cliente assume server morto e reconecta.

## Limites conhecidos

- TCP de localhost: latencia ~1-3ms por mensagem
- Throughput: testado ate ~5000 ticks/s sem perda (chega no que NT
  consegue gerar)
- Subscriptions multiplexadas: 1 inscricao real no NT por symbol,
  N clientes inscritos receberem broadcast da mesma fonte. Eficiente.
