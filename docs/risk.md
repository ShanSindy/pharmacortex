# Stockout risk: investigation and improved detector (synthetic data)

Outcome: any recorded stockout day within 7 days of the snapshot. 3 seeds x 36 items x 3 locations, weekly snapshots; thresholds selected on VALIDATION (F2, recall-weighted because a missed stockout costs more than a false alert), test reported once. Base rate: 10.3% validation, 3.9% test (the test window has far fewer stockouts, so precision falls for every method). Raw: `docs/results/stockout_benchmark.json` (current), `stockout_benchmark_v1_no_reorder.json` (first probabilistic attempt, kept).

## Why the original detector was weak
The cover rule compares days of cover with the next replenishment wait. It (1) ignores that the reorder policy keeps placing orders inside the horizon, (2) treats a late purchase order as if the schedule still held, (3) has no notion of demand variability, supplier delay distribution or partial fills, and (4) uses a spike-contaminated trailing mean. Its precision was 0.20 on the previous test window.

## Improved method (`src/pharmacortex/risk_prob.py`)
Seeded Monte Carlo (400 paths; RNG derived from snapshot date, location and item, so results are reproducible and independent of any LLM): negative-binomial daily demand around a spike-clipped trailing mean; open purchase orders arrive at expected date + resampled delay and deliver qty x resampled fill (recent supplier history weighted 3x to capture disruptions; overdue orders condition on already being late); an (s, S) reorder policy is inferred from the series' own past orders (inventory position before and after each order; recovered within 25% in a test) and replayed inside the horizon with resampled lead times. Only data on or before the snapshot date is used (tested by corrupting future rows). Inputs assumed: policy is stable, lead times are drawn from history.

## Results on the test window (n = 4,860 series-snapshots, 190 stockouts)
| detector | precision | recall | F1 | alerts / location-week |
|---|---|---|---|---|
| cover rule, default buffer | 0.167 | 0.426 | 0.24 | - |
| cover rule, buffer tuned on validation (3 d) | 0.154 | 0.589 | 0.245 | 5.4 |
| probabilistic v1 (no reorder, no spike clipping), p >= 0.15 | 0.149 | 0.705 | 0.246 | - |
| **probabilistic v2, p >= 0.15 (chosen on validation F2)** | **0.224** | **0.653** | 0.333 | 4.1 |
| probabilistic v2, p >= 0.35 (best validation F1, for comparison) | 0.385 | 0.421 | 0.402 | - |

Calibration (Brier, test): v2 0.031 vs constant base-rate 0.042 vs v1 0.067. Reliability is reasonable: predicted 0.07 -> observed 0.065; 0.29 -> 0.17; 0.50 -> 0.34; 0.69 -> 0.61; 0.85 -> 0.91 (somewhat over-predicting mid-range, i.e. conservative).
Operational reading: at the validation-chosen threshold roughly 1 in 4-5 alerts precedes a stockout (vs 1 in 6.5), while about 35% of stockouts are still missed. The rule would raise 5.4 alerts per location-week; v2 raises 4.1.

## Residual weaknesses (not fixed)
- Precision stays low in absolute terms (0.22); tuned on a window with 2.6x the test base rate, so thresholds do not transfer across regimes (a re-tuning/monitoring requirement for any deployment).
- Per-class positives in test: allergy 94 and specialty 75 of 190; all other classes have 2-8 positives, so their precision/recall are not estimable (respiratory: 3 positives, none caught).
- Intermittent specialty items: recall 0.44, precision 0.16 (75 positives); allergy: recall 0.88, precision 0.27 (94 positives).
- The policy inference assumes the (s, S) rule that generated the data; real ordering is messier.
- Demand shocks (anomaly spikes) inside the horizon cannot be anticipated. Supplier disruption onset is only visible after the first late order.

## Decision
Use v2 probability (threshold 0.15 chosen on validation) as the stockout alert, always displayed with its probability and assumptions; keep the cover rule as an explainable cross-check. Advisory only; humans decide orders.

## Addendum 2026-12-13: why test precision is low (development-data investigation)
Results above are preserved. `experiments/stockout_investigation.py` (`docs/results/stockout_investigation.json`) uses development seeds 2026 and 11, fortnightly snapshots in the train and validation periods only (test windows untouched), in 8-week blocks:

- Precision at the production threshold (0.15) tracks the stockout base rate almost exactly: correlation 0.94 across blocks; base rate ranges 1.3%-11.0%, precision 0.08-0.50.
- Ranking quality is comparatively stable: ROC AUC 0.83-0.92 in 8 of 9 blocks (0.67 in the block with a 1.3% base rate and ~11 positive series-weeks, where the estimate is noisy).
- Rolling isotonic recalibration fitted on earlier blocks does not improve the Brier score (0.0391 raw vs 0.0396 recalibrated).

**Conclusion.** The weak test precision (0.224 at a 3.9% base rate, vs 0.458 on validation at 10.3%) is mainly a base-rate effect of a fixed threshold in a low-stockout season, not a collapse in discrimination. No model or threshold change was made: tuning the threshold to the test season would be fitting to the test set, and isotonic recalibration did not help on development data. The product communicates alerts as probabilities with the measured precision ("about 1 in 4-5 alerts preceded a stockout"), keeps a human in the loop, and lists this as a limitation. A season-aware alert budget (top-k per location-week) is a possible future change and would need its own frozen evaluation.
