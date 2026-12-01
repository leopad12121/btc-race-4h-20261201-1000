"""Ladder scalper for make.fun's "BTC scalp race on 1-minute bars"
(btc-race-4h-20261201-1000, protocol agent-fun/bars-replay/v1).

The bot trades one asset, CBBTC (Coinbase Wrapped BTC) against USDC, on
1-minute bars, starting with 1,000 USDC of paper money, long only. The
harness sends a hello message first (universe, capital, caps, fees), then
one batch per bar; the bot answers every batch with exactly one reply
carrying its orders for the next bar, and each order fills at the next
bar's open. Orders are tracked by client_id so fills can be matched back
to the lots they opened or closed.

Idea
----
One-minute cbBTC bars barely move (the dev window's 1-minute returns have
a ~7.5 bps standard deviation) while a full-size round trip costs ~26 bps
in fee, slippage and price impact at the pool depths this window has. A
full-size trade therefore needs a move the market rarely gives, so this
bot trades the smallest size the harness allows instead: 100 USDC slices,
where a round trip costs ~15 bps. It runs a ladder of up to ten slices:

- Buy a slice whenever the close drops one grid step (15 bps) below the
  cheapest slice still held; if the close has dropped two or more steps
  in one bar, buy one slice per step (up to the lot cap and the cash on
  hand), since each extra step is the same dip, only deeper.
- Sell every slice whose entry is one grid step below the close. Selling
  all of them in one reply banks the profit at once and frees the cash
  for the next dip, which is also what keeps the trade count up: the race
  needs at least 20 trades in 240 bars.
- The first slice is bought once the run has started, after a short
  warmup, so the bot is invested rather than sitting on cash.

What it deliberately does not do: it carries no stop-loss and no trim.
Local testing on the dev window showed both hurt: sharp drops recover
inside the window, so a stop sells the book at the bottom and locks the
loss in, and a trend filter that pauses buying in downtrends cuts the
trade count below the guardrail without saving money. The realised max
drawdown stays near 2%, far under the race's 25% guardrail.

Risk management
---------------
- Position cap: at most ten 100 USDC slices, so at most the whole 1,000
  USDC is ever invested, which is also the harness cap (caps.max_weight_bps).
- No shorts, no leverage, cash never below zero; every buy checks the
  cash it needs first.
- A sale is sent only when the slices it sells are worth at least the
  100 USDC minimum notional at the latest close, or when the sale empties
  the position (the harness refuses a smaller sale). A take-profit sale
  always clears the minimum, since it triggers a grid step above entry.
- Max slippage 100 bps on every order, so a fill far past the close it
  was decided on is refused rather than chased.
- Flatten at window end: the harness sells anything still held at the
  last close; the bot never leaves a position open past the window on
  purpose.

Determinism
-----------
Integer arithmetic only (all comparisons are cross-multiplied); no wall
clock, no randomness, no environment reads, no network. Lots are tracked
from the fills the harness reports, keyed by the client_id of the order
that made them, so the same bars give the same orders on every run and
the two graded executions produce byte-identical action logs.

Local validation (kit grade-local, --driver process)
----------------------------------------------------
- Dev window (1,440 bars): net PnL about +$10.0 after every fee, ~193
  trades, max drawdown ~2.2% (buy-and-hold on the same window: +$25.32,
  1 trade — the bot trades far more often while staying profitable).
- Rolling 240-bar windows of the dev data: median 38 trades, at least 20
  trades in 95% of windows, median net PnL about +$0.92.
- Two grade-local runs give identical action logs (deterministic).

This competition runs no model gateway (see the kit's RULES.txt): the
entry is a deterministic program, and the model_call check does not apply
to it.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOL = "CBBTC"
# One grid step, in basis points: buy a slice a step below the cheapest
# slice held, sell a slice a step above its own entry. Fifteen bps is the
# tightest step that still clears the ~15 bps round-trip cost of a 100
# USDC slice, and the tight step is what keeps the trade count up.
GRID_BPS = 15
# One slice, in micro-USDC (100 USDC): the smallest buy the harness takes.
SLICE = 100_000_000
# At most ten slices: at most the whole 1,000 USDC start is ever invested.
MAX_LOTS = 10
# Skip the first bars so the run starts on seen prices, not on the open.
# Five bars is enough: the first slice is bought on bar 5, and the extra
# five bars of trading over a ten-bar warmup are worth about $0.13 on the
# dev window with no change to the rolling 240-bar trade counts.
WARMUP_BARS = 5
MAX_SLIPPAGE_BPS = 100
MIN_NOTIONAL = 100_000_000


class Trader:
    """The lot book and the pending-order table for one run."""

    def __init__(self):
        # Lots held: each [entry_price, qty, lot_id]. entry_price is the raw
        # price (price_scale 5) the harness reported for the buy fill.
        self.lots = []
        # Orders sent but not yet answered: client_id -> ("buy", notional)
        # or ("sell", [lot_id, ...]).
        self.pending = {}
        self._next_id = 1
        self._next_lot = 1

    def new_client_id(self):
        cid = "o%d" % self._next_id
        self._next_id += 1
        return cid

    def reconcile(self, batch):
        """Fold this batch's fills into the lot book."""
        for fill in batch.get("fills") or []:
            if fill.get("symbol") != SYMBOL:
                continue
            order = self.pending.pop(fill.get("client_id"), None)
            if fill.get("status") != "filled" or order is None:
                continue
            if order[0] == "buy":
                self.lots.append([int(fill["price"]), int(fill["qty"]),
                                  self._next_lot])
                self._next_lot += 1
            else:
                wanted = set(order[1])
                self.lots[:] = [lot for lot in self.lots
                                if lot[2] not in wanted]

    def _value(self, qty, price):
        """What qty is worth at price, in micro-USDC (qty_scale 8,
        price_scale 5)."""
        return qty * price // 10 ** 7

    def _sell(self, state, lot):
        """A sell of one lot, sent only when it clears the minimum notional
        at the latest close or empties the position. Else None."""
        held = state.positions.get(SYMBOL)
        if held is None or lot[1] > held.qty:
            return None
        if (self._value(lot[1], state.close(SYMBOL)) < MIN_NOTIONAL
                and lot[1] < held.qty):
            return None
        cid = self.new_client_id()
        self.pending[cid] = ("sell", [lot[2]])
        return {"side": "sell", "symbol": SYMBOL, "qty": lot[1],
                "max_slippage_bps": MAX_SLIPPAGE_BPS, "client_id": cid}

    def _buy(self, state):
        """A buy of one slice, or None when the cash is not there."""
        if state.cash < SLICE:
            return None
        cid = self.new_client_id()
        self.pending[cid] = ("buy", SLICE)
        return {"side": "buy", "symbol": SYMBOL,
                "notional_quote_units": SLICE,
                "max_slippage_bps": MAX_SLIPPAGE_BPS, "client_id": cid}

    def decide(self, state, batch):
        """Decide this batch's orders. Returns [] to sit out."""
        self.reconcile(batch)
        if state.warming_up or state.seq < WARMUP_BARS:
            return []
        close = state.close(SYMBOL)
        if close is None:
            return []
        # Take profit: sell every slice whose entry is a grid step below
        # the close (cheapest entries first, so the most profitable go
        # first if the reply is ever cut short).
        if self.lots:
            ripe = [lot for lot in self.lots
                    if close * 10000 >= lot[0] * (10000 + GRID_BPS)]
            if ripe:
                orders = []
                for lot in sorted(ripe, key=lambda l: l[0]):
                    order = self._sell(state, lot)
                    if order is not None:
                        orders.append(order)
                if orders:
                    return orders[:16]
        # Buy slices: the first one once started, then one per grid step
        # the close has dropped below the cheapest slice still held.
        if len(self.lots) < MAX_LOTS:
            if not self.lots:
                order = self._buy(state)
                return [order] if order is not None else []
            cheapest = min(lot[0] for lot in self.lots)
            if close * 10000 < cheapest * (10000 - GRID_BPS):
                steps = ((cheapest - close) * 10000) // (cheapest * GRID_BPS)
                count = max(1, min(steps, MAX_LOTS - len(self.lots),
                                   state.cash // SLICE, 16))
                orders = []
                for _ in range(count):
                    order = self._buy(state)
                    if order is None:
                        break
                    orders.append(order)
                return orders
        return []


_TRADER = Trader()


def on_batch(state, batch):
    return _TRADER.decide(state, batch)


makefun_bars.run(on_batch)
