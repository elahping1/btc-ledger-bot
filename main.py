#!/usr/bin/env python3
"""BTC Ledger bot — make.fun competition
"BTC Ledger: Trade 3 Assets, Keep the Most BTC"
Harness: agent-fun/btc-ledger/v1 (protocol verified from the official
competition JSON, `rules` field, 2026-12-07).

Protocol (verified, NOT the bars-replay hello/batch protocol):
  * Reads lines from stdin until EOF, answers each line before the next
    is sent, then exits 0. One JSON object per line, one JSON object back.
  * Input line: {"asset":"ETH"|"SOL"|"RAY","t":<ignored>,
                 "open":"...","high":"...","low":"...","close":"...",
                 "volume":"0"} — prices are decimal integer strings in
    pBTC per whole unit. One line per asset per 15-minute step, in the
    order ETH, SOL, RAY. An asset with no candle at a step gets no line.
  * Answer: {"action":"hold"} | {"action":"buy","pct":N} |
    {"action":"sell","pct":N}, N a whole number 20..100, percent of
    TOTAL holdings E (BTC balance + positions at latest close).
    Anything else counts as a hold.
  * Fill: orders fill at the open of the asset's next candle, 0.3% fee.
    A buy spends floor(E*N/100) pBTC; a sell sells
    floor(floor(E*N/100)*10^12 / latest close) units, capped at the
    position. Orders on the last step never fill. At the end every
    position is sold at its latest close with the same fee.
  * Score: final BTC * (1 - worst drawdown), exact integers, floored
    once. An entry with no filled trade ranks below every entry that
    traded and takes no prize, so at least one filled trade is required.

Strategy (drawdown-first, conservative; final v5b — see README for
the sweep that chose these numbers):
  * Default is holding BTC. Only trade on confirmed signals.
  * Trend entry: SMA(16) > SMA(64), close > SMA(16), SMA(16) rising
    vs 4 bars ago, and 48-bar return > +3.0%. Size 40% of holdings.
  * Dip entry (ETH/SOL only, never RAY): close >= 2.5% below the
    48-bar high, close above the previous close (reversal
    confirmation), and close > SMA(64). Size 30%.
    Never buy a falling knife.
  * Exits (whole position): take-profit +8% over entry fill, trailing
    stop 3% below the peak close since entry, hard stop 3% below
    entry fill, trend break (close < SMA(64)), time stop after 96
    bars. After an exit, 48 bars cooldown (96 after a losing exit).
  * Global brake: if simulated equity falls 2% from its peak, sell
    everything and stop entering for 48 bars. It re-arms only when
    equity makes a new peak.
  * Late probe: if no trade has filled by bar 250, buy the strongest
    asset (best 48-bar return, if > -0.5%) with 20%, so the entry
    clears the one-trade bar. Exits still apply.
  * At most 1 concurrent position. At most one pending order per
    asset (fills land before the next line for that asset).

Determinism: integer arithmetic only — no floats in any decision, no
network, no wall clock, no file access, no randomness. The bot keeps
its own ledger (BTC balance, positions, pending orders) using the
exact integer fill math above, so its view of total holdings matches
the harness. Two runs on the same input give byte-identical replies.

Run: python3 -P -s main.py
"""

import json
import sys

SCALE = 10 ** 12  # pBTC per BTC; also 10^-12 units per whole asset unit
START_PBTC = 1_000_000_000_000  # 1.0 BTC
FEE_BPS = 30  # 0.3% per trade; keep 9970/10000 of the traded amount
ASSETS = ("ETH", "SOL", "RAY")

# Strategy constants (all integer; percentages as whole numbers).
# Final (v5b): chosen by sweeping v1 -> v2 -> v3b -> v4/v5 on three
# 72-hour windows (dev 2026-12-01..04, 2026-11-27..30, 2026-12-04..07).
# v1 churned 26-36 trades/window and scored ~0.90-0.97; v5b makes
# 2-8 trades, mean score 0.990, best window 1.023 (W1), worst 0.952
# (W3, a down window for alts). Score is final BTC * (1 - worst
# drawdown), so a 2% drawdown needs final BTC above 1.020 just to tie
# hold-BTC: rare trades, wide-enough stops, and a tight equity brake
# matter more than catching every move. No variant beat hold-BTC on
# average across the three windows — see README for the honest numbers.
SMA_FAST = 16
SMA_SLOW = 64
DIP_WINDOW = 48
TREND_SIZE = 40       # % of total holdings
DIP_SIZE = 30         # % of total holdings
PROBE_SIZE = 20       # % of total holdings
TAKE_PROFIT_PCT = 8   # % above entry fill
TRAILING_PCT = 3      # % below peak close since entry
HARD_STOP_PCT = 3     # % below entry fill
TIME_STOP_BARS = 96
COOLDOWN_BARS = 48
LOSS_COOLDOWN_BARS = 96
BRAKE_DRAWDOWN_PCT = 2  # % equity drawdown from peak -> liquidate
BRAKE_BARS = 48
PROBE_BAR = 250
MAX_POSITIONS = 1


def to_int(value):
    """Parse a price field (decimal integer string or int) to int.

    Purely integer-based: a stray decimal point is truncated by
    string splitting, never by float conversion, so no float ever
    touches a decision.
    """
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if "." in text:
        text = text.split(".")[0] or "0"
    return int(text)


def sma(values, window):
    """Integer simple moving average of the last `window` values."""
    if len(values) < window:
        return None
    return sum(values[-window:]) // window


class LedgerBot:
    def __init__(self):
        self.btc = START_PBTC
        self.closes = {a: [] for a in ASSETS}       # closes per asset
        self.position = {a: 0 for a in ASSETS}      # qty in 10^-12 units
        self.entry_open = {a: None for a in ASSETS}  # fill price (pBTC)
        self.peak_close = {a: 0 for a in ASSETS}    # max close since entry
        self.entry_bar = {a: 0 for a in ASSETS}
        self.cooldown_until = {a: 0 for a in ASSETS}  # bar index
        self.pending = {a: None for a in ASSETS}    # ("buy", spend) | ("sell", qty)
        self.filled_trades = 0
        self.peak_equity = START_PBTC
        self.brake_until_line = -1
        self.brake_armed = True
        self.brake_peak = START_PBTC
        self.lines_seen = 0

    # -- ledger helpers -------------------------------------------------
    def latest_close(self, asset):
        hist = self.closes[asset]
        return hist[-1] if hist else None

    def total_holdings(self):
        """E = BTC balance + positions valued at latest closes (floored)."""
        total = self.btc
        for a in ASSETS:
            qty = self.position[a]
            if qty:
                close = self.latest_close(a)
                if close is not None:
                    total += qty * close // SCALE
        return total

    def reserved_spend(self):
        return sum(order[1] for order in self.pending.values()
                   if order is not None and order[0] == "buy")

    def positions_held(self):
        return sum(1 for a in ASSETS if self.position[a] > 0)

    # -- fill simulation (mirrors the harness exactly) ------------------
    def apply_pending_fill(self, asset, open_price):
        """Apply this asset's pending order at the open of its next candle."""
        order = self.pending[asset]
        if order is None:
            return
        self.pending[asset] = None
        kind, amount = order
        if kind == "buy":
            spend = amount
            qty = (spend * (10000 - FEE_BPS) // 10000) * SCALE // open_price
            if qty > 0:
                self.position[asset] += qty
                self.btc -= spend
                self.filled_trades += 1
                self.entry_open[asset] = open_price
                self.entry_bar[asset] = len(self.closes[asset])
                self.peak_close[asset] = self.latest_close(asset) or 0
        else:  # sell
            qty = min(amount, self.position[asset])
            if qty > 0:
                proceeds = (qty * open_price // SCALE) * (10000 - FEE_BPS) // 10000
                self.position[asset] -= qty
                self.btc += proceeds
                self.filled_trades += 1
                if self.position[asset] == 0:
                    self.entry_open[asset] = None
                    self.peak_close[asset] = 0

    # -- decision -------------------------------------------------------
    def decide(self, asset, close):
        bars = self.closes[asset]
        n = len(bars)
        holding = self.position[asset] > 0

        # Global brake: liquidate while it is active.
        if self.lines_seen < self.brake_until_line:
            if holding:
                return self._sell(asset, 100)
            return {"action": "hold"}

        if holding:
            entry = self.entry_open[asset]
            peak = self.peak_close[asset]
            # Hard stop: 2% below entry fill.
            if close * 100 <= entry * (100 - HARD_STOP_PCT):
                return self._exit(asset, LOSS_COOLDOWN_BARS)
            # Trailing stop: 3% below peak close since entry.
            if close * 100 <= peak * (100 - TRAILING_PCT):
                return self._exit(asset, COOLDOWN_BARS)
            # Take profit: 5% above entry fill.
            if close * 100 >= entry * (100 + TAKE_PROFIT_PCT):
                return self._exit(asset, COOLDOWN_BARS)
            # Trend broken: close below the slow average.
            slow = sma(bars, SMA_SLOW)
            if slow is not None and close < slow:
                return self._exit(asset, COOLDOWN_BARS)
            # Time stop: 48 bars held.
            if n - self.entry_bar[asset] >= TIME_STOP_BARS:
                return self._exit(asset, COOLDOWN_BARS)
            return {"action": "hold"}

        # Not holding: entries.
        if n < self.cooldown_until[asset]:
            return {"action": "hold"}
        if self.positions_held() >= MAX_POSITIONS:
            return {"action": "hold"}
        if n < SMA_SLOW:
            return {"action": "hold"}

        fast = sma(bars, SMA_FAST)
        slow = sma(bars, SMA_SLOW)
        fast_4_ago = sum(bars[-SMA_FAST - 4:-4]) // SMA_FAST
        # Trend entry: fast > slow, close > fast, fast rising, and a
        # strong 48-bar return (> +3.0%). Weak crossovers are noise.
        if (close > fast and fast > slow and fast > fast_4_ago
                and close * 1000 > bars[-DIP_WINDOW - 1] * 1030):
            return self._buy(asset, TREND_SIZE)
        # Dip entry: >= 2.5% below the 48-bar high, reversal confirmed,
        # still above the slow average. Never on RAY: it is the most
        # volatile of the three and dip-buying it lost money twice on
        # the dev window in testing.
        if n >= DIP_WINDOW:
            high48 = max(bars[-DIP_WINDOW:])
            if (close * 1000 <= high48 * 975
                    and close > bars[-2]
                    and close > slow
                    and asset != "RAY"):
                return self._buy(asset, DIP_SIZE)
        # Late probe: guarantee the one-trade bar.
        if self.filled_trades == 0 and n >= PROBE_BAR:
            best = None
            best_ret = None
            for a in ASSETS:
                h = self.closes[a]
                if len(h) >= DIP_WINDOW:
                    ret = h[-1] * 1000 // h[-DIP_WINDOW]  # per-mille of 48 bars ago
                    if best_ret is None or ret > best_ret:
                        best_ret = ret
                        best = a
            if best == asset and best_ret is not None and best_ret >= 995:
                return self._buy(asset, PROBE_SIZE)
        return {"action": "hold"}

    def _buy(self, asset, pct):
        total = self.total_holdings()
        spend = total * pct // 100
        if spend <= 0 or spend > self.btc - self.reserved_spend():
            return {"action": "hold"}
        self.pending[asset] = ("buy", spend)
        return {"action": "buy", "pct": pct}

    def _sell(self, asset, pct):
        total = self.total_holdings()
        close = self.latest_close(asset)
        if close is None:
            return {"action": "hold"}
        qty = total * pct // 100 * SCALE // close
        if qty <= 0:
            return {"action": "hold"}
        qty = min(qty, self.position[asset])
        if qty <= 0:
            return {"action": "hold"}
        self.pending[asset] = ("sell", qty)
        return {"action": "sell", "pct": pct}

    def _exit(self, asset, cooldown):
        """Sell the whole position; set the re-entry cooldown."""
        entry = self.entry_open[asset]
        close = self.latest_close(asset)
        lost = entry is not None and close is not None and close < entry
        result = self._sell(asset, 100)
        if result["action"] == "sell":
            self.cooldown_until[asset] = len(self.closes[asset]) + (
                LOSS_COOLDOWN_BARS if lost else cooldown)
        return result

    # -- main loop ------------------------------------------------------
    def run(self):
        out = sys.stdout
        for line in sys.stdin:
            self.lines_seen += 1
            try:
                obj = json.loads(line)
                asset = obj.get("asset")
                open_price = to_int(obj["open"])
                close = to_int(obj["close"])
            except Exception:
                out.write('{"action":"hold"}\n')
                out.flush()
                continue
            if asset not in ASSETS or open_price <= 0 or close <= 0:
                out.write('{"action":"hold"}\n')
                out.flush()
                continue

            # 1. Pending orders for this asset fill at this candle's open.
            self.apply_pending_fill(asset, open_price)
            # 2. Record this candle's close.
            self.closes[asset].append(close)
            if self.position[asset] > 0 and close > self.peak_close[asset]:
                self.peak_close[asset] = close
            # 3. Equity / drawdown brake (checked on total holdings).
            # Re-arms only when equity makes a new peak after a brake,
            # because drawdown is measured from the peak and never shrinks.
            equity = self.total_holdings()
            if equity > self.peak_equity:
                self.peak_equity = equity
                if not self.brake_armed and equity > self.brake_peak:
                    self.brake_armed = True
            if (self.brake_armed
                    and equity * 100 < self.peak_equity * (100 - BRAKE_DRAWDOWN_PCT)):
                self.brake_armed = False
                self.brake_peak = self.peak_equity
                self.brake_until_line = self.lines_seen + BRAKE_BARS * len(ASSETS)
            # 4. Decide for this asset's line.
            decision = self.decide(asset, close)
            out.write(json.dumps(decision, separators=(",", ":")) + "\n")
            out.flush()


def main():
    LedgerBot().run()


if __name__ == "__main__":
    main()
