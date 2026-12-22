# How missing, zero and invalid demand is represented through the pipeline

Audit of the code as of this change; synthetic data only. "Unknown" means no usable observation; it is never zero.

| Question | Finding | Evidence |
|---|---|---|
| Genuine zero demand | An explicit row with `demanded = 0`. The synthetic generator writes one row per series per day, so zeros are rows. | `synth.py`, `api/repo.py::import_dataset` |
| Missing observation | An absent row (the database cannot hold NULL here). | `models.DemandDaily`: `demanded`, `dispensed` are NOT NULL integers |
| Non-finite or negative values | Cannot be stored: integer columns and `CHECK (demanded >= 0 and dispensed >= 0 and dispensed <= demanded)`. The only import path (`import_dataset`) converts with `int(...)`, which raises on NaN. In-memory frames outside the database are not validated. | `models.py`, `repo.py` |
| Date missing for some series | NaN in the wide forecast matrix (pivot). The forecasters treat NaN as unknown after #72 (before it, `robust_ma` turned it into a large value, `ets_weekly` lost its level, Croston counted a zero interval). | `forecast.wide_demand`, #71, #72 |
| Date missing for every series | Before this change: no row at all, so rolling windows, weekday factors and the 364-day seasonal lag counted rows and silently compressed time. Now `wide_demand` reindexes to a complete daily calendar, so such a date is an all-NaN row. Complete data is unchanged. | `tests/test_missing_dates.py` |
| Trailing window for a recommendation | `recommend.compute` uses the last 28 **recorded** rows (`s.iloc[-28:]`), a deliberate property of the active policy that is not changed here: with unrecorded days the window reaches further back in calendar time. `readiness` already measures a calendar window and warns; the explanation now also lists missing information when the 28 recorded days span more than 28 calendar days. Recommendation quantities are unchanged. | `reco_explain.explain_calc`, `reco_readiness.assess` |
| Insufficient history | `compute` raises no error for short history; explanation reports fewer than 28 observed days as missing information; readiness warns below 21 observed days in the window and blocks at zero. No demand rows at all: no recommendation is created (explanation "unavailable"). | `reco_explain`, `reco_readiness` |
| Stock-out censoring | `dispensed < demanded` marks served-short days and the forecast and policy use `demanded` (the recorded request). Censoring therefore affects the estimate only if unserved requests are not recorded; readiness reports days with zero stock or unmet demand. The generator has such days on 1.6% of series-days. | `reco_readiness` check `stockout_censoring`; #71 |
| Evaluation | The closed-loop replay simulates complete series; it has no missing observations (downstream effects of gaps are in `docs/missing-data-downstream.md` when available). | `reco_longitudinal.py` |

## Data contract question for the owner
This audit treats an absent demand row as unknown, matching readiness ("days without a record are not treated as zero demand"). If a real feed omitted zero-demand days, absent would mean zero and the calendar reindex would then understate demand. Confirm the contract before connecting any real feed.
