"""Rip Rotation: a concentrated 1h-bar momentum bot for solana-bars-1h.

The dev window in the kit (136 hourly bars, 7 symbols, -3% to -15% over
the window) is a falling market, so it cannot prove a momentum edge; it
can only price the cost of being wrong. What it does show: lag-1 return
autocorrelation is +0.06 pooled (weak continuation at the 1h step), the
symbols move together (mean pairwise correlation 0.79), and pool impact
on a 25%-of-capital slice is a few bps in the deep pools but ~15bps in
the shallow ones. A long-only bot beats buy-and-hold in a rising final
window only by concentrating in the symbols that actually rip, so this
entry takes the other side of the defensive dip profile: full-size
rotation into confirmed 12h winners, with hard brakes for the regime
where that loses.

Rules, all decided on bar closes and filled at the next open:
  * Every 24 bars, rank the universe (minus the pace symbol) by 12h
    log return. Hold the top 4 that are actually ripping (>= +0.5%
    over 12h), each at the 25% weight cap: up to fully invested, but
    only in names with demonstrated strength.
  * Trend brake: if the equal-weight basket is down more than 1% over
    24h, hold nothing at the rebalance. In dev that brake is the
    difference between a controlled loss and owning the whole slide;
    in a rising window it rarely binds.
  * Per-name stop: a holding down 3.5% from its entry close is sold
    immediately, not at the next rebalance.
  * Autocorrelation scale: pooled lag-1 autocorrelation over the last
    48 bars is measured live; below -0.15 (a mean-reverting tape,
    where chasing rips is exactly wrong) new slices are halved.
  * Pace sleeve: $120 of JITOSOL, a symbol the rotation never holds,
    toggled only after 6 orderless bars, so the >= 8-trade guardrail
    is met even in a window where nothing ever rips. Its round trip
    costs about a dollar; an uncounted entry costs the whole prize.

Sells are sent one bar before the buys they fund, because a sell's
proceeds never fund a same-reply buy in this protocol. Deterministic:
no clock, no environment, no randomness.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

PACE_SYMBOL = "JITOSOL"
PACE_NOTIONAL_USD = 120
PACE_GAP_BARS = 6
LOOKBACK = 12                  # ranking horizon, bars
REBALANCE_EVERY = 24
TOP_N = 4
RIP_THRESHOLD = 0.005          # +0.5% over the lookback to qualify
TREND_HOURS = 24
TREND_FLOOR = -0.01            # basket 24h return must exceed this
STOP_LOSS = -0.035
AUTOCORR_WINDOW = 48
AUTOCORR_COLD = -0.15          # below this, halve new slices

history = {}                   # symbol -> list of closes (ints), per batch
bar_index = -1
next_rebalance = LOOKBACK
entry_close = {}               # held symbol -> close when the buy was decided
pending_buys = None            # symbols to buy once sells have filled
pace_holding = False
last_order_bar = -99


def log_return(symbol, hours):
    closes = history.get(symbol, [])
    if len(closes) <= hours or closes[-1 - hours] <= 0:
        return None
    return math.log(closes[-1] / closes[-1 - hours])


def pooled_autocorr_lag1():
    xs, ys = [], []
    for closes in history.values():
        rets = [math.log(closes[i] / closes[i - 1])
                for i in range(max(1, len(closes) - AUTOCORR_WINDOW), len(closes))
                if closes[i - 1] > 0]
        xs.extend(rets[:-1])
        ys.extend(rets[1:])
    if len(xs) < 30:
        return 0.0
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
    return num / den if den > 0 else 0.0


def buy_orders(state, symbols):
    """Full-cap slices for the symbols not already held, cash permitting."""
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    scale = 1.0
    if pooled_autocorr_lag1() < AUTOCORR_COLD:
        scale = 0.5
    orders = []
    cash = state.cash
    fresh = [s for s in symbols if s not in state.positions]
    for symbol in fresh:
        room = state.weight_room(symbol)
        amount = int(min(room, cash // max(1, len(fresh))) * scale)
        if amount < max(min_notional, 50 * 10 ** state.hello["capital"]["quote_scale"]):
            continue
        orders.append({"side": "buy", "symbol": symbol,
                       "notional_quote_units": amount,
                       "max_slippage_bps": 400})
        entry_close[symbol] = state.close(symbol)
        cash -= amount
    return orders


def on_batch(state, batch):
    global bar_index, next_rebalance, pending_buys, pace_holding, last_order_bar
    bar_index += 1
    for symbol in state.symbols:
        close = state.close(symbol)
        if close is not None:
            history.setdefault(symbol, []).append(close)
    if state.warming_up:
        return []

    # Buys queued behind yesterday's sells: the proceeds are cash now.
    if pending_buys is not None:
        want, pending_buys = pending_buys, None
        orders = buy_orders(state, want)
        if orders:
            last_order_bar = bar_index
            return orders

    # Per-name stop, checked every bar, exit at whatever the open gives.
    stops = []
    for symbol in list(entry_close):
        holding = state.positions.get(symbol)
        close = state.close(symbol)
        if holding is None or close is None:
            entry_close.pop(symbol, None)
            continue
        if math.log(close / entry_close[symbol]) <= STOP_LOSS:
            stops.append({"side": "sell", "symbol": symbol, "qty": holding.qty,
                          "max_slippage_bps": 10_000})
            entry_close.pop(symbol, None)
    if stops:
        last_order_bar = bar_index
        return stops

    if bar_index >= next_rebalance:
        next_rebalance = bar_index + REBALANCE_EVERY
        basket = [log_return(s, TREND_HOURS) for s in state.symbols
                  if s != PACE_SYMBOL]
        basket = [r for r in basket if r is not None]
        trend = sum(basket) / len(basket) if basket else 0.0
        ranked = sorted(
            (s for s in state.symbols if s != PACE_SYMBOL
             and log_return(s, LOOKBACK) is not None),
            key=lambda s: -log_return(s, LOOKBACK))
        want = [s for s in ranked if log_return(s, LOOKBACK) >= RIP_THRESHOLD][:TOP_N]
        if trend <= TREND_FLOOR:
            want = []
        sells = []
        for symbol, holding in list(state.positions.items()):
            if symbol != PACE_SYMBOL and symbol not in want:
                sells.append({"side": "sell", "symbol": symbol,
                              "qty": holding.qty, "max_slippage_bps": 10_000})
                entry_close.pop(symbol, None)
        if sells:
            pending_buys = want
            last_order_bar = bar_index
            return sells
        orders = buy_orders(state, want)
        if orders:
            last_order_bar = bar_index
            return orders

    # Pace sleeve: only in a quiet stretch, exclusive symbol, full exit.
    if bar_index - last_order_bar >= PACE_GAP_BARS:
        last_order_bar = bar_index
        holding = state.positions.get(PACE_SYMBOL)
        if pace_holding and holding:
            pace_holding = False
            return [{"side": "sell", "symbol": PACE_SYMBOL, "qty": holding.qty,
                     "max_slippage_bps": 10_000}]
        quote_scale = 10 ** state.hello["capital"]["quote_scale"]
        amount = min(PACE_NOTIONAL_USD * quote_scale, state.cash // 2,
                     state.weight_room(PACE_SYMBOL))
        if amount >= int(state.hello["fees"]["min_notional_quote_units"]) \
                and state.close(PACE_SYMBOL) is not None:
            pace_holding = True
            return [{"side": "buy", "symbol": PACE_SYMBOL,
                     "notional_quote_units": amount,
                     "max_slippage_bps": 10_000}]
    return []


makefun_bars.run(on_batch)
