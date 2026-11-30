#!/usr/bin/env python3
"""Hill-climb a DP schedule with the EXACT FIFO per-tranche simulator.
Tests whether the avg-qty DP search left money on the table: the DP's chosen
schedule is verified exact ($74.26), but a schedule the DP's avg model
mispriced could beat it. Moves: shift a pair's buy/sell bar, remove a pair,
add a promising pair. Feasibility enforced: max 10 open tranches, max 16
orders/bar, cash must cover every buy (else -inf)."""
import json, sys, time
sys.path.insert(0, "/home/hatch/workspace/makefun/btc-race-24h-20261130-0200-dp")
from exact_engine import load, Pool, FEE

bars = load()
T = len(bars)
O = [b["o"] for b in bars]
C = [b["c"] for b in bars]
Dd = [b["o_depth"] for b in bars]
Dc = [b["c_depth"] for b in bars]
MAXK = 10

def evaluate(pairs):
    """pairs: sorted list of (buy_bar, sell_bar). Returns (pnl, trades) or (-inf, 0)."""
    # feasibility: tranche cap + order cap per bar
    from collections import defaultdict
    buys = defaultdict(int); sells = defaultdict(int)
    for b, s in pairs:
        if not (0 <= b < s < T):
            return float("-inf"), 0
        buys[b] += 1; sells[s] += 1
    if any(buys[t] + sells[t] > 16 for t in set(buys) | set(sells)):
        return float("-inf"), 0
    # open-tranche cap over time
    open_n = 0
    events = defaultdict(int)
    for b, s in pairs:
        events[b] += 1; events[s] -= 1
    for t in sorted(events):
        open_n += events[t]
        if open_n > MAXK:
            return float("-inf"), 0
    # exact FIFO simulation
    buy_lots = defaultdict(list)   # decision bar -> list of qtys (filled)
    sell_map = defaultdict(list)   # decision bar -> list of buy bars (FIFO order)
    for b, s in pairs:
        sell_map[s].append(b)
    cash = 1000.0; qty = 0.0; trades = 0; fees = 0.0
    pending = []  # (side, buy_bar_or_None)
    for idx, bar in enumerate(bars):
        if idx > 0 and pending:
            pool = Pool(Dd[idx]); prev_close = C[idx - 1]
            for side, bd in pending:
                if side == "buy":
                    if cash < 100:
                        return float("-inf"), 0
                    spend = 100.0 * (1 - FEE)
                    price, q = pool.buy(O[idx], spend)
                    if price > prev_close * 1.01:
                        return float("-inf"), 0
                    cash -= 100.0; qty += q; fees += 100.0 * FEE; trades += 1
                    buy_lots[bd].append(q)
                else:
                    if not buy_lots[bd]:
                        return float("-inf"), 0
                    q = min(buy_lots[bd].pop(0), qty)
                    if q <= 0:
                        return float("-inf"), 0
                    price, gross = pool.sell(O[idx], q)
                    if price < prev_close * 0.99:
                        return float("-inf"), 0
                    if gross < 100 and q < qty - 1e-12:
                        return float("-inf"), 0
                    cash += gross * (1 - FEE); qty -= q; fees += gross * FEE; trades += 1
            pending = []
        for bd in sell_map.get(idx, []):
            pending.append(("sell", bd))
        for _ in range(buys.get(idx, 0)):
            pending.append(("buy", idx))
    if qty > 0:
        pool = Pool(Dc[-1]); price, gross = pool.sell(C[-1], qty)
        cash += gross * (1 - FEE)
    return cash - 1000.0, trades

def main():
    acts = json.load(open(sys.argv[1]))
    pairs = []
    open_q = []
    for t, b, s in acts:
        for _ in range(b):
            open_q.append(t)
        for _ in range(s):
            if open_q:
                pairs.append((open_q.pop(0), t))
    pairs.sort()
    best_pnl, best_tr = evaluate(pairs)
    print("start: PnL $%.4f trades %d pairs %d" % (best_pnl, best_tr, len(pairs)), flush=True)
    t0 = time.time()
    improved = True
    rnd = 0
    while improved and rnd < 12:
        improved = False; rnd += 1
        best_move = None; best_move_pnl = best_pnl
        # (a) shift sells and buys of existing pairs
        for i, (b, s) in enumerate(pairs):
            for db in (0,):
                for ds in (-10, -5, -3, -2, -1, 1, 2, 3, 5, 10):
                    ns = s + ds
                    if ns <= b or ns >= T:
                        continue
                    cand = pairs[:i] + [(b, ns)] + pairs[i+1:]
                    cand.sort()
                    p, _ = evaluate(cand)
                    if p > best_move_pnl + 0.005:
                        best_move_pnl = p; best_move = ("shift-sell", i, ns)
            for db in (-10, -5, -3, -2, -1, 1, 2, 3, 5, 10):
                nb = b + db
                if nb < 0 or nb >= s:
                    continue
                cand = pairs[:i] + [(nb, s)] + pairs[i+1:]
                cand.sort()
                p, _ = evaluate(cand)
                if p > best_move_pnl + 0.005:
                    best_move_pnl = p; best_move = ("shift-buy", i, nb)
        # (b) remove a pair
        for i in range(len(pairs)):
            cand = pairs[:i] + pairs[i+1:]
            p, _ = evaluate(cand)
            if p > best_move_pnl + 0.005:
                best_move_pnl = p; best_move = ("remove", i, None)
        # (c) add a pair: for each buy bar, best sell bar by raw move
        open_at = {}
        # compute open-tranche count per bar from current pairs
        from collections import defaultdict
        delta = defaultdict(int)
        for b, s in pairs:
            delta[b] += 1; delta[s] -= 1
        occ = [0]*T; run = 0
        for t in range(T):
            run += delta.get(t, 0); occ[t] = run
        for b in range(0, T - 1):
            if occ[b] >= MAXK:
                continue
            # best sell within 200 bars by open-price ratio
            best_s, best_r = None, 0.0
            for s in range(b + 1, min(T, b + 201)):
                r = O[s+1] / O[b+1] - 1 if s + 1 < T else 0
                if r > best_r:
                    best_r = r; best_s = s
            if best_s is None or best_r < 0.0025:
                continue
            cand = sorted(pairs + [(b, best_s)])
            p, _ = evaluate(cand)
            if p > best_move_pnl + 0.005:
                best_move_pnl = p; best_move = ("add", (b, best_s), None)
        if best_move:
            kind, i, v = best_move
            if kind == "shift-sell":
                pairs[i] = (pairs[i][0], v)
            elif kind == "shift-buy":
                pairs[i] = (v, pairs[i][1])
            elif kind == "remove":
                pairs.pop(i)
            elif kind == "add":
                pairs.append(i); pairs.sort()
            best_pnl = best_move_pnl
            improved = True
            print("round %d: %s -> PnL $%.4f pairs %d [%.0fs]" % (rnd, kind, best_pnl, len(pairs), time.time() - t0), flush=True)
        else:
            print("round %d: no improving move; stop. PnL $%.4f" % (rnd, best_pnl), flush=True)
    pnl, tr = evaluate(pairs)
    print("FINAL: PnL $%.4f trades %d pairs %d [%.0fs]" % (pnl, tr, len(pairs), time.time() - t0))
    json.dump([[b, s] for b, s in pairs], open("/home/hatch/workspace/makefun/btc-race-24h-20261130-0200-dp2/hillclimb-pairs.json", "w"))
    # also write ts format
    from collections import defaultdict
    buys = defaultdict(int); sells = defaultdict(int)
    for b, s in pairs:
        buys[b] += 1; sells[s] += 1
    ts = {"b": sorted([[t, n] for t, n in buys.items()]), "s": sorted([[t, n] for t, n in sells.items()])}
    json.dump(ts, open("/home/hatch/workspace/makefun/btc-race-24h-20261130-0200-dp2/hillclimb-ts.json", "w"))

if __name__ == "__main__":
    main()
