# Evidence states: why there is no figure

A figure that the records cannot support is not shown as zero, and the item is not dropped from a list in silence. The risk, anomaly and forecast
responses name each such item with a state and a reason (`claims.py`).

| State | Meaning | Example |
|---|---|---|
| (a number, including 0) | Assessed from records that pass the checks | No stock on hand and no lots: nothing can expire |
| `missing_data` | A record the calculation needs does not exist | Stock on hand with no lot record; no demand rows |
| `insufficient_history` | Too few observed days | Fewer than 21 demand days; fewer than 28 for anomalies |
| `stale_data` | The newest usable record is too old | Recent demand missing beyond the readiness limit and the latest record over 1 day old; lot snapshot holds stock that has since expired |
| `incomplete_data` | Records exist but have gaps | Days without demand rows; some stock on hand has no lot record |
| `not_applicable` | The calculation has no meaning here | Stockout probability with no recent demand |
| `not_assessed` | The calculation was blocked or returned nothing | A blocking readiness check; a non-finite forecast |

Notes and limits:

- `check_first` marks a stockout or expiry item whose unreliable calculation still crosses the alert line. No figure is shown for it.
- An anomaly that was found is listed even when days are missing; an item with none found and two or more of the last 14 days missing is `incomplete_data`.
- The assistant's raw read-only tools still return bare values; its verifier and fallback apply these rules.
- An expiry risk found in the recorded lots is listed even when some stock has no lot record (`partial: true`): read it as incomplete.
- A lot snapshot more than 7 days old is `stale_data`: it cannot show that nothing is expiring, because later receipts are not in it. An item whose raw
  calculation still crosses the alert line is named to check first.
- An anomaly found while recent demand is patchy is listed with `partial: true`: there may be others on the unrecorded days.
- A probability below 1% or above 99% is shown as `<1%` or `>99%`; a simulation cannot show certainty.
- Permission-restricted data: these views have no per-location or per-row restrictions (every signed-in role can read them). A refused request is shown as an error, never as an empty list.
- Counts on the overview cover assessed items only and say how many were not assessed.
- The thresholds (21 of 28 days, 1-day age) are the readiness defaults, configurable assumptions rather than pharmacy standards.
