import json, urllib.request, time, statistics
API="https://api.hyperliquid.xyz/info"
def post(p):
    r=urllib.request.Request(API,data=json.dumps(p).encode(),headers={"Content-Type":"application/json"})
    return json.loads(urllib.request.urlopen(r,timeout=30).read())
def candles(coin):
    now=int(time.time()*1000)
    d=post({"type":"candleSnapshot","req":{"coin":coin,"interval":"1h","startTime":now-4990*3600000,"endTime":now}})
    return [(int(c["t"]),float(c["o"]),float(c["h"]),float(c["l"]),float(c["c"]),float(c["v"])) for c in d]
def atr_arr(bars,n=14):
    out=[0.0]*len(bars);trs=[]
    for i in range(1,len(bars)):
        h,l,pc=bars[i][2],bars[i][3],bars[i-1][4]
        trs.append(max(h-l,abs(h-pc),abs(l-pc)))
        if len(trs)>=n: out[i]=sum(trs[-n:])/n
    return out

def candidates(bars):
    """first close beyond each TD line, with the 4 DeMark qualifiers evaluated."""
    A=atr_arr(bars); n=len(bars); out=[]
    # zigzag pivots
    piv=[];trend='up';peak=bars[0][2];pi=0;tr=bars[0][3];ti=0
    for i in range(1,n):
        h,l=bars[i][2],bars[i][3]
        if trend=='up':
            if h>peak: peak=h;pi=i
            if l<=peak*0.98: piv.append((i,pi,peak,'H'));trend='down';tr=l;ti=i
        else:
            if l<tr: tr=l;ti=i
            if h>=tr*1.02: piv.append((i,ti,tr,'L'));trend='up';peak=h;pi=i
    for a,b in zip(piv,piv[2:]):
        if a[3]!=b[3]: continue
        kind,t1,p1,t2,p2,conf=a[3],a[1],a[2],b[1],b[2],b[0]
        if t2==t1: continue
        m=(p2-p1)/(t2-t1)
        for i in range(max(conf+1,2), n):
            line=p2+m*(i-t2); line_prev=p2+m*((i-1)-t2)
            o,h,l,c=bars[i][1],bars[i][2],bars[i][3],bars[i][4]
            tick=max(1e-8, c*1e-6)
            if kind=='H' and c>line:
                tl=min(bars[i-1][3], bars[i-2][4]); bp=bars[i-1][4]-tl
                q1 = bars[i-1][4] < bars[i-2][4]
                q2 = o>line and o>bars[i-1][4] and h>o+tick
                q3 = bars[i-1][4]+bp < line_prev
                q4 = o>bars[i-1][4] and o>bars[i-2][4] and line>bars[i-1][2]
                out.append((i,'long',kind,(q1,q2,q3,q4),c)); break
            if kind=='L' and c<line:
                th=max(bars[i-1][2], bars[i-2][4]); sp=th-bars[i-1][4]
                q1 = bars[i-1][4] > bars[i-2][4]
                q2 = o<line and o<bars[i-1][4] and l<o-tick
                q3 = bars[i-1][4]-sp > line_prev
                q4 = o<bars[i-1][4] and o<bars[i-2][4] and line<bars[i-1][3]
                out.append((i,'short',kind,(q1,q2,q3,q4),c)); break
    return out

def run(bars, cands, pick, rr=2.0, stop_atr=1.0, hold=72):
    A=atr_arr(bars); sig={}
    for i,side,kind,q,e in cands:
        if pick(q) and i not in sig: sig[i]=(side,e)
    pos=None; out=[]
    for i in range(len(bars)):
        o,h,l,c=bars[i][1],bars[i][2],bars[i][3],bars[i][4]
        if pos:
            hs=(l<=pos['s']) if pos['side']=='long' else (h>=pos['s'])
            ht=(h>=pos['t']) if pos['side']=='long' else (l<=pos['t'])
            if hs: ex,why=pos['s'],'stop'
            elif ht: ex,why=pos['t'],'target'
            elif i-pos['i']>=hold: ex,why=c,'time'
            else: ex=None
            if ex is not None:
                g=((ex-pos['e']) if pos['side']=='long' else (pos['e']-ex))/pos['r']
                out.append(dict(i=pos['i'],x=i,why=why,R=g-0.0008*pos['e']/pos['r'])); pos=None
            continue
        if i in sig:
            side,e=sig[i]; s=e-stop_atr*A[i] if side=='long' else e+stop_atr*A[i]
            r=abs(e-s)
            if r<=1e-12: continue
            t=e+rr*r if side=='long' else e-rr*r
            pos=dict(i=i,e=e,s=s,t=t,r=r,side=side)
    return out
def st(t):
    if not t: return None
    r=[x['R'] for x in t];w=[x for x in r if x>0];l=[x for x in r if x<=0]
    return dict(n=len(r),win=100*len(w)/len(r),avgR=statistics.mean(r),pf=(sum(w)/abs(sum(l))) if l else 9.99)

meta,ctxs=post({"type":"metaAndAssetCtxs"})
rows=[]
for u,c in zip(meta["universe"],ctxs):
    try: rows.append((u["name"],float(c["dayNtlVlm"])))
    except: pass
rows.sort(key=lambda r:-r[1])
coins=[n for n,v in rows if v>5e6][:10]
data={}
for c in coins:
    try: data[c]=candles(c); time.sleep(0.3)
    except Exception as e: print(c,"err",e)
print("coins:",coins)
variants=[
 ("no qualifier (baseline)", lambda q: True),
 ("Q1 prior down close",     lambda q: q[0]),
 ("Q2 gap up + follow-through", lambda q: q[1]),
 ("Q3 buying-pressure check", lambda q: q[2]),
 ("Q4 exceptional open",     lambda q: q[3]),
 ("ANY of four (DeMark)",    lambda q: any(q)),
]
print(f"\n{'variant':30} {'n':>5} {'win%':>5} {'avgR':>6} {'PF':>5} {'medianR':>7}")
for name,pick in variants:
    res=[]
    for c,b in data.items():
        cd=candidates(b)
        s=st(run(b,cd,pick))
        if s and s['n']>=20: res.append(s)
    if res:
        print(f"{name:30} {sum(x['n'] for x in res):5d} {statistics.mean([x['win'] for x in res]):5.1f} "
              f"{statistics.mean([x['avgR'] for x in res]):+6.3f} {statistics.mean([x['pf'] for x in res]):5.2f} "
              f"{statistics.median([x['avgR'] for x in res]):+7.3f}")
print(f"\nper-pair, ANY-of-four:")
for c,b in data.items():
    cd=candidates(b); s=st(run(b,cd,lambda q: any(q)))
    if s: print(f"  {c:6} n={s['n']:3d} win={s['win']:5.1f}% avgR={s['avgR']:+.3f} PF={s['pf']:.2f}")
