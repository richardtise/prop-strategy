#!/usr/bin/env python3
"""
Pre-registered test harness. Reads lab/data.db, builds a causal hourly panel,
tests each hypothesis on train (first 70%) and test (last 30%), logs to `runs`.

  python3 harness.py --list
  python3 harness.py --run H1_oi_crowding
  python3 harness.py --all
"""
import argparse, hashlib, json, math, os, sqlite3, statistics, time
from hypotheses import HYPOTHESES

DB = os.path.join(os.path.dirname(__file__), "data.db")

def q(db, sql, args=()):
    return db.execute(sql, args).fetchall()

def rolling_z(vals, win=200, minp=50):
    out = []
    for i, v in enumerate(vals):
        if v is None: out.append(None); continue
        lo = max(0, i - win + 1)
        chunk = [x for x in vals[lo:i + 1] if x is not None]
        if len(chunk) < minp or len(chunk) < 3: out.append(None); continue
        m = statistics.mean(chunk); s = statistics.pstdev(chunk)
        out.append((v - m) / s if s else None)
    return out

def rolling_pct(vals, win=500, minp=100):
    out = []
    for i, v in enumerate(vals):
        if v is None: out.append(None); continue
        lo = max(0, i - win + 1)
        chunk = [x for x in vals[lo:i + 1] if x is not None]
        if len(chunk) < minp: out.append(None); continue
        out.append(sum(1 for x in chunk if x <= v) / len(chunk))
    return out


def vwap_table(db):
    """session VWAP (00:00 UTC reset) + 24h rolling VWAP, from the finest candles we have.
    Returns {(coin, hour_sec): {vwap_s, dist, dist_z, above, reclaim}}."""
    has1m = q(db, "select count(*) from candles where interval='1m'")[0][0]
    iv = "1m" if has1m > 500 else "1h"
    rows = q(db, f"select coin, ts, o,h,l,c,v from candles where interval=? order by coin, ts", (iv,))
    out = {}
    per = {}
    for coin, ts, o, h, l, c, v in rows:
        per.setdefault(coin, []).append((ts // 1000, (h + l + c) / 3.0, c, v))
    for coin, recs in per.items():
        day_pv = day_v = 0.0
        cur_day = None
        roll = []                      # (sec, pv, v)
        prev_above = None
        dists = []
        for sec, tp, c, v in recs:
            d = sec // 86400
            if d != cur_day:
                cur_day, day_pv, day_v = d, 0.0, 0.0
            pv = tp * v
            day_pv += pv; day_v += v
            roll.append((sec, pv, v))
            cutoff = sec - 24 * 3600
            while roll and roll[0][0] <= cutoff: roll.pop(0)
            rpv = sum(x[1] for x in roll); rv = sum(x[2] for x in roll)
            vwap_s = day_pv / day_v if day_v else None
            vwap_24 = rpv / rv if rv else None
            dist = (c / vwap_s - 1) if vwap_s else None
            dists.append(dist)
            above = (c > vwap_s) if vwap_s else None
            reclaim = (above and prev_above is False) if above is not None else None
            prev_above = above
            out[(coin, (sec // 3600) * 3600)] = dict(
                vwap_s=vwap_s, vwap_24=vwap_24, dist=dist, above=above, reclaim=reclaim)
        for (coin2, hr), d in list(out.items()):
            if coin2 != coin: continue
        # z-score of dist, causal, per coin
        zs = rolling_z(dists)
        keys = [(c2, h2) for (c2, h2) in out if c2 == coin]
        for (c2, h2), z in zip(keys, zs):
            out[(c2, h2)]["dist_z"] = z
    return out

def build_panel(db):
    """Hourly panel. Uses ctx when available, else seeded 1h candles (price-only)."""
    n_ctx = q(db, "select count(*) from ctx")[0][0]
    panel = []
    if n_ctx >= 300:
        rows = q(db, "select ts,coin,funding,oi,premium,oracle,mark,day_vlm from ctx order by coin,ts")
        by_coin = {}
        for ts, coin, funding, oi, prem, oracle, mark, vlm in rows:
            by_coin.setdefault(coin, {}).setdefault(ts // 3600, []).append((ts, funding, oi, oracle, mark, vlm))
        for coin, buckets in by_coin.items():
            hrs = sorted(buckets)
            recs = []
            for h in hrs:
                xs = sorted(buckets[h])
                recs.append(dict(coin=coin, ts=h * 3600, close=xs[-1][4], oi=xs[-1][2],
                                 funding=xs[-1][1], basis=(xs[-1][4] - xs[-1][3]) / xs[-1][3]))
            for i in range(len(recs)):
                r = recs[i]; r["ret_1h"] = recs[i]["close"] / recs[i-1]["close"] - 1 if i >= 1 else None
                r["ret_4h"] = recs[i]["close"] / recs[i-4]["close"] - 1 if i >= 4 else None
                r["ret_24h"] = recs[i]["close"] / recs[i-24]["close"] - 1 if i >= 24 else None
                r["oi_chg_1h"] = recs[i]["oi"] / recs[i-1]["oi"] - 1 if i >= 1 else None
                r["oi_chg_4h"] = recs[i]["oi"] / recs[i-4]["oi"] - 1 if i >= 4 else None
                r["oi_chg_24h"] = recs[i]["oi"] / recs[i-24]["oi"] - 1 if i >= 24 else None
            hv = {}
            for coin2, hr, s in q(db, "select coin, ts/60, sum(buy-sell) from cvd group by coin,2"):
                hv[(coin2, hr)] = s
            for r in recs:
                r["cvd_1h"] = hv.get((r["coin"], r["ts"] // 60))
            for k in ["ret_1h","ret_4h","ret_24h","oi_chg_1h","oi_chg_4h","oi_chg_24h","basis","cvd_1h","funding"]:
                z = rolling_z([x.get(k) for x in recs]); 
                for r, v in zip(recs, z): r[k + "_z"] = v
            z = rolling_pct([x.get("funding") for x in recs])
            for r, v in zip(recs, z): r["funding_pct"] = v
            vt = vwap_table(db)
            for r in recs:
                v = vt.get((r["coin"], (r["ts"] // 3600) * 3600))
                if v: r.update(v)
            panel.extend(recs)
    else:
        for coin, row in q(db, "select distinct coin, interval from candles where interval='1h'"):
            recs = []
            for (ts, o, h, l, c, v) in q(db, "select ts,o,h,l,c,v from candles where coin=? and interval='1h' order by ts", (coin,)):
                recs.append(dict(coin=coin, ts=ts // 1000, close=c, volume=v))
            for i in range(len(recs)):
                r = recs[i]
                r["ret_1h"] = recs[i]["close"] / recs[i-1]["close"] - 1 if i >= 1 else None
                r["ret_4h"] = recs[i]["close"] / recs[i-4]["close"] - 1 if i >= 4 else None
                r["ret_24h"] = recs[i]["close"] / recs[i-24]["close"] - 1 if i >= 24 else None
            for k in ["ret_1h","ret_4h","ret_24h","volume"]:
                z = rolling_z([x.get(k) for x in recs])
                for r, v in zip(recs, z): r[k + "_z"] = v
            vt = vwap_table(db)
            for r in recs:
                v = vt.get((r["coin"], (r["ts"] // 3600) * 3600))
                if v: r.update(v)
            panel.extend(recs)
    # forward returns
    by_coin = {}
    for r in panel: by_coin.setdefault(r["coin"], []).append(r)
    for coin, recs in by_coin.items():
        recs.sort(key=lambda r: r["ts"])
        for i, r in enumerate(recs):
            for h in (24, 48):
                r[f"fwd_{h}"] = (recs[i+h]["close"] / r["close"] - 1) if i + h < len(recs) else None
    return panel

def tstat(xs):
    if len(xs) < 3: return 0.0
    s = statistics.pstdev(xs)
    return statistics.mean(xs) / (s / math.sqrt(len(xs))) if s else 0.0

def test(hyp, panel, db):
    h = hyp["horizon_h"]
    key = f"fwd_{h}"
    need = hyp["requires"]
    have = [r for r in panel if r.get(key) is not None and all(r.get(k) is not None for k in need)]
    if not have:
        return dict(verdict="INSUFFICIENT", n=0, reason=f"missing {need}")
    picks = [r for r in have if hyp["signal"](r)]
    if len(picks) < 20:
        return dict(verdict="INSUFFICIENT", n=len(picks),
                    reason=f"only {len(picks)} signals (need 20)")
    picks.sort(key=lambda r: r["ts"])
    cut = picks[int(len(picks) * 0.7)]["ts"]
    tr = [r for r in picks if r["ts"] < cut]; te = [r for r in picks if r["ts"] >= cut]
    d = hyp["direction"]
    def m(xs): return statistics.mean(xs) if xs else 0.0
    tr_r = [d * 10000 * r[key] for r in tr]; te_r = [d * 10000 * r[key] for r in te]
    base = [10000 * r[key] for r in have]          # unconditional, same horizon
    out = dict(n=len(picks), n_train=len(tr), n_test=len(te),
               train_bps=m(tr_r), test_bps=m(te_r), base_bps=m(base),
               train_t=tstat(tr_r), test_t=tstat(te_r),
               hit=100 * sum(1 for x in te_r if x > 0) / len(te_r) if te_r else 0.0)
    if len(te_r) < 50:
        out["verdict"] = "KILL (test n<50)"
    elif out["test_bps"] * d > 0 and out["test_t"] > 2.5:
        out["verdict"] = "PASS"
    else:
        out["verdict"] = "KILL"
    return out

def log(db, hyp, res):
    sig = hashlib.sha256(json.dumps({k: v for k, v in hyp.items() if k != "signal"},
                                    sort_keys=True, default=str).encode()).hexdigest()
    prev = q(db, "select params from runs where hyp_id=? order by id desc limit 1", (hyp["id"],))
    if prev and prev[0][0] != sig:
        print(f"!! {hyp['id']} definition changed since last run — treating as a NEW hypothesis, log it under a new id.")
    db.execute("INSERT INTO runs(ts,hyp_id,params,n,metric,verdict) VALUES(?,?,?,?,?,?)",
               (int(time.time()), hyp["id"], sig, res.get("n", 0),
                res.get("test_bps", 0.0), res["verdict"]))
    db.commit()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--run", default=None)
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    db = sqlite3.connect(a.db)
    db.execute("CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, hyp_id TEXT, params TEXT, split_ts INTEGER, n INTEGER, metric REAL, verdict TEXT)")
    if a.list:
        for h in HYPOTHESES:
            print(f"{h['id']:22} {h['horizon_h']:3d}h  dir={h['direction']:+d}  {h['name']}")
        return
    panel = build_panel(db)
    coins = len({r['coin'] for r in panel})
    span = (max(r['ts'] for r in panel) - min(r['ts'] for r in panel)) // 86400 if panel else 0
    print(f"panel: {len(panel)} rows, {coins} coins, {span} days\n")
    todo = [h for h in HYPOTHESES if (a.all or h["id"] == a.run)]
    K = len(todo)
    print(f"{'id':22} {'n':>5} {'train bps':>10} {'t':>5} {'test bps':>9} {'t':>5} {'hit%':>5}  verdict")
    for h in todo:
        r = test(h, panel, db)
        if r.get("n", 0) == 0:
            print(f"{h['id']:22} {'-':>5} {'':>10} {'':>5} {'':>9} {'':>5} {'':>5}  {r['verdict']}: {r.get('reason','')}")
            continue
        print(f"{h['id']:22} {r['n']:5d} {r['train_bps']:+10.1f} {r['train_t']:+5.2f} "
              f"{r['test_bps']:+9.1f} {r['test_t']:+5.2f} {r['hit']:5.1f}  {r['verdict']}")
        log(db, h, r)
    print(f"\n{K} hypotheses tested. Bonferroni threshold for |t| at 5% family-wise ≈ "
          f"{2.5 if K<=6 else 3.0:.1f}. Anything below that is noise, not an edge.")

if __name__ == "__main__":
    main()
