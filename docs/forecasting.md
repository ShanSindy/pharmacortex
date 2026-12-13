# Forecasting investigation and benchmark (synthetic v2 data)

Target: mean daily demand over the next h days (h = 1, 7, 14) per location x medication. 5 seeds (2026, 11, 12, 13, 14), 36 items x 3 locations x 730 days (30 core + 6 intermittent "specialty"), origins every 3 days, chronological 70/15/15 split, training targets end before the validation boundary. Alphas and method families chosen on VALIDATION pooled over seeds; the test window was evaluated once per configuration (re-runs after adding the routing analysis reproduced the same non-routing numbers). Raw: `docs/results/forecast_benchmark.json`, `forecast_diagnosis.json`; code: `experiments/forecast_diagnosis.py`, `experiments/forecast_benchmark.py`, `src/pharmacortex/forecast_methods.py`.

## Why did the GBM not beat the 28-day moving average? (validation-only diagnosis)
| seed | oracle (true mean) | MA28 | GBM current | GBM no day-of-year | GBM ratio target |
|---|---|---|---|---|---|
| 2026 | 0.121 | 0.158 | 0.153 | 0.150 | 0.152 |
| 11 | 0.118 | 0.150 | 0.151 | 0.151 | 0.149 |
| 12 | 0.119 | 0.153 | 0.154 | 0.151 | 0.150 |
Findings: (1) ~0.12 WAPE is irreducible noise (oracle using the generator's true mean), so total headroom over MA28 is ~0.03. (2) The GBM sits within +-0.005 of MA28 on validation, i.e. it was never clearly worse or better; the earlier "test GBM 0.147 vs MA28 0.138" gap was within seed/split variation. (3) Removing day-of-year features helps slightly because ~1 year of training history cannot support learning annual seasonality; the ratio target does not change the picture. Conclusion: with this data volume and smooth Poisson demand the GBM adds complexity without reliable gain.

## Test results (WAPE; lower is better; 5 seeds pooled, n = 18,900 at h=7)
| h | MA28 | selected on validation | GBM | seasonal naive | class-routed* |
|---|---|---|---|---|---|
| 1 | 0.331 | ETS a=0.1: 0.286 | 0.287 | 0.360 | 0.284 |
| 7 | 0.150 | robust MA28: 0.147 | 0.152 | 0.166 | 0.138 |
| 14 | 0.139 | robust MA28: 0.136 | 0.142 | 0.126 | 0.116 |
*Class-routed = per demand class the method with the best validation WAPE (e.g. seasonal naive for respiratory, SBA for specialty/intermittent, MA56 for stable chronic items). Routing was chosen on validation and evaluated on test once; it still searched 10 candidates x 7 classes, so expect some optimism. Test WAPE for seasonal naive at h=14 beat the validation-selected method; it was not selected because it was worse on validation (selection was not changed after seeing test).

Intermittent specialty items (h=7): WAPE 0.68 (SBA) vs 0.75 (MA28) vs 0.74 (GBM): intermittent demand remains hard (WAPE near 0.7 with ~70% zero days), as expected.
Seasonal respiratory (h=7): seasonal naive 0.152 vs MA28 0.187 / ETS 0.180 / GBM 0.195: annual seasonality matters, which the 1-year training window cannot teach the GBM.

## Prediction intervals (80% nominal, standardised residual quantiles from validation, coverage on test)
Overall coverage 0.75-0.80 (h=1: 0.79; h=7: 0.77-0.78; h=14: 0.75-0.76), i.e. slightly under-covering. By class (GBM, h=7): allergy 0.75, analgesic 0.83, antibiotic 0.86, chronic 0.81, gi 0.82, specialty 0.81, **respiratory 0.54** (seasonal level shifts between validation and test break the residual assumption). Intervals must therefore be shown with this caveat and are not calibrated for strongly seasonal items.

## Decisions
- Production forecaster = class-aware statistical router (not the GBM); the GBM stays as a benchmark challenger. No model is promoted on one metric; promotion rules are specified in the model-lifecycle phase.
- Limitations: synthetic Poisson demand, single data generator, test window is one 110-day period per seed, WAPE denominators small for intermittent items; bias and MAE are in the JSON (relative bias is negative for every method: -1% to -7% at h=7, i.e. systematic under-forecasting, -1.7% for the router).

## Addendum 2026-12-13: interval under-coverage investigation and fix
The results above are unchanged and preserved. This addendum records a follow-up done without re-using the test windows above.

**Diagnosis.** The chronological split puts validation in late May to mid-September (the respiratory off-season; the generator peaks in late January) and test in mid-September to December (the rising season). Interval quantiles calibrated on validation residuals alone therefore describe one season and are applied in another.

**Development experiment** (`experiments/interval_investigation.py`, `docs/results/interval_investigation.json`). Development seeds, rows from the test windows dropped before any computation. Rolling 110-day blocks inside the train/validation period; quantiles calibrated on earlier data only; robust MA28 forecasts, h=7, 80% nominal.

| Calibration data | Coverage | Mean width | Worst class-block | Respiratory |
|---|---|---|---|---|
| A: preceding 110 days only (old rule) | 0.750 | 3.56 | 0.288 | 0.587 |
| B: all preceding history, sqrt scale | 0.801 | 3.82 | 0.751 | 0.819 |
| C: all history, relative scale | 0.802 | 4.78 | 0.589 | 0.818 |
| D: all history, per season half | 0.799 | 3.80 | 0.736 | 0.811 |

B was chosen (simplest, near-nominal, smallest worst case for little extra width). `lifecycle.train_router` now calibrates interval quantiles on train+validation residuals; method selection remains validation-only. Test: `tests/test_lifecycle.py::test_intervals_are_calibrated_on_all_pre_test_history_while_selection_stays_on_validation`.

**One-time confirmation on fresh seeds 8301-8305** (`experiments/interval_confirmation.py`, `docs/results/interval_confirmation.json`; pre-registered in the script; production router, untouched test windows):

| | Coverage | Mean width | allergy | analgesic | antibiotic | chronic | gi | respiratory | specialty |
|---|---|---|---|---|---|---|---|---|---|
| A validation-only | 0.767 | 3.56 | 0.667 | 0.771 | 0.739 | 0.781 | 0.817 | 0.775 | 0.812 |
| B train+validation | 0.792 | 3.83 | 0.710 | 0.801 | 0.761 | 0.774 | 0.815 | 0.864 | 0.814 |

Reading: overall coverage moves close to nominal (0.79) for about 8% wider intervals. With the routed seasonal-naive method, respiratory under-coverage on these seeds was smaller than the 0.54 above (which was measured on GBM/MA intervals), and B now over-covers respiratory (0.86). **Allergy remains under-covered (0.71)** and antibiotic is slightly low (0.76); these stay documented limitations. Routed test WAPE on the fresh seeds: 0.138 vs MA28 0.150, consistent with the original benchmark.

**Remaining limitation.** The API's built-in fallback forecaster (used when no router version is registered) applies fixed, uncalibrated bounds (±1.3·sqrt(forecast)); the UI labels it "built-in fallback". Register and promote a trained router to get calibrated intervals.
