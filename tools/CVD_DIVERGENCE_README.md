# Spot-vs-perp CVD divergence scanner

Watches **Bybit spot vs Bybit perp** aggressive order flow for the Breakout Prop pair list and
alerts your phone when the two CVDs move in opposite directions.

## How it works

- Subscribes to every `publicTrade.<SYMBOL>` stream for spot and linear perps.
- Every trade: `delta = ± qty × price` (buy aggressor = +, sell aggressor = −), bucketed per minute.
- Every 15s: sums the last **15 minutes** of each venue and checks:
  - signs differ (one net buy, one net sell),
  - each side is above a **volume-scaled** threshold (`max($50k, 0.05% of smaller 24h turnover)`),
  - divergence score `(|spot − perp|) / (|spot| + |perp|) ≥ 0.55`,
  - 30-minute cooldown per symbol,
  - 15-minute warm-up after start (so it never fires on partial data).
- Push via **Telegram** or **ntfy**.

Coverage: 37 of 39 Breakout crypto pairs. Missing: **TAO, ZEC** (Bybit has no spot market for
them). PEPE/SHIB/PUMP are mapped automatically (Bybit lists their perps as 1000× contracts).

## Setup — Telegram

1. Message **@BotFather** → `/newbot` → copy the token.
2. Message your new bot once, then open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` and read `chat.id` (or ask @userinfobot).
3. Export both and test:

```bash
export TG_BOT_TOKEN="123456:ABC..."
export TG_CHAT_ID="123456789"
python3 cvd_divergence.py --test-alert
```

## Setup — ntfy (no bot, no account)

1. Install the **ntfy** app, subscribe to a topic you invent (e.g. `cvd-7f3k9x`).
2. `export NTFY_TOPIC="cvd-7f3k9x"` and run `--test-alert`.

## Run

```bash
cd ~/Downloads/hype_strategy
nohup python3 cvd_divergence.py > cvd.log 2>&1 &
tail -f cvd.log
```

Dry run (prints alerts, sends nothing): `python3 cvd_divergence.py --dry-run`

## Tuning

Edit the constants at the top:

| constant | meaning |
|---|---|
| `WINDOW_MIN = 15` | lookback for the divergence |
| `SCORE_THRESH = 0.55` | 0.55 = moderate; 0.75 = only clean divergences |
| `COOLDOWN_MIN = 30` | per-symbol alert spacing |
| `MIN_SIDE_USD` | absolute floor when 24h turnover isn't available |

Alert format:

```
⚡ HYPE spot-vs-perp CVD divergence (15m): spot +0.42M vs perp -0.31M | spot BUY / perp SELL | score +0.59
```

## Caveats

- This is **Bybit only**. Coinglass aggregates spot and futures across many venues; a single-venue
  divergence is noisier. Treat it as "worth a look", not a trade signal.
- "Spot buy / perp sell" is descriptive — it can mean spot accumulation (often bullish) or perp
  shorting into a rally (often bearish). The scanner tells you the flows diverged; the context
  (regime, OI, price level) decides the direction.
- Binance's futures WebSocket was unreachable from the build environment, which is why Bybit is
  used for both legs. If you want Binance spot + HL perp later, only the `feed()` calls change.
