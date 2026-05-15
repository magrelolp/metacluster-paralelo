// =============================================================================
// MetaClusterBridge.cs
// AddOn pro NinjaTrader 8 que expoe TCP server local pra integrar com o
// MetaCluster (Python).
//
// Protocolo: JSON linha-a-linha (newline-delimited JSON) em localhost:7777.
// Ver PROTOCOL.md pra spec completa.
//
// Instalacao:
//   1. Copie este arquivo pra: Documents\NinjaTrader 8\bin\Custom\AddOns\
//   2. Reinicie o NinjaTrader 8
//   3. NT vai compilar o AddOn automaticamente (Roslyn embarcado).
//   4. Menu Tools deve mostrar item "MetaCluster Bridge" — clique pra
//      ativar/desativar o server. Por padrao o server inicia junto com NT.
//   5. Verifique no Output (NinjaTrader → Tools → Output Window) se ha
//      logs "[METACLUSTER-BRIDGE] Server listening on 127.0.0.1:7777".
//
// Por que TCP cru e nao WebSocket: NT8 roda em .NET Framework 4.x.
// WebSocket server-side precisa de HttpListener + handshake — overhead
// grande. Como o cliente Python esta na mesma maquina (localhost),
// TCP cru com JSON linha-a-linha eh mais simples e igualmente rapido.
//
// Seguranca: bind APENAS em 127.0.0.1 (loopback). Sem auth porque eh
// localhost — qualquer processo na maquina ja teria acesso. NAO expor
// na rede externa nem mudar pra 0.0.0.0.
// =============================================================================

using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using NinjaTrader.Cbi;
using NinjaTrader.Code;
using NinjaTrader.Data;
using NinjaTrader.NinjaScript;
using NinjaTrader.NinjaScript.AddOns;

namespace NinjaTrader.NinjaScript.AddOns
{
    public class MetaClusterBridge : AddOnBase
    {
        // ----- Config -----
        private const int LISTEN_PORT = 7777;
        private const string TAG = "[METACLUSTER-BRIDGE]";

        // ----- Singleton -----
        // O Indicator MetaClusterTickRelay captura ticks via
        // OnMarketData(MarketDataEventArgs) — API que SO funciona em
        // Indicator/Strategy — e chama `Instance.PushTick(...)`.
        // AddOnBase nao tem acesso a esse event, por isso o Indicator
        // intermediario eh necessario.
        internal static MetaClusterBridge Instance { get; private set; }

        // ----- TCP server state -----
        private TcpListener listener;
        private CancellationTokenSource cts;
        private Task acceptTask;
        private readonly List<ClientSession> clients = new List<ClientSession>();
        private readonly object clientsLock = new object();

        // ----- Subscriptions (instrumento -> contagem de clientes) -----
        // Mantemos um unico market data handler por instrumento e
        // multiplexamos pros clientes inscritos. Quando o ultimo cliente
        // desinscreve, removemos o handler.
        private readonly Dictionary<string, MarketDataSub> subs =
            new Dictionary<string, MarketDataSub>();
        private readonly object subsLock = new object();

        protected override void OnStateChange()
        {
            if (State == State.SetDefaults)
            {
                Name = "MetaCluster Bridge";
                Description = "TCP server pra integrar com MetaCluster Python";
            }
            else if (State == State.Configure)
            {
                Instance = this;
                StartServer();
            }
            else if (State == State.Terminated)
            {
                StopServer();
                Instance = null;
            }
        }

        // =====================================================================
        // PushTick: ponto de entrada chamado pelo Indicator MetaClusterTickRelay
        // a cada tick LIVE capturado via OnMarketData. Broadcast pros TCP
        // clients subscribed naquele symbol + adiciona ao buffer historico.
        // =====================================================================
        internal void PushTick(string symbol, double bid, double ask,
                                 double last, long volume, int flags,
                                 long timeMsc)
        {
            MarketDataSub sub;
            lock (subsLock)
            {
                if (!subs.TryGetValue(symbol, out sub)) return;
            }
            sub.BroadcastTick(symbol, bid, ask, last, volume, flags, timeMsc);
        }

        // =====================================================================
        // PushTickHistorical: chamado pelo Indicator durante State.Historical
        // (Tick Replay). SO armazena no buffer; NAO faz broadcast pra clientes.
        // Motivo: Tick Replay reproduz ate centenas de milhares de ticks em
        // poucos segundos — broadcast estouraria a send queue dos clientes.
        // Clientes recebem o buffer historico em batch quando OnRelayHistoricalEnd
        // eh chamado (transicao Historical → Realtime).
        // =====================================================================
        internal void PushTickHistorical(string symbol, double bid, double ask,
                                          double last, long volume, int flags,
                                          long timeMsc)
        {
            MarketDataSub sub;
            lock (subsLock)
            {
                if (!subs.TryGetValue(symbol, out sub))
                {
                    // Indicator pode ter rodado ANTES de qualquer cliente
                    // se inscrever. Criamos o sub on-demand pra nao perder
                    // os ticks historicos.
                    var instrument = Instrument.GetInstrument(symbol);
                    if (instrument == null) return;
                    sub = new MarketDataSub(instrument, this);
                    subs[symbol] = sub;
                }
            }
            sub.StoreHistoricalTick(symbol, bid, ask, last, volume,
                                      flags, timeMsc);
        }

        // =====================================================================
        // OnRelayHistoricalEnd: chamado pelo Indicator quando State muda
        // de Historical → Realtime. Bridge entao envia o buffer historico
        // acumulado pros clientes ja conectados (que estavam esperando)
        // e marca o sub como "synced" pra que live ticks comecem a chegar.
        // =====================================================================
        internal void OnRelayHistoricalEnd(string symbol, int historicalCount)
        {
            MarketDataSub sub;
            lock (subsLock)
            {
                if (!subs.TryGetValue(symbol, out sub)) return;
            }
            Log($"Historical end on {symbol}: {historicalCount} ticks. "
                + "Enviando buffer pros clientes conectados.");
            sub.FlushHistoricalToListeners(symbol);
        }

        // =====================================================================
        // Server lifecycle
        // =====================================================================

        private void StartServer()
        {
            try
            {
                listener = new TcpListener(IPAddress.Loopback, LISTEN_PORT);
                listener.Start();
                cts = new CancellationTokenSource();
                acceptTask = Task.Run(() => AcceptLoop(cts.Token));
                Log($"Server listening on 127.0.0.1:{LISTEN_PORT}");
            }
            catch (Exception ex)
            {
                Log($"FAILED to start server: {ex.Message}", true);
            }
        }

        private void StopServer()
        {
            try
            {
                cts?.Cancel();
                listener?.Stop();
                lock (clientsLock)
                {
                    foreach (var c in clients) c.Close();
                    clients.Clear();
                }
                lock (subsLock)
                {
                    foreach (var s in subs.Values) s.Unsubscribe();
                    subs.Clear();
                }
                Log("Server stopped");
            }
            catch (Exception ex)
            {
                Log($"error stopping: {ex.Message}", true);
            }
        }

        private async Task AcceptLoop(CancellationToken token)
        {
            while (!token.IsCancellationRequested)
            {
                try
                {
                    var tcp = await listener.AcceptTcpClientAsync();
                    var session = new ClientSession(tcp, this);
                    lock (clientsLock) clients.Add(session);
                    Log($"client connected from {tcp.Client.RemoteEndPoint}");
                    _ = Task.Run(() => session.Run(token));
                }
                catch (ObjectDisposedException) { break; }
                catch (Exception ex)
                {
                    Log($"accept error: {ex.Message}", true);
                    await Task.Delay(500);
                }
            }
        }

        internal void OnClientDisconnect(ClientSession session)
        {
            lock (clientsLock) clients.Remove(session);
            // Decrementa subscriptions desse cliente.
            lock (subsLock)
            {
                foreach (var sym in session.SubscribedSymbols.ToList())
                {
                    UnsubscribeMarketData(sym, session);
                }
            }
            Log("client disconnected");
        }

        // =====================================================================
        // Market data multiplexing
        // =====================================================================

        internal bool SubscribeMarketData(string symbol, ClientSession session)
        {
            // FIX CRITICO: a chave do dict TEM que ser Instrument.FullName,
            // nao o string que o cliente Python enviou. NT8 tem aliasing
            // de symbols (ex: cliente envia "ES 06-26" e NT resolve pro
            // instrument cujo FullName eh "ES JUN26"). Indicator
            // MetaClusterTickRelay chama PushTick com Instrument.FullName.
            // Sem essa normalizacao, PushTick procura "ES JUN26" mas o
            // dict tem "ES 06-26" → return silencioso → ticks descartados.
            var instrument = Instrument.GetInstrument(symbol);
            if (instrument == null)
            {
                Log($"unknown symbol: {symbol}", true);
                return false;
            }
            string key = instrument.FullName;
            lock (subsLock)
            {
                if (!subs.TryGetValue(key, out var sub))
                {
                    sub = new MarketDataSub(instrument, this);
                    sub.Subscribe();
                    subs[key] = sub;
                }
                sub.AddListener(session);
                session.SubscribedSymbols.Add(key);
            }
            if (key != symbol)
            {
                Log($"Subscribe alias: '{symbol}' → '{key}' (FullName)");
            }
            return true;
        }

        // Conta de ticks no buffer historico (pra Subscribe response).
        internal int GetBufferCount(string symbolKey)
        {
            lock (subsLock)
            {
                if (subs.TryGetValue(symbolKey, out var sub))
                    return sub.BufferCount;
            }
            return 0;
        }

        // Envia buffer historico pra um cliente especifico via TCP.
        // Chamado pelo HandleSubscribe apos AddListener.
        internal void SendHistoricBuffer(string symbolKey,
                                          ClientSession session)
        {
            MarketDataSub sub;
            lock (subsLock)
            {
                if (!subs.TryGetValue(symbolKey, out sub)) return;
            }
            // Roda em task separada pra nao bloquear o socket recv thread
            // do cliente (que esta processando o request Subscribe).
            Task.Run(() =>
            {
                try { sub.SendBufferTo(session, symbolKey); }
                catch (Exception ex)
                {
                    Log($"SendHistoricBuffer error: {ex.Message}", true);
                }
            });
        }

        internal void UnsubscribeMarketData(string symbol, ClientSession session)
        {
            // Resolve pra FullName (mesmo trato do Subscribe). Se o
            // instrument nao existe mais, cai no fallback do nome cru.
            var instrument = Instrument.GetInstrument(symbol);
            string key = instrument != null ? instrument.FullName : symbol;
            // Coleta o sub a ser desinscrito SOB o lock, mas chama
            // sub.Unsubscribe() FORA do lock. Evita re-entrancia caso o
            // event handler `-=` bloqueie em evento in-flight do NT.
            MarketDataSub toUnsubscribe = null;
            lock (subsLock)
            {
                if (subs.TryGetValue(key, out var sub))
                {
                    sub.RemoveListener(session);
                    session.SubscribedSymbols.Remove(key);
                    if (sub.ListenerCount == 0)
                    {
                        subs.Remove(key);
                        toUnsubscribe = sub;
                    }
                }
            }
            toUnsubscribe?.Unsubscribe();
        }

        // =====================================================================
        // Logging
        // =====================================================================

        internal void Log(string msg, bool err = false)
        {
            try
            {
                NinjaTrader.Code.Output.Process(
                    $"{TAG} {msg}",
                    err ? PrintTo.OutputTab2 : PrintTo.OutputTab1);
            }
            catch { /* swallow */ }
        }
    }

    // =========================================================================
    // MarketDataSub: 1 inscricao real no NT por instrumento, multiplexado
    // pros N clientes que quiserem aquele simbolo.
    // =========================================================================

    // =========================================================================
    // TickRecord: snapshot leve dum tick (pra buffer historico no Bridge).
    // =========================================================================
    internal struct TickRecord
    {
        public double Bid;
        public double Ask;
        public double Last;
        public long Volume;
        public int Flags;
        public long TimeMsc;
    }

    internal class MarketDataSub
    {
        // Buffer historico — preserva ticks ate cliente Python conectar.
        // ES futures @ ~16 ticks/s × 3600s × 9h = ~520k ticks. Limite 500k
        // cobre ~9h de pregao (manha + tarde US). ~25-30 bytes por record
        // em RAM = ~15MB por symbol. Aceitavel.
        private const int MAX_BUFFER = 500000;

        private readonly Instrument instrument;
        private readonly MetaClusterBridge bridge;
        private readonly List<ClientSession> listeners = new List<ClientSession>();
        private readonly object lk = new object();
        private bool firstTickLogged = false;
        // Buffer circular de ticks. LinkedList tem O(1) pra add/remove
        // ambas pontas e iteracao linear.
        private readonly LinkedList<TickRecord> tickBuffer =
            new LinkedList<TickRecord>();
        private readonly object bufLock = new object();

        public int ListenerCount { get { lock (lk) return listeners.Count; } }
        public int BufferCount { get { lock (bufLock) return tickBuffer.Count; } }

        public MarketDataSub(Instrument inst, MetaClusterBridge br)
        {
            instrument = inst;
            bridge = br;
        }

        // Subscribe/Unsubscribe sao no-op aqui — o stream de ticks vem
        // do Indicator MetaClusterTickRelay (que precisa estar no chart
        // do symbol). MarketDataSub mantem apenas a lista de listeners
        // (TCP clients) e faz broadcast quando recebe PushTick.
        public void Subscribe()
        {
            bridge.Log($"registered listener for {instrument.FullName} — "
                        + "aguardando ticks do Indicator MetaClusterTickRelay "
                        + "(precisa estar adicionado no chart desse symbol)");
        }

        public void Unsubscribe()
        {
            bridge.Log($"unregistered listener for {instrument.FullName}");
        }

        public void AddListener(ClientSession s)
        {
            lock (lk) { if (!listeners.Contains(s)) listeners.Add(s); }
        }

        public void RemoveListener(ClientSession s)
        {
            lock (lk) listeners.Remove(s);
        }

        // StoreHistoricalTick: usado pelo PushTickHistorical do Bridge.
        // SO armazena no buffer; nao broadcast.
        public void StoreHistoricalTick(string symbol, double bid, double ask,
                                          double last, long volume, int flags,
                                          long timeMsc)
        {
            lock (bufLock)
            {
                tickBuffer.AddLast(new TickRecord
                {
                    Bid = bid, Ask = ask, Last = last,
                    Volume = volume, Flags = flags, TimeMsc = timeMsc
                });
                while (tickBuffer.Count > MAX_BUFFER)
                    tickBuffer.RemoveFirst();
            }
        }

        // FlushHistoricalToListeners: chamado quando Indicator passa
        // de Historical → Realtime. Envia o buffer acumulado pra todos
        // os listeners atualmente conectados (que ainda nao receberam).
        public void FlushHistoricalToListeners(string symbol)
        {
            List<ClientSession> snapshot;
            lock (lk) snapshot = new List<ClientSession>(listeners);
            foreach (var l in snapshot)
            {
                try { SendBufferTo(l, symbol); }
                catch (Exception ex)
                {
                    bridge.Log($"Flush error: {ex.Message}", true);
                }
            }
        }

        // Envia o buffer historico pra um cliente novo. Chamado pelo
        // HandleSubscribe APOS AddListener. Envia 1 mensagem
        // "OnHistoryBegin", todos os ticks como "OnTick" normais, e
        // termina com "OnHistoryEnd". Cliente Python sabe quando o
        // historico terminou pra comecar processamento.
        public void SendBufferTo(ClientSession s, string symbol)
        {
            TickRecord[] snapshot;
            lock (bufLock)
            {
                snapshot = new TickRecord[tickBuffer.Count];
                tickBuffer.CopyTo(snapshot, 0);
            }
            if (snapshot.Length == 0) return;
            // Sinaliza inicio
            s.EnqueueSend("{\"method\":\"OnHistoryBegin\",\"params\":{"
                + $"\"symbol\":\"{symbol}\","
                + $"\"count\":{snapshot.Length}" + "}}");
            // Envia ticks. EnqueueSend eh O(1), thread-safe.
            for (int i = 0; i < snapshot.Length; i++)
            {
                var t = snapshot[i];
                string json = "{\"method\":\"OnTick\",\"params\":{"
                    + $"\"symbol\":\"{symbol}\","
                    + $"\"time_msc\":{t.TimeMsc},"
                    + $"\"bid\":{Inv(t.Bid)},"
                    + $"\"ask\":{Inv(t.Ask)},"
                    + $"\"last\":{Inv(t.Last)},"
                    + $"\"volume\":{t.Volume},"
                    + $"\"flags\":{t.Flags}"
                    + "}}";
                s.EnqueueSend(json);
            }
            // Sinaliza fim do historico — cliente sabe que daqui pra
            // frente tudo eh live.
            s.EnqueueSend("{\"method\":\"OnHistoryEnd\",\"params\":{"
                + $"\"symbol\":\"{symbol}\"" + "}}");
            bridge.Log($"sent {snapshot.Length} historic ticks "
                        + $"for {symbol}");
        }

        // =====================================================================
        // BroadcastTick: chamado pelo MetaClusterBridge.PushTick (que por sua
        // vez eh chamado pelo Indicator MetaClusterTickRelay.OnMarketData).
        // Tambem armazena no buffer historico pra novos clientes que se
        // conectarem depois pegarem historico completo.
        // =====================================================================
        public void BroadcastTick(string symbol, double bid, double ask,
                                    double last, long volume, int flags,
                                    long timeMsc)
        {
            // 1. Adiciona ao buffer historico (circular FIFO).
            lock (bufLock)
            {
                tickBuffer.AddLast(new TickRecord
                {
                    Bid = bid, Ask = ask, Last = last,
                    Volume = volume, Flags = flags, TimeMsc = timeMsc
                });
                while (tickBuffer.Count > MAX_BUFFER)
                    tickBuffer.RemoveFirst();
            }

            if (!firstTickLogged)
            {
                firstTickLogged = true;
                bridge.Log($"FIRST TICK relayed for {symbol}: "
                            + $"bid={bid} ask={ask} last={last} vol={volume}");
            }
            try
            {
                string json = "{\"method\":\"OnTick\",\"params\":{"
                    + $"\"symbol\":\"{symbol}\","
                    + $"\"time_msc\":{timeMsc},"
                    + $"\"bid\":{Inv(bid)},"
                    + $"\"ask\":{Inv(ask)},"
                    + $"\"last\":{Inv(last)},"
                    + $"\"volume\":{volume},"
                    + $"\"flags\":{flags}"
                    + "}}";

                List<ClientSession> snapshot;
                lock (lk) snapshot = new List<ClientSession>(listeners);
                foreach (var l in snapshot) l.EnqueueSend(json);
            }
            catch (Exception ex)
            {
                bridge.Log($"BroadcastTick error: {ex.Message}", true);
            }
        }

        private static string Inv(double d)
        {
            return d.ToString("0.#########",
                System.Globalization.CultureInfo.InvariantCulture);
        }
    }

    // =========================================================================
    // ClientSession: handler de UMA conexao TCP. Le linhas JSON, processa
    // request, manda resposta. Tambem mantem fila de notificacoes (ticks)
    // que sao enviadas async pra nao bloquear o emitter.
    // =========================================================================

    internal class ClientSession
    {
        // Capacity da send queue. 600k suporta enviar o buffer historico
        // completo (500k ticks) sem estourar — Tick Replay dispara
        // FlushHistoricalToListeners que enfileira tudo de uma vez.
        // Cada msg ~120 bytes → ~70MB peak RAM por client. Aceitavel.
        private const int SEND_QUEUE_CAPACITY = 600000;

        private readonly TcpClient tcp;
        private readonly MetaClusterBridge bridge;
        private NetworkStream stream;
        private StreamReader reader;
        private StreamWriter writer;
        public HashSet<string> SubscribedSymbols { get; } = new HashSet<string>();
        private volatile bool closed = false;

        // Fila async pra desacoplar o thread do NT (que dispara ticks)
        // do socket send (que pode bloquear se cliente lento). Sem isso,
        // um cliente lento atrasa o handler de ticks do NT pra TODOS os
        // simbolos. Thread dedicada de send drena a fila.
        private readonly BlockingCollection<string> sendQueue =
            new BlockingCollection<string>(
                new ConcurrentQueue<string>(), SEND_QUEUE_CAPACITY);
        private Task sendTask;

        public ClientSession(TcpClient t, MetaClusterBridge b)
        {
            tcp = t;
            bridge = b;
        }

        public async Task Run(CancellationToken token)
        {
            try
            {
                stream = tcp.GetStream();
                reader = new StreamReader(stream, Encoding.UTF8);
                writer = new StreamWriter(stream, new UTF8Encoding(false))
                {
                    AutoFlush = false,
                    NewLine = "\n"
                };

                // Inicia thread de send em paralelo com loop de recv
                sendTask = Task.Run(() => SendLoop(token));

                while (!token.IsCancellationRequested && !closed)
                {
                    string line = await reader.ReadLineAsync();
                    if (line == null) break;
                    line = line.Trim();
                    if (line.Length == 0) continue;
                    HandleRequest(line);
                }
            }
            catch (Exception ex)
            {
                bridge.Log($"session error: {ex.Message}", true);
            }
            finally
            {
                Close();
                bridge.OnClientDisconnect(this);
            }
        }

        public void EnqueueSend(string json)
        {
            // NUNCA bloqueia o caller (thread do NT no caso de ticks).
            // Se a fila esta cheia (cliente muito lento), descarta a
            // mensagem e marca close pra disconnect via SendLoop.
            if (closed) return;
            if (!sendQueue.TryAdd(json))
            {
                bridge.Log("send queue full — disconnecting slow client",
                            true);
                closed = true;
                try { sendQueue.CompleteAdding(); } catch { }
            }
        }

        private void SendLoop(CancellationToken token)
        {
            // Thread dedicada que drena a fila e escreve no socket.
            // Bloqueio aqui afeta SO esta session, nunca o NT.
            try
            {
                foreach (var json in sendQueue.GetConsumingEnumerable(token))
                {
                    if (closed) break;
                    // Guard contra null (BlockingCollection<string> aceita
                    // null; foreach `var json` poderia receber null em race
                    // conditions de disconnect → ArgumentNullException no
                    // WriteLine). "Value cannot be null" no Tab2 do user
                    // era este caso.
                    if (json == null) continue;
                    if (writer == null) break;
                    try
                    {
                        writer.WriteLine(json);
                        writer.Flush();
                    }
                    catch (ObjectDisposedException)
                    {
                        // Socket/stream ja fechado — sai limpo.
                        closed = true;
                        break;
                    }
                    catch (Exception ex)
                    {
                        bridge.Log($"send error: {ex.Message}", true);
                        closed = true;
                        break;
                    }
                }
            }
            catch (OperationCanceledException) { /* shutdown */ }
            catch (ObjectDisposedException) { /* sendQueue disposed */ }
            catch (InvalidOperationException) { /* sendQueue completed */ }
            catch (Exception ex)
            {
                bridge.Log($"send loop error: {ex.Message}", true);
            }
        }

        public void Close()
        {
            closed = true;
            try { sendQueue.CompleteAdding(); } catch { }
            try { writer?.Dispose(); } catch { }
            try { reader?.Dispose(); } catch { }
            try { tcp?.Close(); } catch { }
            try { sendQueue.Dispose(); } catch { }
        }

        // =====================================================================
        // Request dispatcher: parse minimo, sem deps externas.
        // Formato: {"id":N,"method":"X","params":{...}}
        // Resposta: {"id":N,"result":{...}} OU {"id":N,"error":"msg"}
        //
        // Parser eh "best effort" — JSON manual sem libs externas pra
        // evitar dependencias. Funciona pra mensagens simples (que e o
        // nosso caso). Se algum metodo precisar JSON complexo, considere
        // adicionar Newtonsoft.Json (ja vem com NT8).
        // =====================================================================

        private void HandleRequest(string line)
        {
            int id = ParseId(line);
            string method = ParseMethod(line);
            try
            {
                switch (method)
                {
                    case "Ping":
                        SendResult(id, "{\"pong\":true}");
                        break;
                    case "Subscribe":
                        HandleSubscribe(id, line);
                        break;
                    case "Unsubscribe":
                        HandleUnsubscribe(id, line);
                        break;
                    case "GetTick":
                        HandleGetTick(id, line);
                        break;
                    case "GetSymbolInfo":
                        HandleGetSymbolInfo(id, line);
                        break;
                    case "GetAccountInfo":
                        HandleGetAccountInfo(id);
                        break;
                    case "GetTerminalInfo":
                        HandleGetTerminalInfo(id);
                        break;
                    case "GetBars":
                        HandleGetBars(id, line);
                        break;
                    case "OrderSend":
                        HandleOrderSend(id, line);
                        break;
                    case "GetPositions":
                        HandleGetPositions(id, line);
                        break;
                    case "GetOrders":
                        HandleGetOrders(id, line);
                        break;
                    case "ClosePosition":
                        HandleClosePosition(id, line);
                        break;
                    case "ModifySLTP":
                        HandleModifySLTP(id, line);
                        break;
                    case "GetHistoryDeals":
                        HandleGetHistoryDeals(id, line);
                        break;
                    default:
                        SendError(id, $"unknown method: {method}");
                        break;
                }
            }
            catch (Exception ex)
            {
                SendError(id, ex.Message);
            }
        }

        // ----- Handlers -----

        private void HandleSubscribe(int id, string line)
        {
            string symbol = ParseStringParam(line, "symbol");
            if (string.IsNullOrEmpty(symbol))
            {
                SendError(id, "missing param: symbol");
                return;
            }
            bool ok = bridge.SubscribeMarketData(symbol, this);
            // Resolve key normalizada (igual SubscribeMarketData faz).
            string key = symbol;
            try
            {
                var inst = Instrument.GetInstrument(symbol);
                if (inst != null) key = inst.FullName;
            }
            catch { /* fallback usa symbol cru */ }
            int bufCount = bridge.GetBufferCount(key);
            // Resposta IMEDIATA com info do historico disponivel.
            // Cliente sabe quantos ticks vai receber.
            SendResult(id, $"{{\"subscribed\":{(ok ? "true" : "false")},"
                            + $"\"symbol\":\"{symbol}\","
                            + $"\"history_count\":{bufCount}}}");
            // Envia buffer historico ANTES de live stream (apos AddListener
            // que ja rolou em SubscribeMarketData). Live ticks novos vao
            // ser enfileirados na mesma queue — chegam DEPOIS dos historicos.
            if (ok && bufCount > 0)
            {
                bridge.SendHistoricBuffer(key, this);
            }
        }

        private void HandleUnsubscribe(int id, string line)
        {
            string symbol = ParseStringParam(line, "symbol");
            if (string.IsNullOrEmpty(symbol))
            {
                SendError(id, "missing param: symbol");
                return;
            }
            bridge.UnsubscribeMarketData(symbol, this);
            SendResult(id, $"{{\"unsubscribed\":true,\"symbol\":\"{symbol}\"}}");
        }

        private void HandleGetTick(int id, string line)
        {
            string symbol = ParseStringParam(line, "symbol");
            var inst = Instrument.GetInstrument(symbol);
            if (inst == null) { SendError(id, "unknown symbol"); return; }
            double bid = (double)(inst.MarketData.Bid?.Price ?? 0);
            double ask = (double)(inst.MarketData.Ask?.Price ?? 0);
            double last = (double)(inst.MarketData.Last?.Price ?? 0);
            long t = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
            SendResult(id, $"{{\"symbol\":\"{symbol}\",\"time_msc\":{t},"
                            + $"\"bid\":{Inv(bid)},\"ask\":{Inv(ask)},"
                            + $"\"last\":{Inv(last)}}}");
        }

        private void HandleGetSymbolInfo(int id, string line)
        {
            string symbol = ParseStringParam(line, "symbol");
            var inst = Instrument.GetInstrument(symbol);
            if (inst == null) { SendError(id, "unknown symbol"); return; }
            var mi = inst.MasterInstrument;
            double point = (double)mi.TickSize;
            int digits = CountDecimals(point);
            double bid = (double)(inst.MarketData.Bid?.Price ?? 0);
            double ask = (double)(inst.MarketData.Ask?.Price ?? 0);
            SendResult(id, $"{{\"symbol\":\"{symbol}\","
                            + $"\"digits\":{digits},"
                            + $"\"point\":{Inv(point)},"
                            + $"\"tick_size\":{Inv(point)},"
                            + $"\"tick_value\":{Inv((double)mi.PointValue)},"
                            + $"\"volume_min\":0.01,\"volume_max\":100.0,"
                            + $"\"volume_step\":0.01,"
                            + $"\"trade_stops_level\":0,"
                            + $"\"trade_contract_size\":{Inv((double)mi.PointValue)},"
                            + $"\"bid\":{Inv(bid)},\"ask\":{Inv(ask)}}}");
        }

        private void HandleGetAccountInfo(int id)
        {
            // Pega primeira conta nao-simulator se houver; senao Sim101.
            // NOTA: Account.All retorna List<Account> generica que nao
            // expoe SyncRoot publicamente. Fazemos snapshot via ToArray()
            // pra iterar com seguranca sem precisar de lock manual.
            Account[] accounts;
            try
            {
                accounts = Account.All?.ToArray() ?? new Account[0];
            }
            catch
            {
                accounts = new Account[0];
            }
            Account acct = null;
            foreach (var a in accounts)
            {
                if (a == null) continue;
                if (acct == null) acct = a;
                // Provider em NT8 eh um enum value type (nao reference)
                // entao NAO podemos usar `?.`. ToString() retorna o nome
                // do enum (ex: "Simulator", "TradeStationAccount", etc).
                string provStr = "";
                try { provStr = a.Provider.ToString() ?? ""; }
                catch { }
                if (!string.IsNullOrEmpty(provStr) && provStr != "Simulator")
                {
                    acct = a;
                    break;
                }
            }
            if (acct == null) { SendError(id, "no account"); return; }
            double balance = (double)acct.Get(AccountItem.CashValue,
                                                acct.Denomination);
            double equity = (double)acct.Get(AccountItem.CashValue,
                                               acct.Denomination);
            // NT nao separa balance/equity nativamente — usamos CashValue.
            // P/L flutuante de posicoes abertas (snapshot via ToArray):
            double profit = 0;
            Position[] positions;
            try
            {
                positions = acct.Positions?.ToArray() ?? new Position[0];
            }
            catch
            {
                positions = new Position[0];
            }
            foreach (var p in positions)
            {
                if (p == null || p.Instrument == null) continue;
                try
                {
                    double cur = (double)(p.Instrument.MarketData.Last?.Price
                                            ?? p.AveragePrice);
                    profit += (double)p.GetUnrealizedProfitLoss(
                        PerformanceUnit.Currency, cur);
                }
                catch { /* skip posicao com erro */ }
            }
            SendResult(id, $"{{\"login\":0,\"server\":\"{Escape(acct.Name)}\","
                            + $"\"balance\":{Inv(balance)},"
                            + $"\"equity\":{Inv(equity + profit)},"
                            + $"\"profit\":{Inv(profit)},"
                            + $"\"currency\":\"{Escape(acct.Denomination.ToString())}\","
                            + $"\"leverage\":100,\"trade_allowed\":true,"
                            + $"\"name\":\"{Escape(acct.Name)}\"}}");
        }

        private void HandleGetTerminalInfo(int id)
        {
            bool connected = true; // se chegou aqui, AddOn rodando
            SendResult(id, $"{{\"connected\":{(connected ? "true" : "false")},"
                            + $"\"trade_allowed\":true,"
                            + $"\"name\":\"NinjaTrader 8\","
                            + $"\"company\":\"NinjaTrader\","
                            + $"\"path\":\"\"}}");
        }

        private void HandleGetBars(int id, string line)
        {
            // GetBars: symbol, timeframe (M1/M5/...), count.
            // NT nao tem API simples pra pegar bars historicos sem
            // Bars.AddBarsToHistoricalDataAsync. Vamos retornar vazio
            // por enquanto e implementar quando Engine precisar
            // (delta_ideal.py — Fase 4).
            SendResult(id, "{\"bars\":[],\"note\":\"GetBars pending\"}");
        }

        // =====================================================================
        // TRADE HANDLERS (Fase 4c)
        //
        // Convencoes MT5 → NT8:
        //   action: 1=DEAL (market) 5=PENDING 6=SLTP 8=REMOVE 10=CLOSE_BY
        //   type:   0=BUY 1=SELL 2=BUY_LIMIT 3=SELL_LIMIT 4=BUY_STOP 5=SELL_STOP
        //   retcode: 10009=DONE 10008=PLACED 10010=DONE_PARTIAL 10006=REJECT
        //
        // NT8 Account.Submit eh fire-and-forget. Returnamos retcode=DONE
        // imediatamente; cliente confirma via GetPositions/GetOrders.
        // =====================================================================

        private static Account GetTradingAccount()
        {
            // Mesma logica do GetAccountInfo: prefere conta nao-simulator;
            // fallback pra primeira disponivel.
            Account[] all;
            try
            {
                all = Account.All?.ToArray() ?? new Account[0];
            }
            catch
            {
                all = new Account[0];
            }
            Account first = null;
            foreach (var a in all)
            {
                if (a == null) continue;
                if (first == null) first = a;
                string prov = "";
                try { prov = a.Provider.ToString() ?? ""; }
                catch { }
                if (!string.IsNullOrEmpty(prov) && prov != "Simulator")
                    return a;
            }
            return first;
        }

        private void HandleOrderSend(int id, string line)
        {
            int action = ParseIntField(line, "action");
            string symbol = ParseStringField(line, "symbol");
            double volume = ParseDoubleField(line, "volume");
            int mt5Type = ParseIntField(line, "type");
            double price = ParseDoubleField(line, "price");
            double sl = ParseDoubleField(line, "sl");
            double tp = ParseDoubleField(line, "tp");
            int magic = ParseIntField(line, "magic");
            string comment = ParseStringField(line, "comment");
            long positionTicket = ParseLongField(line, "position");

            // action=6 (SLTP) — caso esquecam de chamar ModifySLTP.
            if (action == 6)
            {
                HandleModifySLTPCore(id, positionTicket, sl, tp);
                return;
            }
            // action=8 (REMOVE pending)
            if (action == 8)
            {
                HandleCancelOrderCore(id, ParseLongField(line, "order"));
                return;
            }

            var acct = GetTradingAccount();
            if (acct == null) { SendError(id, "no account"); return; }
            var inst = Instrument.GetInstrument(symbol);
            if (inst == null) { SendError(id, "unknown symbol"); return; }

            OrderAction orderAction;
            OrderType orderType;
            switch (mt5Type)
            {
                case 0: orderAction = OrderAction.Buy;        orderType = OrderType.Market; break;
                case 1: orderAction = OrderAction.SellShort;  orderType = OrderType.Market; break;
                case 2: orderAction = OrderAction.Buy;        orderType = OrderType.Limit; break;
                case 3: orderAction = OrderAction.SellShort;  orderType = OrderType.Limit; break;
                case 4: orderAction = OrderAction.Buy;        orderType = OrderType.StopMarket; break;
                case 5: orderAction = OrderAction.SellShort;  orderType = OrderType.StopMarket; break;
                default:
                    SendError(id, $"unsupported order type: {mt5Type}");
                    return;
            }

            // NT8 volume eh contratos (int). Floor pra evitar oversize.
            int qty = Math.Max(1, (int)Math.Round(volume));
            string ocoId = string.Empty;
            string oref = Guid.NewGuid().ToString("N").Substring(0, 12);
            try
            {
                var order = acct.CreateOrder(
                    inst, orderAction, orderType,
                    OrderEntry.Manual, TimeInForce.Day,
                    qty, price, /*stopPrice*/ 0,
                    ocoId, comment ?? string.Empty, /*gtd*/ DateTime.MaxValue,
                    /*customOrder*/ null);
                acct.Submit(new[] { order });

                // Aguarda ate 3s pelo OrderUpdate dar Working/Filled.
                // Polling simples — NT8 nao bloqueia em Submit.
                long ticket = 0;
                double fillPrice = price;
                int retcode = 10009;
                string filledComment = comment ?? string.Empty;
                var deadline = DateTime.UtcNow.AddSeconds(3);
                while (DateTime.UtcNow < deadline)
                {
                    try
                    {
                        if (order.OrderState == OrderState.Filled
                            || order.OrderState == OrderState.PartFilled)
                        {
                            ticket = ParseTicket(order.OrderId);
                            fillPrice = (double)order.AverageFillPrice;
                            retcode = order.OrderState == OrderState.PartFilled
                                ? 10010 : 10009;
                            filledComment = "filled";
                            break;
                        }
                        if (order.OrderState == OrderState.Working
                            || order.OrderState == OrderState.Accepted)
                        {
                            ticket = ParseTicket(order.OrderId);
                            retcode = orderType == OrderType.Market ? 10009 : 10008;
                            filledComment = orderType == OrderType.Market
                                ? "working" : "placed";
                            break;
                        }
                        if (order.OrderState == OrderState.Rejected
                            || order.OrderState == OrderState.CancelPending
                            || order.OrderState == OrderState.Cancelled)
                        {
                            SendError(id, $"order rejected: {order.OrderState}");
                            return;
                        }
                    }
                    catch { /* state em transicao — retry */ }
                    Thread.Sleep(50);
                }
                if (ticket == 0)
                {
                    // Sem confirmacao — devolve sucesso parcial; cliente
                    // valida via GetPositions/GetOrders depois.
                    SendError(id, "submit timeout (sem confirmacao em 3s)");
                    return;
                }

                // Apos preencher MARKET, aplica SL/TP se fornecidos.
                if (orderType == OrderType.Market && (sl > 0 || tp > 0))
                {
                    TryAttachSLTP(acct, inst, order, qty, orderAction, sl, tp);
                }

                SendResult(id,
                    $"{{\"ok\":true,\"retcode\":{retcode},"
                    + $"\"deal\":0,\"order\":{ticket},"
                    + $"\"position\":{ticket},"
                    + $"\"volume\":{Inv(qty)},"
                    + $"\"price\":{Inv(fillPrice)},"
                    + $"\"comment\":\"{Escape(filledComment)}\"}}");
            }
            catch (Exception ex)
            {
                SendError(id, $"order_send: {ex.Message}");
            }
        }

        private void TryAttachSLTP(Account acct, Instrument inst,
                                     Order parent, int qty,
                                     OrderAction parentAction,
                                     double sl, double tp)
        {
            try
            {
                // Acao oposta pra fechar a posicao.
                OrderAction oppositeAction =
                    (parentAction == OrderAction.Buy)
                        ? OrderAction.Sell
                        : OrderAction.BuyToCover;
                if (sl > 0)
                {
                    var stop = acct.CreateOrder(
                        inst, oppositeAction, OrderType.StopMarket,
                        OrderEntry.Manual, TimeInForce.Gtc,
                        qty, /*limitPrice*/ 0, /*stopPrice*/ sl,
                        string.Empty, "sl",
                        DateTime.MaxValue, null);
                    acct.Submit(new[] { stop });
                }
                if (tp > 0)
                {
                    var lim = acct.CreateOrder(
                        inst, oppositeAction, OrderType.Limit,
                        OrderEntry.Manual, TimeInForce.Gtc,
                        qty, /*limitPrice*/ tp, /*stopPrice*/ 0,
                        string.Empty, "tp",
                        DateTime.MaxValue, null);
                    acct.Submit(new[] { lim });
                }
            }
            catch (Exception ex)
            {
                bridge.Log($"TryAttachSLTP: {ex.Message}", true);
            }
        }

        private void HandleGetPositions(int id, string line)
        {
            string filterSymbol = ParseStringField(line, "symbol");
            long filterTicket = ParseLongField(line, "ticket");
            var acct = GetTradingAccount();
            if (acct == null) { SendResult(id, "{\"positions\":[]}"); return; }

            Position[] positions;
            try
            {
                positions = acct.Positions?.ToArray() ?? new Position[0];
            }
            catch
            {
                positions = new Position[0];
            }

            var sb = new StringBuilder("{\"positions\":[");
            bool first = true;
            foreach (var p in positions)
            {
                if (p == null || p.Instrument == null) continue;
                if (p.Quantity == 0) continue;
                string sym = p.Instrument.FullName;
                if (!string.IsNullOrEmpty(filterSymbol)
                        && sym != filterSymbol) continue;
                long tk = 0;
                try { tk = (long)p.GetHashCode(); } catch { }
                if (filterTicket > 0 && tk != filterTicket) continue;
                // NT8 Position nao tem .Type — usa sign do Quantity.
                int posType = (p.MarketPosition == MarketPosition.Long) ? 0 : 1;
                double vol = Math.Abs(p.Quantity);
                double avg = (double)p.AveragePrice;
                double cur = avg;
                try
                {
                    cur = (double)(p.Instrument.MarketData.Last?.Price ?? avg);
                }
                catch { }
                double profit = 0;
                try
                {
                    profit = (double)p.GetUnrealizedProfitLoss(
                        PerformanceUnit.Currency, cur);
                }
                catch { }
                if (!first) sb.Append(",");
                first = false;
                sb.Append("{");
                sb.Append($"\"ticket\":{tk},");
                sb.Append($"\"symbol\":\"{Escape(sym)}\",");
                sb.Append($"\"type\":{posType},");
                sb.Append($"\"volume\":{Inv(vol)},");
                sb.Append($"\"price_open\":{Inv(avg)},");
                sb.Append($"\"sl\":0.0,\"tp\":0.0,");
                sb.Append($"\"profit\":{Inv(profit)},");
                sb.Append($"\"swap\":0.0,\"commission\":0.0,");
                sb.Append($"\"time_msc\":{DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()},");
                sb.Append($"\"magic\":1100,\"comment\":\"\",");
                sb.Append($"\"price_current\":{Inv(cur)}");
                sb.Append("}");
            }
            sb.Append("]}");
            SendResult(id, sb.ToString());
        }

        private void HandleGetOrders(int id, string line)
        {
            string filterSymbol = ParseStringField(line, "symbol");
            long filterTicket = ParseLongField(line, "ticket");
            var acct = GetTradingAccount();
            if (acct == null) { SendResult(id, "{\"orders\":[]}"); return; }

            Order[] orders;
            try
            {
                orders = acct.Orders?.ToArray() ?? new Order[0];
            }
            catch
            {
                orders = new Order[0];
            }

            var sb = new StringBuilder("{\"orders\":[");
            bool first = true;
            foreach (var o in orders)
            {
                if (o == null || o.Instrument == null) continue;
                if (o.OrderState != OrderState.Working
                    && o.OrderState != OrderState.Accepted) continue;
                long tk = ParseTicket(o.OrderId);
                if (filterTicket > 0 && tk != filterTicket) continue;
                string sym = o.Instrument.FullName;
                if (!string.IsNullOrEmpty(filterSymbol)
                        && sym != filterSymbol) continue;
                int otype = MapNtOrderTypeToMt5(o.OrderAction, o.OrderType);
                if (!first) sb.Append(",");
                first = false;
                sb.Append("{");
                sb.Append($"\"ticket\":{tk},");
                sb.Append($"\"symbol\":\"{Escape(sym)}\",");
                sb.Append($"\"type\":{otype},");
                sb.Append($"\"volume_initial\":{Inv(o.Quantity)},");
                sb.Append($"\"volume_current\":{Inv(o.Quantity - o.Filled)},");
                sb.Append($"\"price_open\":{Inv((double)o.LimitPrice)},");
                sb.Append($"\"sl\":0.0,\"tp\":0.0,");
                sb.Append($"\"state\":1,");
                sb.Append($"\"time_setup_msc\":{DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()},");
                sb.Append($"\"magic\":1100,\"comment\":\"\"");
                sb.Append("}");
            }
            sb.Append("]}");
            SendResult(id, sb.ToString());
        }

        private void HandleClosePosition(int id, string line)
        {
            long ticket = ParseLongField(line, "ticket");
            double volume = ParseDoubleField(line, "volume");
            var acct = GetTradingAccount();
            if (acct == null) { SendError(id, "no account"); return; }
            Position target = null;
            try
            {
                foreach (var p in (acct.Positions?.ToArray()
                                    ?? new Position[0]))
                {
                    if (p == null) continue;
                    long tk = 0;
                    try { tk = (long)p.GetHashCode(); } catch { }
                    if (tk == ticket) { target = p; break; }
                }
            }
            catch { }
            if (target == null) { SendError(id, "position not found"); return; }
            int qty = (volume > 0) ? (int)Math.Round(volume)
                                   : Math.Abs(target.Quantity);
            OrderAction action = (target.MarketPosition == MarketPosition.Long)
                                  ? OrderAction.Sell
                                  : OrderAction.BuyToCover;
            try
            {
                var close = acct.CreateOrder(
                    target.Instrument, action, OrderType.Market,
                    OrderEntry.Manual, TimeInForce.Day,
                    qty, 0, 0, string.Empty, "close",
                    DateTime.MaxValue, null);
                acct.Submit(new[] { close });
                SendResult(id,
                    $"{{\"ok\":true,\"retcode\":10009,\"deal\":0,"
                    + $"\"order\":{ticket},\"position\":{ticket},"
                    + $"\"volume\":{Inv(qty)},"
                    + $"\"price\":0.0,\"comment\":\"closing\"}}");
            }
            catch (Exception ex)
            {
                SendError(id, $"close_position: {ex.Message}");
            }
        }

        private void HandleModifySLTP(int id, string line)
        {
            long ticket = ParseLongField(line, "ticket");
            double sl = ParseDoubleField(line, "sl");
            double tp = ParseDoubleField(line, "tp");
            HandleModifySLTPCore(id, ticket, sl, tp);
        }

        private void HandleModifySLTPCore(int id, long ticket,
                                           double sl, double tp)
        {
            // NT8 nao expoe SL/TP "attached" como atributos do Position.
            // Strategy: localiza orders pending vinculadas (comment "sl"/"tp")
            // e modifica via ChangeOrder. Simplificacao: se ja nao existe,
            // cria novas via TryAttachSLTP.
            var acct = GetTradingAccount();
            if (acct == null) { SendError(id, "no account"); return; }
            Position pos = null;
            try
            {
                foreach (var p in (acct.Positions?.ToArray()
                                    ?? new Position[0]))
                {
                    if (p == null) continue;
                    long tk = 0;
                    try { tk = (long)p.GetHashCode(); } catch { }
                    if (tk == ticket) { pos = p; break; }
                }
            }
            catch { }
            if (pos == null)
            {
                SendError(id, "position not found");
                return;
            }
            int qty = Math.Abs(pos.Quantity);
            OrderAction opposite = (pos.MarketPosition == MarketPosition.Long)
                ? OrderAction.Sell : OrderAction.BuyToCover;
            try
            {
                // Cancela orders SL/TP pre-existentes.
                Order[] existing;
                try
                {
                    existing = acct.Orders?.ToArray() ?? new Order[0];
                }
                catch
                {
                    existing = new Order[0];
                }
                foreach (var o in existing)
                {
                    if (o == null || o.Instrument == null) continue;
                    if (o.Instrument.FullName != pos.Instrument.FullName)
                        continue;
                    if (o.OrderState != OrderState.Working
                        && o.OrderState != OrderState.Accepted) continue;
                    if (o.Name == "sl" || o.Name == "tp")
                    {
                        try { acct.Cancel(new[] { o }); } catch { }
                    }
                }
                // Anexa as novas.
                if (sl > 0)
                {
                    var stop = acct.CreateOrder(
                        pos.Instrument, opposite, OrderType.StopMarket,
                        OrderEntry.Manual, TimeInForce.Gtc,
                        qty, 0, sl, string.Empty, "sl",
                        DateTime.MaxValue, null);
                    acct.Submit(new[] { stop });
                }
                if (tp > 0)
                {
                    var lim = acct.CreateOrder(
                        pos.Instrument, opposite, OrderType.Limit,
                        OrderEntry.Manual, TimeInForce.Gtc,
                        qty, tp, 0, string.Empty, "tp",
                        DateTime.MaxValue, null);
                    acct.Submit(new[] { lim });
                }
                SendResult(id,
                    "{\"ok\":true,\"retcode\":10009,\"comment\":\"modified\"}");
            }
            catch (Exception ex)
            {
                SendError(id, $"modify_sltp: {ex.Message}");
            }
        }

        private void HandleCancelOrderCore(int id, long ticket)
        {
            var acct = GetTradingAccount();
            if (acct == null) { SendError(id, "no account"); return; }
            try
            {
                foreach (var o in (acct.Orders?.ToArray() ?? new Order[0]))
                {
                    if (o == null) continue;
                    if (ParseTicket(o.OrderId) != ticket) continue;
                    acct.Cancel(new[] { o });
                    SendResult(id,
                        "{\"ok\":true,\"retcode\":10009,\"comment\":\"cancelled\"}");
                    return;
                }
            }
            catch (Exception ex)
            {
                SendError(id, $"cancel: {ex.Message}");
                return;
            }
            SendError(id, "order not found");
        }

        private void HandleGetHistoryDeals(int id, string line)
        {
            // NT8 tem Execution objects no Account.Executions. Filtramos
            // por janela de tempo. date_from/date_to em ms epoch.
            long fromMs = ParseLongField(line, "date_from");
            long toMs = ParseLongField(line, "date_to");
            var acct = GetTradingAccount();
            if (acct == null) { SendResult(id, "{\"deals\":[]}"); return; }

            Execution[] execs;
            try
            {
                execs = acct.Executions?.ToArray() ?? new Execution[0];
            }
            catch
            {
                execs = new Execution[0];
            }

            var sb = new StringBuilder("{\"deals\":[");
            bool first = true;
            foreach (var e in execs)
            {
                if (e == null || e.Instrument == null) continue;
                long execMs = 0;
                try
                {
                    execMs = new DateTimeOffset(e.Time,
                        TimeZoneInfo.Local.GetUtcOffset(e.Time))
                        .ToUnixTimeMilliseconds();
                }
                catch { continue; }
                if (fromMs > 0 && execMs < fromMs) continue;
                if (toMs > 0 && execMs > toMs) continue;
                int side = (e.MarketPosition == MarketPosition.Long) ? 0 : 1;
                long tk = ParseTicket(e.ExecutionId);
                long orderTk = ParseTicket(e.Order?.OrderId);
                if (!first) sb.Append(",");
                first = false;
                sb.Append("{");
                sb.Append($"\"ticket\":{tk},");
                sb.Append($"\"order\":{orderTk},");
                sb.Append($"\"position_id\":{orderTk},");
                sb.Append($"\"symbol\":\"{Escape(e.Instrument.FullName)}\",");
                sb.Append($"\"type\":{side},\"entry\":0,");
                sb.Append($"\"volume\":{Inv(Math.Abs(e.Quantity))},");
                sb.Append($"\"price\":{Inv((double)e.Price)},");
                sb.Append($"\"profit\":0.0,");
                sb.Append($"\"swap\":0.0,\"commission\":{Inv((double)e.Commission)},");
                sb.Append($"\"time_msc\":{execMs},");
                sb.Append($"\"magic\":1100,\"comment\":\"\"");
                sb.Append("}");
            }
            sb.Append("]}");
            SendResult(id, sb.ToString());
        }

        // =====================================================================
        // Trade helpers
        // =====================================================================

        private static int MapNtOrderTypeToMt5(OrderAction action,
                                                 OrderType type)
        {
            bool buy = (action == OrderAction.Buy
                        || action == OrderAction.BuyToCover);
            switch (type)
            {
                case OrderType.Market: return buy ? 0 : 1;
                case OrderType.Limit: return buy ? 2 : 3;
                case OrderType.StopMarket: return buy ? 4 : 5;
                default: return buy ? 0 : 1;
            }
        }

        private static long ParseTicket(string orderId)
        {
            if (string.IsNullOrEmpty(orderId)) return 0;
            // OrderId pode ser numerico ou guid — converte pra long
            // determinístico via hash quando nao parser.
            if (long.TryParse(orderId, out var v)) return v;
            unchecked
            {
                long h = 0;
                foreach (var ch in orderId) h = h * 131 + ch;
                return Math.Abs(h);
            }
        }

        // =====================================================================
        // Response helpers
        // =====================================================================

        private void SendResult(int id, string resultJson)
        {
            EnqueueSend($"{{\"id\":{id},\"result\":{resultJson}}}");
        }

        private void SendError(int id, string msg)
        {
            EnqueueSend($"{{\"id\":{id},\"error\":\"{Escape(msg)}\"}}");
        }

        // =====================================================================
        // Parsing minimo de JSON (sem dependencias externas).
        // Funciona pra mensagens shape {"id":N,"method":"X","params":{...}}
        // que e o que nosso protocolo envia. Pra strings com chars especiais
        // (ascii basico) e numeros simples, suficiente.
        // =====================================================================

        private static int ParseId(string s)
        {
            int idx = s.IndexOf("\"id\":");
            if (idx < 0) return 0;
            int start = idx + 5;
            int end = start;
            while (end < s.Length && (char.IsDigit(s[end]) || s[end] == '-')) end++;
            if (end == start) return 0;
            if (int.TryParse(s.Substring(start, end - start), out var v))
                return v;
            return 0;
        }

        private static string ParseMethod(string s)
        {
            return ParseStringField(s, "method");
        }

        private static string ParseStringParam(string line, string key)
        {
            // Procura "key":"value" dentro do bloco params.
            // Versao mais simples: busca a chave no body inteiro.
            return ParseStringField(line, key);
        }

        private static string ParseStringField(string s, string key)
        {
            string needle = $"\"{key}\":\"";
            int idx = s.IndexOf(needle);
            if (idx < 0) return "";
            int start = idx + needle.Length;
            int end = s.IndexOf('"', start);
            if (end < 0) return "";
            return s.Substring(start, end - start);
        }

        private static string ExtractNumericLiteral(string s, string key)
        {
            // Numericos podem nao ter aspas. Procura "key": e depois pega
            // ate virgula, fechamento de objeto, ou whitespace.
            string needle = $"\"{key}\":";
            int idx = s.IndexOf(needle);
            if (idx < 0) return "";
            int start = idx + needle.Length;
            // Pula whitespace
            while (start < s.Length && char.IsWhiteSpace(s[start])) start++;
            if (start >= s.Length) return "";
            // Se for string com aspas, delega ao ParseStringField.
            if (s[start] == '"')
            {
                int e = s.IndexOf('"', start + 1);
                if (e < 0) return "";
                return s.Substring(start + 1, e - start - 1);
            }
            int end = start;
            while (end < s.Length)
            {
                char c = s[end];
                if (char.IsDigit(c) || c == '-' || c == '.' || c == 'e'
                    || c == 'E' || c == '+') end++;
                else break;
            }
            if (end == start) return "";
            return s.Substring(start, end - start);
        }

        private static int ParseIntField(string s, string key)
        {
            string lit = ExtractNumericLiteral(s, key);
            if (string.IsNullOrEmpty(lit)) return 0;
            if (int.TryParse(lit,
                System.Globalization.NumberStyles.Any,
                System.Globalization.CultureInfo.InvariantCulture,
                out var v)) return v;
            return 0;
        }

        private static long ParseLongField(string s, string key)
        {
            string lit = ExtractNumericLiteral(s, key);
            if (string.IsNullOrEmpty(lit)) return 0;
            if (long.TryParse(lit,
                System.Globalization.NumberStyles.Any,
                System.Globalization.CultureInfo.InvariantCulture,
                out var v)) return v;
            return 0;
        }

        private static double ParseDoubleField(string s, string key)
        {
            string lit = ExtractNumericLiteral(s, key);
            if (string.IsNullOrEmpty(lit)) return 0.0;
            if (double.TryParse(lit,
                System.Globalization.NumberStyles.Any,
                System.Globalization.CultureInfo.InvariantCulture,
                out var v)) return v;
            return 0.0;
        }

        // =====================================================================
        // Output helpers
        // =====================================================================

        private static string Inv(double d)
        {
            return d.ToString("0.#########",
                                System.Globalization.CultureInfo.InvariantCulture);
        }

        private static string Escape(string s)
        {
            // Escape JSON-safe: backslash, quote, control chars comuns.
            // Garante que strings vindas do NT (account name, comment,
            // erro de exception) nao quebrem o parsing do cliente Python.
            if (string.IsNullOrEmpty(s)) return "";
            var sb = new StringBuilder(s.Length + 8);
            foreach (var ch in s)
            {
                switch (ch)
                {
                    case '\\': sb.Append("\\\\"); break;
                    case '"': sb.Append("\\\""); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    case '\b': sb.Append("\\b"); break;
                    case '\f': sb.Append("\\f"); break;
                    default:
                        if (ch < 0x20)
                            sb.AppendFormat("\\u{0:x4}", (int)ch);
                        else
                            sb.Append(ch);
                        break;
                }
            }
            return sb.ToString();
        }

        private static int CountDecimals(double d)
        {
            if (d == 0) return 0;
            int count = 0;
            while (d < 1 && count < 10) { d *= 10; count++; }
            return count;
        }
    }
}
