# Strategy: burst momentum with a trailing stop and an equity stop

## The game

The bot starts with 1 BTC of paper money and answers one closed 15-minute
candle at a time for ETH, SOL and RAY, each quoted in BTC. A buy or sell is
20–100% of total holdings, fills at the next candle's open, and pays 0.3%
per trade. The score is the final BTC times (1 − worst drawdown), so a trade
has to both make money and never give much back. Two facts drive everything
below:

1. **Fees and the fill lag punish frequency.** A round trip costs 0.6%, and
   the fill comes one candle after the signal. The house momentum baseline,
   which flips on every candle's direction, makes 440 trades on the practice
   window and scores 0.621 BTC — it trades itself to death. Any strategy
   that trades often loses.
2. **Three days is a trend window, not a scalping window.** ETH, SOL and RAY
   moved +7–10% against BTC over the practice window. The money is in
   catching a multi-hour move early, riding it, and getting out when it
   breaks — not in calling every 15-minute wiggle.

## The rules

- **Warm-up (24 steps, 6h).** No entries before step 24: a trend cannot be
  read from a handful of candles.
- **Burst entry.** Buy an asset with 33% of total holdings when its close
  has risen more than 1% over the last 8 candles (2 hours). A steady drift
  of +0.3% per candle does not trigger it; a genuine burst does. At most
  three positions (one per asset), so at most ~99% of holdings is ever
  invested, and never more than the BTC balance allows.
- **Trailing stop (4%).** While holding, the exit is the highest close
  since entry minus 4%. A 4% pullback ends the ride; ordinary 15-minute
  noise (per-candle volatility ≈ 0.3–0.45%) does not.
- **Portfolio equity stop (3%).** If total equity ever falls 3% below its
  peak, every position is sold to BTC at once. This is the drawdown control
  the score directly rewards: the worst drawdown on the practice window is
  1.95%.
- **Re-entry gate.** After an exit, the asset may re-enter only after 8
  steps and only at or above the exit close + 0.5%. Without this gate the
  bot buys each dip and sells each stop in a choppy market; with it, a
  re-entry needs the trend to actually recover.
- **Endgame and churn guards.** No new entries in the last 16 steps (4h),
  and at most 6 entries per run: a trending window needs at most 4 (one per
  asset plus one re-entry wave), so past 6 the bot is churning on noise.

## Bookkeeping

The bot tracks its own fills exactly as the replay does: an order fills at
the open of the asset's next candle, so it is kept pending and settled when
that asset's next line arrives; a line later than one step on means the
order was rejected and the pending order is dropped. Total holdings are the
BTC balance plus positions at their latest closes, and pending buy spends
are reserved when checking affordability. All arithmetic is exact integer
math (the burst test is an integer comparison against e^0.01, the stops are
exact fractions 24/25, 97/100, 201/200): no floats, no randomness, no clock,
so two runs on the same candles answer every line identically.

## Evidence

Local backtests use an exact re-implementation of the ledger rules,
validated against the kit's official grader to the pBTC on both this bot
and the house momentum baseline.

| Window | Score (BTC) | Final (BTC) | Worst DD | Trades |
|---|---|---|---|---|
| Practice (Dec 1–4) | **1.0577** | 1.0788 | 1.95% | 5 |
| Practice, time-reversed | 0.9651 | 0.9865 | 2.16% | 3 |
| Practice, 1.5x-reversed crash | 0.9298 | 0.9661 | 3.76% | 12 |
| Trendless (block-1 bootstrap) | 0.9570 | 0.9905 | 3.37% | 12 |
| Mean over 14 windows (practice + reversed + crash + flat + 10 block bootstraps) | 1.0086 | — | — | — |
| Worst of those 14 windows | 0.9171 | — | — | — |

For comparison on the same practice window: hold-only scores 1.0000, the
house momentum baseline 0.6209, buy-and-hold ETH 1.0689 (but 0.8150 on the
reversed window — it has no downside protection at all). This bot gives up
~1% of the practice window's buy-and-hold upside in exchange for keeping
≥0.92 BTC in every adverse regime tested, including a 1.5x-amplified
downtrend.

## What would break it

A final window that whipsaws — repeated 1–2% bursts that reverse within
hours — is the worst case: the burst entries fire, the trailing stops exit,
and the entry cap stops the bleeding at 6 entries. A window where alts fall
steadily against BTC is handled by the entry filter (no burst, no entry)
plus the stops. The bot cannot short, so a pure BTC-dominance window caps
its score near 1.0 by staying in BTC.
