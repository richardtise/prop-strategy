import json, urllib.request, time, statistics, math
from concurrent.futures import ThreadPoolExecutor
src=open("reclaim.py").read().split("meta,ctxs=post")[0]
exec(src)
API="https://api.hyperliquid.xyz/info"
def post(p, tries=4):
    body=json.dumps(p).encode()
    for a in range(tries):
        try:
            r=urllib.request.Request(API,data=body,headers={"Content-Type":"application/json"})
            with urllib.request.urlopen(r,timeout=60) as x: return json.loads(x.read())
        except Exception:
            if a==tries-1: raise
            time.sleep(2*(a+1))
END=(int(time.time())//3600)*3600*1000
STEP={"15m":900000,"4h":14400000,"1h":3600000}
import os
os.makedirs("cache",exist_ok=True)
def fetch(coin, iv, n):
    path=f"cache/{coin}_{iv}_{n}.json"
    if os.path.exists(path):
        d=json.load(open(path))
    else:
        d=post({"type":"candleSnapshot","req":{"coin":coin,"interval":iv,
                "startTime":END-n*STEP[iv],"endTime":END}})
        json.dump(d,open(path,"w"))
    return [(int(c["t"]),float(c["o"]),float(c["h"]),float(c["l"]),float(c["c"]),float(c["v"])) for c in d]
def load(coin):
    b=fetch(coin,"15m",2500); h=fetch(coin,"4h",400)
    print(f"loaded {coin}: 15m={len(b)} 4h={len(h)}",flush=True)
    return coin,b,h
meta,ctxs=post({"type":"metaAndAssetCtxs"})
rows=[]
for u,c in zip(meta["universe"],ctxs):
    try:
        v=float(c["dayNtlVlm"]); px=float(c["markPx"])
        if v>5e6 and 10**-u["szDecimals"]*px<=25: rows.append((u["name"],v))
    except: pass
rows.sort(key=lambda r:-r[1]); coins=[n for n,_ in rows]
print("universe:",len(coins))
with ThreadPoolExecutor(max_workers=3) as ex:
    data=list(ex.map(load, coins))
# collect trades (gated by 4h EMA50 and ungated)
def trades(gated):
    out=[]
    for coin,b,h in data:
        if len(b)<800 or len(h)<100: continue
        for t in run(b,h,max_hold=96,use_regime=gated):
            out.append((b[t['i']][0], b[t['x']][0], t['R'], t['side'], coin))
    out.sort(key=lambda x:x[0])
    return out
gated=trades(True); ungated=trades(False)
print(f"signals: gated={len(gated)} ungated={len(ungated)}")
# account simulation
def account(tr, risk=20.0, start=10000.0, target=10900.0, dd_floor=9700.0,
            max_conc=3, daily_limit=300.0):
    eq=start; peak=start; dd=0; taken=0; skipped=0; daily={}
    open_t=[]; log=[]
    for et,xt,R,side,coin in tr:
        for ot in [x for x in open_t if x[1]<=et]:
            open_t.remove(ot); pnl=ot[2]*risk; eq+=pnl
            d=ot[1]//86400000; daily[d]=daily.get(d,0)+pnl
            peak=max(peak,eq); dd=max(dd,peak-eq)
        if eq<=dd_floor: return dict(status="DD_BREACH",eq=eq,dd=dd,taken=taken,skipped=skipped,day=et//86400000)
        if eq>=target:   return dict(status="TARGET",eq=eq,dd=dd,taken=taken,skipped=skipped,day=et//86400000)
        d=et//86400000
        if daily.get(d,0)<=-daily_limit: skipped+=1; continue
        if len(open_t)>=max_conc: skipped+=1; continue
        open_t.append((et,xt,R)); taken+=1
    for ot in sorted(open_t,key=lambda x:x[1]):
        eq+=ot[2]*risk; peak=max(peak,eq); dd=max(dd,peak-eq)
    return dict(status="END",eq=eq,dd=dd,taken=taken,skipped=skipped,day=tr[-1][1]//86400000 if tr else 0)
def summarize(name,tr,**kw):
    a=account(tr,**kw)
    wins=sum(1 for t in tr if t[2]>0)
    print(f"{name:34} taken={a['taken']:4d} skipped={a['skipped']:4d} "
          f"final=${a['eq']:.2f} ({(a['eq']/10000-1)*100:+.2f}%) maxDD=${a['dd']:.2f} "
          f"status={a['status']}")
print(f"\n{'scenario':34} {'taken':>5} {'skipped':>7} {'final':>18} {'maxDD':>12} status")
summarize("gated, risk $20",gated,risk=20)
summarize("ungated, risk $20",ungated,risk=20)
summarize("gated, risk $50",gated,risk=50)
summarize("gated, risk $100",gated,risk=100)
summarize("ungated, risk $50",ungated,risk=50)
sh=[t for t in gated if t[3]=='short']
summarize("gated SHORTS ONLY, risk $20",sh,risk=20)
summarize("gated SHORTS ONLY, risk $50",sh,risk=50)
summarize("gated SHORTS ONLY, risk $100",sh,risk=100)
# direction split of gated signals
for side in ["long","short"]:
    xs=[t for t in gated if t[3]==side]
    print(f"\ngated {side}: n={len(xs)} totalR={sum(t[2] for t in xs):+.1f} "
          f"avgR={statistics.mean([t[2] for t in xs]) if xs else 0:+.3f}")
