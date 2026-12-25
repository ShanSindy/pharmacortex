# Guided lookup: metric definitions

All views are read-only, computed from the loaded synthetic snapshot as of its data date. Denominator: the medications of the chosen location (or the one
chosen medication; the answer then starts "<id> only:"). A medication that cannot be assessed is named with the reason and is outside every count.

| View | Definition | Excluded from the count (and named) | Freshness | Limits |
|---|---|---|---|---|
| Inventory and cover | On hand on the data date; cover = on hand / mean demand of the last 28 records | No inventory record; cover withheld for stale or patchy demand or expired lots | Inventory dated the data date | Estimate, not an observation |
| Low stock | Cover < the supplier's observed 90th-percentile lead time | No inventory or demand; stale, patchy or no recent demand; expired lots; fewer than 3 received orders | As above | Lead time over all receipts. Recorded zero stock is always listed. Open orders shown, not added |
| Cover above a chosen threshold | Cover > the days the user selects (starts at 30, an illustration) | As above | As above | Not a finding of excess stock. Lead time and the 30-day expiry position are shown beside it |
| Stockout exposure | Simulated probability within 7 days, flagged at the alert threshold | Evidence checks fail, or no recent demand | Recent demand within the readiness limits (a day or two may be missing) | Simulation estimate |
| Expiry exposure | Units in lots expiring within 30 days that recent demand would not use, first-expiry-first-out; flagged at 5 or more | No lot snapshot, snapshot over 7 days old, lots not covering stock (a risk already found in partial lots is listed and marked), stale demand | Lot snapshot at most 7 days old | Recorded lots are also listed |
| Recorded waste | Units recorded as expired in the window; also by whole 30-day period | None | Records up to the data date | No record is not proof of no waste. Cost uses the current catalogue price |
| Open purchase orders | Orders with no receipt; days past expected | None | As recorded | A missing receipt does not prove non-delivery |
| Supplier fulfilment | Of orders that fell due in the window: received by the expected date / all due. Fill = received / ordered, over received orders | Orders due on the data date | Window chosen by the user | Short deliveries can count as on time |
| Supplier lead time | Receipt date minus order date: shortest, median, p90, longest | Suppliers with fewer than 3 received orders | As above | Outstanding orders are not in it, so long delays are understated |
| Forecast availability | Medications with a computed forecast | No demand, stale demand, not computed, dates differ | Demand up to the data date | Forecast, not observation |
| Recommendation readiness | The data-readiness checks run on current data | None (missing records make an item "not ready") | Current snapshot | Limits are configurable assumptions |
| Completeness | Demand days of 28, inventory on the data date, lot coverage | None | Current snapshot | A present record can still be wrong |

Not available from the current records: inventory age (lots have no receipt date), and anything about patients, prescriptions or clinical use.
