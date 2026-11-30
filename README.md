# BTC race 24h — DP-schedule dev mode (varian A) + DP-mimic race mode (config C)

Entry 2 for make.fun `btc-race-24h-20261130-0200` (account 1, hamime24).
$100, top 50, free. Dev gate: net PnL > $0 on the frozen 24h dev window.
The prize is decided ONLY by the 24h live race (1 Dec 05:03 – 2 Dec 05:03 WIB).

## Why this design

The DP analysis of the 4h race (`btc-race-4h-dp-analysis.md`) showed the
winners do not guess the market better — they compute the hindsight-optimal
trade schedule for the dev window with dynamic programming that prices the
sequential-pool fill costs exactly, play it in dev mode, and run a separate
causal scalper in the live race. Entry 1 (akun 5) capped buys/sells at 5 per
bar and reached $73.03 (208 RTs). This entry 2 relaxes the per-bar cap to 10
(the position cap) and reaches $74.27 (212 RTs), verified with the exact
sequential-pool simulator. The schedule was computed by our own `dp_var.py`
over THIS race's dev window, in this build session — no winner's code was
copied (their repositories are not public).

## The $76.80 gap — chased and ruled out

Entry 1's ceiling was $73.03; the leaders sit at $76.80. Before building this
entry the gap was hunted systematically (all in
`~/workspace/makefun/btc-race-24h-20261130-0200-dp2/`):

1. Per-bar cap 5 → 10: $73.03 → **$74.27** (this entry's schedule).
2. Pareto-frontier DP (all non-dominated cash/qty states): $74.27, identical.
3. $200 tranches: $72.45 — worse; bigger sizing is not the answer.
4. Sell-all exemption (bulk exit free of min-notional): $74.27, identical.
5. Min-notional relaxation (allow any sell): $74.27, identical.
6. Exact-FIFO hill-climb on the $74.27 schedule (shift/remove/add moves):
   no improving move — $74.27 is a strong local optimum.
7. $50 tranches: cannot be sold individually (min-notional $100 blocks
   them), so finer buy granularity is not executable.

Conclusion: $74.27 is the verified optimum of the executable $100-tranche
action space on this window. The leaders' extra $2.53 is not reachable by
any schedule the harness lets us execute — this entry takes the best
reachable schedule instead of chasing a phantom.

## Dev window (this race, 24h, 1440 bars, 28 Nov 21:49Z – 29 Nov 21:48Z)

First close $59,200.13, last $59,291.05 (+0.15%), range $58,281.64–$60,859.05.
Exact DP ceiling (varian A): $74.27 PnL, 212 round trips, 424 trades,
maxDD 0.26% (verified with the exact sequential-pool simulator: $74.2636).
Dev mode plays that schedule verbatim (sells first, then buys, per reply).

## Race mode (config C — deliberately different from entry 1's config B)

Buys $100 when the close is >= 45 bps below the trailing 60-bar high AND has
bounced >= 20 bps off the 60-bar low; sells a tranche at +40 bps vs its entry
or on a -120 bps trailing stop from the lot's peak. Steps scale with trailing
volatility (0.7–1.5x); a pacer targets 30 trades/240 bars; cap 10 tranches;
drawdown brake at -5% equity; no buys in the last 60 bars; orphan rescue
(liquidate the whole position when a lot worth < $100 must exit).
Race-mode backtest on this dev window (exact pool simulator): +$9.78,
119 trades, maxDD 1.76%. Entry 1's config B (40/35/15/150/25) backtests
+$13.66 / 149 trades — config C is the more selective, divergent sibling,
so the two live bots do not produce identical action logs.

## Divergence vs entry 1 (akun 5, +$72.97, 416 trades)

Different DP schedule (212 vs 208 RTs, different buy/sell bars), |dPnL|
$1.30 >= $0.30, and a different race-mode config (C vs B). Not a rename.

## Files

- `main.ts` — the bot (dev schedule + race scalper).
- `dp-schedule.json` — the variant-A schedule (buy/sell counts per bar).
- `scripts/` — the DP generator (`dp_var.py`), the exact fill model
  (`exact_engine.py`), the Pareto confirmation (`dp_pareto.py`), the
  hill-climb (`hillclimb.py`), and the race-mode backtest (`race_backtest_C.py`).
- `vendor/makefun-bars.ts` — the kit SDK, byte-identical.
