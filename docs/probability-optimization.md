# Recommendation-generation performance: what was slow and what changed

Measured and implemented on synthetic data; no policy, parameter, simulation size or forecasting method was changed.

## Finding (from `docs/operations-verification.md`)
Generating recommendations took about 4.4-5.8 s for 108 series and about 95 % of it was spent in `stockout_probability`, of which about 88 % was `infer_reorder_policy`. Re-profiling showed what that meant:
* `infer_reorder_policy` scanned the purchase-order history with a pandas filter for **every past order of the series** (quadratic per series), about 0.09 s per series.
* The only memo was in the API's `STATE.stockout_prob` (used by the risk screens, not by recommendation generation, and not by the assistant's tools), so a second generation, the risk pages and the assistant each recomputed the same seeded simulation.

## Changes (`src/pharmacortex/risk_prob.py`)
1. **`infer_reorder_policy` computes the same numbers with array operations** (`_vectorised_positions`): for each order, the units still outstanding from earlier orders (received quantity if received, else ordered quantity) and the inventory position. It is used only when every quantity column is an integer dtype, the inventory dates are unique, there are no missing inventory values, no missing quantities (nullable integers) and at most 2,000 orders in the series (the array version builds an n x n matrix); otherwise the original scan (`_legacy_positions`, kept verbatim) runs. For integer quantities the sums are exact in any order, so the result is identical, not approximately equal. This is a second implementation of the same definition, with the same quantiles. An independent review (Opus 5.5) ran 12,000 randomised frames (several integer dtypes, shared and tied dates, receipts on order days, missing receipts) with zero differences from the original scan, and found one gap that is now closed (nullable integers holding missing values previously yielded NaN instead of taking the original path).
2. **A bounded per-snapshot memo around the unchanged simulation** (`_compute_stockout_probability`). The calculation is a pure function of the snapshot's data and its arguments (its random generator is derived from the as-of date, location and medication, never from time or global state), so an identical call gives an identical result. Properties:
   * **Lifetime:** the memo is an attribute of the `Snapshot` object. A data refresh builds a new snapshot with an empty memo; nothing survives across snapshots or requests.
   * **Key:** `(location, medication, horizon, n_sims, reorder, robust)`, plus the snapshot's as-of date and the identity of the frames and mapping the calculation reads (`_inv`, `_inv_hist`, `_po`, `_series`, `_catalog`); if any of these is replaced on the snapshot (the tests and what-if code rebind them) the entry is ignored and recomputed.
   * **Copies:** callers receive a deep copy, so a stored result cannot be altered.
   * **Failures** are never stored. **Bound:** at most 4,096 entries per snapshot, least-recently-used eviction.
   * **Concurrency:** identical simultaneous requests share one computation (single flight); a failing leader does not poison waiters, who compute for themselves.
   * `STATE.stockout_prob` now delegates to the same function, so the risk screens, the assistant tools and recommendation generation share one memo. `risk_prob.CACHE_ENABLED = False` bypasses it.
   * **Known limit:** an in-place mutation of a frame's contents (not a rebinding) would not be detected. The application builds a snapshot once and never mutates it.

## Equivalence evidence (`tests/test_stockout_probability_memo.py`, 12 tests, plus the existing suite)
* The array computation equals the original scan for every series of three synthetic worlds (exact list equality), and the fallback paths are exercised.
* The memoised and unmemoised probability dictionaries are equal for every series, on a miss and on a hit.
* `recommend`, `reco_explain.explain` (structured explanation and uncertainty fields) and `reco_readiness.snapshot` are compared as whole dictionaries between "before" (memo off, original scan) and "after" on fresh snapshots for five configurations (default, review-aware trigger, z = 0, review-aware with z = 2.05, supplied forecast of zero) over every third series of three worlds that include specialty, intermittent and short-shelf-life items and supplier disruption windows; only the wall-clock `assessed_at` stamp is excluded.
* The benchmark also checks equality of every recommendation dictionary of every series (48, 108 and 216 series)  for one as-of date per workload before it times anything.
* Cache behaviour: keys distinguish every argument and every snapshot; replaced inputs are never answered from a stale entry; copies; eviction and bound; failures not stored; six concurrent threads give identical results with each calculation run once; bypass switch. The API test that checks the simulation runs once per loaded snapshot now counts the real computations (the memo moved below the old spy point); its assertion is unchanged.
* Sealed and fresh-validation data were not used (synthetic development worlds only).

## Measurements (`experiments/probability_optimization_benchmark.py`, `docs/results/probability_optimization_benchmark.json`)
Same machine, datasets and call for before and after ("before" = memo bypassed and the original scan; the call is `recommend` for every series). Seconds per full generation, median (min-max, repetitions):

| workload | before | after, cold memo (fresh snapshot) | after, warm memo (same snapshot) | speed-up cold / warm | 4 concurrent generations on one snapshot | memo after a cold generation |
|---|---|---|---|---|---|---|
| 48 series | 1.527 (1.519-1.532, n=3) | 0.364 (0.363-0.369, n=5) | 0.084 (0.08-0.087, n=5) | 4.2x / 18.2x | 0.752 s, 48 computations for 192 calls | 48 entries, 10.3 KiB of stored results; whole-generation traced peak 1160 KiB |
| 108 series (reported baseline) | 3.811 (3.745-3.872, n=3) | 1.11 (1.087-1.133, n=5) | 0.214 (0.208-0.218, n=5) | 3.4x / 17.8x | 2.015 s, 108 computations for 432 calls | 108 entries, 23.4 KiB of stored results; whole-generation traced peak 2075 KiB |
| 216 series (bounded larger) | 8.753 (8.71-8.771, n=3) | 3.333 (3.297-3.39, n=5) | 0.494 (0.488-0.55, n=5) | 2.6x / 17.7x | 5.355 s, 216 computations for 864 calls | 216 entries, 46.9 KiB of stored results; whole-generation traced peak 3512 KiB |

Process RSS growth during a cold generation was 1-6 MiB (psutil, noisy at this scale). The "memo after a cold generation" column reports the JSON size of the stored results (a lower bound on the memo's memory; each entry also holds a small key) and, separately, the peak of Python allocations traced during one extra cold generation, which is dominated by the simulation itself, not by the memo. Timings are taken without tracemalloc. Absolute times differ between runs of this benchmark on the same machine (the 108-series cold figure was 1.34 s in an earlier run and 1.11 s in this one); the before/after ratio is the stable quantity, and each run compares before and after within the same process.

End to end through the API with the database (`experiments/performance_measure.py`, repeated generation, one warm-up call excluded): **4,385 ms before, 232 ms after** (p50; `docs/results/performance_measurements_after_probability_memo.json`), 7 SQL statements per call both times. This is the repeated-generation case; the first generation after a refresh is the cold column above (about 1.1-1.3 s for 108 series). Related read paths: `/overview` 112-317 ms before and 82 ms after, the assistant's `get_stockout_probability` tool call 53-137 ms before and under 1 ms on a memo hit.

## What remains
The cold first generation still takes about 1.1-1.3 s for 108 series (roughly 12 ms per series, now spread over the pandas filtering in `Snapshot.pipeline`/`supplier_history` and the 400-path simulation itself); no target was set and no further change is proposed without a new profile. Four concurrent cold generations are limited by the interpreter lock and pandas; single flight removes the duplicated work but not the serial cost.
