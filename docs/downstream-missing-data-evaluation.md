# Downstream inventory evaluation of the missing-data forecasting corrections

Development evidence on synthetic data. Reproduce: `python experiments/downstream_missing_data.py` (about 3 minutes; writes `docs/results/downstream_missing_data_development.json`). Seeds 9201-9203 only; no validation, hold-out or fresh seeds were used, and nothing here changes the default recommendation policy or selects a forecasting method or policy.

## Question and design
Do the NaN-aware forecasters (PR #72) and the calendar panel (PR #73) lead to better replenishment outcomes than the implementations they replaced? The same simple forecast-driven ordering rule is driven by the previous and the corrected forecaster on identical observed data (paired cases):

* **World:** 12 synthetic medications plus 4 intermittent specialty items, 3 locations (48 series per seed), 730 days. Each case is an 84-day closed-loop replay (`reco_longitudinal`) with lot-level starting stock, realised supplier lead times and fills, supplier disruption windows and shelf-life write-offs, six start dates per seed, 34,560 replays in total, every one checked for inventory conservation (start + receipts - sold - expired = end stock) and sold + unmet = demand.
* **Observation scenarios (assumed stress levels, not estimates of any real pharmacy):** `complete`; `random10` (10 % of series-days unknown); `gaps14x3` (three 14-day unknown gaps per series); `dates10` (10 % of calendar dates unrecorded for every series); `censored_sales` (series = dispensed units).
* **Ordering rule (same for both, not the application's policy):** every 7 days, order up to f*(L+R) + 1.64*sd*sqrt(L+R) minus stock and units in transit; sd from the last 28 known days. **No order when the forecast is NaN or fewer than 14 of the last 28 days are known.** A sensitivity run lets a buyer fall back to the mean of the known days instead.
* **Information:** the forecasters are causal (a test checks that truncating the panel does not change earlier forecasts), the replay never exposes future demand, and the target is the true mean demand of the next 7 days.
* **Statistics:** the unit of resampling is the series (cases of one series are correlated); 95 % intervals are a cluster bootstrap with 1,000 resamples. They are conditional on three synthetic worlds with one corruption draw each, are not corrected for the many comparisons, and are not intervals over pharmacies. Specialty and other slices are exploratory (36 specialty series). Per-seed results are in the JSON (`per_seed`).

Reading notes: in `complete` and `censored_sales` there are no unknown values, so previous and corrected code give identical results by construction (this is a pairing control, and `censored_sales` is **not** evidence about censoring handling). In `dates10`, sba/tsb are identical by construction (skipping an unknown row equals dropping it) and the scenario measures #72 and #73 together. "Expired from replenishment" excludes the shared starting stock, which dominates total expiry (about 9 units per case, of which about 8.6 are starting stock).

## Results: all series (previous → corrected)
| scenario | method | decision availability old→new | forecast MAE old→new | fill rate old→new (new−old, 95% CI) | mean inventory old→new | expired from replenishment/case old→new | orders/case old→new |
|---|---|---|---|---|---|---|---|
| random10 | robust_ma28 | 1.000→1.000 | 2.299→1.251 | 0.974→0.956 (-0.018, -0.020 to -0.016) | 83.4→66.6 | 0.63→0.43 | 9.63→9.45 |
| random10 | ets_a0.1 | 0.902→1.000 | 1.718→1.285 | 0.908→0.956 (+0.048, +0.044 to +0.052) | 67.5→67.1 | 0.58→0.42 | 7.82→9.29 |
| random10 | sba_a0.1 | 1.000→1.000 | 1.628→1.300 | 0.931→0.950 (+0.019, +0.017 to +0.021) | 58.7→64.2 | 0.40→0.41 | 9.46→9.55 |
| random10 | tsb_a0.1 | 1.000→1.000 | 1.490→1.283 | 0.939→0.957 (+0.018, +0.016 to +0.020) | 61.4→67.6 | 0.41→0.42 | 9.27→9.36 |
| gaps14x3 | robust_ma28 | 0.987→0.987 | 2.037→1.241 | 0.954→0.946 (-0.008, -0.010 to -0.006) | 75.6→66.0 | 0.90→0.41 | 9.17→9.34 |
| gaps14x3 | ets_a0.1 | 0.937→0.992 | 1.295→1.278 | 0.920→0.950 (+0.030, +0.025 to +0.035) | 65.1→66.8 | 0.43→0.43 | 8.70→9.23 |
| gaps14x3 | sba_a0.1 | 0.992→0.992 | 1.442→1.291 | 0.935→0.944 (+0.009, +0.007 to +0.010) | 62.4→63.9 | 0.40→0.40 | 9.41→9.47 |
| gaps14x3 | tsb_a0.1 | 0.992→0.992 | 1.513→1.272 | 0.934→0.950 (+0.017, +0.014 to +0.020) | 64.7→67.2 | 0.41→0.41 | 9.20→9.28 |
| dates10 | robust_ma28 | 1.000→1.000 | 1.267→1.255 | 0.955→0.955 (+0.000, -0.000 to +0.000) | 66.5→66.5 | 0.43→0.42 | 9.50→9.45 |
| dates10 | ets_a0.1 | 1.000→1.000 | 1.277→1.286 | 0.956→0.956 (-0.000, -0.001 to -0.000) | 67.3→67.2 | 0.41→0.41 | 9.29→9.30 |
| dates10 | sba_a0.1 | 1.000→1.000 | 1.304→1.304 | 0.949→0.949 (+0.000, +0.000 to +0.000) | 64.1→64.1 | 0.40→0.40 | 9.55→9.55 |
| dates10 | tsb_a0.1 | 1.000→1.000 | 1.282→1.282 | 0.956→0.956 (+0.000, +0.000 to +0.000) | 67.4→67.4 | 0.41→0.41 | 9.36→9.36 |

Forecast bias (all series, relative): `random10` robust_ma28 +21.9 % → -1.6 %; sba -14.3 % → -5.2 %; tsb -10.2 % → -0.3 %; ets about -0.7 % → -0.9 %. Complete-data bias is the same for both (robust_ma28 -1.7 %, sba -5.2 %, tsb -0.3 %).

## Specialty (exploratory)
| scenario | method | decision availability old→new | forecast MAE old→new | fill rate old→new (new−old, 95% CI) | mean inventory old→new | expired from replenishment/case old→new | orders/case old→new |
|---|---|---|---|---|---|---|---|
| random10 | robust_ma28 | 1.000→1.000 | 0.864→0.424 | 0.981→0.916 (-0.064, -0.078 to -0.053) | 18.1→10.2 | 0.81→0.19 | 7.09→7.11 |
| random10 | ets_a0.1 | 0.900→1.000 | 0.576→0.426 | 0.897→0.918 (+0.022, +0.011 to +0.034) | 12.8→10.4 | 0.65→0.19 | 5.07→6.51 |
| random10 | sba_a0.1 | 1.000→1.000 | 0.386→0.396 | 0.906→0.918 (+0.011, +0.010 to +0.013) | 9.0→9.6 | 0.11→0.12 | 7.66→7.69 |
| random10 | tsb_a0.1 | 1.000→1.000 | 0.407→0.419 | 0.913→0.924 (+0.010, +0.008 to +0.012) | 9.8→10.4 | 0.16→0.18 | 6.83→6.82 |
| gaps14x3 | robust_ma28 | 0.993→0.993 | 0.771→0.423 | 0.939→0.915 (-0.024, -0.033 to -0.017) | 16.7→10.3 | 1.25→0.16 | 6.65→7.06 |
| gaps14x3 | ets_a0.1 | 0.934→0.996 | 0.434→0.424 | 0.897→0.919 (+0.022, +0.014 to +0.030) | 10.3→10.4 | 0.23→0.18 | 6.03→6.49 |
| gaps14x3 | sba_a0.1 | 0.996→0.996 | 0.392→0.396 | 0.912→0.918 (+0.006, +0.004 to +0.007) | 9.3→9.6 | 0.10→0.10 | 7.67→7.62 |
| gaps14x3 | tsb_a0.1 | 0.996→0.996 | 0.419→0.419 | 0.914→0.923 (+0.008, +0.005 to +0.012) | 10.1→10.4 | 0.15→0.15 | 6.69→6.76 |

## What the evidence supports
1. **The corrected forecasters stay close to their own complete-data outcome** when days are randomly or contiguously unknown (for example robust_ma28 `random10`: fill 0.956 and inventory 66.6 against 0.956 and 66.6 complete). The previous implementations drifted: ets lost forecasts (availability 0.90), sba/tsb counted unknown days as zero (under-forecast by 5-14 %, about 1.8-1.9 points lower fill and 5-6 fewer units of inventory), robust_ma28 replaced unknown days by its clipping cap (over-forecast by 10-22 %).
2. **Forecast error improved in every unknown-data scenario for robust_ma28, sba and tsb** (for example robust_ma28 `random10` MAE 2.30 → 1.25). This did **not** translate into a uniform inventory improvement, which is the reason both are reported.
3. **robust_ma28 is the unfavourable case and it is preserved here:** with the corrected code fill is 1.6-2.0 points lower than with the previous code (`random10`; specialty 5-8 points lower) and inventory is lower (66.6 against 83.4 overall; 10 against 18 units for specialty), and replenishment expiry is lower. The previous code's higher fill came from an upward forecast bias created by replacing unknown values with a cap, i.e. an unintended extra safety stock, not from better forecasting. The corrected code reproduces its complete-data operating point. A service level, if wanted, belongs in an explicit, evaluated safety-stock setting, not in a bias.
4. **ets:** with the primary rule (no forecast, no order), the previous code's NaN forecasts caused missed orders and a lower fill. With the known-mean fallback the corrected code's fill advantage shrinks from about +4.8 points to about +0.7 (`random10`, interval +0.5 to +0.9) and to about zero (`gaps14x3`), so most of the primary-rule gain is a consequence of the decision rule, and the remaining gain is small.
5. **Whole missing dates (`dates10`):** no material downstream difference (fill differences within about 0.001); the main effect of #73 is correct representation and honest warnings, not a measurable outcome change in this setting.
6. The signs of the fill and inventory differences are the same in all three seeds for every method in `random10` and `gaps14x3` (see `per_seed`), except small ets inventory differences that change sign.

## What it does not support
* That corrected forecasting "improves inventory outcomes" in general: it is mixed for robust_ma28 and depends on the ordering rule and on the service level the rule happens to produce.
* Anything about real pharmacies, real missing-data rates, censoring handling, or selecting a forecaster or a production policy.
* Total expiry as an outcome (dominated by shared starting stock) or the specialty slice as more than exploratory.

## Review
Independent Opus 5.5 methodology review (read-only): sound for development-evidence conclusions with required changes, all made here: the known-mean fallback sensitivity, per-seed reporting, the "by construction" statements, the cap-induced-bias explanation for robust_ma28, and conditional wording of the intervals. Suggested but not done: a z-sweep so previous and corrected can be compared on a fill-versus-inventory curve, and a test that pins the target alignment.
