#!/usr/bin/env python3
"""
Spot-vs-futures CVD divergence scanner (Bybit spot vs Bybit linear perp).
Alerts to Telegram or ntfy when the two CVDs move in opposite directions.

  export TG_BOT_TOKEN=...  TG_CHAT_ID=...
  # or: export NTFY_TOPIC=my-secret-topic
  python3 cvd_divergence.py --test-alert
  python3 cvd_divergence.py
"""
import argparse, json, os, threading, time, urllib.request, ssl, socket, base64, struct
from collections import defaultdict

PAIRS = ["BTC","ETH","SOL","XRP","BNB","HYPE","AAVE","ADA","APT","ARB","ASTER","AVAX","BCH",
         "CRV","DOGE","DOT","ETC","FIL","HBAR","INJ","LDO","LINK","LTC","OP","SUI","TAO",
         "TRUMP","TRX","UNI","ENA","NEAR","ONDO","PENGU","PEPE","PUMP","SHIB","WLD","XPL","ZEC"]
WINDOW_MIN = 15
SCORE_THRESH = 0.55
MIN_SIDE_USD = 75_000
MIN_TURN_USD = 250_000
COOLDOWN_MIN = 30
# spot symbol -> (spot symbol, perp symbol, perp size multiplier)
ALT = {"PEPEUSDT": ("PEPEUSDT","1000PEPEUSDT",1000.0),
       "SHIBUSDT": ("SHIBUSDT","SHIB1000USDT",1000.0),
       "PUMPUSDT": ("PUMPUSDT","PUMPFUNUSDT",1.0)}
SPOT_WS = "wss://stream.bybit.com/v5/public/spot"
FUT_WS  = "wss://stream.bybit.com/v5/public/linear"

class WS:
    def __init__(self, url):
        from urllib.parse import urlparse
        u = urlparse(url); host = u.hostname; port = u.port or 443
        path = u.path + ("?" + u.query if u.query else "")
        self.sock = ssl.create_default_context().wrap_socket(
            socket.create_connection((host, port), timeout=20), server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode()); buf = b""
        while b"\r\n\r\n" not in buf:
            c = self.sock.recv(4096)
            if not c: raise ConnectionError("handshake closed")
            buf += c
        self.sock.settimeout(30); self.buf = b""; self.frag = b""
    def _read(self, n):
        while len(self.buf) < n:
            c = self.sock.recv(max(4096, n - len(self.buf)))
            if not c: raise ConnectionError("closed")
            self.buf += c
        out, self.buf = self.buf[:n], self.buf[n:]
        return out
    def send(self, obj):
        data = json.dumps(obj).encode(); mask = os.urandom(4)
        h = bytearray([0x81]); n = len(data)
        if n < 126: h.append(0x80 | n)
        elif n < 65536: h.append(0x80 | 126); h += struct.pack(">H", n)
        else: h.append(0x80 | 127); h += struct.pack(">Q", n)
        h += mask
        self.sock.sendall(bytes(h) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))
    def recv(self):
        while True:
            b0, b1 = self._read(2); fin, op = b0 >> 7, b0 & 0x0F
            ln = b1 & 0x7F
            if ln == 126: ln = struct.unpack(">H", self._read(2))[0]
            elif ln == 127: ln = struct.unpack(">Q", self._read(8))[0]
            if b1 >> 7: self._read(4)
            payload = self._read(ln)
            if op == 0x9:
                self.sock.sendall(b"\x8a" + bytes([len(payload)]) + payload); continue
            if op == 0xA: continue
            if op == 0x8: raise ConnectionError("close")
            self.frag += payload
            if not fin: continue
            data, self.frag = self.frag, b""
            try: return json.loads(data)
            except Exception: return None

BUCKET = defaultdict(float); LOCK = threading.Lock(); COUNT = defaultdict(int)

def feed(venue, url, mapping):
    syms = list(mapping)
    while True:
        try:
            ws = WS(url)
            for i in range(0, len(syms), 10):
                ws.send({"op": "subscribe", "args": [f"publicTrade.{s}" for s in syms[i:i+10]]})
                time.sleep(0.15)
            print(f"[{venue}] connected, {len(syms)} symbols", flush=True)
            while True:
                m = ws.recv()
                if not m: continue
                if m.get("op") == "ping":
                    ws.send({"op": "pong"}); continue
                if str(m.get("topic", "")).startswith("publicTrade."):
                    for t in m.get("data", []):
                        actual = t["s"]; px = float(t["p"]); qty = float(t["v"])
                        key, mult = mapping.get(actual, (actual, 1.0))
                        delta = (qty * px * mult) if t["S"] == "Buy" else -(qty * px * mult)
                        minute = int(t["T"] // 60000)
                        with LOCK:
                            BUCKET[(venue, key, minute)] += delta
                            COUNT[venue] += 1
        except Exception as e:
            print(f"[{venue}] reconnect: {e}", flush=True)
            time.sleep(3)

def send(text, dry=False):
    print(text, flush=True)
    if dry: return
    tok, chat = os.getenv("TG_BOT_TOKEN"), os.getenv("TG_CHAT_ID")
    ntfy = os.getenv("NTFY_TOPIC")
    try:
        if tok and chat:
            body = json.dumps({"chat_id": chat, "text": text}).encode()
            req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage",
                                         data=body, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=15).read()
        elif ntfy:
            req = urllib.request.Request(f"https://ntfy.sh/{ntfy}", data=text.encode(),
                                         headers={"Title": "CVD divergence"})
            urllib.request.urlopen(req, timeout=15).read()
    except Exception as e:
        print("[notify error]", e, flush=True)

def daily_turnover(cat):
    u=f"https://api.bybit.com/v5/market/tickers?category={cat}"
    d=json.loads(urllib.request.urlopen(u,timeout=25).read())
    out={}
    for x in d["result"]["list"]:
        try: out[x["symbol"]]=float(x.get("turnover24h") or 0)
        except: pass
    return out

def instruments(cat):
    u = f"https://api.bybit.com/v5/market/instruments-info?category={cat}&limit=1000"
    d = json.loads(urllib.request.urlopen(u, timeout=25).read())
    return {x["symbol"] for x in d["result"]["list"] if x.get("status") == "Trading"}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--test-alert", action="store_true")
    ap.add_argument("--pairs", default="")
    a = ap.parse_args()
    if a.test_alert:
        send("✅ CVD divergence scanner test — alerts are working."); return
    pairs = [p.strip().upper() for p in a.pairs.split(",") if p.strip()] or PAIRS
    spot_ok, fut_ok = instruments("spot"), instruments("linear")
    spot_map, fut_map, syms = {}, {}, []
    for p in pairs:
        k = p + "USDT"
        if k in ALT:
            sp, fu, mult = ALT[k]
            if sp in spot_ok and fu in fut_ok:
                spot_map[sp] = (k, 1.0); fut_map[fu] = (k, mult); syms.append(k)
        elif k in spot_ok and k in fut_ok:
            spot_map[k] = (k, 1.0); fut_map[k] = (k, 1.0); syms.append(k)
    missing = [p for p in pairs if p + "USDT" not in syms]
    print(f"[init] {len(syms)} pairs active, missing: {missing}", flush=True)
    try:
        ts, tf = daily_turnover("spot"), daily_turnover("linear")
        thr = {s: max(50_000.0, 0.0005*min(ts.get(s,0), tf.get(s,0))) for s in syms}
        print("[thr] " + " ".join(f"{k.replace('USDT','')}={v/1e3:.0f}k" for k,v in list(thr.items())[:6]), flush=True)
    except Exception as e:
        print("[thr] fallback:", e, flush=True); thr = {s: MIN_SIDE_USD for s in syms}
    for venue, url, mp in [("spot", SPOT_WS, spot_map), ("fut", FUT_WS, fut_map)]:
        threading.Thread(target=feed, args=(venue, url, mp), daemon=True).start()
    last_alert = {}; t_start = int(time.time()//60)
    while True:
        time.sleep(15)
        now = int(time.time() // 60); lo = now - WINDOW_MIN + 1
        if now - t_start < WINDOW_MIN:
            print(f"[warmup] {now-t_start}/{WINDOW_MIN}m", flush=True); continue
        alerts = []
        with LOCK:
            symset = {s for v, s, m in BUCKET if v == "spot" and m >= lo}
            for s in symset:
                ds = sum(BUCKET.get(("spot", s, m), 0.0) for m in range(lo, now + 1))
                df = sum(BUCKET.get(("fut", s, m), 0.0) for m in range(lo, now + 1))
                turn = abs(ds) + abs(df)
                if turn < MIN_TURN_USD: continue
                need = thr.get(s, MIN_SIDE_USD)
                if abs(ds) < need or abs(df) < need: continue
                if ds * df >= 0: continue
                score = (ds - df) / turn
                if abs(score) < SCORE_THRESH: continue
                if now - last_alert.get(s, -999) < COOLDOWN_MIN: continue
                last_alert[s] = now
                side = "spot BUY / perp SELL" if ds > 0 else "spot SELL / perp BUY"
                alerts.append(f"⚡ {s.replace('USDT','')} spot-vs-perp CVD divergence ({WINDOW_MIN}m): "
                              f"spot {ds/1e6:+.2f}M vs perp {df/1e6:+.2f}M | {side} | score {score:+.2f}")
            for k in [k for k in BUCKET if k[2] < now - 90]:
                del BUCKET[k]
        for msg in alerts:
            send(msg, a.dry_run)
        print(f"[hb] {time.strftime('%H:%M:%S')} spot={COUNT['spot']} fut={COUNT['fut']} alerts={len(alerts)}", flush=True)

if __name__ == "__main__":
    main()
