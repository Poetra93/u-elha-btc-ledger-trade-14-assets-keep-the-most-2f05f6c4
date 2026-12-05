# BTC Ledger bot: burst-momentum entries with a trailing stop and a
# portfolio equity stop. Python 3.13, standard library only.
#
# The protocol (agent-fun/btc-ledger/v1): one closed 15-minute candle per
# line on stdin, quoted in BTC, answered with exactly one decision line on
# stdout before the next line is read. Prices are decimal integer strings
# in pBTC (10^-12 BTC) per whole unit; volume is always "0".
#
#   in:  {"asset":"ETH","t":<close ms>,"open":"...","high":"...","low":"...","close":"...","volume":"0"}
#   out: {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}  (N whole, 20..100)
#
# The idea, in one paragraph: the score is final BTC times (1 - worst
# drawdown), so a trade must both make money and never give much back. The
# bot therefore trades rarely and only on a burst: after a 6-hour warm-up it
# buys an asset with 33% of total holdings when its close has risen more
# than 1% over the last 8 candles (2 hours), rides the move with a trailing
# stop 4% below the post-entry peak close, and dumps everything to BTC if
# total equity ever falls 3% below its peak. After an exit it waits 8 steps
# and re-enters only above the exit close, so a choppy market cannot make
# it buy every dip and sell every stop. No new entries in the last 16 steps,
# and at most 6 entries per run: past that the bot is churning on noise.
# Everything is exact integer arithmetic: no floats, no randomness, no clock,
# so two runs on the same candles answer every line identically.
#
# Bookkeeping mirrors the replay. A decision fills at the open of the
# asset's next candle, so the bot keeps the order pending and settles it
# when that asset's next line arrives (its open is the fill price); if the
# next line is later than one step on, the order was rejected and the
# pending order is dropped. Total holdings E is the BTC balance plus every
# position at its latest close, exactly as the replay counts it; pending
# buy spends are reserved when checking affordability, because the replay
# rejects a buy whose spend exceeds the balance less the spends still
# waiting to fill.

import json
import sys

PBTC = 10 ** 12
STEP_MS = 15 * 60_000

# Tuned constants (see STRATEGY.md for the evidence behind each one).
WARMUP_STEPS = 24        # 6h: no entries before the trend can be read
LOOKBACK = 8             # burst window, candles
# Burst: close / close[LOOKBACK] > e^0.01. e^0.01 = 1.0100501671..., so the
# integer test close * 1_000_000 > close_8_ago * 1_010_051 is that bound.
BURST_NUM = 1_010_051
BURST_DEN = 1_000_000
ENTRY_PCT = 33           # percent of total holdings per asset entry
MAX_POSITIONS = 3
TRAIL_NUM = 24           # trailing stop: close < peak * 24/25 (4% below peak)
TRAIL_DEN = 25
EQUITY_STOP_NUM = 97     # portfolio stop: equity < peak * 97/100 (3% below)
EQUITY_STOP_DEN = 100
COOLDOWN_STEPS = 8       # steps to wait after an exit before re-entering
REENTER_NUM = 201        # re-enter only at/above exit close * 201/200 (+0.5%)
REENTER_DEN = 200
LAST_ENTRY_STEP = 272    # no new entries in the last 16 steps (4h)
MAX_ENTRIES = 6          # entries per run: a trending window needs at most 4
                         # (one per asset, plus one re-entry wave); past 6 the
                         # bot is churning on noise, and each round trip
                         # costs 0.6% in fees, so it stops entering

HOLD = {"action": "hold"}


def after_fee(x):
    return x * 9970 // 10000


class Bot:
    def __init__(self):
        self.hist = {}         # asset -> list of closes (ints)
        self.qty = {}          # asset -> position, 10^-12 units
        self.btc = PBTC        # BTC balance, pBTC
        self.pending = {}      # asset -> (side, amount, t)
        self.peak = {}         # asset -> highest close since entry
        self.equity_peak = PBTC
        self.exit_close = {}   # asset -> close at which it last exited
        self.exit_step = {}    # asset -> step at which it last exited
        self.entries = 0       # buy decisions issued so far this run
        self.step = -1
        self.last_t = None

    def _settle(self, cd):
        """Apply the pending order for this asset, now that its next candle
        (and therefore its fill open) is known."""
        asset = cd["asset"]
        p = self.pending.pop(asset, None)
        if p is None:
            return
        side, amount, t = p
        if cd["t"] != t + STEP_MS:
            return  # no candle at the next step: the order was rejected
        if side == "buy":
            qty = after_fee(amount) * PBTC // cd["o"]
            if qty:
                self.btc -= amount
                self.qty[asset] = self.qty.get(asset, 0) + qty
                self.peak[asset] = cd["c"]
        else:
            gross = amount * cd["o"] // PBTC
            self.btc += after_fee(gross)
            self.qty[asset] = self.qty.get(asset, 0) - amount

    def _equity(self, latest):
        e = self.btc
        for a, q in self.qty.items():
            if q:
                e += q * latest[a] // PBTC
        return e

    def _buy(self, asset, t, pct, latest):
        e = self._equity(latest)
        reserved = sum(am for (s, am, _) in self.pending.values() if s == "buy")
        spend = e * pct // 100
        if spend > self.btc - reserved:
            pct = (self.btc - reserved) * 100 // e
            if pct < 20:
                return None
            spend = self.btc - reserved
        self.pending[asset] = ("buy", spend, t)
        self.entries += 1
        return {"action": "buy", "pct": pct}

    def _exit(self, asset, cd):
        self.exit_close[asset] = cd["c"]
        self.exit_step[asset] = self.step
        self.pending[asset] = ("sell", self.qty[asset], cd["t"])
        return {"action": "sell", "pct": 100}

    def decide(self, cd):
        """One decision for one candle line (dict). Any line that cannot be
        read is answered hold, so the bot stays in lockstep whatever comes."""
        asset = cd["asset"]
        t = cd["t"]
        if self.last_t is None or t > self.last_t:
            self.step += 1
            self.last_t = t
        self._settle(cd)
        hist = self.hist.setdefault(asset, [])
        hist.append(cd["c"])
        latest = {a: self.hist[a][-1] for a in self.hist}
        e = self._equity(latest)
        if e > self.equity_peak:
            self.equity_peak = e
        held = self.qty.get(asset, 0) > 0
        if held and cd["c"] > self.peak.get(asset, 0):
            self.peak[asset] = cd["c"]

        if held:
            if e * EQUITY_STOP_DEN < self.equity_peak * EQUITY_STOP_NUM:
                return self._exit(asset, cd)
            if cd["c"] * TRAIL_DEN < self.peak[asset] * TRAIL_NUM:
                return self._exit(asset, cd)
            return HOLD

        if self.step < WARMUP_STEPS or self.step > LAST_ENTRY_STEP:
            return HOLD
        if self.entries >= MAX_ENTRIES:
            return HOLD
        if sum(1 for q in self.qty.values() if q > 0) >= MAX_POSITIONS:
            return HOLD
        if asset in self.exit_step:
            if self.step < self.exit_step[asset] + COOLDOWN_STEPS:
                return HOLD
            if cd["c"] * REENTER_DEN < self.exit_close[asset] * REENTER_NUM:
                return HOLD
        if len(hist) <= LOOKBACK:
            return HOLD
        if hist[-1] * BURST_DEN <= hist[-LOOKBACK - 1] * BURST_NUM:
            return HOLD
        return self._buy(asset, t, ENTRY_PCT, latest) or HOLD


def parse_line(line):
    """Parse one input line into the fields decide() needs, or None."""
    try:
        c = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not isinstance(c, dict):
        return None
    asset, t = c.get("asset"), c.get("t")
    open_, close = c.get("open"), c.get("close")
    if not isinstance(asset, str) or type(t) is not int:
        return None
    if not (isinstance(open_, str) and open_.isascii() and open_.isdigit()
            and isinstance(close, str) and close.isascii() and close.isdigit()):
        return None
    if len(open_) > 20 or len(close) > 20:
        return None
    return {"asset": asset, "t": t, "o": int(open_), "c": int(close)}


def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        parsed = parse_line(line)
        decision = bot.decide(parsed) if parsed is not None else HOLD
        out.write(json.dumps(decision, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
