# Sparse demand: what can be improved

Script `experiments/demand_uncertainty_study.py`, results `docs/results/demand_uncertainty_development.json`, tests `tests/test_demand_uncertainty_study.py`.
Follows [intermittent-demand-study.md](intermittent-demand-study.md). **Synthetic development data only. Report only: no model is promoted and no policy changes.**
No validation, hold-out or sealed seed was used.

## Expected demand and actual demand are different targets
A forecast of 3.5 units a week can be exactly right about the average and still miss most weeks, because individual weeks are 0, 2 or 11. The generator is known, so
the distribution of each future total can be computed exactly and every score split into what no forecaster could remove and what belongs to the method. The computed
distribution is calibrated on the scored data (its stated 10/50/80/90/95% levels hold 9.7/49.4/80.7/90.6/95.4% of outcomes at 7 days).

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

## Decomposition on the three development seeds (111 series)
| | 7 days | 14 days |
|---|---|---|
| Lowest expected WAPE of any forecast | 62.2% | 46.5% |
| Expected WAPE of the true mean | 65.1% | 47.8% |
| Noise, root mean squared (units) | 3.90 | 5.52 |

| Share of expected squared error a perfect forecast would remove | 7 days | 14 days |
|---|---|---|
| 28-day average | 17.6% | 28.9% |
| Served fallback | 15.3% | 25.8% |
| 182-day average | 9.6% | 17.6% |
| All-history average | 5.8% | 10.9% |
| TSB, alpha 0.03 | 6.8% | 13.0% |
| SBA, alpha 0.03 | 5.1% | 10.2% |

* **Bias** is a minor part: squared bias is under 1% of each method's own error variance for SBA and the 28-day average. Their error is mostly estimation noise from
  short memory, which is why longer memory helps.
* **Occurrence** has almost nothing left to gain: the plain historical share scores Brier 0.120 against 0.118 for the true probability. TSB scores 0.134.
* **Quantity when demand occurred:** mean absolute error 2.69 (SBA) against 2.61 for the true conditional mean; the 28-day average has 2.99.
* **Unfavorable:** on the 9 intermittent (not lumpy) series the served fallback is closer to the truth than SBA (1.69 against 2.01 units at 7 days, 3.68 against
  4.24 at 14). Nine series are too few to generalise from, and the advantage of long memory depends on demand that barely changes.

## Uncertainty: quantiles and intervals
The average and the spread were chosen separately. `poisson` assumes no extra variability; `fitted` estimates variance over mean from past totals.

| Average + spread (7 days) | 80% range covers | Range width (units) | Pinball 0.9 | Pinball 0.95 | Held at 0.95 |
|---|---|---|---|---|---|
| 28-day + Poisson | 65% | 4.8 | 0.96 | 0.73 | 86% |
| 28-day + fitted | 83% | 7.7 | 0.88 | 0.59 | 94% |
| SBA + Poisson | 70% | 4.9 | 0.85 | 0.64 | 89% |
| SBA + fitted | 88% | 8.0 | 0.79 | 0.53 | 95% |
| True distribution | 89% | 8.1 | 0.78 | 0.51 | 96% |

Spread and average each matter for quantile loss; spread matters more at the 0.95 level. Only a fitted spread makes a requested level mean what it says.

## Inventory, stockouts and waste
The same stylised weekly order-up-to simulation as the first study (not the application's policy), days 548-729.

**At a requested quantile the spread decides what you get.** SBA with a Poisson spread at 0.95 delivers a 91.5% fill rate with 7.0 units on hand per item and 13
expired units; with a fitted spread, 96.8% with 10.7 units and 47 expired. A Poisson spread did not reach a 95% fill rate at any level up to 0.98.

**At the same fill rate the average decides what it costs.** Interpolated to a 90% fill rate:

| Average + spread | Units on hand per item | Expired units | Expired value |
|---|---|---|---|
| 28-day + fitted | 7.8 | 34 | 3108 |
| 28-day + Poisson | 7.5 | 25 | 2626 |
| SBA + fitted | 6.5 | 15 | 466 |
| SBA + Poisson | 6.4 | 12 | 404 |
| True distribution | 6.3 | 6 | 512 |

So, on this data:
1. To **choose a service level and get it**, a better spread is worth more than a better average.
2. To **use less stock and waste less for the service actually achieved**, a better average is worth more. The spread adds nothing there; it changes which level to ask for.

## Limits
One synthetic generator with almost constant specialty demand: this favours long memory and cannot show where it fails (a change in use, a new item, a discontinuation).
Stock-outs do not censor demand. Fixed lead times in the simulation. 36 medication clusters, no correction for the number of comparisons, and the same development
seeds as earlier studies. Nothing here is evidence about real pharmacy demand or about `recommend()`, which does not order from forecast quantiles.

## Next step, if wanted
Before any candidate: a development generator in which sparse demand changes over time. Then SBA plus a fitted spread against the served method, on unused seeds,
with a promotion rule written beforehand.
