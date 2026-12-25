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

The figure reproduces exactly. **Most of it does not look reducible:** the generator's own true mean, which no real forecaster could know, scores 63.1% on the same targets.
That is one realised sample of a mean that omits the injected spikes, so it is a guide and not a bound.

## Method
Development seeds 9201-9203 with 12 slow movers each: 111 series (102 lumpy, 9 intermittent), classified from days before 365. **108 are specialty items and 3 are
seasonal core items** (two allergy or respiratory intermittent, one allergy lumpy) that are sparse at the smallest location. Smoothing constants chosen on days 365-547;
days 548-729 scored. Every forecast uses only earlier days (tested). The primary point score is RMSSE (the root of the average, over series, of each series' scaled squared
error), because absolute error and WAPE are minimised by the median, which is zero for much sparse demand. 95% intervals resample medication clusters (39); there is no
correction for the number of comparisons.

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
* **Long memory fails on seasonal sparse items.** On the 3 core series (their true daily means vary many times over the scored period) RMSSE is 0.62 for the 28-day
  average, 0.75 for SBA and 0.99 for the all-history average. On the 2 intermittent core series 7-day MAE is 2.95 (28-day), 4.29 (SBA), 6.10 (all history) and 6.89
  (182-day). On specialty items alone the headline holds: 0.875 (28-day), 0.789 (all history), 0.795 (SBA). Three series show the failure but cannot measure its size.
* TSB's probability of any demand in the window scored worse than the plain historical share (Brier 0.126 against 0.120 at 7 days, 0.040 against 0.036 at 14).

## Intervals and quantiles
Share of 7-day totals at or below each quantile (the target is the level itself):

| Level | 0.5 | 0.8 | 0.9 | 0.95 |
|---|---|---|---|---|
| Past totals (empirical) | 0.57 | 0.82 | 0.91 | 0.95 |
| Negative binomial | 0.56 | 0.84 | 0.92 | 0.95 |

The upper quantiles are close to nominal. At the low end counts are discrete and often zero (0.21 at level 0.1), so a central "80%" range holds about 88%.
The fallback's displayed bounds, added up over 7 days (which assumes the days move together), hold 94% with a range about 45% wider than the empirical one.

## Inventory implications (a stylised policy, not the application's)
Order up to a quantile, weekly, of demand over the days until the next order can arrive (review period plus lead time, less one day); fixed lead times, unmet demand
lost, shelf life 62.5% of the catalogue's; days 548-729.

| Level from | Quantile | Fill rate | Demand days short | Units on hand per item | Expired units |
|---|---|---|---|---|---|
| Past totals | 0.80 | 86.5% | 11.9% | 5.1 | 30 |
| Past totals | 0.90 | 93.0% | 6.1% | 7.6 | 52 |
| Past totals | 0.95 | 96.6% | 3.2% | 10.0 | 74 |
| Negative binomial | 0.80 | 86.9% | 11.3% | 5.3 | 22 |
| Negative binomial | 0.90 | 93.0% | 6.1% | 7.6 | 41 |
| Negative binomial | 0.95 | 96.1% | 3.7% | 9.9 | 69 |

Going from 0.80 to 0.95 buys 10 points of fill rate for about twice the stock and two and a half times the expiry. That is an owner's trade-off, not a forecasting result.
The two distributions differ little. This says nothing about `recommend()`, which does not order from forecast quantiles and was not simulated here.

## Limits
One synthetic generator; specialty demand (108 of the 111 series) with almost no trend or season, no new or discontinued items, no substitution and no censoring by stock-outs. The same
development seeds have been looked at before. Nothing here is evidence about real pharmacy demand.

## If this is taken further
A candidate would be SBA or a long average, with empirical quantiles, **for sparse items without a season**, not for everything classified intermittent or lumpy. It
needs a rule for telling them apart and a generator with changing demand, then the existing selection protocol on unused seeds. Neither is done here.
