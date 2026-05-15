# Agente: Boleta Faculdade Trader (MQ5)

> Arquivo: Boleta_Faculdade_Trader.mq5
> Versao: 58.0 (2473 linhas, encoding UTF-16)
> Copyright: Faculdade Trader (faculdadetrader.com)

## Visao geral

EA (Expert Advisor) para MT5 que funciona como boleta de operacao manual
com automacoes integradas. Painel de botoes no grafico + atalhos de teclado
para operar rapidamente. Inclui Cluster Engine propria, trailing stop,
breakeven killer, ordem posicionada e take no fechamento do cluster.

## Arquitetura: Ordens Assincronas

A boleta usa `OrderSendAsync()` em vez de `OrderSend()` para TODAS as
operacoes. Fluxo em duas etapas:

### Etapa 1: Entrada rapida (sem SL/TP)
```mql5
// SendOrder() linha 1912
g_ReqFast.action = TRADE_ACTION_DEAL;
g_ReqFast.sl = 0;  // sem SL
g_ReqFast.tp = 0;  // sem TP
OrderSendAsync(g_ReqFast, res);  // retorna em ~1ms
```

### Etapa 2: SL/TP aplicado DEPOIS (OnTradeTransaction)
```mql5
// OnTradeTransaction() linha 1849
// Quando servidor confirma execucao:
sltp.action = TRADE_ACTION_SLTP;
sltp.sl = openPrice +/- g_SlDist;  // sobre preco REAL
sltp.tp = openPrice +/- g_TpDist;
OrderSendAsync(sltp, sres);
```

**Vantagem**: entrada em ~1ms (vs ~50-200ms sincrono). SL/TP calculado
sobre preco real de abertura (nao teorico) evita erro 10016.

## 3 Estrategias por botao do mouse

| Botao | Estrategia | Inputs |
|-------|-----------|--------|
| Esquerdo | S1 | Inp_S1_Lot, Trigger, Step, Offset, InitialSL, InitialTP |
| Meio | S2 | Inp_S2_* |
| Direito | S3 | Inp_S3_* |

Cada estrategia tem configuracao independente de lote e trailing.

## Atalhos de teclado

| Tecla | Acao | Funcao |
|-------|------|--------|
| F | Compra a mercado | SendOrder(ORDER_TYPE_BUY) |
| G | Venda a mercado | SendOrder(ORDER_TYPE_SELL) |
| Z / SPACE | Zerar tudo | PanicClose() |
| H | BK (Breakeven Killer) | BK toggle |
| J | TF (Take no Fechamento) | TF toggle |

Usa `GetAsyncKeyState()` da user32.dll (mais rapido que OnChartEvent).

## Features principais

### BK - Breakeven Killer (linha 902)
- Toggle via tecla H
- Remove TODOS os TPs das posicoes abertas
- Monitora lucro total: se ficar negativo, fecha TUDO
- Protege lucro sem TP fixo (deixa correr enquanto positivo)
- `BK_CloseAll()`: fecha todas as posicoes via OrderSendAsync em loop
- `BK_RemoveAllTP()`: TRADE_ACTION_SLTP com tp=0 para cada posicao

### OP - Ordem Posicionada (linhas 158-178, 448)
- Arma BUY e/ou SELL em preco especifico com zona (low-high)
- `ArmOPFromLine()`: usa linha horizontal do grafico como referencia
- Quando preco entra na zona e SAI pelo outro lado, executa ordem
- Suporta "Apos" (segunda entrada apos a principal)
- Estados: Armed, WasIn, Apos

### TF - Take no Fechamento (linhas 263, 827)
- Toggle via tecla J
- Fecha posicoes quando o cluster atual fecha (CloseClusterAndFire)
- Opcao `Inp_TF_DirecaoOrdem`: so fecha na direcao do delta
  - Se delta > 0: so fecha COMPRAS (take)
  - Se delta < 0: so fecha VENDAS (take)
  - Nao fecha posicoes contra o delta (seria stop, nao take)

### CLU - Cluster Live (linhas 1265)
- Mostra delta do cluster em formacao no painel
- Botoes CLU BUY / CLU SELL: armam ordem automatica no fechamento
- Quando cluster fecha com delta na direcao armada, executa ordem
- `Inp_CluLive`: mostra delta em tempo real (desativar em alta vol)
- `Inp_CluDebug`: mostra 5 primeiros clusters para comparacao

### Trailing Stop (linhas 1298-1411)
- Por posicao individual (slots de MAX_SLOTS=50)
- Parametros: Trigger (pontos pra ativar), Step (incremento), Offset
- Roda a cada Inp_TrailInterval ms (default 300)
- Modifica SL via OrderSendAsync(TRADE_ACTION_SLTP)
- `ProcessTrailing()`: loop por todas as posicoes, checa cada slot
- `ProcessPosition()`: calcula novo SL se trigger atingido

### Stop Loss de Seguranca (linha 61)
- `Inp_SafetyStopPct`: % do saldo inicial do dia
- Se perda atinge X%, para de operar (bloqueia boleta)
- `g_DayStartBalance`: capturado no OnInit/inicio do dia

### AutoTP (linha 76)
- TP automatico por estrategia: 1x, 2x, 3x passo do trailing
- Ativado via `Inp_AutoTP`

## Cluster Engine integrada (linhas 210-1200)

A boleta tem sua PROPRIA engine de clusters, independente do Oraculo.

### Estrutura
```mql5
double g_CluOpen, g_CluClose, g_CluHigh, g_CluLow;
long   g_CluSumAsk, g_CluSumBid;
long   g_CluDelta;
int    g_CluCount;
int    g_CluCriterion;   // delta para fechar
double g_CluPriceStep;   // passo do preco
```

### Funcoes principais
- `ProcessClusterTick(MqlTick)`: processa cada tick (mesma logica do Python)
- `CloseClusterAndFire()`: fecha cluster, dispara CLU BUY/SELL/TF
- `ResetCluster()`: zera cluster para iniciar novo
- `InitClusterFromHistory()`: carrega historico ao iniciar
- `AddVolumeToLevel()`: acumula volume por nivel
- `CalculatePOC()`: calcula Point of Control
- `CheckCluTriggers()`: verifica se CLU/TF devem disparar

### GAMMA_SYNC_EVENT (linha 1435)
Evento customizado para sincronizar com indicador externo (Gamma).
Salva estado dos botoes, re-inicializa clusters, restaura estado.

## Configuracoes gerais

| Input | Default | Descricao |
|-------|---------|-----------|
| Inp_Slippage | 10 | Slippage maximo em pontos |
| Inp_TrailInterval | 300 | Intervalo do trailing em ms |
| Inp_MaxPositions | 50 | Max posicoes simultaneas |
| Inp_LotIncrement | 0.01 | Incremento dos botoes +/- |
| Inp_LotPadrao | 0.0 | Lote no modo OFF |
| Inp_Moeda | BRL | Moeda local para conversao |
| Inp_SafetyStopPct | 0 | Stop diario (% saldo, 0=off) |

## Conversao de moeda

- Busca cotacao USD/BRL (ou outra) via wininet.dll (HTTP)
- Funcao `DownloadURL_DLL()`: GET HTTP para API de cotacao
- Mostra valores em R$, EUR, GBP, JPY, etc no painel
- `GetCurrencySymbol()`: retorna simbolo da moeda

## Licenciamento

- Input `Inp_EmailLicenca`: email para validar
- `ValidarLicenca()`: HTTP request para servidor da Faculdade Trader
- `ValidarLicencaComCache()`: cache local para nao validar a cada init
- `SaveLicenseCache()` / `IsLicenseCacheValid()`: persistencia
- Se invalido: `g_Bloqueada = true`, boleta nao envia ordens

## DLLs importadas

| DLL | Funcoes | Uso |
|-----|---------|-----|
| wininet.dll | InternetOpenW, InternetOpenUrlW, InternetReadFile, InternetCloseHandle | HTTP requests (licenca, cotacao) |
| shell32.dll | ShellExecuteW | Abrir URLs no navegador |
| user32.dll | GetAsyncKeyState | Leitura de teclas (mais rapido que eventos) |

## OnChartEvent (linha 1424)

Processa cliques nos botoes do painel:
- BTN_BUY / BTN_SELL: compra/venda a mercado
- BTN_STRAT1/2/3: alterna estrategia
- BTN_LOT_UP/DOWN: ajusta lote
- BTN_ZERO: zera posicoes
- BTN_BK: toggle breakeven killer
- BTN_OP_BUY/SELL: arma ordem posicionada
- BTN_CLU_BUY/SELL: arma cluster buy/sell
- BTN_TF: toggle take no fechamento
- BTN_ATL: toggle auto trailing
- GAMMA_SYNC_EVENT: sincronizacao com indicador

## Performance

- OnTick: atualiza cache bid/ask/spread, processa cluster tick,
  verifica OP (ordem posicionada), atualiza painel
- OnTimer: trailing stop (a cada TrailInterval ms), teclas (GetAsyncKeyState),
  BK check, contagem de posicoes
- OrderSendAsync: ~1ms por ordem (vs 50-200ms sincrono)
- Trailing em slots fixos (MAX_SLOTS=50): O(n_posicoes) por timer

## Relacao com o Oraculo

| Aspecto | Boleta MQ5 | Oraculo Python |
|---------|-----------|----------------|
| Cluster Engine | Propria (dentro do EA) | super_terminal.py |
| Execucao | Dentro do MT5 (rapida) | Via mt5 Python lib (mais lenta) |
| Visual | Painel simples (botoes) | Grafico completo (footprint) |
| Estrategias | 3 fixas (trailing) | Ilimitadas (conditions, forming) |
| BK/TF/OP | Sim | Nao (usa outro modelo) |
| Backtest | Nao | Morpheus.py |

A boleta e para EXECUCAO RAPIDA manual. O Oraculo e para ANALISE e
execucao automatica baseada em estrategias complexas.

## Arquivos relacionados

- Boleta_Faculdade_Trader.mq5 (este arquivo)
- order_executor.py (Oraculo usa logica similar: SL/TP por distancia)
