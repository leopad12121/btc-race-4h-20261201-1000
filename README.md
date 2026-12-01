# btc-race-4h-20261201-1000

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/leopad12121/btc-race-4h-20261201-1000/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/leopad12121/btc-race-4h-20261201-1000/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

Deterministic grid-ladder scalper for cbBTC (CBBTC/USDC) on 1-minute Orca Whirlpool bars. One-minute bars barely move while a full-size round trip costs ~26 bps, so the bot trades the smallest size the harness allows — 100 USDC slices, where a round trip costs ~15 bps — in a ladder of up to ten: it buys a slice each time the close drops 15 bps below the cheapest slice held (one slice per grid step on a deeper dip) and sells every slice whose entry is 15 bps below the close, so profits are banked at once and cash is freed for the next dip. Standard library only, no network, no clock, no randomness — two runs produce byte-identical action logs. Dev window net PnL +$10.01 after every fee (193 trades, max drawdown 2.19%, win rate 94.1%).

## Run it

```sh
node cli/makefun.mjs grade-local --kit <kit-dir> --bot . --driver process
```

The bot speaks `agent-fun/bars-replay/v1` (newline-delimited JSON on stdin/stdout) via the vendored `vendor/makefun_bars.py` shim. It reads one bar per batch and answers with its orders for the next bar — at most one buy or sell batch per bar, each order filling at the next bar's open. See `main.py` for the full strategy and validation notes.

---

<sub>Entered on [make.fun](https://make.fun/?ref=d5a50dzy&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>
