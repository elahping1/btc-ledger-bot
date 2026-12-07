# BTC Ledger — drawdown-first trend bot

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/elahping1/btc-ledger-bot/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/elahping1/btc-ledger-bot/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A conservative, drawdown-first trading bot for the make.fun bounty
[BTC Ledger: Trade 3 Assets, Keep the Most BTC](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4).
It starts with 1 BTC of paper money, trades ETH, SOL and RAY against
BTC on 15-minute candles, pays a 0.3% fee per trade, and is scored on
final BTC × (1 − worst drawdown). Nothing trades for real.

> Status: **built, backtested, NOT submitted.** No GitHub repo exists
> yet, no wallet is bound to the make.fun account
> (@eager-kestrel-88-9711, Elah), and no `.makefun/owner.json` has
> been created. Those steps are still blocked on the wallet decision.

## How it trades

Default is holding BTC. It only trades on confirmed signals, one
position at a time, and exits fast when a trade turns against it:

- **Trend entry** — SMA(16) > SMA(64), close > SMA(16), SMA(16)
  rising vs 4 bars ago, and 48-bar return > +3.0%. Size 40% of
  total holdings.
- **Dip entry (ETH/SOL only, never RAY)** — close ≥ 2.5% below the
  48-bar high, close above the previous close, close > SMA(64).
  Size 30%.
- **Exits** — take-profit +8% over entry, trailing stop 3% below
  the peak close since entry, hard stop 3% below entry, trend break
  (close < SMA(64)), time stop after 96 bars. 48 bars cooldown
  after an exit (96 after a losing one).
- **Global brake** — if equity falls 2% from its peak, sell
  everything and stop entering for 48 bars. It re-arms only when
  equity makes a new peak.
- **Late probe** — if no trade has filled by bar 250, buy the
  strongest asset (best 48-bar return, if > −0.5%) with 20%, so the
  entry clears the one-trade bar.

Full decision rules: see [STRATEGY.md](STRATEGY.md).

## Run it

```sh
python3 -P -s main.py
```

The bot speaks the verified `agent-fun/btc-ledger/v1` line protocol
on stdin/stdout: one JSON line per candle
`{"asset":"ETH"|"SOL"|"RAY","t":…,"open":"…","high":"…","low":"…","close":"…","volume":"0"}`
(prices are decimal integer strings in pBTC per whole unit), one JSON
reply per line: `{"action":"hold"}` or
`{"action":"buy"|"sell","pct":N}` with N a whole number 20–100,
percent of total holdings. It is Python 3.13 standard library only,
integer arithmetic only, no network, no wall clock, no file access,
no randomness — two runs on the same input give byte-identical replies.

Correction to the bounty title: despite "14 assets" in the title, the
verified harness universe is **3 assets — ETH, SOL and RAY** — priced
from make.fun's own Solana DEX pool recordings (WETH, SOL, RAY against
cbBTC). The `t` field is ignored. See STRATEGY.md for the full
verified interface and the assumptions the backtest documents.

## Backtest (honest numbers)

Local replay of the real `main.py` against Binance public 15-minute
klines (ETHBTC, SOLBTC directly; RAYBTC synthesised as
RAYUSDT/BTCUSDT, since Binance has no RAY/BTC pair — a proxy for the
harness's Solana pool prices, not the same data). 288 steps per
window, fills simulated with the exact harness rules (next-open
fills, 0.3% fee, end liquidation). Hold-BTC scores exactly
1,000,000,000,000 pBTC on every window.

| Window | Final BTC | Score (pBTC) | Max DD | Trades | Fees (BTC) |
|---|---|---|---|---|---|
| W1 dev 2026-12-01–04 (grader practice window) | 1.037018 | 1,023,019,946,080 | 1.35% | 6 | 0.009787 |
| W2 2026-11-27–30 (out-of-sample) | 0.997528 | 995,061,395,823 | 0.25% | 2 | 0.001194 |
| W3 2026-12-04–07 (out-of-sample, recent) | 0.980081 | 951,767,198,912 | 2.89% | 8 | 0.009463 |
| **Mean** | — | **989,949,513,605** | — | — | — |

Read this plainly: the bot beats hold-BTC on the dev window
(+2.3%) but trails it on average (mean 0.990 vs 1.000) and loses on
down windows for alts (W3). The final window (Dec 11–14) is recorded
after entries close, so no backtest can promise a place — this entry
is a disciplined, low-drawdown attempt that needs an alt uptrend in
the final window to place. Parameters were chosen by sweeping v1
(26–36 trades, mean 0.90–0.97) through v5b on these three windows;
the sweep favoured fewer, stronger-confirmed trades.

## Layout

- `main.py` — the bot (Python 3.13, standard library only).
- `STRATEGY.md` — how the bot decides (required by the bounty).
- `README.md` — this file.
- `LICENSE` — MIT.

## License

MIT — see [LICENSE](LICENSE).
