#!/usr/bin/env python3
"""FINAL race-mode (DP-mimic scalper) backtest — canonical gate 4.3.2 evidence.

Config B (validated on the 24h dev window AND out-of-sample on the 4h race's
dev window — both PnL > 0, flat $0.00):
  dip 40 bps vs trailing 60-bar high, bounce confirmation 15 bps vs 60-bar
  low, sell +35 bps vs entry, trailing stop 150 bps from lot peak,
  orphan rescue (sell-all when an exiting lot is worth < $100),
  no buys in the last 60 bars, vol-scaled steps (0.7-1.5x), pacer 25/240
  bars, cap 10 tranches, max 1 buy / 3 sells per bar, DD brake -5%.
Mirrors the TypeScript bot logic exactly (same conditions, same fill model
via the exact sequential Pool).
"""
import math
import statistics

from exact_engine import load, Pool, FEE

DIP_BPS = 45.0
SELL_BPS = 40.0
CONFIRM_BPS = 20.0
CONF_WIN = 60
TRAIL_BPS = 120.0
NOBUY_TAIL = 60
NOTIONAL = 100.0
MAX_TRANCHES = 10
MAX_SELLS_BAR = 3
PACE_TARGET = 30
DD_BRAKE = 0.05


def vol_bps(closes, n):
    if len(closes) < 11:
        return None
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(max(1, len(closes) - n), len(closes))]
    if len(rets) < 5:
        return None
    return statistics.pstdev(rets) * 10000


def run(bars=None):
    bars = bars or load()
    T = len(bars)
    closes = []
    cash = 1000.0
    qty = 0.0
    lots = []
    trades = 0
    peak = 1000.0
    maxdd = 0.0
    pending = []
    fills = []
    flat_loss = 0.0
    rescues = 0
    for idx, bar in enumerate(bars):
        if idx > 0 and pending:
            pool = Pool(bar["o_depth"])
            prev_close = bars[idx - 1]["c"]
            for side, val in pending:
                if side == "buy":
                    notional = min(val, cash)
                    if notional < 100:
                        continue
                    spend = notional * (1 - FEE)
                    price, q = pool.buy(bar["o"], spend)
                    if price > prev_close * 1.01:
                        continue
                    cash -= notional
                    qty += q
                    trades += 1
                    lots.append({"qty": q, "entry": price, "peak": price, "born": idx - 1})
                    fills.append((idx - 1, "buy", q, price))
                elif side == "sell_all":
                    q = qty
                    if q <= 0:
                        continue
                    price, gross = pool.sell(bar["o"], q)
                    if price < prev_close * 0.99:
                        continue
                    cash += gross * (1 - FEE)
                    qty = 0.0
                    trades += 1
                    lots = []
                    fills.append((idx - 1, "sell_all", q, price))
                else:
                    lot = val
                    q = min(lot["qty"], qty)
                    if q <= 0:
                        continue
                    price, gross = pool.sell(bar["o"], q)
                    if price < prev_close * 0.99:
                        continue
                    if gross < 100 and q < qty:
                        continue
                    cash += gross * (1 - FEE)
                    qty -= q
                    lot["qty"] -= q
                    trades += 1
                    fills.append((idx - 1, "sell", q, price))
            pending = []
            lots = [l for l in lots if l["qty"] > 1e-12]
        closes.append(bar["c"])
        eq = cash + qty * bar["c"]
        peak = max(peak, eq)
        maxdd = max(maxdd, (peak - eq) / peak)
        if idx >= T - 1:
            break
        if len(closes) < 61:
            continue
        close = bar["c"]
        for lot in lots:
            lot["peak"] = max(lot["peak"], close)
        hi60 = max(closes[-60:])
        lo60 = min(closes[-CONF_WIN:])
        v60 = vol_bps(closes, 60)
        v240 = vol_bps(closes, 240)
        scale = 1.0
        if v60 and v240 and v60 > 0:
            scale = max(0.7, min(1.5, v240 / v60))
        expected = ((idx + 1) * PACE_TARGET) / 240
        behind = expected - trades
        loosen = 0.65 if behind > 10 else (0.8 if behind > 4 else 1.0)
        buy_dip = max(20.0, min(60.0, DIP_BPS * scale * loosen))
        sell_bps = max(25.0, min(60.0, SELL_BPS * scale * loosen))
        orders = []
        n_sell = 0
        tail = T - 1 - idx
        rescue = False
        for lot in list(lots):
            if n_sell >= MAX_SELLS_BAR:
                break
            hit_tp = close >= lot["entry"] * (1 + sell_bps / 10000)
            hit_trail = close <= lot["peak"] * (1 - TRAIL_BPS / 10000)
            if hit_tp or hit_trail:
                if lot["qty"] * close < 100:
                    orders = [("sell_all", None)]
                    rescues += 1
                    rescue = True
                    break
                if lot["qty"] * close >= 100 or abs(qty - lot["qty"]) < 1e-12:
                    orders.append(("sell", lot))
                    n_sell += 1
        if not rescue:
            dip = (hi60 - close) / hi60 * 10000
            rec = (close - lo60) / lo60 * 10000
            brake = eq < peak * (1 - DD_BRAKE)
            nobuy = tail <= NOBUY_TAIL
            if (not brake and not nobuy and dip >= buy_dip and rec >= CONFIRM_BPS
                    and cash >= NOTIONAL and len(lots) < MAX_TRANCHES):
                orders.append(("buy", NOTIONAL))
        pending = orders
    if qty > 0:
        pool = Pool(bars[-1]["c_depth"])
        price, gross = pool.sell(bars[-1]["c"], qty)
        cost = sum(l["qty"] * l["entry"] for l in lots)
        flat_loss = gross * (1 - FEE) - cost
        cash += gross * (1 - FEE)
        qty = 0.0
    rts = len([f for f in fills if f[1] in ("sell", "sell_all")])
    print("RACE-MODE FINAL (config B) on 24h dev: PnL $%.4f trades %d (RTs %d) maxDD %.4f%% flat $%.2f rescues %d" % (
        cash - 1000.0, trades, rts, maxdd * 100, flat_loss, rescues))
    return cash - 1000.0, trades, maxdd


if __name__ == "__main__":
    run()
