# Recommendation data readiness

`src/pharmacortex/reco_readiness.py` (`assess(snap, loc, med, config)`) reports whether the inputs of a replenishment recommendation are present, recent and
consistent. It is a **report**: it never changes or blocks a recommendation, and a person still reviews every one.

State: `ready`, `ready_with_warnings`, `not_ready` (any blocking check). Each check has a status (`ok`, `warning`, `blocking`, `unknown`), a detail and its
**effect on reliability**.

| Check | Blocking | Warning | Note |
|---|---|---|---|
| inventory_observation | none on/before as-of; invalid value; older than `max_inventory_age_days` | | missing is not zero |
| demand_history | no rows; negative/missing values | fewer than `min_history_days` observed days in the 28-day window; more than `max_missing_fraction` of days without a record | a recorded zero stays a zero; a missing day is never zero |
| stockout_censoring | | more than `max_censored_fraction` of window days with no stock or unmet demand | observed demand understates true demand on those days |
| supplier_lead_time | item not in catalog | fewer than `min_lead_receipts` completed receipts (policy assumes 5 days) | |
| outstanding_orders | open order with missing/negative quantity | open order more than `overdue_order_days` past expected date | the policy counts open orders as arriving |
| expiry_information | | no lot record, or snapshot older than 7 days | expiry risk cannot be assessed, not assumed safe |
| forecast_uncertainty | | coefficient of variation above 1 | `unknown` when mean demand in the window is zero |

Limits are `ReadinessConfig` fields (validated: finite, non-negative, fractions in [0, 1]). Defaults are conservative choices tied to the policy's own windows
(1 day inventory age because the data are daily, 21 of 28 demand days, 3 receipts as in `Snapshot.lead_stats`); they are **assumptions for the owner to set**, not
pharmacy standards, and no universal freshness threshold is claimed. Tested on synthetic fixtures only (`tests/test_reco_readiness.py`, 17 tests).

Not included yet: wiring into the API, UI or explanations (`reco_explain` already lists its own missing information); a per-item batch report. Dataset-level
checks (unit consistency across systems) need a real data contract and are out of scope for synthetic data.
