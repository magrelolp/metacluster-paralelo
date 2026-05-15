"""Mega teste de formulas - TODAS as abordagens possiveis."""
import MetaTrader5 as mt5
from datetime import datetime, timezone
import math, numpy as np, struct
from decimal import Decimal, ROUND_DOWN, getcontext
getcontext().prec = 20

mt5.shutdown()
mt5.initialize(path=r"C:\Program Files\MetaTrader 5 EXNESS\terminal64.exe")
ticks = mt5.copy_ticks_range("XAUUSDm",
    datetime(2026,3,31,0,0,0,tzinfo=timezone.utc),
    datetime(2026,3,31,0,10,0,tzinfo=timezone.utc),
    mt5.COPY_TICKS_ALL)
ts = 0.001; CRIT = 1500

REF = [
    {"ask":396,"bid":2192,"delta":-1796,"count":21},
    {"ask":10060,"bid":8556,"delta":1504,"count":186},
    {"ask":8142,"bid":6615,"delta":1527,"count":153},
    {"ask":5514,"bid":3987,"delta":1527,"count":71},
    {"ask":7013,"bid":8784,"delta":-1771,"count":118},
]
bids = ticks["bid"].astype(np.float64)

results = []

def run(name, diff_fn, reset_fn=None):
    prev = float(bids[0])
    state = {"rem":0.0, "acc":0.0, "acc_buy":0.0, "acc_sell":0.0,
             "iprev": round(float(bids[0])/ts), "cnt":0}
    ask=0;bid_v=0;cnt=1;delta=0;clusters=[]
    for i in range(1, len(bids)):
        price = float(bids[i])
        d = diff_fn(price, prev, state)
        prev = price
        if d == 0: continue
        vol = abs(d)
        if d>0: ask+=vol
        else: bid_v+=vol
        delta=ask-bid_v; cnt+=1
        if abs(delta)>=CRIT:
            clusters.append({"ask":ask,"bid":bid_v,"delta":delta,"count":cnt})
            ask=0;bid_v=0;cnt=0;delta=0
            state["rem"]=0.0; state["acc"]=0.0
            state["acc_buy"]=0.0; state["acc_sell"]=0.0
            state["iprev"]=round(price/ts)
            if reset_fn: reset_fn(state)
            if len(clusters)>=5: break
    if len(clusters) < 5: return
    err = sum(abs(c["ask"]-REF[i]["ask"])+abs(c["bid"]-REF[i]["bid"]) for i,c in enumerate(clusters))
    dets = " ".join(f"A{c['ask']-REF[i]['ask']:+4d}B{c['bid']-REF[i]['bid']:+4d}" for i,c in enumerate(clusters))
    results.append((err, name, dets))

# 1. Baselines
run("round", lambda p,pr,s: round((p-pr)/ts))

def frac_trunc(p,pr,s):
    rem=s["rem"]; raw=(p-pr)/ts+rem; d=math.trunc(raw); s["rem"]=raw-d; return d
run("Frac Trunc Reset", frac_trunc)

# 2. float32
run("float32 round", lambda p,pr,s: round(float(np.float32(p)-np.float32(pr))/ts))
run("float32 trunc", lambda p,pr,s: math.trunc(float(np.float32(p)-np.float32(pr))/ts))

def f32_frac(p,pr,s):
    rem=s["rem"]; raw=float(np.float32(p)-np.float32(pr))/ts+rem
    d=math.trunc(raw); s["rem"]=raw-d; return d
run("float32 frac trunc", f32_frac)

# 3. Decimal (precisao exata)
def decimal_exact(p,pr,s):
    return int(Decimal(str(p))-Decimal(str(pr)))/int(Decimal("0.001"))
# Skip - too slow

# 4. BUY=round SELL=trunc e vice-versa
run("BUY=round SELL=trunc", lambda p,pr,s: round((p-pr)/ts) if (p-pr)>0 else math.trunc((p-pr)/ts))
run("BUY=trunc SELL=round", lambda p,pr,s: math.trunc((p-pr)/ts) if (p-pr)>0 else round((p-pr)/ts))

# 5. Bidirecional acc (separar buy e sell)
def bidir(p,pr,s):
    raw=(p-pr)/ts
    if raw==0: return 0
    if raw>0:
        s["acc_buy"]+=raw; d=math.trunc(s["acc_buy"]); s["acc_buy"]-=d; return d
    else:
        s["acc_sell"]+=raw; d=math.trunc(s["acc_sell"]); s["acc_sell"]-=d; return d
run("Bidir acc trunc", bidir)

def bidir_round(p,pr,s):
    raw=(p-pr)/ts
    if raw==0: return 0
    if raw>0:
        s["acc_buy"]+=raw; d=round(s["acc_buy"]); s["acc_buy"]-=d; return d
    else:
        s["acc_sell"]+=raw; d=round(s["acc_sell"]); s["acc_sell"]-=d; return d
run("Bidir acc round", bidir_round)

# 6. Preco acc com ND
def pacc_nd3(p,pr,s):
    s["acc"]=round(s["acc"]+(p-pr),3); d=math.trunc(s["acc"]/ts); s["acc"]=round(s["acc"]-d*ts,3); return d
run("Preco acc ND3 trunc", pacc_nd3)

# 7. Hash-based (bit do preco decide)
def hash_price(p,pr,s):
    raw=(p-pr)/ts; r=round(raw); t=math.trunc(raw)
    if r==t: return r
    n=int.from_bytes(struct.pack("d",p),"little")
    return r if (n&1) else t
run("Hash bit preco", hash_price)

def hash_prev(p,pr,s):
    raw=(p-pr)/ts; r=round(raw); t=math.trunc(raw)
    if r==t: return r
    n=int.from_bytes(struct.pack("d",pr),"little")
    return r if (n&1) else t
run("Hash bit prev", hash_prev)

def hash_diff(p,pr,s):
    raw=(p-pr)/ts; r=round(raw); t=math.trunc(raw)
    if r==t: return r
    n=int.from_bytes(struct.pack("d",p-pr),"little")
    return r if (n&1) else t
run("Hash bit diff", hash_diff)

# 8. Epsilon-based
for eps in [0.1, 0.2, 0.3, 0.4, 0.45, 0.49, 0.499]:
    def make(e):
        def fn(p,pr,s):
            raw=(p-pr)/ts; r=round(raw); frac=abs(raw-r)
            return r if frac<e else math.trunc(raw)
        return fn
    run(f"Epsilon {eps}", make(eps))

# 9. Positivo=floor, Negativo=ceil (oposto de trunc)
run("pos=floor neg=ceil", lambda p,pr,s: math.floor((p-pr)/ts) if (p-pr)>0 else math.ceil((p-pr)/ts))

# 10. Combinar frac trunc com bidir
def frac_bidir(p,pr,s):
    raw=(p-pr)/ts
    if raw==0: return 0
    key = "acc_buy" if raw>0 else "acc_sell"
    s[key]+=raw; d=math.trunc(s[key]); s[key]-=d; return d
run("Frac bidir trunc", frac_bidir)

# 11. Acumular preco bruto sem reset
def pacc_no_reset(p,pr,s):
    s["acc"]+=(p-pr); d=math.trunc(s["acc"]/ts); s["acc"]-=d*ts; return d
run("Preco acc trunc NO reset", pacc_no_reset, lambda s: None)

# 12. MathRound do MQL5 (half away from zero)
def mql5_round(x):
    if x >= 0: return math.floor(x + 0.5)
    else: return math.ceil(x - 0.5)

run("MQL5 MathRound", lambda p,pr,s: mql5_round((p-pr)/ts))

def mql5_frac(p,pr,s):
    rem=s["rem"]; raw=(p-pr)/ts+rem; d=mql5_round(raw)
    # Frac com MQL5 round
    s["rem"]=raw-d; return d
run("MQL5 frac round", mql5_frac)

# 13. Converter para inteiro via bit manipulation
def bit_to_int(x):
    """Converte double para inteiro mais proximo sem usar round/trunc."""
    if x >= 0: return int(x + 0.5)
    else: return -int(-x + 0.5)
run("bit_to_int(x+0.5)", lambda p,pr,s: bit_to_int((p-pr)/ts))

# 14. Usar (long)(val + sign*0.5) como faz C/C++ tipicamente
def c_round(p,pr,s):
    raw = (p-pr)/ts
    if raw >= 0: return int(raw + 0.5)
    else: return -int(-raw + 0.5)
run("C-style round int(x+0.5*sign)", c_round)

# 15. (long)(val) com NormalizeDouble antes
def nd_then_cast(p,pr,s):
    raw = round((p-pr)/ts, 8)  # ND com 8 digitos
    return int(raw)
run("ND(8) then int()", nd_then_cast)

for nd in [3,5,6,7]:
    def make_nd(n):
        def fn(p,pr,s):
            raw = round((p-pr)/ts, n)
            return int(raw)
        return fn
    run(f"ND({nd}) then int()", make_nd(nd))

# 16. Frac trunc com NormalizeDouble no raw
def frac_nd_trunc(p,pr,s):
    rem=s["rem"]; raw=round((p-pr)/ts+rem, 8)
    d=math.trunc(raw); s["rem"]=raw-d; return d
run("Frac: ND(8) raw + trunc", frac_nd_trunc)

# 17. PRECO em pontos inteiros, acumula inteiros
def int_acc(p,pr,s):
    pp = round(p/ts); ppr = s.get("iprev", round(pr/ts))
    d = int(pp - ppr); s["iprev"] = pp; return d
run("Int pts: round(p/ts) acc", int_acc)

# 18. Combinar: se diff muito perto de inteiro (>0.999) usa round, senao trunc
for thresh in [0.99, 0.999, 0.9999, 0.99999]:
    def make_t(t):
        def fn(p,pr,s):
            raw=(p-pr)/ts; frac=abs(raw-round(raw))
            return round(raw) if frac<(1-t) else math.trunc(raw)
        return fn
    run(f"Near-int thresh {thresh}", make_t(thresh))

# === SORT E PRINT ===
results.sort(key=lambda x: x[0])
print(f"\n{'='*90}")
print(f"{'RANKING':60s} {'ERR':>5s}  DETALHES")
print(f"{'='*90}")
for err, name, dets in results[:25]:
    marker = " <<<" if err <= 29 else ""
    print(f"{name:60s} {err:5d}  {dets}{marker}")

mt5.shutdown()
