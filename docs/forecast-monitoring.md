# Forecast monitoring (report only)

`GET /monitoring/forecast` (any signed-in role) and the "Forecast monitoring" section of the Models page show how the forecasts the **currently active** configuration would have made did over past 28-day windows (not necessarily what was served then). Nothing is written, retrained or promoted, and there are **no thresholds, alerts or verdicts**: no clinical or operational standard is implied.

## What is computed (`src/pharmacortex/monitoring.py`)
* **Origins:** non-overlapping, every `horizon_days` (7), four per window; six windows, newest ending at the last recorded day. A window needs 56 days of history before its first origin.
* **Forecast:** the active router's method per medication class, with the same point and interval formulas the forecast endpoint uses. Causal: only data up to the origin.
* **Actual:** mean demand over the following `horizon_days`. If any of those days is unrecorded, the pair is excluded and counted; it is never treated as zero. A recorded target for which the method or the reference has no finite forecast (too little recent data) is counted separately as *unforecastable* and not scored; the forecast endpoint returns no figure and a reason in that situation.
* **Error:** WAPE and bias (positive means over-forecasting), and the share of actuals inside the nominal 80% interval.
* **Reference:** a plain 28-day average scored on exactly the same series and origins. If both get worse, the data probably changed. If only the active model does, the cause can be the model **or** a data change that its method adapts to slowly (for example a level shift under a year-on-year method). With the built-in fallback the reference is nearly the same method, so the comparison says little. Neither reading is proof.
* **Data completeness:** recorded series-days over calendar series-days in the window, shown beside the errors so a data problem is not read as model degradation.
* **Forecast inputs:** completeness of the 28 days before each window is shown too, because gaps there change the forecasts even when the window itself is complete.
* **Coverage of completeness:** every catalogue medication at every location up to the data date counts, so a series or trailing days with no records at all are missing, not invisible.
* **Demand level:** per series, the last 28 days over the 182 days before, comparing like weekdays (a series with a weekday never recorded in either period is left out); median and quartiles.

## Interval, absolute and scaled errors
* **MAE** in units per day; **interval width**, and the **interval score** for a nominal 80% interval (width, plus 10 per unit an actual falls outside). A lower score is better between forecasts of the same demand; it is in units, so it cannot be compared across demand levels. No score is a pass mark.
* **Scaled error** (a window shows the **median** over series, because a series with a near-zero scale can have a ratio in the tens): a series' mean absolute error divided by the error of forecasting each week by the week before it, measured on demand before the oldest window and fixed for all windows. No percentage of demand is taken per series, so zero demand does not divide by zero. Where that simple rule never erred, or there are fewer than 28 pairs, the scaled error is **undefined**: the series is counted (`scaled_undefined`) and left out of the median, never given 0.
* **By group:** the same interval figures per medication group. **By series:** quartiles, how many are above the plain average, and the five largest. Some series are always in the top five; it is a place to look, not a finding.
* **Not included:** separate horizons (the active configuration forecasts one, the 7-day mean) and comparison between model versions.

## What it is not
Not out-of-sample (the active configuration may have been chosen and calibrated on data that overlaps these windows), not a log of what was shown at the time (forecasts are recomputed from today's data), not statistically tested (few origins per window), and synthetic.

## First observation (default synthetic data, seed 2026, built-in fallback forecaster)
The fallback's "80%" interval contained 91-98% of actuals in the six windows: its fixed bounds (±1.3·√forecast) are far wider than nominal for a 7-day mean. This is consistent with the UI's existing statement that those bounds are uncalibrated. It is reported here, not changed: a calibrated router is registered and promoted through the existing gate. Active and reference errors stayed close (12-15% against 12-15%). Computation took 0.07 s for 90 series over two years.

## Demand pattern groups

Each series is classified from the days before the oldest scored window: mean days between demands (limit 1.32) and squared variation of demand sizes
(limit 0.49) give smooth, erratic, intermittent or lumpy; fewer than 8 demand days is "not classified". Percentage error is unstable where demand is sparse.

Development data only (seed 2026, 730 days, 30 catalogue and 6 sparse items, built-in fallback router, not a trained one; six 28-day windows, 2026-12):

| Pattern | Series | Medications | Targets | Error (fallback) | Error (28-day average) | Average miss, units/day | Generator's true mean | Bias | 80% interval held |
|---|---|---|---|---|---|---|---|---|---|
| Smooth | 81 | 30 | 1944 | 12.8% | 13.3% | 1.42 | 10.4% | -2.3% | 95.9% |
| Erratic | 9 | 6 | 216 | 20.7% | 20.1% | 2.01 | 11.5% | -16.8% | 85.2% |
| Lumpy | 18 | 6 | 432 | 71.9% | 72.3% | 0.32 | 63.1% | -0.9% | 96.5% |

No series fell in the intermittent group. "Generator's true mean" is the error of forecasting with the mean the data were generated from, which no real forecaster knows.

How to read it:

* **Lumpy error is mostly noise at this scale.** Demand is about 0.45 units a day, and even the true mean misses by 63% of demand. The fallback is nearly the same
  method as the 28-day average, so their closeness says little. See [the sparse-demand study](intermittent-demand-study.md), where longer averages did better.
* **The erratic under-forecast is mostly season, not pattern.** 8 of the 9 erratic series are respiratory and the scored months cover their seasonal rise: with the
  28-day average, respiratory series are under-forecast by 17% when erratic and 18% when smooth, and the one other erratic series is over-forecast by 6%.
* **Labels depend on the generator's injected spikes.** With the spike and outage days removed, all 9 erratic series become smooth and 12 of the 18 lumpy series
  become intermittent.
* The groups are small and share medications across locations, so the series are not independent.

These are synthetic-data findings; no policy was changed.
