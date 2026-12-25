# Sparse and uneven demand

Script `experiments/intermittent_demand_study.py`, results `docs/results/intermittent_demand_development.json`, tests `tests/test_intermittent_demand_study.py`.
**Synthetic data only. Report only: no model is promoted and no replenishment policy changes.** No validation, hold-out or sealed seed was used.

## What the "72% error" is
The monitoring view's figure for lumpy items is WAPE: total absolute error divided by total demand, pooled over all series and weekly targets.

| Item | Value |
|---|---|
| Target | mean daily demand over the next 7 days, from 24 weekly origins |
| Sample | 18 series (6 medications x 3 locations), 432 targets |
| Denominator | 1358 units demanded, about 3.1 units per series and week; 16% of targets are zero |
| Compared with | a 28-day average: 72.3% against the served method's 71.9% |

The figure reproduces exactly. **It is mostly not reducible:** the generator's own true mean, which no real forecaster could know, scores 63.1% on the same targets.

## Method
Development seeds 9201-9203 with 12 slow movers each: 111 series (102 lumpy, 9 intermittent), classified from days before 365. Smoothing constants chosen on days
365-547; days 548-729 scored. Every forecast uses only earlier days (tested). The primary point score is RMSSE, because absolute error and WAPE are minimised by the
median, which is zero for much sparse demand. 95% intervals resample medication clusters (36); there is no correction for the number of comparisons.

Candidates and why: long averages (the obvious baseline for stable demand); Croston and SBA (size and interval smoothed separately, made for this pattern); TSB (adds
decay when an item stops selling); the empirical distribution of past totals and a negative binomial (inventory needs a quantile, not a mean). Bootstrap and machine
learning methods were not added: the question is not yet limited by model flexibility.

## Results, next 7 days
| Method | RMSSE | MAE (units) | Relative bias | Difference from 28-day average in mean scaled squared error (95%) |
|---|---|---|---|---|
| 28-day average | 0.869 | 2.82 | -0.9% | |
| Served fallback (clipped 28-day) | 0.860 | 2.78 | -3.1% | -0.025 to -0.007 |
| 182-day average | 0.808 | 2.66 | -0.3% | -0.141 to -0.054 |
| All-history average | 0.795 | 2.60 | -1.9% | -0.159 to -0.083 |
| Croston, alpha 0.03 | 0.794 | 2.60 | +1.0% | -0.154 to -0.097 |
| SBA, alpha 0.03 | 0.794 | 2.59 | -0.5% | -0.154 to -0.098 |
| TSB, alpha 0.03 | 0.808 | 2.64 | +0.1% | -0.127 to -0.080 |
| Forecast of zero | 1.195 | 4.07 | -100% | +0.531 to +0.845 |
| Generator's true mean | 0.786 | 2.44 | -10.8% | -0.162 to -0.116 |

* Longer memory helps: SBA, Croston and the all-history average remove most of the gap between the 28-day average and the true mean. The same order held at 14 days
  (RMSSE 0.916 for the 28-day average, 0.796 SBA, 0.801 all history, 0.777 true mean).
* **The smallest smoothing constant tried won for all three methods**, at both horizons. The grid was not extended after seeing this. It is what a generator with
  nearly constant specialty demand would produce, so it is weak evidence about demand that changes.
* The true mean is 11% low because the generator adds demand spikes on top of it, so it is an approximate floor and not a strict one.

**Unfavorable and mixed results**
* For the 9 intermittent (not lumpy) series, all-history and 182-day averages had *larger* absolute error than the 28-day average (3.30 and 3.52 against 2.95).
  Nine series are too few to conclude anything.
* TSB's probability of any demand in the window scored worse than the plain historical share (Brier 0.134 against 0.120 at 7 days, 0.045 against 0.036 at 14).

## Intervals and quantiles
Share of 7-day totals at or below each quantile (the target is the level itself):

| Level | 0.5 | 0.8 | 0.9 | 0.95 |
|---|---|---|---|---|
| Past totals (empirical) | 0.57 | 0.82 | 0.91 | 0.95 |
| Negative binomial | 0.56 | 0.84 | 0.92 | 0.95 |

The upper quantiles are close to nominal. At the low end counts are discrete and often zero (0.21 at level 0.1), so a central "80%" range holds about 88%.
The fallback's displayed bounds, added up over 7 days (which assumes the days move together), hold 94% with a range about 45% wider than the empirical one.

## Inventory implications (a stylised policy, not the application's)
Order up to a quantile of demand over review period plus lead time, weekly; fixed lead times, unmet demand lost, shelf life 62.5% of the catalogue's; days 548-729.

| Level from | Quantile | Fill rate | Demand days short | Units on hand per item | Expired units |
|---|---|---|---|---|---|
| Past totals | 0.80 | 88.9% | 9.5% | 5.8 | 37 |
| Past totals | 0.90 | 94.5% | 4.9% | 8.5 | 62 |
| Past totals | 0.95 | 97.4% | 2.4% | 10.9 | 88 |
| Negative binomial | 0.80 | 89.2% | 9.2% | 6.0 | 30 |
| Negative binomial | 0.90 | 94.3% | 5.0% | 8.4 | 50 |
| Negative binomial | 0.95 | 97.0% | 2.9% | 10.8 | 82 |

Going from 0.80 to 0.95 buys 8 points of fill rate for almost twice the stock and more than twice the expiry. That is an owner's trade-off, not a forecasting result.
The two distributions differ little. This says nothing about `recommend()`, which does not order from forecast quantiles and was not simulated here.

## Limits
One synthetic generator; specialty demand with almost no trend or season, no new or discontinued items, no substitution and no censoring by stock-outs. The same
development seeds have been looked at before. Nothing here is evidence about real pharmacy demand.

## If this is taken further
A candidate would be SBA or a long average for series classified as intermittent or lumpy, with empirical quantiles. It needs a generator with changing demand
(where long memory can fail), then the existing selection protocol on unused seeds. Neither is done here.
