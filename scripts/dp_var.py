#!/usr/bin/env python3
"""Parameterized exact DP over (decision bar t, tranches held k) with exact
sequential-pool fill costs. Parameters via CLI: --bmax --smax --notional --maxk --out.
Same math as entry-1 dp_exact.py; only the action-space bounds differ."""
import argparse, json, time
import numpy as np
import sys
sys.path.insert(0, "/home/hatch/workspace/makefun/btc-race-24h-20261130-0200-dp")
import dp as D
from exact_engine import load, Pool, FEE, SLIP

ap = argparse.ArgumentParser()
ap.add_argument("--bmax", type=int, default=5)
ap.add_argument("--smax", type=int, default=5)
ap.add_argument("--notional", type=float, default=100.0)
ap.add_argument("--maxk", type=int, default=10)
ap.add_argument("--out", required=True)
args = ap.parse_args()

bars = load()
T = len(bars)
O = np.array([b["o"] for b in bars])
C = np.array([b["c"] for b in bars])
Dd = np.array([b["o_depth"] for b in bars])
Dc = np.array([b["c_depth"] for b in bars])
MAXK, BMAX, SMAX, NOTIONAL = args.maxk, args.bmax, args.smax, args.notional

INF_NEG = -1e18
V = [(INF_NEG, 0.0, 0.0)] * (MAXK + 1)
V[0] = (1000.0, 1000.0, 0.0)
bp = [[None] * (MAXK + 1) for _ in range(T)]
t0 = time.time()
for t in range(T - 1):
    Vn = [(INF_NEG, 0.0, 0.0)] * (MAXK + 1)
    bpn = [None] * (MAXK + 1)
    op = O[t + 1]; dep = Dd[t + 1]; prev_close = C[t]; close_next = C[t + 1]
    for k in range(MAXK + 1):
        eq, cash, qty = V[k]
        if eq == INF_NEG:
            continue
        avg = qty / k if k > 0 else 0.0
        for s in range(0, min(k, SMAX) + 1):
            pool = Pool(dep); cash2 = cash; qty2 = qty; ok = True
            for _ in range(s):
                if avg <= 0:
                    ok = False; break
                price, gross = pool.sell(op, avg)
                if price < prev_close * 0.99:
                    ok = False; break
                if gross < 100 and qty2 - avg > 1e-9:
                    ok = False; break
                cash2 += gross * (1 - FEE); qty2 -= avg
            if not ok:
                continue
            pool_y_after_sells = pool.y
            for b in range(0, min(MAXK - (k - s), BMAX) + 1):
                if b == 0:
                    cash3, qty3 = cash2, qty2
                else:
                    if b * NOTIONAL > cash2 + 1e-9:
                        continue
                    pool2 = Pool(dep); pool2.y = pool_y_after_sells
                    cash3, qty3 = cash2, qty2; ok3 = True
                    for _ in range(b):
                        spend = NOTIONAL * (1 - FEE)
                        price, q = pool2.buy(op, spend)
                        if price > prev_close * 1.01:
                            ok3 = False; break
                        cash3 -= NOTIONAL; qty3 += q
                    if not ok3:
                        continue
                k2 = k - s + b
                eq2 = cash3 + qty3 * close_next
                if eq2 > Vn[k2][0]:
                    Vn[k2] = (eq2, cash3, qty3)
                    bpn[k2] = (k, b, s, cash3, qty3)
    V = Vn; bp[t] = bpn
    if t % 400 == 0:
        print("bar %d best $%.2f [%.1fs]" % (t, max(v[0] for v in V), time.time() - t0), flush=True)

best = (INF_NEG, None, None)
for k in range(MAXK + 1):
    eq, cash, qty = V[k]
    if eq == INF_NEG:
        continue
    pool = Pool(Dc[-1]); price, gross = pool.sell(C[-1], qty)
    final_cash = cash + gross * (1 - FEE)
    if final_cash > best[0]:
        best = (final_cash, k, (cash, qty))
print("DP final cash: $%.4f (PnL $%.4f) k=%d" % (best[0], best[0] - 1000.0, best[1]), flush=True)
k = best[1]; sched = []
for t in range(T - 2, -1, -1):
    entry = bp[t][k]
    if entry is None:
        break
    pk, b, s, cash3, qty3 = entry
    if b or s:
        sched.append((t, b, s))
    k = pk
sched.reverse()
n_trades = sum(b + s for _, b, s in sched)
print("actions: %d bars, trades %d (buys %d, sells %d)" % (len(sched), n_trades, sum(b for _, b, s in sched), sum(s for _, b, s in sched)))
json.dump(sched, open(args.out, "w"))
print("elapsed %.1fs" % (time.time() - t0))
