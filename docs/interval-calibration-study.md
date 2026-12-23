# Fallback interval calibration: development study (report only)

Script `evals/interval_calibration.py`, results `docs/results/interval_calibration_development.json`, tests `tests/test_interval_calibration.py`. **Nothing in the application changed:** no model, interval, recommendation policy or threshold.

## Question
The built-in fallback (used when no router version is active) draws `forecast ± 1.3·√forecast` as its "80%" interval. Monitoring found it contained 91-98% of actuals. Is it simply too wide?

## Design
Synthetic development seeds 2026, 11 and 12 only (no validation, hold-out or fresh seed). Forecast: the fallback method (`robust_ma28`), non-overlapping origins at horizons 7, 14 and 28. Candidates are fitted on residuals whose target ends before the last 180 days and scored on those 180 days. Targets with any unrecorded day are dropped. Scenarios: default data; with 6 slow movers per seed (for intermittent demand); 10% of days unrecorded. Scores: coverage, mean width in units/day, and the interval score (width plus a penalty for misses; lower is better).

Candidates: `current_fixed` (±1.3), `pooled_quantiles` (10th/90th percentile of past standardised residuals), `by_intermittence` (split at half the recent days being zero, a study split and not a standard), `by_class`.

## Result, default data
| Horizon | Candidate | n | Coverage (range) | Width | Interval score |
|---|---|---|---|---|---|
| 7 | current_fixed | 6750 | 0.951 (0.945-0.958) | 7.70 | 8.67 |
| 7 | pooled_quantiles | 6750 | 0.804 (0.793-0.814) | 4.27 | 7.00 |
| 7 | by_class | 6750 | 0.780 (0.769-0.792) | 4.13 | 6.95 |
| 14 | current_fixed | 3240 | 0.960 (0.951-0.970) | 7.69 | 8.26 |
| 14 | pooled_quantiles | 3240 | 0.807 (0.790-0.826) | 3.89 | 6.25 |
| 14 | by_class | 3240 | 0.772 (0.749-0.794) | 3.70 | 5.93 |
| 28 | current_fixed | 1620 | 0.935 (0.910-0.959) | 7.65 | 8.55 |
| 28 | pooled_quantiles | 1620 | 0.798 (0.762-0.836) | 3.83 | 6.68 |
| 28 | by_class | 1620 | 0.765 (0.728-0.802) | 3.65 | 5.62 |

Yes: overall, the fixed interval is unnecessarily wide, and quantiles fitted on the past come close to 0.80 at a little over half the width with a better interval score.

## What overall coverage hides (unfavourable)
* **Respiratory under-covers badly.** At 7 days the fixed interval covers 0.87, pooled quantiles **0.61**, by-class 0.74. At 28 days: 0.65, **0.33**, 0.72. The wide interval was hiding this class. This agrees with the under-coverage recorded earlier for calibrated router intervals (docs/forecasting.md).
* **Misses are lopsided.** With pooled quantiles at 7 days, 13% of actuals are above the interval and 7% below. Above is the side that matters for running out.
* **By-class intervals under-cover slightly** overall (0.77-0.78).

## Intermittent demand and missing data
* Default data has almost no intermittent rows (10 at 7 days), so nothing can be concluded from them. With slow movers (1358 rows at 7 days) the fixed interval covers 0.95 and the candidates 0.81, at about two thirds of the width. Grouping by intermittence made no material difference.
* With 10% of days unrecorded the 7- and 14-day results are similar, but dropping incomplete targets leaves only 80 rows at 28 days (coverage range 0.61-0.83 for pooled): too few to judge, and the rows that survive are not a random sample.

## Limitations
Development seeds that have been looked at before; synthetic demand with a generator the methods were developed against; one 180-day evaluation period (one season); the coverage range resamples origin dates only, so serial dependence between dates is ignored and the true uncertainty is larger; no significance test.

## Proposal (needs the maintainer's decision; not implemented)
1. Prefer the existing route: register and promote a trained router, which already calibrates its intervals, through the promotion gate.
2. If the fallback itself is to change, the only candidate worth taking forward is **by-class quantiles**, because pooled quantiles fail respiratory. Before any change: predefine acceptance (overall and worst-class coverage, interval score, share above the interval), then run once on seeds not yet used, under a separate authorization. No seed is opened by this study.
3. Until then keep the fixed interval and keep labelling it uncalibrated. It errs wide in most classes, which is the safer direction, although not for respiratory at long horizons.
