# Forecast robustness to missing and censored observations (development evidence)

Script `experiments/forecast_robustness.py`, results `docs/results/forecast_robustness_development.json`, tests `tests/test_forecast_robustness.py`. Synthetic data, development seeds 9201-9203 only (30 medications x 3 locations, 6 slow movers, 730 days), horizon 7 days, one origin per 7 days from day 120. No validation, hold-out or fresh seeds were used, no parameter was tuned, no method was selected, and **no active forecasting or recommendation policy was changed.**

## Question and design
How do the forecasters in `forecast_methods.py` behave when the observed demand series is imperfect? Observation scenarios built from the clean `demanded` series: 10% of days unknown (NaN) and the same days set to zero; three 14-day gaps per series, unknown and as zero; the generator's own `dispensed` series (demand censored by stock-outs, 1.6% of days); and a stress case where on 10% of days only half the demand was seen. Methods are causal (a forecast at day t uses days up to t). The forecast is always scored against the **true** mean demanded over the next 7 days from the clean series, never against the corrupted series it was built from. Missing observations are unknown, never zero; the as-zero scenarios exist only to show what that mistake costs. Experiment-local NaN-aware variants of ETS and TSB are included to show that the defects below are fixable; production code was unchanged in the analysis (PR #71) and is corrected in #72 (see the addendum).

Metrics: availability (share of origins with a forecast), mean absolute error in units/day, relative bias (sum of errors / sum of targets; negative = under-forecast), WAPE, under-forecast share. WAPE and relative bias are ratios of sums and are used descriptively; for the zero-heavy specialty group the absolute error in units is the primary number. Three seeds give a rough view of consistency (per-seed biases are in the JSON); no confidence intervals or significance tests are claimed, and the series within a seed are not independent.

## Findings (regular items, 3 seeds pooled; specialty in the JSON)
| Scenario | Method | Availability | MAE (units/day) | Relative bias |
|---|---|---|---|---|
| clean | ma28 | 1.00 | 1.442 | -0.005 |
| clean | robust_ma28 | 1.00 | 1.394 | -0.013 |
| clean | ets a=0.1 | 1.00 | 1.433 | -0.006 |
| 10% days unknown | ma28 | 1.00 | 1.461 | -0.005 |
| 10% days unknown | **robust_ma28** | 1.00 | **2.640** | **+0.205** |
| 10% days unknown | **ets a=0.1** | **0.90** | **2.013** | -0.005 |
| 10% days unknown | ets a=0.1, NaN-aware (local) | 1.00 | 1.446 | -0.006 |
| 10% days unknown | sba / tsb | 1.00 | 1.838 / 1.681 | -0.127 / -0.085 |
| same days filled with zero | ma28 | 1.00 | 1.709 | -0.103 |

1. **Treating unknown as zero costs about 10% of demand** for every level method (relative bias -0.10 for ma28, ets and robust_ma28 at 10% missing; -0.06 to -0.08 for three 14-day gaps), consistently across the three seeds.
2. **`robust_ma` turns unknown days into large demand (confirmed defect).** It clips with `W.where(W <= cap, cap)`; a NaN fails the comparison and is replaced by the cap (trailing median x 2.5 + 8 units). With 10% of days unknown the forecast is biased **+21%** (regular) and **+122%** (specialty: a cap of at least 8 units against typical demand under 1). This is the method that validation selected at h = 7 in the original benchmark.
3. **`ets_weekly` loses the forecast on unknown days and resets its level (confirmed defect).** The level becomes NaN, the forecast is unavailable (90% availability), and the next known day restarts the level from a single day, which raises the error of the forecasts that remain available (MAE 2.01 vs 1.43). The NaN-aware variant removes both effects.
4. **Croston/SBA/TSB treat unknown days as zero demand intervals** (SBA's results with unknown days are identical to the as-zero scenario), giving -9% to -13% bias. A NaN-aware TSB recovers (bias +1.4%, MAE 1.47).
5. **`moving_average` (ma28) is the only production method that already ignores unknown days** and degrades little (MAE 1.461 vs 1.442).
6. **Stock-out censoring** (the `dispensed` view) lowers forecasts modestly in this generator: regular bias -0.018 vs -0.005 (ma28), specialty -0.096 vs -0.002, because stock-outs are rare (1.6% of days) under the baseline policy. The stress case (10% of days halved) gives -0.056 (regular) and -0.070 (specialty) for ma28. Intermittent items are the most exposed. Note that in the application the demand series is the recorded demanded quantity, not dispensed, so censoring enters only where requests that were not served are not recorded.
7. Clean-data accuracy differences between methods are small (regular MAE 1.39 to 1.46); this analysis is about robustness, not a method ranking.

## What this does not show
Downstream inventory consequences (fill, mean stock, expiry, unmet demand) were **not measured here**: the closed-loop replay would need each forecaster plugged into the policy, which is a separate, larger change. Lead-time variability is not part of this experiment. Missingness here is random or in fixed-length gaps; real missingness may be related to demand. Whole missing dates (rows absent from every series) do not appear as NaN in the pivot at all; the windows then span more calendar days, which is not tested. One generator, three seeds, development role only. No claim about real pharmacy data.

## Recommendation (not implemented)
Make `robust_ma`, `ets_weekly` and the Croston family explicitly NaN-aware (skip unknown days) in a separate change, with the characterization tests in `tests/test_forecast_robustness.py` flipped from "known defect" to "fixed", and decide separately whether any validation-selected method choice should be revisited. The owner should confirm that production data can contain unknown days before this is prioritised.

## Addendum: NaN-aware forecasters (fix/forecast-nan-aware)
`robust_ma`, `ets_weekly` and the Croston/SBA/TSB estimators now skip unknown days: `robust_ma` keeps NaN instead of replacing it with the clipping cap; the ETS level and the Croston/TSB state are left unchanged on an unknown day. On complete data the outputs are identical to before (checked frame-for-frame on a synthetic panel including an intermittent series), so registered models, router fingerprints and the active policy are unaffected; only series with unknown days change. The same experiment re-run on the fixed code (`docs/results/forecast_robustness_development_after_nan_fix.json`, earlier results kept) gives, with 10% of days unknown (regular items): robust_ma28 MAE 1.410 / bias -0.013 (was 2.640 / +0.205), ets availability 1.00 / MAE 1.446 (was 0.90 / 2.013), SBA bias -0.036 (was -0.127), TSB MAE 1.473 (was 1.681). The production methods now equal the experiment-local NaN-aware variants. Unknown-as-zero scenarios are unchanged by design. Same limits as above (development seeds, three seeds, descriptive). Whether a validation-selected method choice should be revisited is not decided here.

### Review notes (independent Opus 5.5 correctness review of #71 and #72)
Confirmed: complete-data results are unchanged (now pinned by `tests/test_forecast_complete_data_identity.py`, which compares with the replaced implementations on five panels including all-zero, constant, leading-zero and single-column series); the target never uses corrupted input; the document's numbers match the result files. Behaviours of the corrected methods that the review found and that are accepted, not hidden:
- **Stale carry.** An unknown day leaves ETS and TSB state unchanged, so if a series stops being recorded the last level is carried indefinitely (the old code returned NaN for ETS and decayed TSB towards zero by treating the days as zeros). There is no staleness signal in the forecaster; readiness and the calendar-complete input (#73) are where a long gap becomes visible.
- **Availability.** `robust_ma` needs 14 known days in its 28-day window, so below about 50% known days it returns no forecast (as `moving_average` does with its own minimum).
- **Croston/SBA before the first demand** return 0.0, whereas TSB and ETS return NaN; unchanged by this fix.
- **Meaning of unknown.** Skipping unknown days is right for missing at random; if an absent row actually means no demand, it over-forecasts intermittent items. The owner must define the ingest rule.
- Ties (error exactly 0) are not counted as under-forecast in `under_forecast_share`.
