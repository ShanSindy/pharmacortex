# Why recalibration hurts the respiratory class (development diagnosis, report only)

Follows [interval-calibration-study.md](interval-calibration-study.md). Script `evals/interval_coverage_diagnosis.py`, results `docs/results/interval_coverage_diagnosis.json`, same development seeds (2026, 11, 12). **Nothing in the application changed, and nothing is proposed for promotion.**

## What was observed
Standardised residual: (actual − forecast) / √forecast. Positive means demand was above the forecast.

| Respiratory, 7-day horizon | Fit window | Test window (last 180 days) | Other classes, test window |
|---|---|---|---|
| Mean residual (bias) | −0.10 | **+0.56** | +0.04 |
| Spread (standard deviation) | 0.83 | 0.76 | 0.58 |

| Coverage of an "80%" interval, pooled quantiles | 7 days | 28 days |
|---|---|---|
| Respiratory, as fitted | 0.61 | 0.33 |
| Same, centred on the test window's own mean (not achievable) | 0.70 | 0.59 |
| Respiratory, own-class quantiles | 0.74 | 0.72 |

| Quarter (7 days) | Mean residual | Fixed ±1.3 | Pooled | By class | Other classes, pooled |
|---|---|---|---|---|---|
| Dec–Mar | −0.09 | 0.96 | 0.79 | 0.90 | 0.85 |
| Mar–Jun | **−0.69** | 0.90 | 0.43 | 0.67 | 0.83 |
| Jun–Sep | +0.35 | 0.88 | 0.64 | 0.77 | 0.86 |
| Sep–Dec | **+0.69** | 0.86 | 0.58 | 0.73 | 0.83 |

At 28 days in Sep–Dec even the fixed interval covers only 0.55, and pooled quantiles 0.17.

## Which explanation holds
* **Forecast bias that changes with the season: yes, the largest part.** A trailing average lags demand: it over-forecasts while respiratory demand falls and under-forecasts while it rises. Over a long fit window the two cancel, so fitted quantiles are centred near zero and then miss in one direction.
* **Wider spread than other classes: yes, a second part.** Centring the test window recovers only some of the shortfall. Pooled quantiles are set mostly by the five less variable classes.
* **Temporal shift: it is the same effect.** The shortfall is large in the spring fall and the autumn rise and small around the winter peak.
* **Small subgroup sample: not the main cause.** 45 series and 1,125 test rows at 7 days, and the pattern recurs across quarters. But there are only two synthetic years, three seeds from one generator, and series on the same date move together, so the effective sample is far smaller than the row count.
* **Model limitation: yes.** On the same test origins the mean residual is +0.56 for the fallback method, +0.54 for a 28-day average and **+0.11 for the year-on-year method** (at 28 days: +0.97, +0.94, +0.07).

## What this does and does not support
* Recalibrating the quantiles alone cannot fix a bias that changes sign. The forecast would have to account for season first.
* The year-on-year result is **flattered by the synthetic data**, whose season repeats exactly each year with a large amplitude. It is not evidence that the method works on real demand, where timing and size of a season vary. It is already a candidate in the trained router, which goes through the promotion gate.
* Grouping by class reduces the harm but still follows the bias (0.67 in spring).
* The fixed interval stays. It is too wide in most classes and too narrow for respiratory in the rise at long horizons: **its overall coverage should not be read as safety for any subgroup.**
* Next step, if wanted: predefine acceptance by class **and by season**, then evaluate on seeds not yet used under separate authorization. No seed is opened here.
