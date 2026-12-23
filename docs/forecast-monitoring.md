# Forecast monitoring (report only)

`GET /monitoring/forecast` (any signed-in role) and the "Forecast monitoring" section of the Models page show how the served forecasts did over past 28-day windows. Nothing is written, retrained or promoted, and there are **no thresholds, alerts or verdicts**: no clinical or operational standard is implied.

## What is computed (`src/pharmacortex/monitoring.py`)
* **Origins:** non-overlapping, every `horizon_days` (7), four per window; six windows, newest ending at the last recorded day. A window needs 56 days of history before its first origin.
* **Forecast:** the active router's method per medication class, with the same point and interval formulas the forecast endpoint uses. Causal: only data up to the origin.
* **Actual:** mean demand over the following `horizon_days`. If any of those days is unrecorded, the pair is excluded and counted; it is never treated as zero.
* **Error:** WAPE and bias (positive means over-forecasting), and the share of actuals inside the nominal 80% interval.
* **Reference:** a plain 28-day average scored on exactly the same series and origins. If both get worse, the data probably changed; if only the active model does, look at the model. Neither reading is proof.
* **Data completeness:** recorded series-days over calendar series-days in the window, shown beside the errors so a data problem is not read as model degradation.
* **Demand level:** per series, mean of the last 28 days over the mean of the 182 days before; median and quartiles.

## What it is not
Not out-of-sample (the active configuration may have been chosen and calibrated on data that overlaps these windows), not a log of what was shown at the time (forecasts are recomputed from today's data), not statistically tested (few origins per window), and synthetic.

## First observation (default synthetic data, seed 2026, built-in fallback forecaster)
The fallback's "80%" interval contained 91-98% of actuals in the six windows: its fixed bounds (±1.3·√forecast) are far wider than nominal for a 7-day mean. This is consistent with the UI's existing statement that those bounds are uncalibrated. It is reported here, not changed: a calibrated router is registered and promoted through the existing gate. Active and reference errors stayed close (12-15% against 12-15%). Computation took 0.07 s for 90 series over two years.
