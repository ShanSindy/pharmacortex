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
