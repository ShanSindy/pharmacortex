# Sparse demand: what can be improved

Script `experiments/demand_uncertainty_study.py`, results `docs/results/demand_uncertainty_development.json`, tests `tests/test_demand_uncertainty_study.py`.
Follows [intermittent-demand-study.md](intermittent-demand-study.md). **Synthetic development data only. Report only: no model is promoted and no policy changes.**
No validation, hold-out or sealed seed was used.

## Expected demand and actual demand are different targets
A forecast of 3.5 units a week can be exactly right about the average and still miss most weeks, because individual weeks are 0, 2 or 11. The generator is known, so
the distribution of each future total can be computed exactly (gamma-mixed Poisson for specialty items, Poisson for core items, plus injected spikes and outages) and
every score split into what no forecaster could remove and what belongs to the method. Calibration at the stated 10/50/80/90/95% levels, 7 days: specialty series
10.0/49.9/80.2/90.3/95.3% of outcomes. The 3 core series give 8/45/89/97/100% on only 78 points; a separate check on 3000 core observations from seeds used by no
evaluation gave 10.2/50.7/80.1/89.9/94.9% (a one-off check, not part of the script or its results file).

## The 72% case
18 lumpy series, 432 weekly targets (the monitoring view's case).

| Scored on the same outcomes | WAPE |
|---|---|
| Served fallback | 71.9% |
| All-history average | 65.4% |
| SBA, alpha 0.03 | 65.0% |
| Generator's true mean | 66.2% |
| Generator's true **median** | 61.0% |

* Expected over repeated outcomes, the lowest WAPE any forecast could reach is **64.9%**, and a perfect forecast of the mean would score 68.0%. This sample drew
  fewer units than expected (3.14 against 3.50 per week), so realised figures sit a few points lower, and a method that forecasts low is flattered.
* **WAPE is the wrong target.** It is lowest for the median, which here is 27% below the mean. Ordering to the median would leave stock short on average.
* The error a method itself adds is small in the long-average methods (about 1% of expected squared error for the all-history average, 2% for SBA) and about 15% for the
  served 28-day methods.

## Decomposition on the three development seeds (111 series: 108 specialty, 3 seasonal core)
| | 7 days | 14 days |
|---|---|---|
| Lowest expected WAPE of any forecast | 60.0% | 44.9% |
| Expected WAPE of the true mean | 62.9% | 46.2% |
| Noise, root mean squared (units) | 3.66 | 5.18 |

| Share of expected squared error a perfect forecast would remove | 7 days | 14 days |
|---|---|---|
| 28-day average | 19.5% | 31.6% |
| Served fallback | 17.1% | 28.3% |
| 182-day average | 10.7% | 19.4% |
| All-history average | 6.4% | 12.0% |
| TSB, alpha 0.03 | 7.7% | 14.5% |
| SBA, alpha 0.03 | 5.7% | 11.3% |

* **Bias:** averaged over all series it is small (squared, under 1% of each method's error variance). That hides series that are persistently over- or under-forecast:
  each series' own average error accounts for 47% of SBA's (small) removable error at 7 days, 27% of the all-history average's and 15% of the 28-day average's. This
  includes slowly varying estimation error, so it is not all bias.
* **Occurrence** has little left to gain: the historical share scores Brier 0.120 against 0.118 for the true probability. TSB scores 0.126.
* **Quantity when demand occurred:** mean absolute error 2.69 (SBA) against 2.61 for the true conditional mean; the 28-day average has 2.99.
* **Unfavorable: long memory fails on seasonal sparse items.** On the 3 core series the share a perfect forecast would remove is 22% for the 28-day average, 43% for
  SBA and 63% for the all-history average (specialty: 19%, 4% and 1%). The two intermittent core series are also why the served fallback beats SBA on the
  intermittent group (1.68 against 1.98 units from the truth).

## Uncertainty: quantiles and intervals
The average and the spread were chosen separately. `poisson` assumes no extra variability; `fitted` estimates variance over mean from past totals.

| Average + spread (7 days) | 80% range covers | Range width (units) | Pinball 0.9 | Pinball 0.95 | Held at 0.95 |
|---|---|---|---|---|---|
| 28-day + Poisson | 65% | 4.8 | 0.96 | 0.73 | 86% |
| 28-day + fitted | 83% | 7.7 | 0.88 | 0.59 | 94% |
| SBA + Poisson | 70% | 4.9 | 0.85 | 0.64 | 89% |
| SBA + fitted | 88% | 8.0 | 0.79 | 0.53 | 95% |
| True distribution | 89% | 7.8 | 0.76 | 0.49 | 96% |

Spread and average each matter for quantile loss; spread matters more at the 0.95 level. Only a fitted spread makes a requested level mean what it says.

## Inventory, stockouts and waste
The same stylised weekly order-up-to simulation as the first study (not the application's policy), days 548-729. One simulated path per item, no intervals, and expiry
counts are small.

**At a requested quantile the spread decides what you get.** SBA with a Poisson spread at 0.95 delivers an 89.7% fill rate with 6.3 units on hand per item and 11
expired units; with a fitted spread, 95.9% with 9.8 units and 38 expired. No Poisson arm reached a 95% fill rate at any level up to 0.98.

**At the same fill rate the average decides what it costs.** Interpolated to a 90% fill rate, the only target both spreads can be compared at:

| Average + spread | Units on hand per item | Expired units | Expired value |
|---|---|---|---|
| 28-day + fitted | 7.6 | 32 | 3009 |
| 28-day + Poisson | 7.4 | 26 | 2630 |
| SBA + fitted | 6.5 | 15 | 462 |
| SBA + Poisson | 6.4 | 12 | 392 |
| True distribution | 6.1 | 5 | 313 |

At 95% with a fitted spread: 28-day average 10.5 units and 80 expired, SBA 9.2 and 32, true mean 8.8 and 16.

So, on this data:
1. To **choose a service level and get it**, a better spread is worth more than a better average.
2. To **use less stock and waste less for the service achieved**, a better average is worth more. At 90% fill the spread added nothing; it changes which level to ask for.

## Limits
One synthetic generator with almost constant specialty demand (108 of 111 series): this favours long memory and cannot show where it fails (a change in use, a new item, a discontinuation).
Stock-outs do not censor demand. Fixed lead times in the simulation. 39 medication clusters, no correction for the number of comparisons, and the same development
seeds as earlier studies. Nothing here is evidence about real pharmacy demand or about `recommend()`, which does not order from forecast quantiles.

## Next step, if wanted
Before any candidate: a development generator in which sparse demand changes over time. Then SBA plus a fitted spread against the served method, for sparse items without a season, on unused seeds,
with a promotion rule written beforehand.
