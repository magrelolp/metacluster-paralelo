// =============================================================================
// MetaClusterTickRelay.cs
// Indicator pro NinjaTrader 8 que captura ticks via OnMarketData() override
// e os repassa pro AddOn MetaClusterBridge (que faz o broadcast TCP pros
// clientes Python).
//
// POR QUE ESTE INDICATOR EXISTE:
// AddOnBase NAO expoe override de OnMarketData(). Esse evento eh API
// canonica de Indicator/Strategy no NT8. Pra um AddOn receber ticks em
// tempo real, o padrao oficial eh:
//   1. AddOn mantem o TCP server e logica de subscribe/broadcast
//   2. Indicator captura ticks via OnMarketData override
//   3. Indicator chama AddOn.Instance.PushTick() singleton
//
// INSTALACAO:
//   1. Copie este arquivo pra:
//      Documents\NinjaTrader 8\bin\Custom\Indicators\
//   2. Copie MetaClusterBridge.cs pra:
//      Documents\NinjaTrader 8\bin\Custom\AddOns\
//   3. Reinicie o NT8 (compila tudo)
//   4. Abra um chart do symbol desejado (ex: ES JUN26)
//   5. Botao direito no chart → Indicators → MetaCluster Tick Relay → Apply
//      (ou arraste o indicator no chart)
//   6. (OPCIONAL) Botao direito → Templates → Save → Default
//      Assim todos os novos charts vem ja com o indicator anexado.
//
// O indicator NAO desenha nada no chart — eh "invisivel". Apenas captura
// ticks e relaya pro AddOn.
//
// Pra desligar relay de um symbol: remove o indicator do chart.
// =============================================================================

using System;
using NinjaTrader.Cbi;
using NinjaTrader.Data;
using NinjaTrader.NinjaScript;
using NinjaTrader.NinjaScript.Indicators;

namespace NinjaTrader.NinjaScript.Indicators
{
    public class MetaClusterTickRelay : Indicator
    {
        // Estado / contadores
        private bool firstHistoricalTickLogged = false;
        private bool firstRealtimeTickLogged = false;
        private int historicalTickCount = 0;
        private int realtimeTickCount = 0;
        private bool tickReplayDetected = false;

        protected override void OnStateChange()
        {
            if (State == State.SetDefaults)
            {
                Name = "MetaCluster Tick Relay";
                Description = "Captura ticks (live + Tick Replay) e envia "
                    + "pro AddOn MetaClusterBridge. Necessario pra "
                    + "streaming TCP pro MetaCluster Python. Pra ter "
                    + "historico do dia, habilite 'Tick Replay' nas "
                    + "propriedades do chart (Data Series → Tick Replay).";
                // CRITICO: precisa OnEachTick pra OnMarketData disparar
                // a cada tick (default OnPriceChange/OnBarClose agrupa).
                Calculate = Calculate.OnEachTick;
                // BarsRequiredToPlot=0 → indicator nao espera N bars
                // antes de comecar a processar. Importante pra TickReplay
                // popular OnMarketData logo no inicio.
                BarsRequiredToPlot = 0;
                // Indicator invisivel — nao desenha nada
                IsOverlay = false;
                DisplayInDataBox = false;
                DrawOnPricePanel = false;
                IsAutoScale = false;
                PaintPriceMarkers = false;
                ShowTransparentPlotsInDataBox = false;
                IsSuspendedWhileInactive = false;
            }
            else if (State == State.Configure)
            {
                // Marca momento de start. State.Historical comeca depois.
                NinjaTrader.Code.Output.Process(
                    $"[METACLUSTER-RELAY] configuring on "
                    + $"{Instrument?.FullName ?? "?"} "
                    + "(aguardando Historical → Realtime)",
                    PrintTo.OutputTab1);
            }
            else if (State == State.Historical)
            {
                NinjaTrader.Code.Output.Process(
                    $"[METACLUSTER-RELAY] active on {Instrument.FullName} "
                    + "(State=Historical) — se chart tem Tick Replay ON, "
                    + "ticks historicos virao agora.",
                    PrintTo.OutputTab1);
            }
            else if (State == State.Realtime)
            {
                tickReplayDetected = (historicalTickCount > 0);
                NinjaTrader.Code.Output.Process(
                    $"[METACLUSTER-RELAY] State=Realtime on "
                    + $"{Instrument.FullName}. "
                    + $"Historicos capturados: {historicalTickCount} "
                    + (tickReplayDetected
                        ? "(Tick Replay ATIVO — OK)"
                        : "(Tick Replay OFF — so live daqui pra frente)"),
                    PrintTo.OutputTab1);
                // Sinaliza fim do historico pra Bridge — clientes
                // conectados sabem que a partir daqui sao ticks live.
                var bridge = NinjaTrader.NinjaScript.AddOns
                    .MetaClusterBridge.Instance;
                if (bridge != null)
                {
                    try
                    {
                        bridge.OnRelayHistoricalEnd(Instrument.FullName,
                                                     historicalTickCount);
                    }
                    catch (Exception ex)
                    {
                        NinjaTrader.Code.Output.Process(
                            $"[METACLUSTER-RELAY] OnRelayHistoricalEnd "
                            + $"error: {ex.Message}", PrintTo.OutputTab2);
                    }
                }
            }
            else if (State == State.Terminated)
            {
                NinjaTrader.Code.Output.Process(
                    $"[METACLUSTER-RELAY] terminated on "
                        + $"{Instrument?.FullName ?? "?"} "
                        + $"(hist:{historicalTickCount} live:{realtimeTickCount})",
                    PrintTo.OutputTab1);
            }
        }

        protected override void OnBarUpdate()
        {
            // No-op. Indicator opera por ticks individuais via OnMarketData,
            // nao por bars.
        }

        protected override void OnMarketData(MarketDataEventArgs e)
        {
            // Disparado a cada tick (bid/ask/last update). Em chart com
            // Tick Replay habilitado, NT alimenta esse callback com
            // ticks HISTORICOS primeiro (State=Historical), depois ticks
            // LIVE (State=Realtime).
            try
            {
                var bridge = NinjaTrader.NinjaScript.AddOns
                    .MetaClusterBridge.Instance;
                if (bridge == null) return;

                string symbol = Instrument.FullName;
                double price = (double)e.Price;
                long volume = e.Volume;
                long timeMsc = new DateTimeOffset(e.Time,
                    TimeZoneInfo.Local.GetUtcOffset(e.Time))
                    .ToUnixTimeMilliseconds();

                // Bid/ask atualizados do snapshot do instrumento. Pra
                // ticks de tipo Bid/Ask/Last, o evento e.Price refere-se
                // ao lado especifico — usamos os snapshots pra ter os
                // tres lados disponiveis simultaneamente.
                double bid = (double)(Instrument.MarketData.Bid?.Price
                                        ?? price);
                double ask = (double)(Instrument.MarketData.Ask?.Price
                                        ?? price);
                double last = (e.MarketDataType == MarketDataType.Last)
                    ? price
                    : (double)(Instrument.MarketData.Last?.Price ?? price);

                // Bit flags compativeis com MT5 (TICK_FLAG_*)
                int flags = 0;
                switch (e.MarketDataType)
                {
                    case MarketDataType.Bid:  flags = 2; break;
                    case MarketDataType.Ask:  flags = 4; break;
                    case MarketDataType.Last: flags = 8; break;
                }

                // Detecta historical vs realtime. Em historical, ticks
                // chegam EM RAJADA (NT reproduz dia inteiro em segundos)
                // — Bridge.PushTickHistorical so armazena no buffer, NAO
                // broadcast aos clientes (evita estourar send queue).
                bool isHistorical = (State == State.Historical);
                if (isHistorical)
                {
                    historicalTickCount++;
                    if (!firstHistoricalTickLogged)
                    {
                        firstHistoricalTickLogged = true;
                        NinjaTrader.Code.Output.Process(
                            $"[METACLUSTER-RELAY] HISTORICO inicio em "
                            + $"{symbol}: type={e.MarketDataType} "
                            + $"price={price}", PrintTo.OutputTab1);
                    }
                    bridge.PushTickHistorical(symbol, bid, ask, last,
                                                volume, flags, timeMsc);
                }
                else
                {
                    realtimeTickCount++;
                    if (!firstRealtimeTickLogged)
                    {
                        firstRealtimeTickLogged = true;
                        NinjaTrader.Code.Output.Process(
                            $"[METACLUSTER-RELAY] LIVE inicio em "
                            + $"{symbol}: type={e.MarketDataType} "
                            + $"price={price} vol={volume}",
                            PrintTo.OutputTab1);
                    }
                    bridge.PushTick(symbol, bid, ask, last, volume,
                                     flags, timeMsc);
                }
            }
            catch (Exception ex)
            {
                NinjaTrader.Code.Output.Process(
                    $"[METACLUSTER-RELAY] OnMarketData error: {ex.Message}",
                    PrintTo.OutputTab2);
            }
        }
    }
}

// Bloco "NinjaScript generated code" foi removido propositalmente.
// Esse boilerplate (factories pra usar o indicator dentro de outros
// indicators/strategies/market analyzers) nao eh necessario pra
// nosso caso, pois o Indicator soh eh usado adicionando diretamente
// num chart manualmente. Manter o bloco causou erro de compilacao
// CS0234 em algumas versoes do NT8 onde MarketAnalyzerColumnBase
// nao esta no mesmo namespace esperado.
