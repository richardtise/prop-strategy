#!/usr/bin/env python3
"""Paper-fill simulator for the 15m VWAP-reclaim strategy (slippage + fees, no keys)."""
import argparse, json, os, sqlite3, statistics, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "..", "reclaim.py")).read().split("meta,ctxs=post")[0]
exec(src)
API = "https://api.hyperliquid.xyz/info"
DB = os.path.join(HERE, "paper.db")
COINS = ["BTC","ETH","SOL","HYPE","XRP","ZEC","XMR","ENA","LIT","AAVE"]
IV_MS = 15*60*1000
SLIP, FEE, MAX_HOLD = 5.0/10000, 4.5/10000, 96
SCHEMA = """CREATE TABLE IF NOT EXISTS paper(
 id INTEGER PRIMARY KEY AUTOINCREMENT, coin TEXT, side TEXT,
 signal_ts INTEGER, entry_ts INTEGER, entry_px REAL, stop REAL, target REAL,
 exit_ts INTEGER, exit_px REAL, reason TEXT, R REAL, status TEXT);"""
STEP = {"15m":900000, "1h":3600000}

def post(p, tries=3):
    body = json.dumps(p).encode()
    for a in range(tries):
        try:
            r = urllib.request.Request(API, data=body, headers={"Content-Type":"application/json"})
            with urllib.request.urlopen(r, timeout=25) as x: return json.loads(x.read())
        except Exception:
            if a == tries-1: raise
            time.sleep(1.5*(a+1))

def fetch(coin, iv, n):
    now = int(time.time()*1000)
    d = post({"type":"candleSnapshot","req":{"coin":coin,"interval":iv,
              "startTime":now-n*STEP[iv],"endTime":now}})
    return [(int(c["t"]),float(c["o"]),float(c["h"]),float(c["l"]),float(c["c"]),float(c["v"])) for c in d]

def load(coin):
    b = [x for x in fetch(coin,"15m",420) if x[0] + IV_MS <= int(time.time()*1000)]
    h = fetch(coin,"1h",240)
    return coin, b, h

def db():
    d = sqlite3.connect(DB); d.executescript(SCHEMA); d.commit(); return d

def evaluate(d, coin, b, h):
    if len(b) < 200 or len(h) < 60: return f"{coin:6} no data"
    last = len(b)-1
    trs = run(b, h, max_hold=MAX_HOLD)
    fresh = [t for t in trs if t['i'] == last]
    if not fresh: return f"{coin:6} no signal"
    t = fresh[0]; side = t['side']; px = b[last][4]
    if d.execute("select 1 from paper where coin=? and status='OPEN'",(coin,)).fetchone():
        return f"{coin:6} already open"
    e = px*(1+SLIP) if side=='long' else px*(1-SLIP)
    if abs(e - t['s']) <= 0: return f"{coin:6} zero risk"
    d.execute("""INSERT INTO paper(coin,side,signal_ts,entry_ts,entry_px,stop,target,status)
                 VALUES(?,?,?,?,?,?,?,'OPEN')""",
              (coin, side, b[last][0], b[last][0]+IV_MS, e, t['s'], t['t']))
    d.commit()
    return f"{coin:6} OPEN {side} @ {e:.4f}  stop {t['s']:.4f}  target {t['t']:.4f}  ({abs(e-t['s'])/e*100:.2f}% risk)"

def manage(d, data):
    out = []
    for pid, coin, side, ets, epx, stop, tgt in d.execute(
            "select id,coin,side,entry_ts,entry_px,stop,target from paper where status='OPEN'").fetchall():
        b = data.get(coin, (None,))[0]
        if not b: continue
        risk = abs(epx - stop); ex = why = None
        for t,o,hh,ll,c,v in b:
            if t < ets: continue
            if side=='long':
                if ll <= stop: ex, why = stop*(1-SLIP), 'stop'
                elif hh >= tgt: ex, why = tgt, 'target'
            else:
                if hh >= stop: ex, why = stop*(1+SLIP), 'stop'
                elif ll <= tgt: ex, why = tgt, 'target'
            if ex is None and t - ets >= MAX_HOLD*IV_MS: ex, why = c, 'time'
            if ex is not None: break
        if ex is not None:
            g = ((ex-epx) if side=='long' else (epx-ex))/risk
            r = g - 2*FEE*epx/risk
            d.execute("UPDATE paper SET exit_ts=?,exit_px=?,reason=?,R=?,status='CLOSED' WHERE id=?",
                      (t, ex, why, r, pid)); d.commit()
            out.append(f"{coin:6} CLOSE {side} {why:6} {r:+.2f}R")
    return out

def report(d):
    r = [x[0] for x in d.execute("select R from paper where status='CLOSED'").fetchall()]
    op = d.execute("select count(*) from paper where status='OPEN'").fetchone()[0]
    if not r: print(f"no closed trades yet  |  open={op}"); return
    w = [x for x in r if x>0]; l = [x for x in r if x<=0]
    pf = sum(w)/abs(sum(l)) if l else float('inf')
    print(f"closed={len(r)} win={100*len(w)/len(r):.1f}% avgR={statistics.mean(r):+.3f} "
          f"PF={pf:.2f} totalR={sum(r):+.1f} | open={op}")

def cycle(d):
    with ThreadPoolExecutor(max_workers=8) as ex:
        data = {c:(b,h) for c,b,h in ex.map(load, COINS)}
    for m in manage(d, data): print(m)
    for c in COINS:
        msg = evaluate(d, c, data[c][0], data[c][1])
        if "OPEN" in msg: print(msg)
    report(d)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true"); ap.add_argument("--report", action="store_true")
    a = ap.parse_args(); d = db()
    if a.report: report(d); return
    if a.once: cycle(d); return
    while True:
        nxt = (int(time.time()*1000)//IV_MS + 1)*IV_MS + 15000
        time.sleep(max(1, (nxt - int(time.time()*1000))/1000))
        print(f"\n[{time.strftime('%H:%M')}] cycle")
        try: cycle(d)
        except Exception as e: print("cycle error:", e)

if __name__ == "__main__": main()
