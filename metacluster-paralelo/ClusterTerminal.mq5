//+------------------------------------------------------------------+
//| ClusterTerminal.mq5 - Cluster engine identica ao indicador ref   |
//| Roda como EA, processa historico + tempo real                     |
//| Imprime clusters no terminal (Experts tab)                       |
//+------------------------------------------------------------------+
#property copyright "ClusterTerminal"
#property version   "1.00"
#property strict

//--- Tipos de cluster
enum ENUM_CLUSTER_TYPE
{
   TYPE_TIMESLOT  = 0, // Fecha por intervalo de tempo
   TYPE_DELTA     = 1, // Fecha quando |delta| >= criterio
   TYPE_VOLUMES   = 2, // Fecha quando volume total >= criterio
   TYPE_PRICE     = 3, // Fecha quando range >= criterio (em price steps)
   TYPE_COUNT     = 4, // Fecha quando num ticks >= criterio
   TYPE_DEAL      = 5, // Fecha quando muda direcao
   TYPE_REVERSAL  = 6, // Fecha em reversao >= criterio
   TYPE_OPEN      = 7  // Fecha quando |last-open| > criterio
};

//--- Inputs
input ENUM_CLUSTER_TYPE InpClusterType    = TYPE_DELTA;  // Tipo do cluster
input int               InpCriterion      = 1500;        // Criterio
input double            InpPriceStep      = 0.150;       // MtickSize (price step para niveis)
input int               InpTimeslotSec    = 300;         // Timeslot (seg) - para TYPE_TIMESLOT
input bool              InpFlagDay        = true;        // Novo cluster em mudanca de dia
input bool              InpFlagTimezone   = false;       // Novo cluster em mudanca de timezone
input bool              InpPrintHistory   = true;        // Imprimir clusters do historico
input int               InpHistoryDays    = 1;           // Dias de historico para carregar
input int               InpDebugTicks     = 0;           // Debug: imprimir N primeiros ticks (0=off)
input bool              InpPrintLevels    = false;       // Imprimir volumes por nivel de preco
input bool              InpDumpTicks      = false;       // Salvar ticks processados em CSV

//+------------------------------------------------------------------+
//| Volume por nivel de preco                                         |
//+------------------------------------------------------------------+
struct SVolumeLevel
{
   long ask;
   long bid;
   int  nask;
   int  nbid;

   void Init() { ask=0; bid=0; nask=0; nbid=0; }
};

//+------------------------------------------------------------------+
//| Dados de um cluster                                               |
//+------------------------------------------------------------------+
struct SClusterData
{
   long     time_msc;
   double   open;
   double   high;
   double   low;
   double   close;
   long     closetime_msc;
   long     delta;
   long     maxdelta;
   long     mindelta;
   int      count;
   SVolumeLevel volumes[];
   int      size;
   long     sum_ask;
   long     sum_bid;
   int      sum_nask;
   int      sum_nbid;
   long     maxask;
   long     maxbid;
   int      imaxask;
   int      imaxbid;
   long     max_total;
   int      imax;
   long     maxdeltalevel;
   int      indextick;
   int      iday;
   int      itz;

   void Init()
   {
      time_msc=0; open=0; high=0; low=0; close=0; closetime_msc=0;
      delta=0; maxdelta=0; mindelta=0; count=0;
      ArrayResize(volumes,1);
      volumes[0].Init();
      size=1;
      sum_ask=0; sum_bid=0; sum_nask=0; sum_nbid=0;
      maxask=0; maxbid=0; imaxask=0; imaxbid=0;
      max_total=0; imax=0; maxdeltalevel=0;
      indextick=0; iday=0; itz=0;
   }
};

//+------------------------------------------------------------------+
//| Estatisticas maximas                                              |
//+------------------------------------------------------------------+
struct SMaxStats
{
   long ask;
   long bid;
   long sum;
   long delta;
   double low;
   double high;
   int start;
   int end;

   void Init()
   {
      ask=0; bid=0; sum=0; delta=0;
      low=DBL_MAX; high=-DBL_MAX;
      start=0; end=0;
   }
};

//+------------------------------------------------------------------+
//| Engine de clusters                                                |
//+------------------------------------------------------------------+
class CClusterEngine
{
private:
   double         m_tickSize;     // symbol point (para volume calc em CFD)
   double         m_priceStep;    // MtickSize (para normalizacao/niveis)

   SClusterData   m_current;      // cluster em formacao
   int            m_currpos;
   int            m_count;        // total clusters fechados
   int            m_reversal;     // -1=last update Low, 1=last update High
   int            m_indextick;
   long           m_lasttickmsc;
   int            m_typelastdeal;
   bool           m_firstTick;

   // Maximos globais
   SMaxStats      m_gmax;

   // Dia
   datetime       m_nextday;
   int            m_cday;
   SMaxStats      m_maxdays[];

   // Timeslot
   datetime       m_nexttime;
   int            m_timeslot;

   // Remainder
   int            m_remainder;

   // Contadores
   int            m_totalReceived;
   int            m_totalSkipped;
   int            m_totalProcessed;

   // Inferencia de deal para CFD
   double         m_prevPrice;     // ultimo preco bruto processado
   double         m_prevNPS;       // ultimo preco NPS (para detectar mudanca de nivel)
   int            m_lastDeal;
   int            m_debugCount;    // contador de ticks para debug

   //--- NPS - normaliza preco usando aritmetica inteira (evita erro de floating point em 0.5)
   double NPS(double price)
   {
      if(m_priceStep<=0) return price;
      // Converter para pontos inteiros para evitar erros de divisao float
      long pricePts = (long)MathRound(price / m_tickSize);
      long stepPts  = (long)MathRound(m_priceStep / m_tickSize);
      if(stepPts<=0) return price;
      // Arredondamento inteiro: (x + half) / div  (truncation = round-half-up para positivos)
      long idx = (pricePts + stepPts/2) / stepPts;
      return NormalizeDouble(idx * m_priceStep, 10);
   }

   //--- MINDEX - indice do preco relativo ao low (aritmetica inteira)
   int MINDEX(double price, double low)
   {
      if(m_priceStep<=0) return 0;
      long pricePts = (long)MathRound(price / m_tickSize);
      long lowPts   = (long)MathRound(low / m_tickSize);
      long stepPts  = (long)MathRound(m_priceStep / m_tickSize);
      if(stepPts<=0) return 0;
      return (int)((pricePts - lowPts) / stepPts);
   }

   //--- Expandir niveis para baixo
   void AddLevelsLow(SClusterData &cl, double newLow)
   {
      if(cl.size==0)
      {
         ArrayResize(cl.volumes,1);
         cl.volumes[0].Init();
         cl.size=1;
         return;
      }
      long lowPts    = (long)MathRound(cl.low / m_tickSize);
      long newLowPts = (long)MathRound(newLow / m_tickSize);
      long stepPts   = (long)MathRound(m_priceStep / m_tickSize);
      int n = (stepPts>0) ? (int)((lowPts - newLowPts) / stepPts) : 0;
      if(n<=0) return;
      int oldSize=cl.size;
      ArrayResize(cl.volumes, oldSize+n);
      // Mover existentes para cima
      for(int i=oldSize-1; i>=0; i--)
         cl.volumes[i+n]=cl.volumes[i];
      // Inicializar novos
      for(int i=0; i<n; i++)
         cl.volumes[i].Init();
      cl.size=oldSize+n;
   }

   //--- Expandir niveis para cima
   void AddLevelsHigh(SClusterData &cl, double newHigh)
   {
      if(cl.size==0)
      {
         ArrayResize(cl.volumes,1);
         cl.volumes[0].Init();
         cl.size=1;
         return;
      }
      long highPts    = (long)MathRound(cl.high / m_tickSize);
      long newHighPts = (long)MathRound(newHigh / m_tickSize);
      long stepPts    = (long)MathRound(m_priceStep / m_tickSize);
      int n = (stepPts>0) ? (int)((newHighPts - highPts) / stepPts) : 0;
      if(n<=0) return;
      int oldSize=cl.size;
      ArrayResize(cl.volumes, oldSize+n);
      for(int i=oldSize; i<oldSize+n; i++)
         cl.volumes[i].Init();
      cl.size=oldSize+n;
   }

   //--- Inicializa cluster
   void InitCluster(double price, long timeMsc, datetime nt=0)
   {
      m_current.Init();
      m_current.time_msc = (nt!=0) ? (long)nt*1000 : timeMsc;
      m_current.low      = price;
      m_current.high     = price;
      m_current.open     = price;
      m_current.close    = price;
      m_current.iday     = m_cday;
   }

   //--- Imprime cluster finalizado
   void PrintCluster(SClusterData &cl)
   {
      datetime tOpen = (datetime)(cl.time_msc/1000);
      string dateStr = TimeToString(tOpen, TIME_DATE);
      string timeStr = TimeToString(tOpen, TIME_SECONDS);
      // Converter formato de data
      StringReplace(dateStr, ".", ".");

      PrintFormat("  Date=%s  Time=%s  O=%.3f  C=%.3f  H=%.3f  L=%.3f  "
                  "ASK=%I64d  BID=%I64d  Delta=%+I64d  Count=%d",
                  dateStr, timeStr,
                  cl.open, cl.close, cl.high, cl.low,
                  cl.sum_ask, cl.sum_bid, cl.delta, cl.count);

      // Imprimir volumes por nivel de preco (de baixo para cima, como o indicador)
      if(InpPrintLevels && cl.size>0)
      {
         for(int i=0; i<cl.size; i++)  // de baixo (low) para cima (high)
         {
            double levelPrice = cl.low + i * m_priceStep;
            long total = cl.volumes[i].ask + cl.volumes[i].bid;
            int ntotal = cl.volumes[i].nask + cl.volumes[i].nbid;
            PrintFormat("    Lv%d [%.3f] Ask=%I64d(%d) Bid=%I64d(%d) Total=%I64d D=%+I64d",
                        i+1, levelPrice,
                        cl.volumes[i].ask, cl.volumes[i].nask,
                        cl.volumes[i].bid, cl.volumes[i].nbid,
                        total, cl.volumes[i].ask - cl.volumes[i].bid);
         }
      }
   }

public:
   CClusterEngine() { }

   //--- Inicializa engine
   void Create(double tickSize, double priceStep)
   {
      m_tickSize   = tickSize;
      m_priceStep  = (priceStep>0) ? priceStep : tickSize;
      m_currpos    = 0;
      m_count      = 0;
      m_reversal   = 0;
      m_indextick  = 0;
      m_lasttickmsc= 0;
      m_typelastdeal=-1;
      m_firstTick  = true;
      m_debugCount = 0;
      m_nextday    = 0;
      m_cday       = 0;
      m_nexttime   = 0;
      m_timeslot   = InpTimeslotSec;
      m_remainder  = InpCriterion;
      m_totalReceived=0;
      m_totalSkipped=0;
      m_totalProcessed=0;
      m_prevPrice  = 0;
      m_prevNPS    = 0;
      m_lastDeal   = 0;

      m_gmax.Init();
      ArrayResize(m_maxdays, 10);
      for(int i=0; i<10; i++) m_maxdays[i].Init();
      m_current.Init();
   }

   int GetCount()     { return m_count; }
   int GetRemainder() { return m_remainder; }
   void GetCurrent(SClusterData &out) { out = m_current; }
   int GetTotalReceived()  { return m_totalReceived; }
   int GetTotalSkipped()   { return m_totalSkipped; }
   int GetTotalProcessed() { return m_totalProcessed; }

   //+------------------------------------------------------------------+
   //| Processa um tick - logica identica ao AddTick do C++              |
   //+------------------------------------------------------------------+
   bool AddTick(double rawPrice, long volume, datetime timeSec, long timeMsc, int deal)
   {
      m_totalReceived++;

      // Normaliza preco (NPS)
      double last = NPS(rawPrice);

      // Primeira inicializacao
      if(m_firstTick)
      {
         m_firstTick = false;
         datetime dayStart = (datetime)((long)timeSec/86400*86400);
         m_nextday = dayStart + 86400;

         if(InpClusterType==TYPE_TIMESLOT)
         {
            datetime nt = (datetime)((long)timeSec/m_timeslot*m_timeslot);
            m_nexttime = nt + m_timeslot;
         }
         InitCluster(last, timeMsc);
         m_gmax.low  = last;
         m_gmax.high = last;
         if(m_cday<ArraySize(m_maxdays))
         {
            m_maxdays[m_cday].low   = last;
            m_maxdays[m_cday].high  = last;
            m_maxdays[m_cday].start = 0;
         }
      }

      // Verificar condicoes para novo cluster
      bool newcluster = false;
      datetime nt = 0;

      // Verificacao de dia
      if(timeSec>=m_nextday && m_nextday>0)
      {
         m_cday++;
         if(m_cday>=ArraySize(m_maxdays))
            ArrayResize(m_maxdays, m_cday+6);
         m_maxdays[m_cday].Init();

         if(InpFlagDay)
         {
            newcluster = true;
            if(InpClusterType==TYPE_TIMESLOT)
            {
               nt = (datetime)((long)timeSec/m_timeslot*m_timeslot);
               m_nexttime = nt + m_timeslot;
            }
            else if(InpClusterType==TYPE_REVERSAL)
               m_reversal = 0;
         }
         datetime dayStart = (datetime)((long)timeSec/86400*86400);
         m_nextday = dayStart + 86400;
      }

      // Verificar condicao do tipo de cluster
      if(!newcluster && m_current.count>0)
      {
         switch(InpClusterType)
         {
         case TYPE_TIMESLOT:
            if(timeSec>=m_nexttime)
            {
               nt = (datetime)((long)timeSec/m_timeslot*m_timeslot);
               m_nexttime = nt + m_timeslot;
               newcluster = true;
            }
            break;

         case TYPE_DELTA:
            if(MathAbs(m_current.delta)>=InpCriterion)
               newcluster = true;
            else
               m_remainder = InpCriterion-(int)MathAbs(m_current.delta);
            break;

         case TYPE_VOLUMES:
            {
               long v = m_current.sum_ask + m_current.sum_bid;
               if(v>=InpCriterion) newcluster = true;
               else m_remainder = InpCriterion-(int)v;
            }
            break;

         case TYPE_PRICE:
            if(MathAbs(last-m_current.low)>(InpCriterion-1)*m_priceStep+FLT_EPSILON ||
               MathAbs(last-m_current.high)>(InpCriterion-1)*m_priceStep+FLT_EPSILON)
               newcluster = true;
            else
            {
               int rng = (m_priceStep>0) ? (int)MathRound((m_current.high-m_current.low)/m_priceStep) : 0;
               m_remainder = InpCriterion - rng;
            }
            break;

         case TYPE_COUNT:
            if(m_current.count>=InpCriterion) newcluster = true;
            else m_remainder = InpCriterion - m_current.count;
            break;

         case TYPE_DEAL:
            if(m_typelastdeal>=0 && m_typelastdeal!=deal)
               newcluster = true;
            break;

         case TYPE_REVERSAL:
            if(m_reversal>0)
            {
               if(m_current.high-last>=InpCriterion*m_priceStep-FLT_EPSILON)
               { newcluster=true; m_reversal=0; }
               else if(m_priceStep>0)
                  m_remainder = InpCriterion-(int)((m_current.high-last)/m_priceStep);
            }
            else if(m_reversal<0)
            {
               if(last-m_current.low>=InpCriterion*m_priceStep-FLT_EPSILON)
               { newcluster=true; m_reversal=0; }
               else if(m_priceStep>0)
                  m_remainder = InpCriterion-(int)((last-m_current.low)/m_priceStep);
            }
            break;

         case TYPE_OPEN:
            if(MathAbs(last-m_current.open)>(InpCriterion-1)*m_priceStep+FLT_EPSILON)
               newcluster = true;
            break;
         }
      }

      // Criar novo cluster
      if(newcluster && m_current.count>0)
      {
         m_remainder = InpCriterion;

         // Calcular maxdeltalevel final
         m_current.maxdeltalevel = 0;
         for(int i=0; i<m_current.size; i++)
         {
            long v = MathAbs(m_current.volumes[i].ask - m_current.volumes[i].bid);
            if(v>m_current.maxdeltalevel) m_current.maxdeltalevel = v;
         }
         if(m_current.maxdeltalevel>m_gmax.delta)
            m_gmax.delta = m_current.maxdeltalevel;

         // Imprimir APENAS os 2 primeiros clusters (com niveis)
         if(m_count < 2)
         {
            PrintFormat("\n=== CLUSTER #%d (engine) ===", m_count+1);
            PrintCluster(m_current);
            for(int i=0; i<m_current.size; i++)
            {
               double levelPrice = m_current.low + i * m_priceStep;
               PrintFormat("    [%.3f] ASK:%5I64d (%2d)  BID:%5I64d (%2d)  D:%+I64d",
                           levelPrice,
                           m_current.volumes[i].ask, m_current.volumes[i].nask,
                           m_current.volumes[i].bid, m_current.volumes[i].nbid,
                           m_current.volumes[i].ask - m_current.volumes[i].bid);
            }
         }

         m_count++;
         m_currpos++;
         m_gmax.end = m_currpos;

         // Iniciar novo cluster
         InitCluster(last, timeMsc, nt);

         // Primeiro volume do novo cluster
         m_current.delta = (deal>0) ? volume : -volume;
         m_current.maxdelta = m_current.delta;
         m_current.mindelta = m_current.delta;

         // Atualizar maxdays
         if(m_cday<ArraySize(m_maxdays))
         {
            if(m_cday>0 && m_maxdays[m_cday].low==DBL_MAX)
            {
               m_maxdays[m_cday].start = m_currpos;
               m_maxdays[m_cday].low   = last;
               m_maxdays[m_cday].high  = last;
            }
            m_maxdays[m_cday].end = m_currpos;
         }
      }
      else
      {
         if(m_lasttickmsc==timeMsc) m_indextick++;
         else m_indextick=0;
         m_lasttickmsc = timeMsc;
      }

      // Salvar ultima preco
      m_current.close       = last;
      m_current.closetime_msc = timeMsc;
      m_current.count++;
      m_typelastdeal = deal;
      m_totalProcessed++;

      // Determinar indice de preco no cluster
      double low  = m_current.low;
      double high = m_current.high;
      int ix;

      if(last < low - FLT_EPSILON)
      {
         AddLevelsLow(m_current, last);
         m_current.low = last;
         m_reversal = -1;
         ix = 0;
         if(last<m_gmax.low) m_gmax.low = last;
         if(m_cday<ArraySize(m_maxdays) && last<m_maxdays[m_cday].low)
            m_maxdays[m_cday].low = last;
      }
      else if(last > high + FLT_EPSILON)
      {
         AddLevelsHigh(m_current, last);
         m_current.high = last;
         m_reversal = 1;
         ix = m_current.size - 1;
         if(last>m_gmax.high) m_gmax.high = last;
         if(m_cday<ArraySize(m_maxdays) && last>m_maxdays[m_cday].high)
            m_maxdays[m_cday].high = last;
      }
      else
      {
         ix = MINDEX(last, m_current.low);
      }

      // Adicionar volume ao nivel
      if(ix>=0 && ix<m_current.size)
      {
         if(deal>0)
         {
            m_current.volumes[ix].ask += volume;
            m_current.volumes[ix].nask++;
            m_current.sum_ask += volume;
            m_current.sum_nask++;
            if(m_current.volumes[ix].ask>m_current.maxask)
            {
               m_current.maxask  = m_current.volumes[ix].ask;
               m_current.imaxask = ix;
               if(m_current.volumes[ix].ask>m_gmax.ask)
                  m_gmax.ask = m_current.volumes[ix].ask;
            }
         }
         else
         {
            m_current.volumes[ix].bid += volume;
            m_current.volumes[ix].nbid++;
            m_current.sum_bid += volume;
            m_current.sum_nbid++;
            if(m_current.volumes[ix].bid>m_current.maxbid)
            {
               m_current.maxbid  = m_current.volumes[ix].bid;
               m_current.imaxbid = ix;
               if(m_current.volumes[ix].bid>m_gmax.bid)
                  m_gmax.bid = m_current.volumes[ix].bid;
            }
         }

         // Atualizar maxdeltalevel incrementalmente
         long d = MathAbs(m_current.volumes[ix].ask - m_current.volumes[ix].bid);
         if(d>m_current.maxdeltalevel) m_current.maxdeltalevel = d;

         // Recalcular delta
         m_current.delta = m_current.sum_ask - m_current.sum_bid;
         if(m_current.delta>m_current.maxdelta) m_current.maxdelta = m_current.delta;
         else if(m_current.delta<m_current.mindelta) m_current.mindelta = m_current.delta;

         // Max total no nivel
         long total = m_current.volumes[ix].ask + m_current.volumes[ix].bid;
         if(total>m_current.max_total)
         {
            m_current.max_total = total;
            m_current.imax = ix;
            if(total>m_gmax.sum) m_gmax.sum = total;
         }
      }

      return newcluster;
   }

   //+------------------------------------------------------------------+
   //| Processa tick bruto (determina preco/volume/deal para CFD)        |
   //+------------------------------------------------------------------+
   bool ProcessTick(MqlTick &tick)
   {
      double price;
      long   vol;
      int    deal;
      double diff = 0;  // para dump CSV

      // Se tem last > 0 (exchange/futuros)
      if(tick.last > 0)
      {
         price = tick.last;
         vol   = (tick.volume>0) ? (long)tick.volume : 1;

         if((tick.flags & TICK_FLAG_BUY)!=0)       deal = 1;
         else if((tick.flags & TICK_FLAG_SELL)!=0)  deal = 0;
         else
         {
            m_totalSkipped++;
            return false; // tick info sem trade
         }
      }
      else
      {
         // CFD: Ticks ponderados (volume = movimento de preco)
         price = tick.bid;
         if(price<=0) { m_totalSkipped++; return false; }

         if(m_prevPrice==0)
         {
            // Primeiro tick: incluir com vol=0 (como o YuCluster faz)
            m_prevPrice = price;
            return AddTick(price, 0, (datetime)tick.time, tick.time_msc, 0);
         }

         // Diff em pontos (volume = movimento de preco)
         diff = MathRound((price - m_prevPrice) / m_tickSize);
         m_prevPrice = price;

         if(diff==0) { m_totalSkipped++; return false; }

         vol  = (long)MathAbs(diff);
         deal = (diff>0) ? 1 : 0;
         m_lastDeal = deal;
      }

      // Debug: imprimir tick individual
      if(InpDebugTicks>0 && m_debugCount<InpDebugTicks)
      {
         m_debugCount++;
         string dealStr = (deal>0) ? "BUY" : "SELL";
         PrintFormat("[tick#%d] time=%s.%03d  bid=%.3f  nps=%.3f  vol=%I64d  %s  prevBid=%.3f  clDelta=%+I64d  clCount=%d",
                     m_debugCount,
                     TimeToString((datetime)tick.time, TIME_SECONDS),
                     (int)(tick.time_msc%1000),
                     price, NPS(price), vol, dealStr,
                     m_prevPrice,
                     m_current.delta, m_current.count);
      }

      // Dump tick para CSV
      if(g_dumpFile != INVALID_HANDLE)
      {
         FileWrite(g_dumpFile,
                   (string)tick.time_msc,
                   DoubleToString(price, 3),
                   DoubleToString(tick.ask, 3),
                   (string)tick.flags,
                   DoubleToString(NPS(price), 3),
                   DoubleToString(diff, 0),
                   (string)vol,
                   (string)deal,
                   (string)m_count,
                   (string)m_current.delta,
                   (string)m_current.sum_ask,
                   (string)m_current.sum_bid,
                   (string)m_current.count);
      }

      return AddTick(price, vol, (datetime)tick.time, tick.time_msc, deal);
   }

   //+------------------------------------------------------------------+
   //| Imprime status do cluster atual                                   |
   //+------------------------------------------------------------------+
   void PrintStatus()
   {
      PrintFormat("[engine] Clusters=%d  delta_parcial=%I64d  levels=%d  count=%d  "
                  "recebidos=%d  pulados=%d  processados=%d",
                  m_count, m_current.delta, m_current.size, m_current.count,
                  m_totalReceived, m_totalSkipped, m_totalProcessed);
   }

   //+------------------------------------------------------------------+
   //| Imprime cluster em formacao (progresso)                           |
   //+------------------------------------------------------------------+
   void PrintProgress()
   {
      string side = (m_current.delta>0) ? "BUY" : ((m_current.delta<0) ? "SELL" : "-");
      Comment(StringFormat("CLUSTER | %s | ASK=%I64d  BID=%I64d  D=%+I64d  lvls=%d  count=%d  rem=%d  %.3f-%.3f",
              side, m_current.sum_ask, m_current.sum_bid, m_current.delta,
              m_current.size, m_current.count, m_remainder,
              m_current.low, m_current.high));
   }
};

//+------------------------------------------------------------------+
//| NPS standalone (para teste fora da engine)                        |
//+------------------------------------------------------------------+
double TestNPS(double price, double tickSize, double priceStep)
{
   if(priceStep<=0) return price;
   long pricePts = (long)MathRound(price / tickSize);
   long stepPts  = (long)MathRound(priceStep / tickSize);
   if(stepPts<=0) return price;
   long idx = (pricePts + stepPts/2) / stepPts;
   return NormalizeDouble(idx * priceStep, 10);
}

//+------------------------------------------------------------------+
//| Teste de formulas de diff nos 2 primeiros clusters                |
//+------------------------------------------------------------------+
void TestFirstCluster(MqlTick &ticks[], int numTicks)
{
   double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   int NM = 6;
   int NUM_CL = 2;
   int i = 0;
   int m = 0;
   int ci = 0;
   int ri = 0;

   if(tickSize<=0) tickSize = SymbolInfoDouble(_Symbol, SYMBOL_POINT);

   // Ref cluster 1
   int    rc1 = 169;
   long   ra1 = 9246;
   long   rb1 = 7740;
   long   rd1 = 1506;

   // Arrays de estado (tamanho fixo)
   double prev[6];
   int    clIdx[6];
   bool   done[6];
   long   rAsk[12];
   long   rBid[12];
   int    rCnt[12];
   double rOpen[12];
   double rClose[12];
   double rHigh[12];
   double rLow[12];

   for(m=0; m<6; m++) { prev[m]=0; clIdx[m]=0; done[m]=false; }
   for(i=0; i<12; i++) { rAsk[i]=0; rBid[i]=0; rCnt[i]=0; rOpen[i]=0; rClose[i]=0; rHigh[i]=0; rLow[i]=0; }

   // Processar ticks
   for(i=0; i<numTicks; i++)
   {
      double price = ticks[i].bid;
      if(price<=0) continue;

      bool allDone = true;
      for(m=0; m<NM; m++) { if(!done[m]) allDone=false; }
      if(allDone) break;

      for(m=0; m<NM; m++)
      {
         if(done[m]) continue;
         ci = clIdx[m];
         ri = ci * NM + m;

         if(prev[m]==0)
         {
            prev[m] = price;
            double nps = TestNPS(price, tickSize, InpPriceStep);
            rOpen[ri]=nps; rHigh[ri]=nps; rLow[ri]=nps; rClose[ri]=nps;
            rCnt[ri] = 1;
            continue;
         }

         double rawVal = (price - prev[m]) / tickSize;
         long diff = 0;
         double f = 0;
         switch(m)
         {
            case 0: diff = (long)MathRound(rawVal); break;
            case 1: diff = (long)(rawVal); break;
            case 2: diff = (long)MathRound(price/tickSize) - (long)MathRound(prev[m]/tickSize); break;
            case 3: diff = (long)(price/tickSize) - (long)(prev[m]/tickSize); break;
            case 4: diff = (long)MathRound((NormalizeDouble(price,digits) - NormalizeDouble(prev[m],digits)) / tickSize); break;
            case 5: f=MathRound(1.0/tickSize); diff=(long)MathRound((price-prev[m])*f); break;
         }
         prev[m] = price;
         if(diff==0) continue;

         long vol = MathAbs(diff);
         int  deal = (diff>0) ? 1 : 0;
         double nps = TestNPS(price, tickSize, InpPriceStep);
         long curDelta = rAsk[ri] - rBid[ri];

         if(rCnt[ri]>0 && MathAbs(curDelta) >= InpCriterion)
         {
            clIdx[m]++;
            if(clIdx[m] >= NUM_CL) { done[m] = true; continue; }
            ci = clIdx[m];
            ri = ci * NM + m;
            rOpen[ri]=nps; rHigh[ri]=nps; rLow[ri]=nps; rClose[ri]=nps;
            rCnt[ri]=1;
            if(deal>0) rAsk[ri] += vol; else rBid[ri] += vol;
            continue;
         }

         rClose[ri] = nps;
         rCnt[ri]++;
         if(nps < rLow[ri] - FLT_EPSILON)  rLow[ri]  = nps;
         if(nps > rHigh[ri] + FLT_EPSILON)  rHigh[ri] = nps;
         if(deal>0) rAsk[ri] += vol; else rBid[ri] += vol;
      }
   }

   // Nomes dos metodos
   string nm0="MathRound";
   string nm1="(long)cast";
   string nm2="IntPts_Round";
   string nm3="IntPts_Cast";
   string nm4="NormDbl";
   string nm5="Mult1000";
   string nms[6];
   nms[0]=nm0; nms[1]=nm1; nms[2]=nm2; nms[3]=nm3; nms[4]=nm4; nms[5]=nm5;

   // Imprimir
   for(ci=0; ci<NUM_CL; ci++)
   {
      Print("");
      PrintFormat("################################################################");
      PrintFormat("#  CLUSTER #%d  -  6 formulas vs referencia", ci+1);
      PrintFormat("################################################################");
      PrintFormat("  %-16s %6s %8s %8s %8s %10s %10s %10s %10s",
                  "Formula", "Count", "ASK", "BID", "Delta", "Open", "Close", "High", "Low");
      if(ci==0)
         PrintFormat("  %-16s %6d %8d %8d %8d %10.3f %10.3f %10.3f %10.3f  <<<",
                     "REFERENCIA", rc1, (int)ra1, (int)rb1, (int)rd1,
                     4643.700, 4645.200, 4645.200, 4642.650);

      for(m=0; m<NM; m++)
      {
         ri = ci * NM + m;
         long delta = rAsk[ri] - rBid[ri];
         string diffs = "";
         if(ci==0)
         {
            if(rAsk[ri]!=ra1) diffs += StringFormat(" A%+I64d", rAsk[ri]-ra1);
            if(rBid[ri]!=rb1) diffs += StringFormat(" B%+I64d", rBid[ri]-rb1);
            if(delta!=rd1)    diffs += StringFormat(" D%+I64d", delta-rd1);
            if(rCnt[ri]!=rc1) diffs += StringFormat(" C%+d", rCnt[ri]-rc1);
            if(rCnt[ri]==rc1 && rAsk[ri]==ra1 && rBid[ri]==rb1) diffs = " *** PERFEITO ***";
         }
         PrintFormat("  %-16s %6d %8I64d %8I64d %8I64d %10.3f %10.3f %10.3f %10.3f%s",
                     nms[m], rCnt[ri], rAsk[ri], rBid[ri], delta,
                     rOpen[ri], rClose[ri], rHigh[ri], rLow[ri], diffs);
      }
   }
   Print("################################################################");
}

//+------------------------------------------------------------------+
//| Variaveis globais                                                 |
//+------------------------------------------------------------------+
CClusterEngine g_engine;
long           g_lastMsc = 0;
int            g_dumpFile = INVALID_HANDLE;  // handle do arquivo CSV

//+------------------------------------------------------------------+
//| Expert initialization                                             |
//+------------------------------------------------------------------+
int OnInit()
{
   double tickSize = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(tickSize<=0) tickSize = SymbolInfoDouble(_Symbol, SYMBOL_POINT);

   PrintFormat("[info] %s | tick_size=%.5f | CRITERION=%d | PRICE_STEP=%.3f",
               _Symbol, tickSize, InpCriterion, InpPriceStep);

   // Criar engine
   g_engine.Create(tickSize, InpPriceStep);

   // Abrir CSV para dump de ticks
   if(InpDumpTicks)
   {
      string fname = "ClusterTicks_" + _Symbol + ".csv";
      g_dumpFile = FileOpen(fname, FILE_WRITE|FILE_CSV|FILE_ANSI, ',');
      if(g_dumpFile != INVALID_HANDLE)
      {
         FileWrite(g_dumpFile, "time_msc", "bid", "ask", "flags",
                   "nps", "diff", "vol", "deal", "cluster_id",
                   "cl_delta", "cl_ask", "cl_bid", "cl_count");
         PrintFormat("[dump] Arquivo: MQL5\\Files\\%s", fname);
      }
      else
         Print("[dump] ERRO ao abrir arquivo CSV!");
   }

   // Carregar historico
   // Inicio do dia atual do servidor, menos dias extras de historico
   datetime dayStart  = (datetime)((long)TimeCurrent()/86400*86400);
   datetime startTime = dayStart - (InpHistoryDays-1)*86400;
   datetime endTime   = TimeCurrent();

   Print("");

   MqlTick ticks[];
   int copied = CopyTicks(_Symbol, ticks, COPY_TICKS_INFO,
                           (long)startTime*1000, 0);

   // Se nao achou ticks (ex: fim de semana), tentar dia anterior
   if(copied<=0 && InpHistoryDays==1)
   {
      startTime = dayStart - 86400;
      PrintFormat("[info] Sem ticks hoje, tentando dia anterior (%s -> %s)...",
                  TimeToString(startTime), TimeToString(endTime));
      copied = CopyTicks(_Symbol, ticks, COPY_TICKS_INFO,
                          (long)startTime*1000, 0);
   }

   if(copied<=0)
   {
      Print("Sem ticks no historico.");
      g_lastMsc = (long)TimeCurrent()*1000;
   }
   else
   {
      // Teste de 6 formulas nos 2 primeiros clusters
      TestFirstCluster(ticks, copied);

      // Engine principal (so imprime clusters 1 e 2)
      Print("\n=== ENGINE PRINCIPAL (incl1st) ===");
      for(int i=0; i<copied; i++)
         g_engine.ProcessTick(ticks[i]);

      g_lastMsc = ticks[copied-1].time_msc;
   }

   Print("");

   // Timer para polling
   EventSetMillisecondTimer(250);

   return INIT_SUCCEEDED;
}

//+------------------------------------------------------------------+
//| Expert deinitialization                                            |
//+------------------------------------------------------------------+
void OnDeinit(const int reason)
{
   EventKillTimer();
   Comment("");
   if(g_dumpFile != INVALID_HANDLE)
   {
      FileClose(g_dumpFile);
      g_dumpFile = INVALID_HANDLE;
      Print("[dump] CSV fechado.");
   }
}

//+------------------------------------------------------------------+
//| OnTick - processa ticks em tempo real                             |
//+------------------------------------------------------------------+
void OnTick()
{
   PollNewTicks();
}

//+------------------------------------------------------------------+
//| OnTimer - backup poll para quando nao ha OnTick                   |
//+------------------------------------------------------------------+
void OnTimer()
{
   PollNewTicks();
}

//+------------------------------------------------------------------+
//| Poll para novos ticks                                             |
//+------------------------------------------------------------------+
void PollNewTicks()
{
   MqlTick ticks[];
   int copied = CopyTicks(_Symbol, ticks, COPY_TICKS_INFO, g_lastMsc+1, 0);

   if(copied<=0) return;

   for(int i=0; i<copied; i++)
   {
      if(ticks[i].time_msc <= g_lastMsc) continue;

      bool closed = g_engine.ProcessTick(ticks[i]);

      if(closed)
      {
         // Cluster foi fechado e impresso em AddTick
      }
   }

   g_lastMsc = ticks[copied-1].time_msc;

   // Atualizar comment com progresso
   g_engine.PrintProgress();
}
//+------------------------------------------------------------------+
