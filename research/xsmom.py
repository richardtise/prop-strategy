import json, urllib.request, time, statistics, math, datetime as dt
API="https://api.hyperliquid.xyz/info"
def post(p):
    r=urllib.request.Request(API,data=json.dumps(p).encode(),headers={"Content-Type":"application/json"})
    return json.loads(urllib.request.urlopen(r,timeout=30).read())
END=(int(time.time())//3600)*3600*1000
def fetch(coin):
    d=post({"type":"candleSnapshot","req":{"coin":coin,"interval":"1h",
            "startTime":END-4990*3600000,"endTime":END}})
    return [(int(c["t"]),float(c["c"])) for c in d]
meta,ctxs=post({"type":"metaAndAssetCtxs"})
rows=[]
for u,c in zip(meta["universe"],ctxs):
    try:
        v=float(c["dayNtlVlm"]); px=float(c["markPx"])
        if v>5e6 and 10**-u["szDecimals"]*px<=25: rows.append((u["name"],v))
    except: pass
rows.sort(key=lambda r:-r[1])
coins=[n for n,_ in rows]
print("universe:",len(coins),"pairs")
daily={}
for c in coins:
    try:
        bars=fetch(c); time.sleep(0.2)
        d={}
        for ts,cl in bars: d[ts//86400000]=cl   # last close of each UTC day
        if len(d)>150: daily[c]=d
    except Exception as e: print(c,"err",e)
coins=[c for c in coins if c in daily]
dates=sorted(set.intersection(*[set(daily[c]) for c in coins]))
print("days:",len(dates),"pairs:",len(coins))
def bt(L,H,k=5,cost=0.0009,short=True):
    rets=[]; prev_l=set(); prev_s=set()
    for t in range(L,len(dates)-H,H):
        mom={c: daily[c][dates[t]]/daily[c][dates[t-L]]-1 for c in coins}
        rank=sorted(coins,key=lambda c:-mom[c])
        longs=set(rank[:k]); shorts=set(rank[-k:]) if short else set()
        fwd={c: daily[c][dates[t+H]]/daily[c][dates[t]]-1 for c in coins}
        rl=statistics.mean(fwd[c] for c in longs)
        rs=statistics.mean(fwd[c] for c in shorts) if shorts else 0.0
        tl=len(longs-prev_l)/k; ts_=len(shorts-prev_s)/k if shorts else 0
        gross=1.0 if not short else 1.0
        cst=cost*(0.5*(tl+ts_) if short else tl)
        rets.append((rl-(rs if short else 0))-cst)
        prev_l,prev_s=longs,shorts
    if len(rets)<5: return None
    eq=[1.0]
    for r in rets: eq.append(eq[-1]*(1+r))
    peak=1;dd=0
    for v in eq: peak=max(peak,v); dd=max(dd,1-v/peak)
    sd=statistics.pstdev(rets)
    return dict(n=len(rets),tot=(eq[-1]-1)*100,sharpe=(statistics.mean(rets)/sd*math.sqrt(365/H)) if sd else 0,
                dd=dd*100,hit=100*sum(1 for r in rets if r>0)/len(rets),
                t=statistics.mean(rets)/(sd/math.sqrt(len(rets))) if sd else 0)
print(f"\n{'config':28} {'periods':>7} {'tot%':>8} {'Sharpe':>7} {'maxDD%':>7} {'hit%':>6} {'t':>6}")
for short in [True,False]:
    for L in [7,14,30]:
        for H in [7,14]:
            s=bt(L,H,5,short=short)
            if s:
                lab=f"{'LS' if short else 'LO'} L={L}d H={H}d"
                print(f"{lab:28} {s['n']:7d} {s['tot']:+8.1f} {s['sharpe']:7.2f} {s['dd']:7.1f} {s['hit']:6.1f} {s['t']:+6.2f}")
