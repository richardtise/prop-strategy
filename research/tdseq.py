import json, urllib.request, time, statistics, math
API="https://api.hyperliquid.xyz/info"
def post(p):
    r=urllib.request.Request(API,data=json.dumps(p).encode(),headers={"Content-Type":"application/json"})
    return json.loads(urllib.request.urlopen(r,timeout=30).read())
END=(int(time.time())//3600)*3600*1000
def fetch(coin, iv, n=4990):
    step={"15m":900000,"1h":3600000}[iv]
    d=post({"type":"candleSnapshot","req":{"coin":coin,"interval":iv,"startTime":END-n*step,"endTime":END}})
    return [(int(c["t"]),float(c["o"]),float(c["h"]),float(c["l"]),float(c["c"]),float(c["v"])) for c in d]
def atr_arr(bars,n=14):
    out=[0.0]*len(bars);trs=[]
    for i in range(1,len(bars)):
        h,l,pc=bars[i][2],bars[i][3],bars[i-1][4]
        trs.append(max(h-l,abs(h-pc),abs(l-pc)))
        if len(trs)>=n: out[i]=sum(trs[-n:])/n
    return out

def signals(bars, mode="setup9", perfected=False):
    """TD Sequential. mode: setup9 | countdown13. Returns list of (i, side)."""
    n=len(bars); out=[]
    cnt=0
    for i in range(4,n):
        if bars[i][4] < bars[i-4][4]:
            cnt+=1
        else:
            cnt=0
        if cnt==9:
            ok=True
            if perfected:
                ok = min(bars[i][3],bars[i-1][3]) < min(bars[i-3][3],bars[i-4][3])
            if ok: out.append((i,'long'))
            if mode=="setup9": cnt=0
    cnt=0
    for i in range(4,n):
        if bars[i][4] > bars[i-4][4]:
            cnt+=1
        else:
            cnt=0
        if cnt==9:
            ok=True
            if perfected:
                ok = max(bars[i][2],bars[i-1][2]) > max(bars[i-3][2],bars[i-4][2])
            if ok: out.append((i,'short'))
            if mode=="setup9": cnt=0
    if mode=="countdown13":
        # buy countdown: after each buy setup, 13 closes <= low[i-2]
        res=[]; setups=[i for i,s in out if s=='long']
        for s in setups:
            c=0
            for j in range(s+1,n):
                if bars[j][4] <= bars[j-2][3]:
                    c+=1
                    if c==13: res.append((j,'long')); break
                if bars[j][4] > bars[j-2][2]: break
        setups_s=[i for i,s in out if s=='short']
        for s in setups_s:
            c=0
            for j in range(s+1,n):
                if bars[j][4] >= bars[j-2][2]:
                    c+=1
                    if c==13: res.append((j,'short')); break
                if bars[j][4] < bars[j-2][3]: break
        out=res
    out.sort()
    return out

def run(bars, sigs, rr=1.5, stop_atr=1.5, hold=96, fee=0.0009):
    A=atr_arr(bars); pos=None; out=[]
    s={}
    for i,side in sigs: s.setdefault(i,side)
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
                out.append(dict(i=pos['i'],x=i,why=why,R=g-fee*pos['e']/pos['r'])); pos=None
            continue
        if i in s:
            side=s[i]; e=c
            stp=e-stop_atr*A[i] if side=='long' else e+stop_atr*A[i]
            r=abs(e-stp)
            if r<=1e-12: continue
            t=e+rr*(e-stp) if side=='long' else e-rr*(stp-e)
            pos=dict(i=i,e=e,s=stp,t=t,r=r,side=side)
    return out
def st(rs):
    if len(rs)<20: return None
    w=[x for x in rs if x>0]; l=[x for x in rs if x<=0]
    if not w or not l: return None
    aw=statistics.mean(w); al=statistics.mean(l)
    return dict(n=len(rs),win=100*len(w)/len(rs),be=100*abs(al)/(aw+abs(al)),
                avgR=statistics.mean(rs),pf=sum(w)/abs(sum(l)),
                t=statistics.mean(rs)/(statistics.pstdev(rs)/math.sqrt(len(rs))))
COINS=["BTC","ETH","SOL","HYPE","XRP","ZEC","XMR","ENA","LIT","AAVE"]
data={}
for c in COINS:
    try:
        data[(c,"15m")]=fetch(c,"15m"); time.sleep(0.2)
        data[(c,"1h")]=fetch(c,"1h"); time.sleep(0.2)
    except Exception as e: print(c,"err",e)
print(f"{'timeframe/variant':30} {'n':>4} {'win%':>5} {'be%':>5} {'avgR':>6} {'PF':>5} {'t':>6}")
for iv,hold in [("15m",96),("1h",72)]:
    for mode,perf in [("setup9",False),("setup9",True),("countdown13",False)]:
        rs=[]
        for c in COINS:
            b=data.get((c,iv))
            if not b or len(b)<800: continue
            rs += [t['R'] for t in run(b,signals(b,mode,perf),hold=hold)]
        s=st(rs)
        if s: print(f"{iv+' '+mode+('+perf' if perf else ''):30} {s['n']:4d} {s['win']:5.1f} {s['be']:5.1f} "
                    f"{s['avgR']:+6.3f} {s['pf']:5.2f} {s['t']:+6.2f}")
