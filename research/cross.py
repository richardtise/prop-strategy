import json, urllib.request, time, datetime as dt, statistics
API="https://api.hyperliquid.xyz/info"
def post(p):
    r=urllib.request.Request(API,data=json.dumps(p).encode(),headers={"Content-Type":"application/json"})
    return json.loads(urllib.request.urlopen(r,timeout=30).read())
def candles(coin, iv="1h"):
    now=int(time.time()*1000); step={"1h":3600000}[iv]
    d=post({"type":"candleSnapshot","req":{"coin":coin,"interval":iv,"startTime":now-4990*step,"endTime":now}})
    return [(int(c["t"]),float(c["o"]),float(c["h"]),float(c["l"]),float(c["c"])) for c in d]
def atr_arr(bars,n=14):
    out=[0.0]*len(bars);trs=[]
    for i in range(1,len(bars)):
        h,l,pc=bars[i][2],bars[i][3],bars[i-1][4]
        trs.append(max(h-l,abs(h-pc),abs(l-pc)))
        if len(trs)>=n: out[i]=sum(trs[-n:])/n
    return out
def zigzag_atr(bars,k):
    A=atr_arr(bars);piv=[];trend='up';peak=bars[0][2];pi=0;tr=bars[0][3];ti=0
    for i in range(1,len(bars)):
        h,l,c=bars[i][2],bars[i][3],bars[i][4]
        thr=k*A[i]/c if A[i]>0 else 0.02
        if trend=='up':
            if h>peak: peak=h;pi=i
            if l<=peak*(1-thr): piv.append((i,pi,peak,'H'));trend='down';tr=l;ti=i
        else:
            if l<tr: tr=l;ti=i
            if h>=tr*(1+thr): piv.append((i,ti,tr,'L'));trend='up';peak=h;pi=i
    return piv
def legs_of(p): return [(a,b) for a,b in zip(p,p[1:]) if a[3]!=b[3]]
def sim_atr(bars,side='long',zk=1.5,fib=0.90,stop_atr=2.0,target='high',min_leg_atr=3.0,max_bars=168,fee=0.0008):
    A=atr_arr(bars);lm={b[0]:(a,b) for a,b in legs_of(zigzag_atr(bars,zk))}
    pend=None;pos=None;out=[]
    for i in range(len(bars)):
        o,h,l,c=bars[i][1],bars[i][2],bars[i][3],bars[i][4]
        if pos:
            hs=(l<=pos['s']) if side=='long' else (h>=pos['s'])
            ht=(h>=pos['t']) if side=='long' else (l<=pos['t'])
            if hs: ex,why=pos['s'],'stop'
            elif ht: ex,why=pos['t'],'target'
            elif i-pos['i']>=max_bars: ex,why=c,'time'
            else: ex=None
            if ex is not None:
                g=((ex-pos['e']) if side=='long' else (pos['e']-ex))/pos['r']
                out.append(dict(i=pos['i'],x=i,why=why,R=g-fee*pos['e']/pos['r']));pos=None
            continue
        if i in lm:
            a,b=lm[i]
            if side=='long' and a[3]=='L' and b[3]=='H' and b[1]>a[1]:
                L,H,aL=a[2],b[2],a[1]
                if H>L and (H-L)/L>=min_leg_atr*A[aL]/bars[aL][4]:
                    leg=H-L;e=H-fib*leg
                    if e>L:
                        s=L-stop_atr*A[i];t=H if target=='high' else H-target*leg
                        if t>e and s<e: pend=dict(e=e,s=s,t=t,arm=i)
            if side=='short' and a[3]=='H' and b[3]=='L' and b[1]>a[1]:
                H,L,aH=a[2],b[2],a[1]
                if H>L and (H-L)/L>=min_leg_atr*A[aH]/bars[aH][4]:
                    leg=H-L;e=L+fib*leg
                    if e<H:
                        s=H+stop_atr*A[i];t=L if target=='high' else L+target*leg
                        if t<e and s>e: pend=dict(e=e,s=s,t=t,arm=i)
        if pend and i>pend['arm']:
            p=pend;fill=None
            if side=='long':
                if o<=p['e']: fill=o
                elif l<=p['e']: fill=p['e']
            else:
                if o>=p['e']: fill=o
                elif h>=p['e']: fill=p['e']
            if fill is not None:
                r=abs(fill-p['s'])
                if r<=0: pend=None;continue
                gap=(fill<=p['s']) if side=='long' else (fill>=p['s'])
                if gap:
                    g=((fill-p['s']) if side=='long' else (p['s']-fill))/r
                    out.append(dict(i=i,x=i,why='gapstop',R=g));pend=None
                else: pos=dict(i=i,e=fill,s=p['s'],t=p['t'],r=r);pend=None
    if pos:
        c=bars[-1][4];g=((c-pos['e']) if side=='long' else (pos['e']-c))/pos['r']
        out.append(dict(i=pos['i'],x=len(bars)-1,why='open',R=g-fee*pos['e']/pos['r']))
    return out
def st(t):
    if not t: return None
    r=[x['R'] for x in t];w=[x for x in r if x>0];l=[x for x in r if x<=0]
    return dict(n=len(r),win=100*len(w)/len(r),avgR=statistics.mean(r),pf=(sum(w)/abs(sum(l))) if l else 9.99,totR=sum(r))
meta,ctxs=post({"type":"metaAndAssetCtxs"})
rows=[]
for u,c in zip(meta["universe"],ctxs):
    try: rows.append((u["name"],float(c["dayNtlVlm"])))
    except: pass
rows.sort(key=lambda r:-r[1])
coins=[n for n,v in rows if v>5e6][:20]
print("coins:",coins)
for label,kw in [("A: .90 / 2xATR / swing-high",dict(fib=0.90,stop_atr=2.0,target='high')),
                 ("B: .786 / 1xATR / 0.382",dict(fib=0.786,stop_atr=1.0,target=0.382))]:
    print(f"\n===== {label} =====")
    print(f"{'coin':8} {'n':>3} {'win%':>5} {'avgR':>6} {'PF':>5} {'totR':>7}")
    allr=[];pos_ct=0;tot=0
    for coin in coins:
        try:
            b=candles(coin)
            if len(b)<800: print(f"{coin:8} short history ({len(b)})"); continue
            s=st(sim_atr(b,**kw))
            if not s or s['n']<25: print(f"{coin:8} n<25"); continue
            print(f"{coin:8} {s['n']:3d} {s['win']:5.1f} {s['avgR']:6.2f} {s['pf']:5.2f} {s['totR']:7.1f}")
            allr.append(s['avgR']);tot+=s['totR']
            if s['avgR']>0: pos_ct+=1
        except Exception as e:
            print(f"{coin:8} err {e}")
    if allr:
        print(f"  -> pairs={len(allr)} positive={pos_ct} mean avgR={statistics.mean(allr):+.3f} median={statistics.median(allr):+.3f} sum totR={tot:+.1f}")
