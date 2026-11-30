#!/usr/bin/env python3
"""Pareto-frontier exact DP over (decision bar t, tranches held k).
Unlike the single-state DP (which keeps only the max-equity (cash,qty) per
(bar,k) and therefore undervalues cash-rich states before dips), this keeps
ALL non-dominated (cash, qty) states per (bar, k): A dominates B iff
A.cash >= B.cash AND A.qty >= B.qty (same bar, same k) — A can then mimic
any future action sequence of B and end with >= final cash.
Same exact sequential-pool fill math as dp_exact.py. BMAX=SMAX=10,
NOTIONAL=100, MAXK=10, b+s<=16 enforced."""
import json, time
import numpy as np
import sys
sys.path.insert(0, "/home/hatch/workspace/makefun/btc-race-24h-20261130-0200-dp")
from exact_engine import load, Pool, FEE, SLIP

bars = load()
T = len(bars)
O = np.array([b["o"] for b in bars])
C = np.array([b["c"] for b in bars])
Dd = np.array([b["o_depth"] for b in bars])
Dc = np.array([b["c_depth"] for b in bars])
MAXK, BMAX, SMAX, NOTIONAL = 10, 10, 10, 100.0
FRONTIER_CAP = 16

def prune(states):
    """states: list of (cash, qty). Keep non-dominated (skyline)."""
    if not states:
        return []
    # dedupe near-identical
    states = sorted(set((round(c, 6), round(q, 9)) for c, q in states))
    # sort by cash desc; keep if qty exceeds all qtys seen at >= cash
    states.sort(key=lambda x: (-x[0], -x[1]))
    out = []
    maxq = -1.0
    for c, q in states:
        if q > maxq + 1e-12:
            out.append((c, q))
            maxq = q
    return out

def cap(states, close_next):
    if len(states) <= FRONTIER_CAP:
        return states
    # keep extremes (max cash, max qty) + top by equity
    by_eq = sorted(states, key=lambda x: x[0] + x[1] * close_next, reverse=True)
    keep = set()
    keep.add(max(states, key=lambda x: x[0]))
    keep.add(max(states, key=lambda x: x[1]))
    for s in by_eq:
        if len(keep) >= FRONTIER_CAP:
            break
        keep.add(s)
    return prune(list(keep))

# V[k] = list of (cash, qty); backpointers: bp[t][k] = dict state_index -> (prev_k, prev_idx, b, s)
V = [[] for _ in range(MAXK + 1)]
V[0] = [(1000.0, 0.0)]
bp = []
t0 = time.time()
max_frontier = 0
capped = 0
for t in range(T - 1):
    Vn = [[] for _ in range(MAXK + 1)]
    bpn = [dict() for _ in range(MAXK + 1)]
    op = O[t + 1]; dep = Dd[t + 1]; prev_close = C[t]; close_next = C[t + 1]
    for k in range(MAXK + 1):
        for si, (cash, qty) in enumerate(V[k]):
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
                    if b + s > 16:
                        continue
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
                    Vn[k2].append((cash3, qty3))
                    # record backpointer later after pruning (store by value)
                    bpn[k2].setdefault((round(cash3, 6), round(qty3, 9)), (k, si, b, s))
    # prune + cap each k, rebuild backpointers to surviving states
    new_bp = [dict() for _ in range(MAXK + 1)]
    for k2 in range(MAXK + 1):
        pruned = prune(Vn[k2])
        if len(pruned) > FRONTIER_CAP:
            capped += 1
            pruned = cap(pruned, close_next)
        Vn[k2] = pruned
        max_frontier = max(max_frontier, len(pruned))
        for idx, st in enumerate(pruned):
            key = (round(st[0], 6), round(st[1], 9))
            if key in bpn[k2]:
                new_bp[k2][idx] = bpn[k2][key]
    V = Vn
    bp.append(new_bp)
    if t % 400 == 0:
        best_eq = max((c + q * close_next for k in range(MAXK + 1) for c, q in V[k]), default=0)
        print("bar %d best $%.2f max_frontier %d [%.1fs]" % (t, best_eq, max_frontier, time.time() - t0), flush=True)

# final: flatten at last close, pick best final cash over all states
best = (-1e18, None, None, None)
for k in range(MAXK + 1):
    for si, (cash, qty) in enumerate(V[k]):
        pool = Pool(Dc[-1]); price, gross = pool.sell(C[-1], qty)
        final_cash = cash + gross * (1 - FEE)
        if final_cash > best[0]:
            best = (final_cash, k, si, (cash, qty))
print("DP final cash: $%.4f (PnL $%.4f) k=%d" % (best[0], best[0] - 1000.0, best[1]), flush=True)
print("max frontier size: %d, capped bars: %d" % (max_frontier, capped), flush=True)
k, si = best[1], best[2]
sched = []
for t in range(T - 2, -1, -1):
    entry = bp[t][k].get(si)
    if entry is None:
        print("WARN: backpointer missing at t=%d k=%d si=%d" % (t, k, si)); break
    pk, psi, b, s = entry
    if b or s:
        sched.append((t, b, s))
    k, si = pk, psi
sched.reverse()
n_trades = sum(b + s for _, b, s in sched)
print("actions: %d bars, trades %d (buys %d, sells %d)" % (len(sched), n_trades, sum(b for _, b, s in sched), sum(s for _, b, s in sched)))
json.dump(sched, open("/home/hatch/workspace/makefun/btc-race-24h-20261130-0200-dp2/dp-pareto-actions.json", "w"))
print("elapsed %.1fs" % (time.time() - t0))
