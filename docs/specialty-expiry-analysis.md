# Why the current and review-aware policies expire far more than naive cover on intermittent items

Phase 3 analysis. **Development seeds 9201-9203 only** (extended 365-day replay, day 307, 324 cases = 270 regular + 54 intermittent "specialty" items from `slow_movers=6`); exploratory; nothing is adopted and the default policy is unchanged. Code: `experiments/reco_expiry_decomposition.py` (result `docs/results/reco_expiry_decomposition_development_slow6.json`, per case and per slice); the replay now records which expired units came from the starting stock (`Trace.expired_start`; the existing outputs are unchanged).

## Is it a simulation defect?
No defect found. Inventory is conserved exactly in every case and policy: start + received = sold + expired + ending (maximum absolute residual 0 over 1,620 case-policy runs), and demand = sold + unmet. Lots expire first-expiring-first-out; unit tests for the split and conservation are in `tests/test_expiry_decomposition.py` (random cases).

## Starting-stock waste versus replenishment-generated waste (units per case)
| Slice | Policy | Fill | Mean on hand | Expired | from start | from replenishment | Orders | Cases with replenishment expiry |
|---|---|---|---|---|---|---|---|---|
| specialty (n=54) | naive cover | 0.729 | 4.3 | 0.09 | 0.04 | 0.06 | 33.9 | - |
| | current default | 0.846 | 9.5 | 2.83 | 0.04 | **2.80** | 13.2 | 21 |
| | review-aware z=0 | 0.785 | 5.4 | 0.15 | 0.04 | 0.11 | 33.5 | 3 |
| | review-aware z=1.64 (candidate) | 0.894 | 10.6 | 2.91 | 0.07 | **2.83** | 16.0 | 21 |
| other (n=270) | naive cover | 0.913 | 46.1 | 1.97 | 1.97 | 0.00 | 51.2 | - |
| | current default | 0.880 | 66.9 | 2.64 | 1.97 | 0.68 | 26.4 | 9 |
| | review-aware z=0 | 0.960 | 65.7 | 2.09 | 1.97 | 0.12 | 51.5 | 3 |
| | review-aware z=1.64 | 0.980 | 88.0 | 2.62 | 1.97 | 0.66 | 49.2 | 8 |

Specialty waste is almost entirely replenishment-generated (starting stock is about 0.04 units per case: those items start with roughly nine days of cover). For regular items most expiry (1.97 of 2.0-2.6) is starting stock shared by every policy, including "no order"; the policies differ by 0.1-0.7 units.

## Which mechanism (exploratory; not causal evidence about actual pharmacies)
Reviewed: forecast bias, order quantity, safety stock, trigger, lead times, review interval, remaining shelf life, lot allocation, outstanding orders, intermittency.
- **Forecast bias: not the cause in aggregate.** Forecast demand over the policy's horizon divided by the demand that followed is 1.00 (specialty) and 1.01 (other) at all decisions. At the decisions that order it is 1.11-1.16 for specialty items (orders follow a recent spike, an expected selection effect), similar for z=0 (1.11) and the others, so it does not separate the policies.
- **Safety stock sizing is the most likely cause in these synthetic runs (supported by a controlled comparison, not proven for real pharmacies).** At specialty orders the default and the candidate carry a safety stock of 8.2 units, about equal to the expected demand over the horizon (8.4 units), because lumpy demand makes the 28-day variance estimate large (variance is floored at the mean). With z=0 the mean order is 5.3 units; the default's is 15.0 and the candidate's 13.1. Waste falls from 2.8 to 0.1 units per case when only z changes, with the review-aware trigger kept, so the trigger is not what creates waste. Orders for specialty are placed 13-16 times a year by the default and candidate against 33-34 by naive cover and z=0: fewer, larger, lumpier orders.
- **Shelf-life cap: never binding** here (0 % of orders capped); the existing cap of half the shelf life of forecast demand is far above what intermittent items need.
- **Lead times, review interval, outstanding orders, lot allocation:** identical across policies by construction (shared realizer, weekly review, first-expiring-first-out); the pipeline is included in the position by all policies. No difference found that points elsewhere.
- Diagnostic ceiling: for each received order the units exceeding the demand that arrived while its lot was alive: 11.4 (default) and 10.2 (candidate) against 2.8 (naive) and 3.6 (z=0) units per case. It ignores other stock and is a ceiling on avoidable waste, not a measure.

## Service versus waste (specialty slice, per case)
Against naive cover: the default buys +0.117 fill for +2.74 expired units and +5.2 on-hand units; z=0 +0.056 fill for +0.06 expired and +1.1 on-hand; the candidate +0.165 fill for +2.82 expired and +6.3 on-hand. Moving from z=0 to the candidate buys +0.109 fill for +2.76 expired units: about 25 expired units per 1.0 of fill (0.25 per percentage point) on these items. Whether that is worth it is an owner decision about the price of waste and of a stockout; no weight is assumed. Synthetic unit cost differs by item, and value-weighted waste was not computed here.

## Reading the numbers precisely
The table separates **total** expired units per case (the "Expired" column) from the part generated by replenishment. Specialty totals: naive 0.09, z=0 0.15, default 2.83, candidate 2.91; replenishment-generated parts: 0.06, 0.11, 2.80, 2.83. Fill: naive 0.729, z=0 0.785, default 0.846, candidate 0.894. Nothing here promotes z=0 or the candidate, and nothing here is a demand-sensitive production policy: z=0 trades 0.061 specialty fill for 2.7 fewer expired units against the default, and the candidate buys 0.048 fill over the default for 0.08 more expired units; both are development results on 54 non-independent cases.

## Limits
Development seeds only, six intermittent items per seed at three locations (n=54 cases that share items, so they are not independent; no interval is claimed); the lot shelf-life assumption (35-90 % of catalog shelf life) and the generator are synthetic; waste concentrates in few cases (21 of 54 cases carry all replenishment waste for the default); the horizon cuts off at day 365, so waste of ending stock is not counted. These findings are mechanisms found by looking at the data, to be tested, not confirmed.

## Implication for candidate selection
A candidate with z=0 removes the specialty waste at the cost of specialty service (0.785 versus naive's 0.729 and the default's 0.846). A selection rule that treats intermittent items separately (for example capping safety stock for items with intermittent demand) is a hypothesis for a new candidate, which would need its own development, then fresh validation; it is not proposed as a change here.
