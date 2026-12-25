#!/usr/bin/env python3
"""
Hyperliquid microstructure recorder — stdlib only.
Writes 1m candles, ctx (OI/funding/basis), top-of-book, and every trade (for CVD) to SQLite.

  python3 recorder.py --once                 # single snapshot, then exit
  python3 recorder.py --coins 15 --duration 600
"""
import argparse, base64, json, os, queue, socket, sqlite3, ssl, struct, sys, threading, time, urllib.request
from datetime import datetime, timezone

API = "https://api.hyperliquid.xyz/info"
WS_URL = "wss://api.hyperliquid.xyz/ws"
MAINNET = ("https://api.hyperliquid.xyz/info", "wss://api.hyperliquid.xyz/ws")
TESTNET = ("https://api.hyperliquid-testnet.xyz/info", "wss://api.hyperliquid-testnet.xyz/ws")
def set_network(testnet=False):
    global API, WS_URL
    API, WS_URL = TESTNET if testnet else MAINNET
    print(f"[net] {'TESTNET' if testnet else 'MAINNET'}  {API}", flush=True)
UA = {"Content-Type": "application/json"}

# ---------------------------------------------------------------- REST
def post(payload, tries=4):
    body = json.dumps(payload).encode()
    for a in range(tries):
        try:
            req = urllib.request.Request(API, data=body, headers=UA)
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except Exception as e:
            if a == tries - 1:
                raise
            time.sleep(1.5 * (a + 1))

# ---------------------------------------------------------------- DB
SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS candles(
  coin TEXT, interval TEXT, ts INTEGER, o REAL, h REAL, l REAL, c REAL, v REAL,
  PRIMARY KEY(coin, interval, ts));
CREATE TABLE IF NOT EXISTS ctx(
  ts INTEGER, coin TEXT, funding REAL, oi REAL, premium REAL, oracle REAL,
  mark REAL, mid REAL, day_vlm REAL, day_base_vlm REAL,
  PRIMARY KEY(ts, coin));
CREATE TABLE IF NOT EXISTS book(
  ts INTEGER, coin TEXT, bid REAL, ask REAL, bid_sz REAL, ask_sz REAL,
  bid_depth REAL, ask_depth REAL, PRIMARY KEY(ts, coin));
CREATE TABLE IF NOT EXISTS trades(
  tid INTEGER PRIMARY KEY, ts INTEGER, coin TEXT, px REAL, sz REAL, side TEXT);
CREATE TABLE IF NOT EXISTS cvd(
  ts INTEGER, coin TEXT, buy REAL, sell REAL, pv REAL, n INTEGER, PRIMARY KEY(ts, coin));
CREATE TABLE IF NOT EXISTS funding(
  ts INTEGER, coin TEXT, rate REAL, premium REAL, PRIMARY KEY(ts, coin));
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, hyp_id TEXT, params TEXT,
  split_ts INTEGER, n INTEGER, metric REAL, verdict TEXT);
"""
def db_open(path):
    db = sqlite3.connect(path, timeout=30)
    db.executescript(SCHEMA)
    try: db.execute("ALTER TABLE cvd ADD COLUMN pv REAL DEFAULT 0")
    except Exception: pass
    db.commit()
    return db

# ---------------------------------------------------------------- minimal WS client
class WS:
    def __init__(self, url):
        assert url.startswith("wss://")
        host, path = url[6:].split("/", 1)
        self.sock = ssl.create_default_context().wrap_socket(
            socket.create_connection((host, 443), timeout=20), server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
               f"Sec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk: raise ConnectionError("ws handshake closed")
            buf += chunk
        if b"101" not in buf.split(b"\r\n")[0]:
            raise ConnectionError("ws upgrade failed: " + buf.split(b"\r\n")[0].decode())
        self.sock.settimeout(30)
        self.buf = b""
        self.frag = b""

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self.buf)))
            if not chunk: raise ConnectionError("ws closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, obj):
        data = json.dumps(obj).encode()
        mask = os.urandom(4)
        h = bytearray([0x81])
        n = len(data)
        if n < 126: h.append(0x80 | n)
        elif n < 65536: h.append(0x80 | 126); h += struct.pack(">H", n)
        else: h.append(0x80 | 127); h += struct.pack(">Q", n)
        h += mask
        self.sock.sendall(bytes(h) + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self):
        while True:
            b0, b1 = self._read(2)
            fin, op = b0 >> 7, b0 & 0x0F
            masked, ln = b1 >> 7, b1 & 0x7F
            if ln == 126: ln = struct.unpack(">H", self._read(2))[0]
            elif ln == 127: ln = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if masked else None
            payload = self._read(ln)
            if mask: payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if op == 0x9:                      # ping -> pong
                self.sock.sendall(b"\x8a" + bytes([len(payload)]) + payload)
                continue
            if op == 0xA: continue             # pong
            if op == 0x8: raise ConnectionError("ws close frame")
            self.frag += payload
            if not fin: continue
            data, self.frag = self.frag, b""
            try: return json.loads(data)
            except Exception: return None

def pinger(ws, stop, every=30):
    while not stop.is_set():
        time.sleep(every)
        try: ws.send({"method": "ping"})
        except Exception: return

# ---------------------------------------------------------------- recorder
class Recorder:
    def __init__(self, db, n_coins=15, min_vlm=5e6, interval=60, raw=False):
        self.db = db
        self.raw = raw
        self.n_coins = n_coins
        self.min_vlm = min_vlm
        self.interval = interval
        self.coins = []
        self.q = queue.Queue()
        self.stop = threading.Event()
        self.last = {"ctx": 0, "book": 0, "candles": 0, "funding": 0, "coins": 0}

    def pick_coins(self):
        meta, ctxs = post({"type": "metaAndAssetCtxs"})
        rows = []
        for u, c in zip(meta["universe"], ctxs):
            try: rows.append((u["name"], float(c["dayNtlVlm"])))
            except Exception: pass
        if "testnet" not in API:
            rows = [r for r in rows if r[1] >= self.min_vlm]
        rows.sort(key=lambda r: -r[1])
        self.coins = [r[0] for r in rows[: self.n_coins]]
        self.ctx_cache = {u["name"]: c for u, c in zip(meta["universe"], ctxs)}
        print(f"[coins] {len(self.coins)}: {','.join(self.coins)}", flush=True)

    def snapshot_ctx(self):
        ts = int(time.time())
        meta, ctxs = post({"type": "metaAndAssetCtxs"})
        self.ctx_cache = {u["name"]: c for u, c in zip(meta["universe"], ctxs)}
        rows = []
        for coin in self.coins:
            c = self.ctx_cache.get(coin)
            if not c: continue
            try:
                rows.append((ts, coin, float(c["funding"]), float(c["openInterest"]),
                             float(c["premium"]), float(c["oraclePx"]), float(c["markPx"]),
                             float(c["midPx"]), float(c["dayNtlVlm"]), float(c["dayBaseVlm"])))
            except Exception: pass
        self.db.executemany("INSERT OR REPLACE INTO ctx VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
        self.db.commit()
        return len(rows)

    def snapshot_book(self):
        ts = int(time.time()); rows = []
        for coin in self.coins:
            try:
                b = post({"type": "l2Book", "coin": coin})
                bids, asks = b["levels"][0], b["levels"][1]
                if not bids or not asks: continue
                rows.append((ts, coin, float(bids[0]["px"]), float(asks[0]["px"]),
                             float(bids[0]["sz"]), float(asks[0]["sz"]),
                             sum(float(x["sz"]) for x in bids), sum(float(x["sz"]) for x in asks)))
            except Exception as e:
                print(f"[book] {coin} {e}", flush=True)
        self.db.executemany("INSERT OR REPLACE INTO book VALUES(?,?,?,?,?,?,?,?)", rows)
        self.db.commit()
        return len(rows)

    def snapshot_candles(self):
        now = int(time.time() * 1000); rows = []
        for coin in self.coins:
            try:
                d = post({"type": "candleSnapshot", "req": {"coin": coin, "interval": "1m",
                          "startTime": now - 5 * 60000, "endTime": now}})
                for c in d:
                    rows.append((coin, "1m", int(c["t"]), float(c["o"]), float(c["h"]),
                                 float(c["l"]), float(c["c"]), float(c["v"])))
            except Exception as e:
                print(f"[candles] {coin} {e}", flush=True)
        self.db.executemany("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)", rows)
        self.db.commit()
        return len(rows)

    def snapshot_funding(self):
        now = int(time.time() * 1000); rows = []
        for coin in self.coins:
            try:
                d = post({"type": "fundingHistory", "coin": coin, "startTime": now - 86400000})
                for f in d:
                    rows.append((int(f["time"]), coin, float(f["fundingRate"]), float(f["premium"])))
            except Exception as e:
                print(f"[funding] {coin} {e}", flush=True)
        self.db.executemany("INSERT OR REPLACE INTO funding VALUES(?,?,?,?)", rows)
        self.db.commit()
        return len(rows)

    def ws_loop(self):
        while not self.stop.is_set():
            try:
                ws = WS(WS_URL)
                for coin in self.coins:
                    ws.send({"method": "subscribe", "subscription": {"type": "trades", "coin": coin}})
                threading.Thread(target=pinger, args=(ws, self.stop), daemon=True).start()
                print(f"[ws] subscribed {len(self.coins)} coins", flush=True)
                while not self.stop.is_set():
                    msg = ws.recv()
                    if not msg: continue
                    if msg.get("channel") == "trades":
                        for t in msg["data"]:
                            self.q.put((int(t["tid"]), int(t["time"]), t["coin"],
                                        float(t["px"]), float(t["sz"]), t["side"]))
            except Exception as e:
                print(f"[ws] reconnect after {e}", flush=True)
                time.sleep(3)

    def drain_trades(self):
        rows = []
        while True:
            try: rows.append(self.q.get_nowait())
            except queue.Empty: break
        if not rows: return 0
        if self.raw:
            self.db.executemany("INSERT OR IGNORE INTO trades VALUES(?,?,?,?,?,?)", rows)
        agg = {}
        for tid, ts, coin, px, sz, side in rows:
            k = (ts // 60000, coin)
            b, s_, pv, n = agg.get(k, (0.0, 0.0, 0.0, 0))
            agg[k] = (b + (sz if side == "B" else 0.0), s_ + (sz if side == "A" else 0.0),
                      pv + px * sz, n + 1)
        self.db.executemany(
            "INSERT INTO cvd(ts,coin,buy,sell,pv,n) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(ts,coin) DO UPDATE SET buy=buy+excluded.buy, sell=sell+excluded.sell, "
            "pv=pv+excluded.pv, n=n+excluded.n",
            [(ts, coin, b, s_, pv, n) for (ts, coin), (b, s_, pv, n) in agg.items()])
        self.db.commit()
        return len(rows)

    def run(self, duration=None):
        self.pick_coins()
        threading.Thread(target=self.ws_loop, daemon=True).start()
        t0 = time.time(); counts = {"ctx": 0, "book": 0, "candles": 0, "funding": 0, "trades": 0}
        while not self.stop.is_set():
            now = time.time()
            if now - self.last["coins"] > 6 * 3600: self.pick_coins(); self.last["coins"] = now
            if now - self.last["ctx"] >= self.interval:
                counts["ctx"] += self.snapshot_ctx(); self.last["ctx"] = now
            if now - self.last["book"] >= self.interval:
                counts["book"] += self.snapshot_book(); self.last["book"] = now
            if now - self.last["candles"] >= self.interval:
                counts["candles"] += self.snapshot_candles(); self.last["candles"] = now
            if now - self.last["funding"] >= 300:
                counts["funding"] += self.snapshot_funding(); self.last["funding"] = now
            counts["trades"] += self.drain_trades()
            if duration and now - t0 > duration: break
            time.sleep(1)
            print(f"[t+{int(now-t0)}s] " + " ".join(f"{k}={v}" for k, v in counts.items()), flush=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join(os.path.dirname(__file__), "data.db"))
    ap.add_argument("--coins", type=int, default=15)
    ap.add_argument("--min-vlm", type=float, default=5e6)
    ap.add_argument("--interval", type=int, default=60)
    ap.add_argument("--duration", type=int, default=None)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--raw", action="store_true", help="also store every trade (large)")
    ap.add_argument("--testnet", action="store_true", help="use Hyperliquid testnet endpoints")
    a = ap.parse_args()
    set_network(a.testnet)
    db = db_open(a.db)
    r = Recorder(db, a.coins, a.min_vlm, a.interval, a.raw)
    if a.once:
        r.pick_coins()
        print("ctx", r.snapshot_ctx(), "book", r.snapshot_book(),
              "candles", r.snapshot_candles(), "funding", r.snapshot_funding())
    else:
        try: r.run(a.duration)
        except KeyboardInterrupt: print("\nstopping")

if __name__ == "__main__":
    main()
