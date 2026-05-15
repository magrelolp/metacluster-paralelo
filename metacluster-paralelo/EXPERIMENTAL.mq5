//+------------------------------------------------------------------+
//|                 GammaDelta Advisor v31 (VIDRO PANEL)             |
//|      Fusão Total: Gamma, Delta, Sync Live e Auto-Load            |
//|   v31: Gamma/1oTick DIRETO nos G1/G2 — chart vidro 100% limpo   |
//|    Copyright 2025, GIANFRANCO ANDRIGUETO - faculdadetrader.com.br |
//+------------------------------------------------------------------+
#property copyright "Copyright 2025, Gianfranco Andrigueto"
#property link      "https://www.faculdadetrader.com.br"
#property version   "31.0"
#property strict

#include <Trade\Trade.mqh>
CTrade m_trade;

#define Z_BG      900
#define Z_SEP     910
#define Z_TXT     920
#define Z_BTN     930

#import "wininet.dll"
   int InternetOpenW(string agent, int accessType, string proxy, string proxyBypass, int flags);
   int InternetOpenUrlW(int internetSession, string url, string headers, int headersLength, int flags, int context);
   int InternetReadFile(int file, uchar &buffer[], int numberOfBytesToRead, int &numberOfBytesRead);
   int InternetCloseHandle(int handle);
#import
#import "user32.dll"
   short GetAsyncKeyState(int vKey);
#import
#import "shell32.dll"
   int ShellExecuteW(int hwnd, string lpOperation, string lpFile, string lpParameters, string lpDirectory, int nShowCmd);
#import

struct GammaLevel { string name; double price; color line_color; ENUM_LINE_STYLE line_style; int line_width; bool show_line; bool show_label; };
struct MarketData {
    double scalpDelta, scalpAnsiosoDelta, microDelta, dayDelta;
    double scalpPasso, scalpAnsiosoPasso, microPasso, dayPasso;
    double currentVolume, volumeRatio;
    string volumeStatus; color volumeColor;
    double volatility; string volatilityStatus; color volatilityColor;
    double spread, price; bool isValid;
};

#define FONT_NAME "Calibri"
#define FONT_BOLD "Calibri Bold"
const string PANEL_NAME_PREFIX = "DeltaIdealInd_";
const double SCALP_DIVISOR    = 6.0;
const double MICRO_MULTIPLIER = 1.0/3.0;
const int    DI_VolumeBars    = 20;
const int    DI_Periodo       = 14;
const double DI_PercentualAtualizacaoDelta = 15.0;

const color PANEL_COLOR_BG      = C'22,22,22';
const color PANEL_SEPARATOR_CLR = C'50,50,50';
const color TEXT_COLOR_HEADER   = C'0,170,255';
const color TEXT_COLOR_VALUE    = C'255,255,255';
const color TEXT_COLOR_LABEL    = C'180,180,180';
const color TEXT_COLOR_LIVE     = C'160,160,160';
const color TEXT_COLOR_SUBTLE   = C'100,100,100';
const color TEXT_COLOR_CREDITS  = C'120,120,120';
const color COLOR_BTN_INACTIVE  = C'80,80,80';
const color CHART_BG_COLOR      = C'30,35,40';

const color COLOR_C1_ACTIVE     = C'255,100,80';
const color COLOR_PADRAO_ACTIVE = C'46,204,113';
const color COLOR_ROSA_ACTIVE   = C'220,50,140';

const color COLOR_SLOT_1 = C'0,150,255';
const color COLOR_SLOT_2 = C'46,204,113';
const color COLOR_SLOT_3 = C'255,165,0';
const color COLOR_SLOT_4 = C'220,50,220';

const color COLOR_BTN_A  = C'0,180,180';

string g_last_extraction_time = "Aguardando...";

GammaLevel levels[];
int total_levels = 0;
string object_prefix = "GammaLevel_";
const string FIRSTTICK_PREFIX = "FirstTick_";
const string NASDAQ_URL = "https://faculdadetrader.com.br/gamma/niveisNASDAQ.txt";
const string XAUUSD_URL = "https://faculdadetrader.com.br/gamma/niveisXAU.txt";
enum ENUM_ASSET_TYPE { ASSET_NASDAQ, ASSET_XAUUSD, ASSET_BTCUSD, ASSET_UNKNOWN };
const double BTC_SCALP_MULTIPLIER = 1.5;

long idCharts[4];
ENUM_TIMEFRAMES slotTimeframe[4] = {PERIOD_M1, PERIOD_M5, PERIOD_M15, PERIOD_M30};
string slotLabel[4] = {"G1","G2","G3","G4"};
long idBoletaCached = -1;
const ushort EVENT_ID_SYNC = 7430;

int g_dest_c1_scalp=0, g_dest_c1_ansioso=1, g_dest_c1_micro=0, g_dest_c1_day=1;
int g_dest_scalp=0, g_dest_ansioso=1, g_dest_micro=0, g_dest_day=1;
int g_dest_scalp2=0, g_dest_ansioso2=1, g_dest_micro2=0, g_dest_day2=1;

string panelName = "";
ENUM_ASSET_TYPE g_assetType = ASSET_UNKNOWN;
int atrHandle=INVALID_HANDLE, atrHandleM1=INVALID_HANDLE;
int g_panel_x=0, g_panel_y=0;

bool g_show_c1_scalp=false, g_show_c1_ansioso=false, g_show_c1_micro=false, g_show_c1_day=false;
bool g_show_scalp=true, g_show_ansioso=true, g_show_micro=false, g_show_day=false;
bool g_show_scalp2=false, g_show_ansioso2=false, g_show_micro2=false, g_show_day2=false;

bool g_show_market=true;

double g_stable_scalpDelta=0, g_stable_ansiosoDelta=0, g_stable_microDelta=0, g_stable_dayDelta=0;

double g_sent_c1_scalpDelta=0, g_sent_c1_scalpPasso=0;
double g_sent_c1_ansiosoDelta=0, g_sent_c1_ansiosoPasso=0;
double g_sent_c1_microDelta=0, g_sent_c1_microPasso=0;
double g_sent_c1_dayDelta=0, g_sent_c1_dayPasso=0;
double g_sent_scalpDelta=0, g_sent_scalpPasso=0;
double g_sent_ansiosoDelta=0, g_sent_ansiosoPasso=0;
double g_sent_microDelta=0, g_sent_microPasso=0;
double g_sent_dayDelta=0, g_sent_dayPasso=0;
double g_sent_scalpDelta2=0, g_sent_scalpPasso2=0;
double g_sent_ansiosoDelta2=0, g_sent_ansiosoPasso2=0;
double g_sent_microDelta2=0, g_sent_microPasso2=0;
double g_sent_dayDelta2=0, g_sent_dayPasso2=0;

bool g_loaded = false;

int g_firsttick_last_count = 0;

input group "=== [LICENCA] ===";
input string EmailLicenca = ""; // E-mail da Licenca
input group "=== [GAMMA] CONFIGURACAO ===";
input bool   InpShowGamma        = true;   // Mostrar Niveis Gamma
input int    InpTextCandleOffset = 1;      // Vela para exibir o nome (0=atual, 1=anterior)
input double InpPriceOffset      = 0.0;    // Deslocamento de preco em pontos
input double InpMergeThreshold   = 1.0;    // Distancia para agrupar niveis proximos (pontos)
input group "=== [GAMMA] CORES ===";
input color InpDefaultColor        = clrYellow;     // Cor padrao dos niveis
input color InpCallResistanceColor = clrRed;        // Cor de resistencia CALL
input color InpPutSupportColor     = clrGreen;      // Cor de suporte PUT
input color InpHVLColor            = clrWhite;      // Cor do nivel KEY/HVL
input color InpMinMaxColor         = clrOrange;     // Cor dos niveis MIN e MAX
input color InpGEXColor            = clrDodgerBlue; // Cor do nivel Gamma/GEX
input color InpGammaWallColor      = clrMaroon;     // Cor do Gamma Wall e FLIP
input group "=== [1o TICK DO DIA] ===";
input bool             InpShowFirstTick  = false;      // Mostrar 1o Tick do Dia
input int              InpFirstTickDays  = 10;         // Quantidade de dias anteriores
input color            InpFirstTickColor = clrMagenta; // Cor da linha do 1o Tick
input ENUM_LINE_STYLE  InpFirstTickStyle = STYLE_DASH; // Estilo da linha do 1o Tick
input int              InpFirstTickWidth = 1;          // Espessura da linha do 1o Tick
input group "=== [CALCULO MANUAL] ===";
input bool   InpCalculoManual = false; // Habilitar ajuste manual +/- no Delta
input double InpPassoAjuste   = 500;   // Passo de ajuste dos botoes + e - (pontos)

//+------------------------------------------------------------------+
//| LICENÇA + DLL                                                    |
//+------------------------------------------------------------------+
string DownloadURL_DLL(string url) {
   int internet = InternetOpenW("Mozilla/5.0", 1, NULL, NULL, 0);
   if(internet <= 0) return "";
   int flags = (int)0x84000000;
   int file = InternetOpenUrlW(internet, url, NULL, 0, flags, 0);
   if(file <= 0) { InternetCloseHandle(internet); return ""; }
   string result = ""; uchar buffer[2048]; int bytesRead = 0;
   while(InternetReadFile(file, buffer, 2048, bytesRead)) {
       if(bytesRead <= 0) break;
       result += CharArrayToString(buffer, 0, bytesRead);
       ArrayInitialize(buffer, 0);
   }
   InternetCloseHandle(file); InternetCloseHandle(internet);
   return result;
}

uint MeuHashSimples(string texto) { uint hash = 0; for(int i=0; i<StringLen(texto); i++) hash = 31*hash + StringGetCharacter(texto,i); return hash; }

bool ValidarAcessoComUUID(string email, string uuid) {
   string url = "https://www.faculdadetrader.com.br/?verificar_licenca=1&email="+email+"&token=Jesus89@&uuid="+uuid;
   string res = DownloadURL_DLL(url);
   return (StringFind(res, "\"tem_gamma\":true") != -1);
}

bool ChecarLicencaDiaria(string email, string uuid) {
    string gvName = "GD_Auth_" + StringFormat("%u", MeuHashSimples(email + uuid));
    int todayDay  = (int)(TimeLocal() / 86400);
    if(GlobalVariableCheck(gvName) && (int)GlobalVariableGet(gvName) == todayDay) {
        Print("OK Licenca em cache — dia ", todayDay);
        return true;
    }
    if(!ValidarAcessoComUUID(email, uuid)) return false;
    GlobalVariableSet(gvName, (double)todayDay);
    Print("OK Licenca validada e salva para o dia ", todayDay);
    return true;
}

MarketData CalculateMarketData() {
    MarketData data; data.isValid = false;
    if(atrHandle==INVALID_HANDLE || atrHandleM1==INVALID_HANDLE) return data;
    double pt = SymbolInfoDouble(_Symbol, SYMBOL_POINT); if(pt <= 0) return data;
    int dg = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
    double pSize = (dg==3||dg==5) ? 10*pt : pt;
    double mult  = (dg==3||dg==5) ? 10.0 : 1.0;
    double bM1[], bD[];
    if(CopyBuffer(atrHandleM1,0,0,1,bM1)<=0 || CopyBuffer(atrHandle,0,0,1,bD)<=0) return data;
    double rawD=(bD[0]/pSize)*mult; double rawS=(bM1[0]/pSize)*mult; double f=1850.0/2000.0;
    data.dayDelta=rawD*f; data.scalpDelta=rawS*f;
    if(g_assetType==ASSET_BTCUSD) data.scalpDelta *= BTC_SCALP_MULTIPLIER;
    data.scalpAnsiosoDelta = data.scalpDelta*3.0;
    data.microDelta        = data.scalpDelta*MICRO_MULTIPLIER;
    data.scalpPasso        = data.scalpDelta/SCALP_DIVISOR;
    data.scalpAnsiosoPasso = data.scalpAnsiosoDelta/SCALP_DIVISOR;
    data.microPasso        = data.microDelta/SCALP_DIVISOR;
    data.dayPasso          = data.dayDelta/SCALP_DIVISOR;
    MqlRates r[]; ArraySetAsSeries(r,true);
    if(CopyRates(_Symbol,PERIOD_CURRENT,0,DI_VolumeBars,r)>=DI_VolumeBars) {
        long tV=0; for(int i=1;i<DI_VolumeBars;i++) tV+=r[i].tick_volume;
        double aV=(double)tV/(DI_VolumeBars-1); data.currentVolume=(double)r[0].tick_volume;
        if(aV>0) {
            data.volumeRatio=(data.currentVolume/aV)*100.0;
            data.volumeStatus=(data.volumeRatio>150)?"FORTE":(data.volumeRatio<50)?"FRACO":"NORMAL";
            data.volumeColor=(data.volumeRatio>150)?C'255,82,82':(data.volumeRatio<50)?C'255,183,77':C'46,204,113';
        }
    }
    data.volatility=data.dayDelta;
    data.volatilityStatus=(data.dayDelta>15)?"ALTA":(data.dayDelta<5)?"BAIXA":"NORMAL";
    data.volatilityColor=(data.dayDelta>15)?C'255,82,82':(data.dayDelta<5)?C'46,204,113':C'255,183,77';
    data.spread=(SymbolInfoInteger(_Symbol,SYMBOL_SPREAD)*pt/pSize)*mult;
    data.isValid=true;
    return data;
}

bool IsChartValid(long chartID) { return (chartID>=0 && ChartSymbol(chartID)!=""); }

color GetSlotColor(int slot) {
    if(slot==0) return COLOR_SLOT_1;
    if(slot==1) return COLOR_SLOT_2;
    if(slot==2) return COLOR_SLOT_3;
    return COLOR_SLOT_4;
}

datetime GetLastCandleTime(ENUM_TIMEFRAMES tf) {
    int offset = MathMax(0, InpTextCandleOffset);
    MqlRates r[]; ArraySetAsSeries(r,true);
    if(CopyRates(_Symbol, tf, 0, offset+1, r) >= offset+1) return r[offset].time;
    return TimeCurrent();
}

void UpdateTextPositionsOnChart(long chartID) {
    if(!IsChartValid(chartID)) return;
    ENUM_TIMEFRAMES tf = (ENUM_TIMEFRAMES)ChartPeriod(chartID);
    datetime lastTF = GetLastCandleTime(tf);
    int totalC = ObjectsTotal(chartID);
    for(int i = 0; i < totalC; i++) {
        string nome = ObjectName(chartID, i);
        if(StringFind(nome, object_prefix) < 0 && StringFind(nome, FIRSTTICK_PREFIX) < 0) continue;
        if((int)ObjectGetInteger(chartID, nome, OBJPROP_TYPE) != OBJ_TEXT) continue;
        ObjectSetInteger(chartID, nome, OBJPROP_TIME, 0, lastTF);
    }
    ChartRedraw(chartID);
}

void UpdateAllTextPositions() {
    for(int c = 0; c < 2; c++) UpdateTextPositionsOnChart(idCharts[c]);
}

void CreateGammaOnChart(long chartID) {
    if(!IsChartValid(chartID) || total_levels == 0) return;
    ObjectsDeleteAll(chartID, object_prefix, 0, -1);
    ENUM_TIMEFRAMES targetTF = (ENUM_TIMEFRAMES)ChartPeriod(chartID);
    datetime targetTime = GetLastCandleTime(targetTF);
    bool proc[]; ArrayResize(proc, total_levels); ArrayInitialize(proc, false);
    int created = 0;
    for(int i = 0; i < total_levels; i++) {
        if(proc[i]) continue;
        string desc = levels[i].name; double price = levels[i].price; color clr = levels[i].line_color;
        proc[i] = true;
        for(int j = i+1; j < total_levels; j++) {
            if(!proc[j] && MathAbs(levels[i].price - levels[j].price) <= InpMergeThreshold * _Point) { desc += " & " + levels[j].name; proc[j] = true; }
        }
        string ln = object_prefix + "L_" + IntegerToString(i);
        ObjectCreate(chartID, ln, OBJ_HLINE, 0, 0, price);
        ObjectSetInteger(chartID, ln, OBJPROP_COLOR, clr); ObjectSetInteger(chartID, ln, OBJPROP_STYLE, STYLE_SOLID);
        ObjectSetInteger(chartID, ln, OBJPROP_WIDTH, 1);   ObjectSetInteger(chartID, ln, OBJPROP_BACK, true);
        ObjectSetInteger(chartID, ln, OBJPROP_SELECTABLE, false); ObjectSetString(chartID, ln, OBJPROP_TEXT, desc);
        string txt = object_prefix + "TXT_" + IntegerToString(i);
        if(ObjectCreate(chartID, txt, OBJ_TEXT, 0, targetTime, price)) {
            ObjectSetInteger(chartID, txt, OBJPROP_COLOR, clr); ObjectSetString(chartID, txt, OBJPROP_TEXT, desc);
            ObjectSetInteger(chartID, txt, OBJPROP_FONTSIZE, 9); ObjectSetString(chartID, txt, OBJPROP_FONT, "Arial");
            ObjectSetInteger(chartID, txt, OBJPROP_ANCHOR, ANCHOR_RIGHT_UPPER);
            ObjectSetInteger(chartID, txt, OBJPROP_BACK, false); ObjectSetInteger(chartID, txt, OBJPROP_SELECTABLE, false);
        }
        created++;
    }
    ChartSetInteger(chartID, CHART_SCALEFIX, false); ChartSetInteger(chartID, CHART_AUTOSCROLL, true);
    ChartRedraw(chartID);
    Print("OK Gamma direto -> chart ", chartID, " (", EnumToString(targetTF), ") niveis: ", created);
}

void CreateFirstTickOnChart(long chartID) {
    if(!InpShowFirstTick || !IsChartValid(chartID)) return;
    ObjectsDeleteAll(chartID, FIRSTTICK_PREFIX, 0, -1);
    int days = MathMax(1, InpFirstTickDays);
    MqlRates d1[]; ArraySetAsSeries(d1, true);
    int copied = CopyRates(_Symbol, PERIOD_D1, 0, days, d1);
    if(copied < 1) return;
    int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
    ENUM_TIMEFRAMES targetTF = (ENUM_TIMEFRAMES)ChartPeriod(chartID);
    datetime targetTime = GetLastCandleTime(targetTF);
    for(int i = 0; i < copied; i++) {
        double openPrice = d1[i].open;
        MqlDateTime dt; TimeToStruct(d1[i].time, dt);
        string dateStr = StringFormat("%02d/%02d/%04d", dt.day, dt.mon, dt.year);
        string idx = IntegerToString(i);
        string lineName = FIRSTTICK_PREFIX + "L_" + idx;
        ObjectCreate(chartID, lineName, OBJ_HLINE, 0, 0, openPrice);
        ObjectSetInteger(chartID, lineName, OBJPROP_COLOR, InpFirstTickColor);
        ObjectSetInteger(chartID, lineName, OBJPROP_STYLE, InpFirstTickWidth > 1 ? STYLE_SOLID : InpFirstTickStyle);
        ObjectSetInteger(chartID, lineName, OBJPROP_WIDTH, InpFirstTickWidth);
        ObjectSetInteger(chartID, lineName, OBJPROP_BACK, true); ObjectSetInteger(chartID, lineName, OBJPROP_SELECTABLE, false);
        ObjectSetString(chartID, lineName, OBJPROP_TEXT, "1o Tick " + dateStr);
        string txtName = FIRSTTICK_PREFIX + "T_" + idx;
        if(ObjectCreate(chartID, txtName, OBJ_TEXT, 0, targetTime, openPrice)) {
            ObjectSetInteger(chartID, txtName, OBJPROP_COLOR, InpFirstTickColor);
            ObjectSetString(chartID, txtName, OBJPROP_TEXT, "1oTICK " + dateStr + " [" + DoubleToString(openPrice, digits) + "]");
            ObjectSetInteger(chartID, txtName, OBJPROP_FONTSIZE, 8); ObjectSetString(chartID, txtName, OBJPROP_FONT, "Arial");
            ObjectSetInteger(chartID, txtName, OBJPROP_ANCHOR, ANCHOR_RIGHT_UPPER);
            ObjectSetInteger(chartID, txtName, OBJPROP_BACK, false); ObjectSetInteger(chartID, txtName, OBJPROP_SELECTABLE, false);
        }
    }
    ChartRedraw(chartID);
}

void UpdateFirstTickLine() {
    if(!InpShowFirstTick) return;
    int days = MathMax(1, InpFirstTickDays);
    MqlRates d1[]; ArraySetAsSeries(d1, true);
    int copied = CopyRates(_Symbol, PERIOD_D1, 0, days, d1);
    if(copied < 1 || copied == g_firsttick_last_count) return;
    g_firsttick_last_count = copied;
    for(int i = 0; i < 2; i++) CreateFirstTickOnChart(idCharts[i]);
    Print("OK 1o Tick criado para ", copied, " dias nos charts G1/G2.");
}

//+------------------------------------------------------------------+
//| UI BUILDERS                                                       |
//+------------------------------------------------------------------+
void DI_CreateLabel(string name, string text, int x, int y, int size, color clr, string font=FONT_NAME, int anchor=ANCHOR_LEFT_UPPER) {
    if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_LABEL,0,0,0);
    ObjectSetInteger(0,name,OBJPROP_XDISTANCE,g_panel_x+x); ObjectSetInteger(0,name,OBJPROP_YDISTANCE,g_panel_y+y);
    ObjectSetString(0,name,OBJPROP_TEXT,text);   ObjectSetInteger(0,name,OBJPROP_FONTSIZE,size);
    ObjectSetInteger(0,name,OBJPROP_COLOR,clr);  ObjectSetString(0,name,OBJPROP_FONT,font);
    ObjectSetInteger(0,name,OBJPROP_ANCHOR,anchor); ObjectSetInteger(0,name,OBJPROP_ZORDER,Z_TXT);
    ObjectSetInteger(0,name,OBJPROP_BACK,false); ObjectSetInteger(0,name,OBJPROP_SELECTABLE,false);
}

void DI_CreateToggleButtonColor(string name, string text, int x, int y, bool state, color activeClr) {
    if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_BUTTON,0,0,0);
    ObjectSetInteger(0,name,OBJPROP_XDISTANCE,g_panel_x+x); ObjectSetInteger(0,name,OBJPROP_YDISTANCE,g_panel_y+y);
    ObjectSetInteger(0,name,OBJPROP_XSIZE,52);   ObjectSetInteger(0,name,OBJPROP_YSIZE,18);
    ObjectSetInteger(0,name,OBJPROP_BGCOLOR,state?activeClr:COLOR_BTN_INACTIVE);
    ObjectSetInteger(0,name,OBJPROP_COLOR,clrWhite); ObjectSetString(0,name,OBJPROP_TEXT,text);
    ObjectSetString(0,name,OBJPROP_FONT,FONT_NAME);  ObjectSetInteger(0,name,OBJPROP_FONTSIZE,7);
    ObjectSetInteger(0,name,OBJPROP_ZORDER,Z_BTN);   ObjectSetInteger(0,name,OBJPROP_BACK,false);
}

void DI_CreateSimpleButton(string name, string text, int x, int y, int w, int h, color bg) {
    if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_BUTTON,0,0,0);
    ObjectSetInteger(0,name,OBJPROP_XDISTANCE,g_panel_x+x); ObjectSetInteger(0,name,OBJPROP_YDISTANCE,g_panel_y+y);
    ObjectSetInteger(0,name,OBJPROP_XSIZE,w);    ObjectSetInteger(0,name,OBJPROP_YSIZE,h);
    ObjectSetInteger(0,name,OBJPROP_BGCOLOR,bg); ObjectSetInteger(0,name,OBJPROP_COLOR,clrWhite);
    ObjectSetString(0,name,OBJPROP_TEXT,text);   ObjectSetString(0,name,OBJPROP_FONT,FONT_NAME);
    ObjectSetInteger(0,name,OBJPROP_FONTSIZE,8); ObjectSetInteger(0,name,OBJPROP_ZORDER,Z_BTN);
    ObjectSetInteger(0,name,OBJPROP_BACK,false);
}

void DI_CreateSendButton(string name, string text, int x, int y) {
    if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_BUTTON,0,0,0);
    ObjectSetInteger(0,name,OBJPROP_XDISTANCE,g_panel_x+x); ObjectSetInteger(0,name,OBJPROP_YDISTANCE,g_panel_y+y);
    ObjectSetInteger(0,name,OBJPROP_XSIZE,55);   ObjectSetInteger(0,name,OBJPROP_YSIZE,26);
    ObjectSetInteger(0,name,OBJPROP_BGCOLOR,C'0,120,215'); ObjectSetString(0,name,OBJPROP_TEXT,text);
    ObjectSetString(0,name,OBJPROP_FONT,FONT_NAME); ObjectSetInteger(0,name,OBJPROP_FONTSIZE,8);
    ObjectSetInteger(0,name,OBJPROP_ZORDER,Z_BTN+5); ObjectSetInteger(0,name,OBJPROP_BACK,false);
}

void DI_CreateSlotButton(string name, int slot, int x, int y) {
    if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_BUTTON,0,0,0);
    ObjectSetInteger(0,name,OBJPROP_XDISTANCE,g_panel_x+x); ObjectSetInteger(0,name,OBJPROP_YDISTANCE,g_panel_y+y);
    ObjectSetInteger(0,name,OBJPROP_XSIZE,28);   ObjectSetInteger(0,name,OBJPROP_YSIZE,26);
    ObjectSetInteger(0,name,OBJPROP_BGCOLOR,GetSlotColor(slot)); ObjectSetInteger(0,name,OBJPROP_COLOR,clrWhite);
    ObjectSetString(0,name,OBJPROP_TEXT,slotLabel[slot]); ObjectSetString(0,name,OBJPROP_FONT,FONT_BOLD);
    ObjectSetInteger(0,name,OBJPROP_FONTSIZE,8); ObjectSetInteger(0,name,OBJPROP_ZORDER,Z_BTN+5);
    ObjectSetInteger(0,name,OBJPROP_BACK,false);
}

void DI_CreateBoletaButton(string name, int x, int y) {
    if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_BUTTON,0,0,0);
    ObjectSetInteger(0,name,OBJPROP_XDISTANCE,g_panel_x+x); ObjectSetInteger(0,name,OBJPROP_YDISTANCE,g_panel_y+y);
    ObjectSetInteger(0,name,OBJPROP_XSIZE,28);   ObjectSetInteger(0,name,OBJPROP_YSIZE,26);
    ObjectSetInteger(0,name,OBJPROP_BGCOLOR,C'100,0,180'); ObjectSetInteger(0,name,OBJPROP_COLOR,clrWhite);
    ObjectSetString(0,name,OBJPROP_TEXT,"B");    ObjectSetString(0,name,OBJPROP_FONT,FONT_BOLD);
    ObjectSetInteger(0,name,OBJPROP_FONTSIZE,9); ObjectSetInteger(0,name,OBJPROP_ZORDER,Z_BTN+5);
    ObjectSetInteger(0,name,OBJPROP_BACK,false);
}

void DI_CreateAtualizarButton(string name, int x, int y) {
    if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_BUTTON,0,0,0);
    ObjectSetInteger(0,name,OBJPROP_XDISTANCE,g_panel_x+x); ObjectSetInteger(0,name,OBJPROP_YDISTANCE,g_panel_y+y);
    ObjectSetInteger(0,name,OBJPROP_XSIZE,28);   ObjectSetInteger(0,name,OBJPROP_YSIZE,26);
    ObjectSetInteger(0,name,OBJPROP_BGCOLOR,COLOR_BTN_A); ObjectSetInteger(0,name,OBJPROP_COLOR,clrWhite);
    ObjectSetString(0,name,OBJPROP_TEXT,"A");    ObjectSetString(0,name,OBJPROP_FONT,FONT_BOLD);
    ObjectSetInteger(0,name,OBJPROP_FONTSIZE,9); ObjectSetInteger(0,name,OBJPROP_ZORDER,Z_BTN+5);
    ObjectSetInteger(0,name,OBJPROP_BACK,false);
}

// Botao compacto 20px para [-] [+] [A] [B] no modo manual
void DI_CreateSmallBtn(string name, string text, int x, int y, color bg) {
    if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_BUTTON,0,0,0);
    ObjectSetInteger(0,name,OBJPROP_XDISTANCE,g_panel_x+x); ObjectSetInteger(0,name,OBJPROP_YDISTANCE,g_panel_y+y);
    ObjectSetInteger(0,name,OBJPROP_XSIZE,20);   ObjectSetInteger(0,name,OBJPROP_YSIZE,26);
    ObjectSetInteger(0,name,OBJPROP_BGCOLOR,bg); ObjectSetInteger(0,name,OBJPROP_COLOR,clrWhite);
    ObjectSetString(0,name,OBJPROP_TEXT,text);   ObjectSetString(0,name,OBJPROP_FONT,FONT_BOLD);
    ObjectSetInteger(0,name,OBJPROP_FONTSIZE,10); ObjectSetInteger(0,name,OBJPROP_ZORDER,Z_BTN+5);
    ObjectSetInteger(0,name,OBJPROP_BACK,false);
}

void DI_CreateSeparator(string name, int x, int y, int width) {
    if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_RECTANGLE_LABEL,0,0,0);
    ObjectSetInteger(0,name,OBJPROP_XDISTANCE,g_panel_x+x); ObjectSetInteger(0,name,OBJPROP_YDISTANCE,g_panel_y+y);
    ObjectSetInteger(0,name,OBJPROP_XSIZE,width); ObjectSetInteger(0,name,OBJPROP_YSIZE,1);
    ObjectSetInteger(0,name,OBJPROP_BGCOLOR,PANEL_SEPARATOR_CLR); ObjectSetInteger(0,name,OBJPROP_BORDER_TYPE,BORDER_FLAT);
    ObjectSetInteger(0,name,OBJPROP_ZORDER,Z_SEP); ObjectSetInteger(0,name,OBJPROP_BACK,false);
}

void DI_CreateSeparatorColor(string name, int x, int y, int width, color clr) {
    if(ObjectFind(0,name)<0) ObjectCreate(0,name,OBJ_RECTANGLE_LABEL,0,0,0);
    ObjectSetInteger(0,name,OBJPROP_XDISTANCE,g_panel_x+x); ObjectSetInteger(0,name,OBJPROP_YDISTANCE,g_panel_y+y);
    ObjectSetInteger(0,name,OBJPROP_XSIZE,width); ObjectSetInteger(0,name,OBJPROP_YSIZE,2);
    ObjectSetInteger(0,name,OBJPROP_BGCOLOR,clr); ObjectSetInteger(0,name,OBJPROP_BORDER_TYPE,BORDER_FLAT);
    ObjectSetInteger(0,name,OBJPROP_ZORDER,Z_SEP); ObjectSetInteger(0,name,OBJPROP_BACK,false);
}

//+------------------------------------------------------------------+
//| GAMMA                                                             |
//+------------------------------------------------------------------+
void UltraCleanMainChart() {
    ChartSetInteger(0,CHART_MODE,CHART_LINE);
    ChartSetInteger(0,CHART_COLOR_BACKGROUND,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_COLOR_CHART_LINE,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_COLOR_FOREGROUND,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_COLOR_CANDLE_BULL,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_COLOR_CANDLE_BEAR,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_COLOR_CHART_UP,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_COLOR_CHART_DOWN,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_COLOR_BID,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_COLOR_ASK,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_COLOR_LAST,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_COLOR_GRID,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_SHOW_GRID,false);
    ChartSetInteger(0,CHART_COLOR_VOLUME,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_SHOW_VOLUMES,CHART_VOLUME_HIDE);
    ChartSetInteger(0,CHART_COLOR_STOP_LEVEL,CHART_BG_COLOR);
    ChartSetInteger(0,CHART_SHOW_PRICE_SCALE,false);
    ChartSetInteger(0,CHART_SHOW_DATE_SCALE,false);
    ChartSetInteger(0,CHART_SHOW_OHLC,false);
    ChartSetInteger(0,CHART_SHOW_BID_LINE,false);
    ChartSetInteger(0,CHART_SHOW_ASK_LINE,false);
    ChartSetInteger(0,CHART_SHOW_LAST_LINE,false);
    ChartSetInteger(0,CHART_SHOW_PERIOD_SEP,false);
    ChartSetInteger(0,CHART_SHOW_TRADE_LEVELS,false);
    ChartSetInteger(0,CHART_SHOW_ONE_CLICK,false);
    ChartSetInteger(0,CHART_SHOW_TICKER,false);
    ChartSetInteger(0,CHART_MOUSE_SCROLL,false);
    ChartSetInteger(0,CHART_SCALEFIX,true);
    ChartRedraw(0);
}

ENUM_ASSET_TYPE DetectAssetType(string symbol) {
    string s=symbol; StringToUpper(s);
    if(StringFind(s,"USTEC")>=0||StringFind(s,"NQ")>=0||StringFind(s,"NASDAQ")>=0) return ASSET_NASDAQ;
    if(StringFind(s,"XAU")>=0||StringFind(s,"GOLD")>=0) return ASSET_XAUUSD;
    if(StringFind(s,"BTC")>=0||StringFind(s,"BITCOIN")>=0||StringFind(s,"XBT")>=0) return ASSET_BTCUSD;
    return ASSET_UNKNOWN;
}

string GetDataURL(ENUM_ASSET_TYPE t) {
    if(t==ASSET_NASDAQ) return NASDAQ_URL;
    if(t==ASSET_XAUUSD) return XAUUSD_URL;
    return "";
}

color GetColorByType(string n) {
    string u=n; StringToUpper(u);
    if(StringFind(u,"CALL")>=0) return InpCallResistanceColor;
    if(StringFind(u,"PUT")>=0)  return InpPutSupportColor;
    if(StringFind(u,"KEY")>=0)  return InpHVLColor;
    if(StringFind(u,"MIN")>=0||StringFind(u,"MAX")>=0) return InpMinMaxColor;
    if(StringFind(u,"FLIP")>=0) return InpGammaWallColor;
    if(StringFind(u,"GAMMA")>=0) return InpGEXColor;
    return InpDefaultColor;
}

bool ParseGamma(string raw) {
    StringReplace(raw,"\r\n","\n"); StringReplace(raw,"\r","\n");
    string lines[]; int cnt=StringSplit(raw,'\n',lines); if(cnt==0) return false;
    int startIdx = 0;
    if(StringFind(lines[0], "HORARIO_EXTRACAO_LOCAL") >= 0) {
        int pos = StringFind(lines[0], ":");
        if(pos >= 0) { g_last_extraction_time = StringSubstr(lines[0], pos+1); StringTrimLeft(g_last_extraction_time); }
        startIdx = 1;
        if(cnt > 1 && StringFind(lines[1], "---") >= 0) startIdx = 2;
        Print("OK Gamma atualizado em: ", g_last_extraction_time);
    } else { Print("AVISO Gamma: header HORARIO_EXTRACAO_LOCAL nao encontrado."); }
    GammaLevel tmp[]; int v=0; ArrayResize(tmp,cnt);
    for(int i=startIdx;i<cnt;i++) {
        string l=lines[i]; StringTrimLeft(l); StringTrimRight(l);
        if(StringLen(l)==0) continue;
        int c=-1;
        for(int k=StringLen(l)-1; k>=0; k--) { if(StringGetCharacter(l,k)==':') { c=k; break; } }
        if(c<0) continue;
        string n=StringSubstr(l,0,c); string p=StringSubstr(l,c+1);
        StringTrimLeft(n); StringTrimRight(n); StringTrimLeft(p); StringTrimRight(p);
        double priceVal = StringToDouble(p);
        if(priceVal <= 0) continue;
        tmp[v].name=n; tmp[v].price=priceVal+InpPriceOffset;
        tmp[v].line_color=GetColorByType(n); tmp[v].line_style=STYLE_SOLID;
        tmp[v].line_width=1; tmp[v].show_line=true; tmp[v].show_label=true; v++;
    }
    if(v==0) return false;
    ArrayResize(levels,v); for(int i=0;i<v;i++) levels[i]=tmp[i];
    total_levels=v; return true;
}

void CloseSameSymbolCharts() {
    long currChart=ChartID(); string currSym=Symbol();
    long chart=ChartFirst();
    while(chart!=-1) {
        long next=ChartNext(chart);
        if(chart!=currChart&&chart!=idBoletaCached&&ChartSymbol(chart)==currSym) ChartClose(chart);
        chart=next;
    }
    for(int i=0;i<4;i++) idCharts[i]=-1;
    Sleep(800);
}

void OpenTwinCharts() {
    for(int slot=0; slot<=1; slot++) {
        if(!IsChartValid(idCharts[slot])) {
            idCharts[slot]=ChartOpen(_Symbol,slotTimeframe[slot]);
            if(idCharts[slot]>0) { ChartApplyTemplate(idCharts[slot],"FaculdadeTrader.tpl"); Print("OK Grafico ",slotLabel[slot]," aberto."); }
        }
    }
    if(!IsChartValid(idBoletaCached)) {
        idBoletaCached=ChartOpen(_Symbol,PERIOD_W1);
        if(idBoletaCached>0) { ChartApplyTemplate(idBoletaCached,"BoletaFaculdadeTrader.tpl"); Print("OK Boleta aberta."); }
    }
    Print("Aguardando templates carregarem (5s)...");
    Sleep(5000);
    for(int i=0; i<2; i++) {
        if(IsChartValid(idCharts[i])) {
            CreateGammaOnChart(idCharts[i]);
            string objWarn="AVISO_5_TECLA";
            ObjectCreate(idCharts[i],objWarn,OBJ_LABEL,0,0,0);
            ObjectSetInteger(idCharts[i],objWarn,OBJPROP_CORNER,CORNER_LEFT_UPPER);
            ObjectSetInteger(idCharts[i],objWarn,OBJPROP_XDISTANCE,50); ObjectSetInteger(idCharts[i],objWarn,OBJPROP_YDISTANCE,50);
            ObjectSetInteger(idCharts[i],objWarn,OBJPROP_COLOR,clrRed);  ObjectSetInteger(idCharts[i],objWarn,OBJPROP_FONTSIZE,20);
            ObjectSetString(idCharts[i],objWarn,OBJPROP_FONT,FONT_BOLD);
            ObjectSetString(idCharts[i],objWarn,OBJPROP_TEXT,"APERTE O 5 DO TECLADO NUMERICO");
            ChartRedraw(idCharts[i]);
        }
    }
}

void ReloadGammaLevels() {
    ArrayFree(levels); total_levels=0;
    if(!InpShowGamma) { Print("Gamma desabilitado."); return; }
    string url=GetDataURL(DetectAssetType(Symbol()));
    if(url=="") { Print("Ativo nao suportado: ",Symbol()); return; }
    string raw=DownloadURL_DLL(url);
    if(StringLen(raw)<=5) { Print("NAO CONSIGO ACESSAR O SERVIDOR DO GAMMA"); return; }
    if(StringFind(raw,"<!DOCTYPE")>=0 || StringFind(raw,"<html")>=0) { Print("NAO CONSIGO ACESSAR O SERVIDOR DO GAMMA"); return; }
    ParseGamma(raw);
}

void ExecutarCarregamento() {
    Print("Iniciando carregamento...");
    CloseSameSymbolCharts();
    ReloadGammaLevels();
    OpenTwinCharts();
    Sleep(1000);
    UltraCleanMainChart();
    g_firsttick_last_count = 0;
    UpdateFirstTickLine();
    ChartSetInteger(0,CHART_BRING_TO_TOP,true);
    ChartRedraw(0);
    Print("Carregamento completo!");
    g_loaded=true;
}

long GetBoletaChartID() {
    if(IsChartValid(idBoletaCached)) return idBoletaCached;
    long chart = ChartFirst();
    while(chart != -1) {
        if(ChartSymbol(chart) == _Symbol && ChartPeriod(chart) == PERIOD_W1) { idBoletaCached = chart; return chart; }
        chart = ChartNext(chart);
    }
    return -1;
}

void EnviarParaSlot(int slot, long deltaVal, double passoVal, string tag) {
    if(!IsChartValid(idCharts[slot])) {
        idCharts[slot]=ChartOpen(_Symbol,slotTimeframe[slot]);
        if(idCharts[slot]>0) {
            ChartApplyTemplate(idCharts[slot],"FaculdadeTrader.tpl");
            Sleep(1500);
            CreateGammaOnChart(idCharts[slot]);
            if(InpShowFirstTick) CreateFirstTickOnChart(idCharts[slot]);
            Print("OK Slot ",slotLabel[slot]," aberto.");
        }
        else { Print("ERRO ao abrir slot ",slotLabel[slot]); return; }
    }
    EventChartCustom(idCharts[slot],EVENT_ID_SYNC,deltaVal,passoVal,tag);
    Print("OK [",tag,"] -> ",slotLabel[slot]," Delta:",deltaVal);
    long boletaID = GetBoletaChartID();
    if(boletaID != -1) {
        EventChartCustom(boletaID,EVENT_ID_SYNC,deltaVal,passoVal,tag);
        Print("OK [",tag,"] -> Semanal (Boleta) Delta:",deltaVal);
    } else Print("AVISO [",tag,"] Grafico semanal nao encontrado!");
}

//+------------------------------------------------------------------+
//| DrawSection                                                       |
//|                                                                   |
//| Modo normal  (InpCalculoManual=false):                            |
//|   [A*] [B] [Slot] [ENVIAR]   (*A só em C1 e C3)                  |
//|                                                                   |
//| Modo manual  (InpCalculoManual=true):                             |
//|   [-] [+] [A] [B] [Slot] [ENVIAR]  (todos os blocos)             |
//|   A envia o g_sent_* atual (ajustado pelo +/-), nao o live        |
//+------------------------------------------------------------------+
int DrawSection(string prefix, string title, color blockClr,
                bool isVisible, int destSlot,
                double sentDelta, double sentPasso,
                int W, int col, int colPasso, int valDelta, int valPasso, int curY,
                bool showBtnA=false)
{
    if(!isVisible) return curY;
    DI_CreateSeparator(panelName+prefix+"_SEP",10,curY-5,W-20);
    DI_CreateLabel(panelName+prefix+"_LBL",title,col,curY,9,blockClr,FONT_BOLD);

    if(InpCalculoManual) {
        // Layout: [-](W-200) [+](W-178) [A](W-154, 28px) [B](W-122, 28px) [Slot](W-90) [ENVIAR](W-58)
        DI_CreateSmallBtn(panelName+prefix+"_BTN_MINUS", "-", W-200, curY, C'160,40,40');
        DI_CreateSmallBtn(panelName+prefix+"_BTN_PLUS",  "+", W-178, curY, C'30,140,30');
        DI_CreateAtualizarButton(panelName+prefix+"_BTN_A", W-154, curY);
        DI_CreateBoletaButton(panelName+prefix+"_BTN_B",    W-122, curY);
    } else {
        // Layout normal: [A*](W-154) [B](W-122) [Slot](W-90) [ENVIAR](W-58)
        if(showBtnA) DI_CreateAtualizarButton(panelName+prefix+"_BTN_A", W-154, curY);
        DI_CreateBoletaButton(panelName+prefix+"_BTN_B", W-122, curY);
    }

    DI_CreateSlotButton(panelName+prefix+"_SLOT", destSlot, W-90, curY);
    DI_CreateSendButton(panelName+prefix+"_BTN_SEND", "ENVIAR", W-58, curY);
    curY+=22;

    DI_CreateLabel(panelName+prefix+"_L_D","Delta:",col,curY,10,TEXT_COLOR_LABEL);
    DI_CreateLabel(panelName+prefix+"_V_D","---",valDelta,curY,12,TEXT_COLOR_LIVE,FONT_NAME,ANCHOR_RIGHT_UPPER);
    DI_CreateLabel(panelName+prefix+"_L_P","Passo:",colPasso,curY,10,TEXT_COLOR_LABEL);
    DI_CreateLabel(panelName+prefix+"_V_P","---",valPasso,curY,12,TEXT_COLOR_LIVE,FONT_NAME,ANCHOR_RIGHT_UPPER);
    curY+=20;
    DI_CreateLabel(panelName+prefix+"_L_LV","Live:",col,curY,9,TEXT_COLOR_LABEL);
    DI_CreateLabel(panelName+prefix+"_V_D_LIVE","...",valDelta,curY,12,blockClr,FONT_BOLD,ANCHOR_RIGHT_UPPER);
    DI_CreateLabel(panelName+prefix+"_V_P_LIVE","...",valPasso,curY,12,blockClr,FONT_NAME,ANCHOR_RIGHT_UPPER);
    curY+=36;
    return curY;
}

void DrawPanel() {
    ObjectsDeleteAll(0,panelName,0,-1);
    int W=310, col=15, curY=68, colPasso=165, valDelta=125, valPasso=W-15;

    string bg=panelName+"_Bg";
    ObjectCreate(0,bg,OBJ_RECTANGLE_LABEL,0,0,0);
    ObjectSetInteger(0,bg,OBJPROP_XDISTANCE,g_panel_x); ObjectSetInteger(0,bg,OBJPROP_YDISTANCE,g_panel_y);
    ObjectSetInteger(0,bg,OBJPROP_XSIZE,W); ObjectSetInteger(0,bg,OBJPROP_BGCOLOR,PANEL_COLOR_BG);
    ObjectSetInteger(0,bg,OBJPROP_BORDER_TYPE,BORDER_FLAT); ObjectSetInteger(0,bg,OBJPROP_CORNER,CORNER_LEFT_UPPER);
    ObjectSetInteger(0,bg,OBJPROP_ZORDER,Z_BG); ObjectSetInteger(0,bg,OBJPROP_BACK,false);
    ObjectSetInteger(0,bg,OBJPROP_SELECTABLE,false);

    DI_CreateLabel(panelName+"_Title","DELTA",15,15,12,TEXT_COLOR_HEADER,FONT_BOLD);
    DI_CreateLabel(panelName+"_Version","v31",68,19,8,TEXT_COLOR_VALUE,FONT_NAME);
    DI_CreateSimpleButton(panelName+"_BTN_LOAD","CARREGAR",205,11,90,22,C'255,120,0');
    DI_CreateSimpleButton(panelName+"_BTN_CALENDAR","CALENDARIO",205,37,90,18,C'0,120,180');
    DI_CreateLabel(panelName+"_TopInfo",_Symbol+" | Spread:",15,42,9,TEXT_COLOR_SUBTLE,FONT_NAME);
    DI_CreateLabel(panelName+"_TopSpreadVal","...",135,42,9,TEXT_COLOR_VALUE,FONT_NAME);
    DI_CreateLabel(panelName+"_LBL_TimeExt","Atualizado em:",15,62,8,TEXT_COLOR_SUBTLE,FONT_NAME);
    DI_CreateLabel(panelName+"_VAL_TimeExt",g_last_extraction_time,108,62,8,C'0,200,255',FONT_NAME);
    curY=78;

    if(g_show_c1_scalp || g_show_c1_ansioso || g_show_c1_micro || g_show_c1_day) {
        curY+=5; DI_CreateSeparatorColor(panelName+"_SEP_C1",10,curY,W-20,COLOR_C1_ACTIVE); curY+=8;
        DI_CreateLabel(panelName+"_LBL_C1_HDR","CALCULO 1",col,curY,9,COLOR_C1_ACTIVE,FONT_BOLD); curY+=26;
    }
    curY = DrawSection("_C1_SCALP","SCALPING",COLOR_C1_ACTIVE,g_show_c1_scalp,g_dest_c1_scalp,g_sent_c1_scalpDelta,g_sent_c1_scalpPasso,W,col,colPasso,valDelta,valPasso,curY,true);
    curY = DrawSection("_C1_ANS","SCALP ANSIOSO",COLOR_C1_ACTIVE,g_show_c1_ansioso,g_dest_c1_ansioso,g_sent_c1_ansiosoDelta,g_sent_c1_ansiosoPasso,W,col,colPasso,valDelta,valPasso,curY,true);
    curY = DrawSection("_C1_MICRO","MICRO SCALP",COLOR_C1_ACTIVE,g_show_c1_micro,g_dest_c1_micro,g_sent_c1_microDelta,g_sent_c1_microPasso,W,col,colPasso,valDelta,valPasso,curY,true);
    curY = DrawSection("_C1_DAY","DAY TRADE",COLOR_C1_ACTIVE,g_show_c1_day,g_dest_c1_day,g_sent_c1_dayDelta,g_sent_c1_dayPasso,W,col,colPasso,valDelta,valPasso,curY,true);

    if(g_show_scalp || g_show_ansioso || g_show_micro || g_show_day) {
        curY+=5; DI_CreateSeparatorColor(panelName+"_SEP_PAD",10,curY,W-20,COLOR_PADRAO_ACTIVE); curY+=8;
        DI_CreateLabel(panelName+"_LBL_PAD_HDR","PADRAO",col,curY,9,COLOR_PADRAO_ACTIVE,FONT_BOLD); curY+=26;
    }
    curY = DrawSection("_P_SCALP","SCALPING",COLOR_PADRAO_ACTIVE,g_show_scalp,g_dest_scalp,g_sent_scalpDelta,g_sent_scalpPasso,W,col,colPasso,valDelta,valPasso,curY);
    curY = DrawSection("_P_ANS","SCALP ANSIOSO",COLOR_PADRAO_ACTIVE,g_show_ansioso,g_dest_ansioso,g_sent_ansiosoDelta,g_sent_ansiosoPasso,W,col,colPasso,valDelta,valPasso,curY);
    curY = DrawSection("_P_MICRO","MICRO SCALP",COLOR_PADRAO_ACTIVE,g_show_micro,g_dest_micro,g_sent_microDelta,g_sent_microPasso,W,col,colPasso,valDelta,valPasso,curY);
    curY = DrawSection("_P_DAY","DAY TRADE",COLOR_PADRAO_ACTIVE,g_show_day,g_dest_day,g_sent_dayDelta,g_sent_dayPasso,W,col,colPasso,valDelta,valPasso,curY);

    if(g_show_scalp2 || g_show_ansioso2 || g_show_micro2 || g_show_day2) {
        curY+=5; DI_CreateSeparatorColor(panelName+"_SEP_ROSA",10,curY,W-20,COLOR_ROSA_ACTIVE); curY+=8;
        DI_CreateLabel(panelName+"_LBL_ROSA_HDR","CALCULO 3",col,curY,9,COLOR_ROSA_ACTIVE,FONT_BOLD); curY+=26;
    }
    curY = DrawSection("_R_SCALP","SCALPING",COLOR_ROSA_ACTIVE,g_show_scalp2,g_dest_scalp2,g_sent_scalpDelta2,g_sent_scalpPasso2,W,col,colPasso,valDelta,valPasso,curY,true);
    curY = DrawSection("_R_ANS","SCALP ANSIOSO",COLOR_ROSA_ACTIVE,g_show_ansioso2,g_dest_ansioso2,g_sent_ansiosoDelta2,g_sent_ansiosoPasso2,W,col,colPasso,valDelta,valPasso,curY,true);
    curY = DrawSection("_R_MICRO","MICRO SCALP",COLOR_ROSA_ACTIVE,g_show_micro2,g_dest_micro2,g_sent_microDelta2,g_sent_microPasso2,W,col,colPasso,valDelta,valPasso,curY,true);
    curY = DrawSection("_R_DAY","DAY TRADE",COLOR_ROSA_ACTIVE,g_show_day2,g_dest_day2,g_sent_dayDelta2,g_sent_dayPasso2,W,col,colPasso,valDelta,valPasso,curY,true);

    if(g_show_market) {
        DI_CreateSeparator(panelName+"_S4",10,curY-5,W-20);
        DI_CreateLabel(panelName+"_LBL_Mkt","ESTATISTICAS",col,curY,9,TEXT_COLOR_HEADER,FONT_BOLD); curY+=20;
        DI_CreateLabel(panelName+"_L_VOL","Volume:",col,curY,8,TEXT_COLOR_LABEL);
        DI_CreateLabel(panelName+"_V_VOL","...",W-15,curY,8,TEXT_COLOR_VALUE,FONT_NAME,ANCHOR_RIGHT_UPPER); curY+=16;
        DI_CreateLabel(panelName+"_L_ATR","Volatilidade:",col,curY,8,TEXT_COLOR_LABEL);
        DI_CreateLabel(panelName+"_V_ATR","...",W-15,curY,8,TEXT_COLOR_VALUE,FONT_NAME,ANCHOR_RIGHT_UPPER); curY+=20;
        DI_CreateSeparator(panelName+"_SEP_MKT",10,curY,W-20); curY+=10;
        DI_CreateLabel(panelName+"_Cr1","Agradecimentos especiais a:",W/2,curY,7,TEXT_COLOR_CREDITS,FONT_NAME,ANCHOR_UPPER); curY+=12;
        DI_CreateLabel(panelName+"_Cr2","Gianfranco Andrigueto",W/2,curY,7,TEXT_COLOR_CREDITS,FONT_BOLD,ANCHOR_UPPER); curY+=20;
    }

    DI_CreateSeparator(panelName+"_Foot",10,curY,W-20); curY+=10;
    int btnW=52, btnGap=2, sX=10;
    DI_CreateToggleButtonColor(panelName+"_BTN_C1_SCALP","SCALP",sX,curY,g_show_c1_scalp,COLOR_C1_ACTIVE);     sX+=btnW+btnGap;
    DI_CreateToggleButtonColor(panelName+"_BTN_C1_ANS","ANSI",sX,curY,g_show_c1_ansioso,COLOR_C1_ACTIVE);       sX+=btnW+btnGap;
    DI_CreateToggleButtonColor(panelName+"_BTN_C1_MICRO","MICRO",sX,curY,g_show_c1_micro,COLOR_C1_ACTIVE);      sX+=btnW+btnGap;
    DI_CreateToggleButtonColor(panelName+"_BTN_C1_DAY","DAY",sX,curY,g_show_c1_day,COLOR_C1_ACTIVE);
    curY+=23; sX=10;
    DI_CreateToggleButtonColor(panelName+"_BTN_P_SCALP","SCALP",sX,curY,g_show_scalp,COLOR_PADRAO_ACTIVE);      sX+=btnW+btnGap;
    DI_CreateToggleButtonColor(panelName+"_BTN_P_ANS","ANSI",sX,curY,g_show_ansioso,COLOR_PADRAO_ACTIVE);       sX+=btnW+btnGap;
    DI_CreateToggleButtonColor(panelName+"_BTN_P_MICRO","MICRO",sX,curY,g_show_micro,COLOR_PADRAO_ACTIVE);      sX+=btnW+btnGap;
    DI_CreateToggleButtonColor(panelName+"_BTN_P_DAY","DAY",sX,curY,g_show_day,COLOR_PADRAO_ACTIVE);
    curY+=23; sX=10;
    DI_CreateToggleButtonColor(panelName+"_BTN_R_SCALP","SCALP",sX,curY,g_show_scalp2,COLOR_ROSA_ACTIVE);       sX+=btnW+btnGap;
    DI_CreateToggleButtonColor(panelName+"_BTN_R_ANS","ANSI",sX,curY,g_show_ansioso2,COLOR_ROSA_ACTIVE);        sX+=btnW+btnGap;
    DI_CreateToggleButtonColor(panelName+"_BTN_R_MICRO","MICRO",sX,curY,g_show_micro2,COLOR_ROSA_ACTIVE);       sX+=btnW+btnGap;
    DI_CreateToggleButtonColor(panelName+"_BTN_R_DAY","DAY",sX,curY,g_show_day2,COLOR_ROSA_ACTIVE);             sX+=btnW+btnGap;
    DI_CreateToggleButtonColor(panelName+"_BTN_MKT","MKT",sX,curY,g_show_market,C'0,170,255');
    curY+=25;
    DI_CreateLabel(panelName+"_Cr3","www.faculdadetrader.com.br",W/2,curY,8,TEXT_COLOR_CREDITS,FONT_BOLD,ANCHOR_UPPER);
    curY+=15;
    ObjectSetInteger(0,bg,OBJPROP_YSIZE,curY+5);
    ChartRedraw();
}

void UpdateValues() {
    MarketData d=CalculateMarketData(); if(!d.isValid) return;
    double fr=DI_PercentualAtualizacaoDelta/100.0;
    if(g_stable_scalpDelta==0||MathAbs(d.scalpDelta-g_stable_scalpDelta)>(g_stable_scalpDelta*fr)) {
        g_stable_scalpDelta=d.scalpDelta; g_stable_ansiosoDelta=d.scalpAnsiosoDelta;
        g_stable_microDelta=d.microDelta; g_stable_dayDelta=d.dayDelta;
    }
    ObjectSetString(0,panelName+"_TopInfo",OBJPROP_TEXT,_Symbol+" | Spread:");
    ObjectSetString(0,panelName+"_TopSpreadVal",OBJPROP_TEXT,StringFormat("%.1f",d.spread));
    ObjectSetString(0,panelName+"_VAL_TimeExt",OBJPROP_TEXT,g_last_extraction_time);
    double fC1=1.5, fPad=1.0, fC3=2.0/3.0;
    double baseC1=d.scalpDelta*fC1, basePad=d.scalpDelta*fPad, baseC3=d.scalpDelta*fC3;

    if(g_show_c1_scalp)  { if(g_sent_c1_scalpDelta>0){ObjectSetString(0,panelName+"_C1_SCALP_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_c1_scalpDelta));ObjectSetString(0,panelName+"_C1_SCALP_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_c1_scalpPasso));} ObjectSetString(0,panelName+"_C1_SCALP_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",baseC1));ObjectSetString(0,panelName+"_C1_SCALP_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",baseC1/SCALP_DIVISOR)); }
    if(g_show_c1_ansioso){ double v=baseC1*3.0; if(g_sent_c1_ansiosoDelta>0){ObjectSetString(0,panelName+"_C1_ANS_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_c1_ansiosoDelta));ObjectSetString(0,panelName+"_C1_ANS_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_c1_ansiosoPasso));} ObjectSetString(0,panelName+"_C1_ANS_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v));ObjectSetString(0,panelName+"_C1_ANS_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v/SCALP_DIVISOR)); }
    if(g_show_c1_micro)  { double v=baseC1*MICRO_MULTIPLIER; if(g_sent_c1_microDelta>0){ObjectSetString(0,panelName+"_C1_MICRO_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_c1_microDelta));ObjectSetString(0,panelName+"_C1_MICRO_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_c1_microPasso));} ObjectSetString(0,panelName+"_C1_MICRO_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v));ObjectSetString(0,panelName+"_C1_MICRO_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v/SCALP_DIVISOR)); }
    if(g_show_c1_day)    { double v=d.dayDelta*fC1; if(g_sent_c1_dayDelta>0){ObjectSetString(0,panelName+"_C1_DAY_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_c1_dayDelta));ObjectSetString(0,panelName+"_C1_DAY_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_c1_dayPasso));} ObjectSetString(0,panelName+"_C1_DAY_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v));ObjectSetString(0,panelName+"_C1_DAY_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v/SCALP_DIVISOR)); }
    if(g_show_scalp)     { if(g_sent_scalpDelta>0){ObjectSetString(0,panelName+"_P_SCALP_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_scalpDelta));ObjectSetString(0,panelName+"_P_SCALP_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_scalpPasso));} ObjectSetString(0,panelName+"_P_SCALP_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",basePad));ObjectSetString(0,panelName+"_P_SCALP_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",basePad/SCALP_DIVISOR)); }
    if(g_show_ansioso)   { double v=basePad*3.0; if(g_sent_ansiosoDelta>0){ObjectSetString(0,panelName+"_P_ANS_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_ansiosoDelta));ObjectSetString(0,panelName+"_P_ANS_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_ansiosoPasso));} ObjectSetString(0,panelName+"_P_ANS_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v));ObjectSetString(0,panelName+"_P_ANS_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v/SCALP_DIVISOR)); }
    if(g_show_micro)     { double v=basePad*MICRO_MULTIPLIER; if(g_sent_microDelta>0){ObjectSetString(0,panelName+"_P_MICRO_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_microDelta));ObjectSetString(0,panelName+"_P_MICRO_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_microPasso));} ObjectSetString(0,panelName+"_P_MICRO_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v));ObjectSetString(0,panelName+"_P_MICRO_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v/SCALP_DIVISOR)); }
    if(g_show_day)       { if(g_sent_dayDelta>0){ObjectSetString(0,panelName+"_P_DAY_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_dayDelta));ObjectSetString(0,panelName+"_P_DAY_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_dayPasso));} ObjectSetString(0,panelName+"_P_DAY_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",d.dayDelta));ObjectSetString(0,panelName+"_P_DAY_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",d.dayDelta/SCALP_DIVISOR)); }
    if(g_show_scalp2)    { if(g_sent_scalpDelta2>0){ObjectSetString(0,panelName+"_R_SCALP_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_scalpDelta2));ObjectSetString(0,panelName+"_R_SCALP_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_scalpPasso2));} ObjectSetString(0,panelName+"_R_SCALP_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",baseC3));ObjectSetString(0,panelName+"_R_SCALP_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",baseC3/SCALP_DIVISOR)); }
    if(g_show_ansioso2)  { double v=baseC3*3.0; if(g_sent_ansiosoDelta2>0){ObjectSetString(0,panelName+"_R_ANS_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_ansiosoDelta2));ObjectSetString(0,panelName+"_R_ANS_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_ansiosoPasso2));} ObjectSetString(0,panelName+"_R_ANS_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v));ObjectSetString(0,panelName+"_R_ANS_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v/SCALP_DIVISOR)); }
    if(g_show_micro2)    { double v=baseC3*MICRO_MULTIPLIER; if(g_sent_microDelta2>0){ObjectSetString(0,panelName+"_R_MICRO_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_microDelta2));ObjectSetString(0,panelName+"_R_MICRO_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_microPasso2));} ObjectSetString(0,panelName+"_R_MICRO_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v));ObjectSetString(0,panelName+"_R_MICRO_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",v/SCALP_DIVISOR)); }
    if(g_show_day2)      { if(g_sent_dayDelta2>0){ObjectSetString(0,panelName+"_R_DAY_V_D",OBJPROP_TEXT,StringFormat("%.0f",g_sent_dayDelta2));ObjectSetString(0,panelName+"_R_DAY_V_P",OBJPROP_TEXT,StringFormat("%.0f",g_sent_dayPasso2));} ObjectSetString(0,panelName+"_R_DAY_V_D_LIVE",OBJPROP_TEXT,StringFormat("%.0f",d.dayDelta*(2.0/3.0)));ObjectSetString(0,panelName+"_R_DAY_V_P_LIVE",OBJPROP_TEXT,StringFormat("%.0f",(d.dayDelta*(2.0/3.0))/SCALP_DIVISOR)); }
    if(g_show_market) { ObjectSetString(0,panelName+"_V_VOL",OBJPROP_TEXT,d.volumeStatus+StringFormat(" (%.0f%%)",d.volumeRatio)); ObjectSetInteger(0,panelName+"_V_VOL",OBJPROP_COLOR,d.volumeColor); ObjectSetString(0,panelName+"_V_ATR",OBJPROP_TEXT,d.volatilityStatus); ObjectSetInteger(0,panelName+"_V_ATR",OBJPROP_COLOR,d.volatilityColor); }
    ChartRedraw();
}

void UpdateButtonStates() {
    color clrDis=C'45,45,45', clrSend=C'0,120,215', clrBoleta=C'100,0,180';
    string allPrefixes[12]={"_C1_SCALP","_C1_ANS","_C1_MICRO","_C1_DAY","_P_SCALP","_P_ANS","_P_MICRO","_P_DAY","_R_SCALP","_R_ANS","_R_MICRO","_R_DAY"};
    int allDests[12]; allDests[0]=g_dest_c1_scalp;allDests[1]=g_dest_c1_ansioso;allDests[2]=g_dest_c1_micro;allDests[3]=g_dest_c1_day;allDests[4]=g_dest_scalp;allDests[5]=g_dest_ansioso;allDests[6]=g_dest_micro;allDests[7]=g_dest_day;allDests[8]=g_dest_scalp2;allDests[9]=g_dest_ansioso2;allDests[10]=g_dest_micro2;allDests[11]=g_dest_day2;
    for(int i=0;i<12;i++) {
        string pfx=allPrefixes[i];
        string nSend=panelName+pfx+"_BTN_SEND", nSlot=panelName+pfx+"_SLOT";
        string nB=panelName+pfx+"_BTN_B",       nA=panelName+pfx+"_BTN_A";
        string nPlus=panelName+pfx+"_BTN_PLUS",  nMinus=panelName+pfx+"_BTN_MINUS";
        if(ObjectFind(0,nSend)>=0){ObjectSetInteger(0,nSend,OBJPROP_BGCOLOR,g_loaded?clrSend:clrDis);ObjectSetInteger(0,nSend,OBJPROP_COLOR,g_loaded?clrWhite:C'80,80,80');}
        if(ObjectFind(0,nSlot)>=0){ObjectSetInteger(0,nSlot,OBJPROP_BGCOLOR,g_loaded?GetSlotColor(allDests[i]):clrDis);ObjectSetInteger(0,nSlot,OBJPROP_COLOR,g_loaded?clrWhite:C'80,80,80');}
        if(ObjectFind(0,nB)>=0){ObjectSetInteger(0,nB,OBJPROP_BGCOLOR,g_loaded?clrBoleta:clrDis);ObjectSetInteger(0,nB,OBJPROP_COLOR,g_loaded?clrWhite:C'80,80,80');}
        if(ObjectFind(0,nA)>=0){ObjectSetInteger(0,nA,OBJPROP_BGCOLOR,g_loaded?COLOR_BTN_A:clrDis);ObjectSetInteger(0,nA,OBJPROP_COLOR,g_loaded?clrWhite:C'80,80,80');}
        if(ObjectFind(0,nPlus)>=0) {ObjectSetInteger(0,nPlus, OBJPROP_BGCOLOR,g_loaded?C'30,140,30':clrDis);ObjectSetInteger(0,nPlus, OBJPROP_COLOR,g_loaded?clrWhite:C'80,80,80');}
        if(ObjectFind(0,nMinus)>=0){ObjectSetInteger(0,nMinus,OBJPROP_BGCOLOR,g_loaded?C'160,40,40':clrDis);ObjectSetInteger(0,nMinus,OBJPROP_COLOR,g_loaded?clrWhite:C'80,80,80');}
    }
    ChartRedraw(0);
}

// Ajusta delta em +/- 500 e recalcula passo
void AjustarDelta(double &sentDelta, double &sentPasso, int direcao) {
    sentDelta = MathMax(0.0, sentDelta + direcao * InpPassoAjuste);
    sentPasso = (sentDelta > 0) ? sentDelta / SCALP_DIVISOR : 0;
    UpdateValues();
}

void OnChartEvent(const int id, const long& l, const double& d, const string& sparam) {
    if(id!=CHARTEVENT_OBJECT_CLICK) return;
    if(sparam==panelName+"_BTN_CALENDAR"){ShellExecuteW(0,"open","https://faculdadetrader.com.br/calendario-economico/",NULL,NULL,1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}

    bool isLoadBtn=(sparam==panelName+"_BTN_LOAD");
    bool isToggle=(StringFind(sparam,"_BTN_C1_")>=0||StringFind(sparam,"_BTN_P_")>=0||StringFind(sparam,"_BTN_R_")>=0||sparam==panelName+"_BTN_MKT");
    if(isToggle&&(StringFind(sparam,"SEND")>=0||StringFind(sparam,"SLOT")>=0||StringFind(sparam,"BTN_B")>=0||StringFind(sparam,"BTN_A")>=0||StringFind(sparam,"BTN_PLUS")>=0||StringFind(sparam,"BTN_MINUS")>=0)) isToggle=false;
    if(!g_loaded&&!isLoadBtn&&!isToggle){ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}

    double fC1=1.5, fPad=1.0, fC3=2.0/3.0, fC1a=1.5, fC3a=2.0/3.0;

    // =========================================================
    // BTN_A — comportamento bifurcado por InpCalculoManual
    // Modo normal (C1/C3):  multiplica Padrao pelo fator e envia
    // Modo manual (todos):  envia g_sent_* atual ajustado pelo +/-
    // =========================================================
    if(sparam==panelName+"_C1_SCALP_BTN_A") {
        if(InpCalculoManual){ if(g_sent_c1_scalpDelta>0)   EnviarParaSlot(g_dest_c1_scalp,  (long)MathRound(g_sent_c1_scalpDelta),  g_sent_c1_scalpPasso,  "SCALP-C1"); }
        else                { if(g_sent_scalpDelta>0)      { double dv=g_sent_scalpDelta*fC1a;   double pv=dv/SCALP_DIVISOR; g_sent_c1_scalpDelta=dv;   g_sent_c1_scalpPasso=pv;   EnviarParaSlot(g_dest_c1_scalp,  (long)MathRound(dv),pv,"SCALP-C1");   } }
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }
    if(sparam==panelName+"_C1_ANS_BTN_A") {
        if(InpCalculoManual){ if(g_sent_c1_ansiosoDelta>0) EnviarParaSlot(g_dest_c1_ansioso,(long)MathRound(g_sent_c1_ansiosoDelta),g_sent_c1_ansiosoPasso,"ANSIOSO-C1"); }
        else                { if(g_sent_ansiosoDelta>0)    { double dv=g_sent_ansiosoDelta*fC1a; double pv=dv/SCALP_DIVISOR; g_sent_c1_ansiosoDelta=dv; g_sent_c1_ansiosoPasso=pv; EnviarParaSlot(g_dest_c1_ansioso,(long)MathRound(dv),pv,"ANSIOSO-C1"); } }
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }
    if(sparam==panelName+"_C1_MICRO_BTN_A") {
        if(InpCalculoManual){ if(g_sent_c1_microDelta>0)   EnviarParaSlot(g_dest_c1_micro,  (long)MathRound(g_sent_c1_microDelta),  g_sent_c1_microPasso,  "MICRO-C1"); }
        else                { if(g_sent_microDelta>0)      { double dv=g_sent_microDelta*fC1a;   double pv=dv/SCALP_DIVISOR; g_sent_c1_microDelta=dv;   g_sent_c1_microPasso=pv;   EnviarParaSlot(g_dest_c1_micro,  (long)MathRound(dv),pv,"MICRO-C1");   } }
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }
    if(sparam==panelName+"_C1_DAY_BTN_A") {
        if(InpCalculoManual){ if(g_sent_c1_dayDelta>0)     EnviarParaSlot(g_dest_c1_day,    (long)MathRound(g_sent_c1_dayDelta),    g_sent_c1_dayPasso,    "DAY-C1"); }
        else                { if(g_sent_dayDelta>0)        { double dv=g_sent_dayDelta*fC1a;     double pv=dv/SCALP_DIVISOR; g_sent_c1_dayDelta=dv;     g_sent_c1_dayPasso=pv;     EnviarParaSlot(g_dest_c1_day,    (long)MathRound(dv),pv,"DAY-C1");     } }
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }

    // Padrao - BTN_A so existe no modo manual
    if(sparam==panelName+"_P_SCALP_BTN_A") {
        if(g_sent_scalpDelta>0)    EnviarParaSlot(g_dest_scalp,   (long)MathRound(g_sent_scalpDelta),   g_sent_scalpPasso,   "SCALP");
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }
    if(sparam==panelName+"_P_ANS_BTN_A") {
        if(g_sent_ansiosoDelta>0)  EnviarParaSlot(g_dest_ansioso, (long)MathRound(g_sent_ansiosoDelta), g_sent_ansiosoPasso, "ANSIOSO");
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }
    if(sparam==panelName+"_P_MICRO_BTN_A") {
        if(g_sent_microDelta>0)    EnviarParaSlot(g_dest_micro,   (long)MathRound(g_sent_microDelta),   g_sent_microPasso,   "MICRO");
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }
    if(sparam==panelName+"_P_DAY_BTN_A") {
        if(g_sent_dayDelta>0)      EnviarParaSlot(g_dest_day,     (long)MathRound(g_sent_dayDelta),     g_sent_dayPasso,     "DAY");
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }

    if(sparam==panelName+"_R_SCALP_BTN_A") {
        if(InpCalculoManual){ if(g_sent_scalpDelta2>0)    EnviarParaSlot(g_dest_scalp2,   (long)MathRound(g_sent_scalpDelta2),   g_sent_scalpPasso2,   "SCALP-R"); }
        else                { if(g_sent_scalpDelta>0)     { double dv=g_sent_scalpDelta*fC3a;   double pv=dv/SCALP_DIVISOR; g_sent_scalpDelta2=dv;   g_sent_scalpPasso2=pv;   EnviarParaSlot(g_dest_scalp2,  (long)MathRound(dv),pv,"SCALP-R");   } }
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }
    if(sparam==panelName+"_R_ANS_BTN_A") {
        if(InpCalculoManual){ if(g_sent_ansiosoDelta2>0)  EnviarParaSlot(g_dest_ansioso2, (long)MathRound(g_sent_ansiosoDelta2), g_sent_ansiosoPasso2, "ANSIOSO-R"); }
        else                { if(g_sent_ansiosoDelta>0)   { double dv=g_sent_ansiosoDelta*fC3a; double pv=dv/SCALP_DIVISOR; g_sent_ansiosoDelta2=dv; g_sent_ansiosoPasso2=pv; EnviarParaSlot(g_dest_ansioso2,(long)MathRound(dv),pv,"ANSIOSO-R"); } }
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }
    if(sparam==panelName+"_R_MICRO_BTN_A") {
        if(InpCalculoManual){ if(g_sent_microDelta2>0)    EnviarParaSlot(g_dest_micro2,   (long)MathRound(g_sent_microDelta2),   g_sent_microPasso2,   "MICRO-R"); }
        else                { if(g_sent_microDelta>0)     { double dv=g_sent_microDelta*fC3a;   double pv=dv/SCALP_DIVISOR; g_sent_microDelta2=dv;   g_sent_microPasso2=pv;   EnviarParaSlot(g_dest_micro2,  (long)MathRound(dv),pv,"MICRO-R");   } }
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }
    if(sparam==panelName+"_R_DAY_BTN_A") {
        if(InpCalculoManual){ if(g_sent_dayDelta2>0)      EnviarParaSlot(g_dest_day2,     (long)MathRound(g_sent_dayDelta2),     g_sent_dayPasso2,     "DAY-R"); }
        else                { if(g_sent_dayDelta>0)       { double dv=g_sent_dayDelta*fC3a;     double pv=dv/SCALP_DIVISOR; g_sent_dayDelta2=dv;     g_sent_dayPasso2=pv;     EnviarParaSlot(g_dest_day2,    (long)MathRound(dv),pv,"DAY-R");     } }
        ObjectSetInteger(0,sparam,OBJPROP_STATE,false); return; }

    // =========================================================
    // BTN_PLUS / BTN_MINUS — ajuste manual +/- 500
    // =========================================================
    if(sparam==panelName+"_C1_SCALP_BTN_PLUS") {AjustarDelta(g_sent_c1_scalpDelta,   g_sent_c1_scalpPasso,    1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_SCALP_BTN_MINUS"){AjustarDelta(g_sent_c1_scalpDelta,   g_sent_c1_scalpPasso,   -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_ANS_BTN_PLUS")   {AjustarDelta(g_sent_c1_ansiosoDelta, g_sent_c1_ansiosoPasso,  1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_ANS_BTN_MINUS")  {AjustarDelta(g_sent_c1_ansiosoDelta, g_sent_c1_ansiosoPasso, -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_MICRO_BTN_PLUS") {AjustarDelta(g_sent_c1_microDelta,   g_sent_c1_microPasso,    1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_MICRO_BTN_MINUS"){AjustarDelta(g_sent_c1_microDelta,   g_sent_c1_microPasso,   -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_DAY_BTN_PLUS")   {AjustarDelta(g_sent_c1_dayDelta,     g_sent_c1_dayPasso,      1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_DAY_BTN_MINUS")  {AjustarDelta(g_sent_c1_dayDelta,     g_sent_c1_dayPasso,     -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_SCALP_BTN_PLUS")  {AjustarDelta(g_sent_scalpDelta,      g_sent_scalpPasso,       1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_SCALP_BTN_MINUS") {AjustarDelta(g_sent_scalpDelta,      g_sent_scalpPasso,      -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_ANS_BTN_PLUS")    {AjustarDelta(g_sent_ansiosoDelta,    g_sent_ansiosoPasso,     1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_ANS_BTN_MINUS")   {AjustarDelta(g_sent_ansiosoDelta,    g_sent_ansiosoPasso,    -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_MICRO_BTN_PLUS")  {AjustarDelta(g_sent_microDelta,      g_sent_microPasso,       1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_MICRO_BTN_MINUS") {AjustarDelta(g_sent_microDelta,      g_sent_microPasso,      -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_DAY_BTN_PLUS")    {AjustarDelta(g_sent_dayDelta,        g_sent_dayPasso,         1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_DAY_BTN_MINUS")   {AjustarDelta(g_sent_dayDelta,        g_sent_dayPasso,        -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_SCALP_BTN_PLUS")  {AjustarDelta(g_sent_scalpDelta2,     g_sent_scalpPasso2,      1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_SCALP_BTN_MINUS") {AjustarDelta(g_sent_scalpDelta2,     g_sent_scalpPasso2,     -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_ANS_BTN_PLUS")    {AjustarDelta(g_sent_ansiosoDelta2,   g_sent_ansiosoPasso2,    1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_ANS_BTN_MINUS")   {AjustarDelta(g_sent_ansiosoDelta2,   g_sent_ansiosoPasso2,   -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_MICRO_BTN_PLUS")  {AjustarDelta(g_sent_microDelta2,     g_sent_microPasso2,      1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_MICRO_BTN_MINUS") {AjustarDelta(g_sent_microDelta2,     g_sent_microPasso2,     -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_DAY_BTN_PLUS")    {AjustarDelta(g_sent_dayDelta2,       g_sent_dayPasso2,        1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_DAY_BTN_MINUS")   {AjustarDelta(g_sent_dayDelta2,       g_sent_dayPasso2,       -1);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}

    // =========================================================
    // BTN_B — reenvia g_sent_* atual para slot + boleta
    // =========================================================
    if(sparam==panelName+"_C1_SCALP_BTN_B"){if(g_sent_c1_scalpDelta>0)   EnviarParaSlot(g_dest_c1_scalp,  (long)MathRound(g_sent_c1_scalpDelta),  g_sent_c1_scalpPasso,  "SCALP-C1");  ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_ANS_BTN_B") {if(g_sent_c1_ansiosoDelta>0)  EnviarParaSlot(g_dest_c1_ansioso,(long)MathRound(g_sent_c1_ansiosoDelta),g_sent_c1_ansiosoPasso,"ANSIOSO-C1");ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_MICRO_BTN_B"){if(g_sent_c1_microDelta>0)   EnviarParaSlot(g_dest_c1_micro,  (long)MathRound(g_sent_c1_microDelta),  g_sent_c1_microPasso,  "MICRO-C1");  ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_DAY_BTN_B") {if(g_sent_c1_dayDelta>0)      EnviarParaSlot(g_dest_c1_day,    (long)MathRound(g_sent_c1_dayDelta),    g_sent_c1_dayPasso,    "DAY-C1");    ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_SCALP_BTN_B"){if(g_sent_scalpDelta>0)       EnviarParaSlot(g_dest_scalp,     (long)MathRound(g_sent_scalpDelta),     g_sent_scalpPasso,     "SCALP");     ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_ANS_BTN_B")  {if(g_sent_ansiosoDelta>0)     EnviarParaSlot(g_dest_ansioso,   (long)MathRound(g_sent_ansiosoDelta),   g_sent_ansiosoPasso,   "ANSIOSO");   ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_MICRO_BTN_B"){if(g_sent_microDelta>0)       EnviarParaSlot(g_dest_micro,     (long)MathRound(g_sent_microDelta),     g_sent_microPasso,     "MICRO");     ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_DAY_BTN_B")  {if(g_sent_dayDelta>0)         EnviarParaSlot(g_dest_day,       (long)MathRound(g_sent_dayDelta),       g_sent_dayPasso,       "DAY");       ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_SCALP_BTN_B"){if(g_sent_scalpDelta2>0)      EnviarParaSlot(g_dest_scalp2,    (long)MathRound(g_sent_scalpDelta2),    g_sent_scalpPasso2,    "SCALP-R");   ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_ANS_BTN_B")  {if(g_sent_ansiosoDelta2>0)    EnviarParaSlot(g_dest_ansioso2,  (long)MathRound(g_sent_ansiosoDelta2),  g_sent_ansiosoPasso2,  "ANSIOSO-R"); ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_MICRO_BTN_B"){if(g_sent_microDelta2>0)      EnviarParaSlot(g_dest_micro2,    (long)MathRound(g_sent_microDelta2),    g_sent_microPasso2,    "MICRO-R");   ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_DAY_BTN_B")  {if(g_sent_dayDelta2>0)        EnviarParaSlot(g_dest_day2,      (long)MathRound(g_sent_dayDelta2),      g_sent_dayPasso2,      "DAY-R");     ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}

    // =========================================================
    // SLOT — cicla destino
    // =========================================================
    if(sparam==panelName+"_C1_SCALP_SLOT"){g_dest_c1_scalp=(g_dest_c1_scalp+1)%4;   ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_c1_scalp]);  ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_c1_scalp));  ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_ANS_SLOT")  {g_dest_c1_ansioso=(g_dest_c1_ansioso+1)%4;ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_c1_ansioso]);ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_c1_ansioso));ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_MICRO_SLOT"){g_dest_c1_micro=(g_dest_c1_micro+1)%4;    ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_c1_micro]);  ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_c1_micro));  ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_DAY_SLOT")  {g_dest_c1_day=(g_dest_c1_day+1)%4;       ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_c1_day]);    ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_c1_day));    ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_SCALP_SLOT") {g_dest_scalp=(g_dest_scalp+1)%4;         ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_scalp]);     ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_scalp));     ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_ANS_SLOT")   {g_dest_ansioso=(g_dest_ansioso+1)%4;      ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_ansioso]);   ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_ansioso));   ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_MICRO_SLOT") {g_dest_micro=(g_dest_micro+1)%4;          ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_micro]);     ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_micro));     ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_DAY_SLOT")   {g_dest_day=(g_dest_day+1)%4;              ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_day]);       ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_day));       ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_SCALP_SLOT") {g_dest_scalp2=(g_dest_scalp2+1)%4;       ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_scalp2]);    ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_scalp2));    ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_ANS_SLOT")   {g_dest_ansioso2=(g_dest_ansioso2+1)%4;    ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_ansioso2]);  ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_ansioso2));  ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_MICRO_SLOT") {g_dest_micro2=(g_dest_micro2+1)%4;        ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_micro2]);    ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_micro2));    ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_DAY_SLOT")   {g_dest_day2=(g_dest_day2+1)%4;            ObjectSetString(0,sparam,OBJPROP_TEXT,slotLabel[g_dest_day2]);      ObjectSetInteger(0,sparam,OBJPROP_BGCOLOR,GetSlotColor(g_dest_day2));      ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}

    // =========================================================
    // BTN_SEND — captura live do ATR e envia
    // =========================================================
    if(sparam==panelName+"_C1_SCALP_BTN_SEND") {MarketData lv=CalculateMarketData();if(lv.isValid){double dv=lv.scalpDelta*fC1;double pv=dv/SCALP_DIVISOR;g_sent_c1_scalpDelta=dv;g_sent_c1_scalpPasso=pv;EnviarParaSlot(g_dest_c1_scalp,(long)MathRound(dv),pv,"SCALP-C1");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_ANS_BTN_SEND")   {MarketData lv=CalculateMarketData();if(lv.isValid){double dv=lv.scalpDelta*fC1*3.0;double pv=dv/SCALP_DIVISOR;g_sent_c1_ansiosoDelta=dv;g_sent_c1_ansiosoPasso=pv;EnviarParaSlot(g_dest_c1_ansioso,(long)MathRound(dv),pv,"ANSIOSO-C1");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_MICRO_BTN_SEND") {MarketData lv=CalculateMarketData();if(lv.isValid){double dv=lv.scalpDelta*fC1*MICRO_MULTIPLIER;double pv=dv/SCALP_DIVISOR;g_sent_c1_microDelta=dv;g_sent_c1_microPasso=pv;EnviarParaSlot(g_dest_c1_micro,(long)MathRound(dv),pv,"MICRO-C1");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_C1_DAY_BTN_SEND")   {MarketData lv=CalculateMarketData();if(lv.isValid){double dv=lv.dayDelta*fC1;double pv=dv/SCALP_DIVISOR;g_sent_c1_dayDelta=dv;g_sent_c1_dayPasso=pv;EnviarParaSlot(g_dest_c1_day,(long)MathRound(dv),pv,"DAY-C1");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_SCALP_BTN_SEND")  {MarketData lv=CalculateMarketData();if(lv.isValid){double dv=lv.scalpDelta;double pv=dv/SCALP_DIVISOR;g_sent_scalpDelta=dv;g_sent_scalpPasso=pv;EnviarParaSlot(g_dest_scalp,(long)MathRound(dv),pv,"SCALP");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_ANS_BTN_SEND")    {MarketData lv=CalculateMarketData();if(lv.isValid){double dv=lv.scalpDelta*3.0;double pv=dv/SCALP_DIVISOR;g_sent_ansiosoDelta=dv;g_sent_ansiosoPasso=pv;EnviarParaSlot(g_dest_ansioso,(long)MathRound(dv),pv,"ANSIOSO");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_MICRO_BTN_SEND")  {MarketData lv=CalculateMarketData();if(lv.isValid){double dv=lv.scalpDelta*MICRO_MULTIPLIER;double pv=dv/SCALP_DIVISOR;g_sent_microDelta=dv;g_sent_microPasso=pv;EnviarParaSlot(g_dest_micro,(long)MathRound(dv),pv,"MICRO");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_P_DAY_BTN_SEND")    {MarketData lv=CalculateMarketData();if(lv.isValid){g_sent_dayDelta=lv.dayDelta;g_sent_dayPasso=lv.dayPasso;EnviarParaSlot(g_dest_day,(long)MathRound(lv.dayDelta),lv.dayPasso,"DAY");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_SCALP_BTN_SEND")  {MarketData lv=CalculateMarketData();if(lv.isValid){double dv=lv.scalpDelta*fC3;double pv=dv/SCALP_DIVISOR;g_sent_scalpDelta2=dv;g_sent_scalpPasso2=pv;EnviarParaSlot(g_dest_scalp2,(long)MathRound(dv),pv,"SCALP-R");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_ANS_BTN_SEND")    {MarketData lv=CalculateMarketData();if(lv.isValid){double dv=lv.scalpDelta*fC3*3.0;double pv=dv/SCALP_DIVISOR;g_sent_ansiosoDelta2=dv;g_sent_ansiosoPasso2=pv;EnviarParaSlot(g_dest_ansioso2,(long)MathRound(dv),pv,"ANSIOSO-R");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_MICRO_BTN_SEND")  {MarketData lv=CalculateMarketData();if(lv.isValid){double dv=lv.scalpDelta*fC3*MICRO_MULTIPLIER;double pv=dv/SCALP_DIVISOR;g_sent_microDelta2=dv;g_sent_microPasso2=pv;EnviarParaSlot(g_dest_micro2,(long)MathRound(dv),pv,"MICRO-R");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}
    if(sparam==panelName+"_R_DAY_BTN_SEND")    {MarketData lv=CalculateMarketData();if(lv.isValid){double dv=lv.dayDelta*(2.0/3.0);double pv=dv/SCALP_DIVISOR;g_sent_dayDelta2=dv;g_sent_dayPasso2=pv;EnviarParaSlot(g_dest_day2,(long)MathRound(dv),pv,"DAY-R");}ObjectSetInteger(0,sparam,OBJPROP_STATE,false);return;}

    // =========================================================
    // BTN_LOAD
    // =========================================================
    if(sparam==panelName+"_BTN_LOAD"){ChartRedraw(0);Sleep(80);ObjectSetInteger(0,sparam,OBJPROP_STATE,false);ChartRedraw(0);ExecutarCarregamento();DrawPanel();UpdateButtonStates();return;}

    // =========================================================
    // Toggle de visibilidade dos blocos
    // =========================================================
    if     (sparam==panelName+"_BTN_C1_SCALP"){g_show_c1_scalp=!g_show_c1_scalp;     DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_C1_ANS")  {g_show_c1_ansioso=!g_show_c1_ansioso; DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_C1_MICRO"){g_show_c1_micro=!g_show_c1_micro;     DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_C1_DAY")  {g_show_c1_day=!g_show_c1_day;         DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_P_SCALP") {g_show_scalp=!g_show_scalp;           DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_P_ANS")   {g_show_ansioso=!g_show_ansioso;       DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_P_MICRO") {g_show_micro=!g_show_micro;           DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_P_DAY")   {g_show_day=!g_show_day;               DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_R_SCALP") {g_show_scalp2=!g_show_scalp2;         DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_R_ANS")   {g_show_ansioso2=!g_show_ansioso2;     DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_R_MICRO") {g_show_micro2=!g_show_micro2;         DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_R_DAY")   {g_show_day2=!g_show_day2;             DrawPanel();UpdateButtonStates();UpdateValues();}
    else if(sparam==panelName+"_BTN_MKT")     {g_show_market=!g_show_market;         DrawPanel();UpdateButtonStates();UpdateValues();}
}

int OnInit() {
    m_trade.SetAsyncMode(true);
    if(ChartPeriod(0)!=PERIOD_MN1){ChartSetSymbolPeriod(0,_Symbol,PERIOD_MN1);return INIT_SUCCEEDED;}
    if(StringLen(EmailLicenca)==0){MessageBox("EMAIL NAO CONFIGURADO!\n\nContato: (14) 99133-7011","ERRO FATAL",MB_OK|MB_ICONERROR);return INIT_PARAMETERS_INCORRECT;}
    string uuid=StringFormat("%u",MeuHashSimples(TerminalInfoString(TERMINAL_DATA_PATH)));
    if(!ChecarLicencaDiaria(EmailLicenca,uuid)){MessageBox("LICENCA INVALIDA!\n\nEmail: "+EmailLicenca+"\n\nWhatsApp: (14) 99133-7011","ACESSO NEGADO",MB_OK|MB_ICONERROR);return INIT_FAILED;}
    Print("OK Licenca valida: ",EmailLicenca);
    ChartSetInteger(0,CHART_SCALEFIX,true);
    ChartSetDouble(0,CHART_FIXED_MAX,9050.0);
    ChartSetDouble(0,CHART_FIXED_MIN,8950.0);
    g_assetType=DetectAssetType(_Symbol);
    if(g_assetType==ASSET_BTCUSD) Print("OK BTC detectado x1.5");
    atrHandle=iATR(_Symbol,PERIOD_M30,DI_Periodo);
    atrHandleM1=iATR(_Symbol,PERIOD_M1,DI_Periodo);
    if(atrHandle==INVALID_HANDLE||atrHandleM1==INVALID_HANDLE){Print("ERRO ATR!");return INIT_FAILED;}
    for(int i=0;i<4;i++) idCharts[i]=-1;
    panelName=PANEL_NAME_PREFIX+IntegerToString(ChartID());
    g_panel_x=0; g_panel_y=0;
    DrawPanel();
    UpdateButtonStates();
    EventSetMillisecondTimer(100);
    Print("OK GammaDelta v31 iniciado.");
    return INIT_SUCCEEDED;
}

void OnDeinit(const int reason) {
    EventKillTimer();
    ObjectsDeleteAll(0,panelName,0,-1);
    if(atrHandle!=INVALID_HANDLE) IndicatorRelease(atrHandle);
    if(atrHandleM1!=INVALID_HANDLE) IndicatorRelease(atrHandleM1);
    Print("GammaDelta v31 removido.");
}

datetime g_lastM15update = 0;
void OnTimer() {
    UpdateValues();
    UpdateFirstTickLine();
    datetime curRef = GetLastCandleTime(slotTimeframe[0]);
    if(curRef != g_lastM15update) { g_lastM15update = curRef; UpdateAllTextPositions(); }
}
void OnTick() {}
//+------------------------------------------------------------------+