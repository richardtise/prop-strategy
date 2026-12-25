# HYPE / crypto systematic strategy — research repo

**Status: research. No proven edge.** This repo contains the data collection, backtest,
paper-trade and alert tooling built while testing a 15m VWAP-reclaim strategy. The measured
edge is small (+0.02R to +0.07R per trade, t < 1.5 after costs), so the point of the paper
simulator is to find out whether it survives out-of-sample — not to trade size.

## What's here

| path | what it does |
|---|---|
| `reclaim.py` | strategy core: session VWAP, 4H/1H EMA50 regime, VWAP-reclaim signal, stop/target |
| `lab/paper.py` | paper-fill simulator: 15m signals, 5 bps slippage, 4.5 bps/side fees, stop fills worse, target at level |
| `lab/recorder.py` | records 1m candles, OI/funding/basis, top-of-book, and 1m CVD from every trade (`--testnet` supported) |
| `lab/harness.py` + `lab/hypotheses.py` | pre-registered hypothesis tests with train/test split + Bonferroni note |
| `lab/seed_history.py` | seeds 1h/1d HYPE history into the DB |
| `tools/cvd_divergence.py` | spot-vs-perp CVD divergence alerts (Telegram/ntfy) |
| `regime_account.py` | 4H-regime backtest + $10K Breakout-style account simulation |
| `research/` | TD Sequential, TD-line and cross-sectional momentum tests |

## Quick start

```bash
# 1) paper-trade the 15m strategy against live data (no keys, no money)
python3 lab/paper.py            # loops on 15m boundaries
python3 lab/paper.py --report   # score closed trades

# 2) collect market microstructure for the forward tests
python3 lab/recorder.py --coins 10
python3 lab/harness.py --all

# 3) spot vs perp CVD divergence alerts
export TG_BOT_TOKEN=...  TG_CHAT_ID=...   # or NTFY_TOPIC=...
python3 tools/cvd_divergence.py --test-alert
python3 tools/cvd_divergence.py
```

Python 3.9+, standard library only, outbound HTTPS/WSS (Hyperliquid, Bybit, GitHub).
No API keys are needed for market data.

## What we learned (so far)

- Fib pullbacks, TD Lines, TD Sequential, breakout-retest and VWAP reclaim were all tested
  across 10–23 liquid pairs. **None** had a robust edge after costs; every in-sample positive
  decayed out-of-sample or was a single-asset artifact.
- The journal evidence was more useful than the backtests: out of 14 trades, the 10 clean ones
  were +$207 (PF 2.12) and the 4 rule-breaks were −$237. The leak was process, not signal.
- The one candidate still alive: **15m VWAP reclaim gated by 4H trend**, at roughly +0.05R.
  It is being forward-tested by `lab/paper.py`.

## Deploy

```bash
nohup python3 lab/paper.py  > paper.log 2>&1 &
nohup python3 lab/recorder.py --coins 10 > recorder.log 2>&1 &
```
A systemd unit or a small VPS is enough; the data volume is tiny (1m CVD is aggregated).

## Disclaimer

Research code, not financial advice. Backtests are not evidence of future returns.
