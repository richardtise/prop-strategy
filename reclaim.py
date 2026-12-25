import json, urllib.request, time, statistics, math, datetime as dt
API="https://api.hyperliquid.xyz/info"
def post(p):
    r=urllib.request.Request(API,data=json.dumps(p).encode(),headers={"Content-Type":"application/json"})
    return json.loads(urllib.request.urlopen(r,timeout=30).read())
def candles(coin, iv):
    now=int(time.time()*1000); step={"5m":300000,"15m":900000,"1h":3600000}[iv]
    d=post({"type":"candleSnapshot","req":{"coin":coin,"interval":iv,"startTime":now-4995*step,"endTime":now}})
    return [(int(c["t"]),float(c["o"]),float(c["h"]),float(c["l"]),float(c["c"]),float(c["v"])) for c in d]
def atr_arr(bars,n=14):
    out=[0.0]*len(bars);trs=[]
    for i in range(1,len(bars)):
        h,l,pc=bars[i][2],bars[i][3],bars[i-1][4]
        trs.append(max(h-l,abs(h-pc),abs(l-pc)))
        if len(trs)>=n: out[i]=sum(trs[-n:])/n
    return out
def ema(v,n):
    k=2/(n+1);o=[v[0]]
    for x in v[1:]: o.append(x*k+o[-1]*(1-k))
    return o
def vwap_session(bars):
    out=[None]*len(bars);pv=v=0.0;day=None;cnt=0
    for i,(t,o,h,l,c,vol) in enumerate(bars):
        d=t//86400000
        if d!=day: day=d;pv=v=0.0;cnt=0
        tp=(h+l+c)/3;pv+=tp*vol;v+=vol;cnt+=1
        out[i]=pv/v if v and cnt>=10 else None
    return out
def regime_map(h1, idx):
    """1h EMA50 rising over 12 bars -> True; map intraday ts to last completed 1h bar."""
    closes=[x[4] for x in h1]; e=ema(closes,50)
    reg=[False]*len(h1)
    for i in range(12,len(h1)): reg[i]= e[i]>e[i-12]
    times=[x[0] for x in h1]; out=[]
    j=0
    for t in idx:
        while j+1<len(times) and times[j+1]<=t: j+=1
        out.append(reg[j-1] if j>=1 else False)
    return out

def run(bars, h1, side_mode="both", rr=1.5, stop_atr=1.5, max_hold=96, fee=0.0009,
        need_below=3, q3f=False):
    A=atr_arr(bars); V=vwap_session(bars); reg=regime_map(h1,[b[0] for b in bars])
    pos=None; out=[]; below=0; above=0
    for i in range(1,len(bars)):
        o,h,l,c=bars[i][1],bars[i][2],bars[i][3],bars[i][4]
        v=V[i]
        if pos:
            hs=(l<=pos['s']) if pos['side']=='long' else (h>=pos['s'])
            ht=(h>=pos['t']) if pos['side']=='long' else (l<=pos['t'])
            if hs: ex,why=pos['s'],'stop'
            elif ht: ex,why=pos['t'],'target'
            elif i-pos['i']>=max_hold: ex,why=c,'time'
            else: ex=None
            if ex is not None:
                g=((ex-pos['e']) if pos['side']=='long' else (pos['e']-ex))/pos['r']
                out.append(dict(i=pos['i'],x=i,why=why,R=g-fee*pos['e']/pos['r'],
                                side=pos['side'],e=pos['e'],s=pos['s'],t=pos['t'])); pos=None
            continue
        if v is None: continue
        pb, pa = below, above
        entered=False
        if side_mode in ("both","long") and reg[i] and c>v and pb>=need_below:
            ok=True
            if q3f and i>=2 and V[i-1] is not None:
                tl=min(bars[i-1][3], bars[i-2][4]); bp=bars[i-1][4]-tl
                ok = (bars[i-1][4]+bp) < V[i-1]
            if ok:
                low_since=min(bars[k][3] for k in range(max(0,i-pb-1),i+1))
                stp=min(c-stop_atr*A[i], low_since)
                if c-stp>1e-12:
                    pos=dict(i=i,e=c,s=stp,t=c+rr*(c-stp),r=c-stp,side='long'); entered=True
        elif side_mode in ("both","short") and (not reg[i]) and c<v and pa>=need_below:
            ok=True
            if q3f and i>=2 and V[i-1] is not None:
                th=max(bars[i-1][2], bars[i-2][4]); sp=th-bars[i-1][4]
                ok = (bars[i-1][4]-sp) > V[i-1]
            if ok:
                high_since=max(bars[k][2] for k in range(max(0,i-pa-1),i+1))
                stp=max(c+stop_atr*A[i], high_since)
                if stp-c>1e-12:
                    pos=dict(i=i,e=c,s=stp,t=c-rr*(stp-c),r=stp-c,side='short'); entered=True
        if entered: below=above=0; continue
        if c<v: below+=1; above=0
        elif c>v: above+=1; below=0
    return out
def st(t):
    if len(t)<20: return None
    r=[x['R'] for x in t];w=[x for x in r if x>0];l=[x for x in r if x<=0]
    if not w or not l: return None
    aw=statistics.mean(w);al=statistics.mean(l)
    return dict(n=len(r),win=100*len(w)/len(r),aw=aw,al=al,be=100*abs(al)/(aw+abs(al)),
                avgR=statistics.mean(r),pf=sum(w)/abs(sum(l)),
                t=statistics.mean(r)/(statistics.pstdev(r)/math.sqrt(len(r))))

meta,ctxs=post({"type":"metaAndAssetCtxs"})
rows=[]
for u,c in zip(meta["universe"],ctxs):
    try: rows.append((u["name"],float(c["dayNtlVlm"])))
    except: pass
rows.sort(key=lambda r:-r[1])
coins=[n for n,v in rows if v>5e6][:10]
h1c={}
for c in coins:
    try: h1c[c]=candles(c,"1h"); time.sleep(0.25)
    except Exception as e: print(c,"1h err",e)
for iv,hold in [("15m",96),("5m",288)]:
    print(f"\n===== {iv} reclaim (hold {hold} bars) =====")
    print(f"{'coin':8} {'n':>3} {'win%':>5} {'be%':>5} {'avgR':>6} {'PF':>5}")
    pooled=[];pers=[]
    for c in coins:
        try: b=candles(c,iv); time.sleep(0.25)
        except Exception as e: print(c,iv,"err",e); continue
        if len(b)<800 or c not in h1c: continue
        tr=run(b,h1c[c],max_hold=hold)
        s=st(tr)
        if s:
            pooled+= [x['R'] for x in tr]; pers.append(s)
            print(f"{c:8} {s['n']:3d} {s['win']:5.1f} {s['be']:5.1f} {s['avgR']:6.2f} {s['pf']:5.2f}")
    if pooled:
        w=[x for x in pooled if x>0]; l=[x for x in pooled if x<=0]
        aw=statistics.mean(w); al=statistics.mean(l)
        be=100*abs(al)/(aw+abs(al)); t=statistics.mean(pooled)/(statistics.pstdev(pooled)/math.sqrt(len(pooled)))
        print(f"POOLED   {len(pooled):3d} {100*len(w)/len(pooled):5.1f} {be:5.1f} {statistics.mean(pooled):+6.3f} "
              f"{sum(w)/abs(sum(l)):5.2f} t={t:+.2f}  pairs positive={sum(1 for s in pers if s['avgR']>0)}/{len(pers)}")
        span=(max(x['i'] for x in []) if False else 0)
