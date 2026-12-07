# Strategy — BTC Ledger bot

## The game

- Start: 1.0 BTC of paper money. Nothing trades for real.
- Each step (15 minutes) sends one line per asset, in the order
  ETH, SOL, RAY. Each line is one JSON object:
  `{"asset":"ETH"|"SOL"|"RAY","t":<ignored>,"open":"…","high":"…",
  "low":"…","close":"…","volume":"0"}`. Prices are decimal integer
  strings in pBTC (10^-12 BTC) per whole unit of the asset.
- Answer each line with exactly one JSON object before the next
  line arrives: `{"action":"hold"}`, `{"action":"buy","pct":N}` or
  `{"action":"sell","pct":N}`, where N is a whole number from 20 to
  100, percent of **total holdings** E (BTC balance + every position
  valued at its latest close, no fee).
- Fills happen at the open of the asset's next candle, with a 0.3%
  fee. A buy spends floor(E × N / 100) pBTC. A sell sells
  floor(floor(E × N / 100) × 10^12 / latest close) units, capped at
  the position held. Orders decided on the last step never fill.
  At the end, every remaining position is sold at its latest close
  with the same fee; that BTC balance is the final BTC, F.
- Score = floor(F × (1 − worst drawdown)) in pBTC, where worst
  drawdown is the largest (peak − equity) / peak over the equity
  curve (starting at 1 BTC, then total holdings at each step's
  closes, then F). An entry with no filled trade ranks below every
  entry that traded and takes no prize.

Verified from the official competition JSON (`harness` and `rules`
fields, fetched 2026-12-07): harness `btc-ledger/v1`, protocol
`agent-fun/btc-ledger/v1`, runtimes node22 / python3.13, universe
ETH / SOL / RAY only (the bounty title says "14 assets", but the
rules state make.fun records only BTC, ETH, SOL and RAY — the other
eleven are not recorded), step 15 minutes, start 1,000,000,000,000
pBTC, fee 30 bps, min trade 20%, max 100%, min 1 trade. Dev window:
candles closing 2026-12-01T00:15Z through 2026-12-04T00:00Z
(288 steps). Final window: candles closing 2026-12-11T12:15Z
through 2026-12-14T12:00Z (288 steps).

## How this bot decides

The bot keeps its own ledger (BTC balance, positions, pending
orders) using the exact integer fill math above, so its view of
total holdings matches the harness. All decisions use integer
arithmetic only — no floats, no network, no clock, no randomness.

1. **Default: hold BTC.** No position is opened without a confirmed
   signal.
2. **Trend entry** (size 40% of total holdings): SMA(16) > SMA(64),
   close > SMA(16), SMA(16) rising vs 4 bars ago, and 48-bar return
   > +3.0%.
3. **Dip entry** (size 30%, ETH/SOL only — never RAY): close ≥ 2.5%
   below the 48-bar high, close above the previous close (reversal
   confirmation), and close > SMA(64). RAY is excluded because it is
   the most volatile of the three and dip-buying it lost money twice
   on the dev window in testing.
4. **Exits** (whole position): take-profit +8% over the entry fill;
   trailing stop 3% below the peak close since entry; hard stop 3%
   below the entry fill; trend break (close < SMA(64)); time stop
   after 96 bars. After an exit, 48 bars cooldown (96 after a
   losing exit).
5. **Global brake**: if simulated equity falls 2% from its peak,
   sell everything and stop entering for 48 bars. It re-arms only
   when equity makes a new peak, because drawdown is measured from
   the peak and never shrinks.
6. **Late probe**: if no trade has filled by bar 250, buy the
   strongest asset (best 48-bar return, if > −0.5%) with 20%, so
   the entry clears the one-trade bar. Normal exits still apply.
7. **At most one concurrent position.** One pending order per asset
   at a time; fills land before the next line for that asset.

## Why this shape

Score = final BTC × (1 − worst drawdown). A 2% drawdown needs
final BTC above 1.020 just to tie hold-BTC, so protecting the
downside matters at least as much as chasing upside — and every
round trip costs 0.6% in fees. That is why the bot trades rarely
(2–8 filled trades per 288-step window in backtests), only on
strong confirmed trends or confirmed dip-bounces, and exits fast
when a trade turns against it. The parameters were chosen by
sweeping variants on three 72-hour windows (see README): the
churny first version (26–36 trades, mean score ~0.90–0.97) was
replaced step by step with fewer, stronger-confirmed trades.

## Backtest assumptions (documented, not hidden)

- Backtest data is Binance public 15-minute klines (ETHBTC, SOLBTC
  directly; RAYBTC synthesised as RAYUSDT / BTCUSDT per candle,
  because Binance has no RAY/BTC spot pair). This is a proxy for the
  harness's Solana DEX pool prices, not the same data — the real
  final window is recorded after entries close and cannot be tested.
- The backtest replays the bot binary itself (`python3 -P -s
  main.py`) and simulates fills with the exact harness rules
  (next-open fills, 0.3% fee, end liquidation, integer pBTC math).
- Results: W1 dev 2026-12-01–04 score 1,023,019,946,080 (final
  1.037018 BTC, max drawdown 1.35%, 6 trades); W2 2026-11-27–30
  score 995,061,395,823 (final 0.997528, drawdown 0.25%, 2 trades);
  W3 2026-12-04–07 score 951,767,198,912 (final 0.980081, drawdown
  2.89%, 8 trades). Mean 989,949,513,605 vs hold-BTC 1,000,000,000,000.
  No variant tested beat hold-BTC on average; the bot needs an alt
  uptrend in the final window to place.
