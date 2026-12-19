# Replenishment recommendation: outcome replay (synthetic)

What this measures: whether following `recommend()` (src/pharmacortex/recommend.py) leaves a location better supplied over the next 21 days than two simple rules,
using the demand and order receipts that actually followed in the simulation. Code: `src/pharmacortex/reco_eval.py`; run: `PYTHONPATH=src python experiments/reco_replay.py`
(about a minute; writes `docs/results/reco_replay.json`); tests: `tests/test_reco_eval.py` (exact simulator arithmetic, determinism, no use of future demand in decisions).

## Method
- Cases: every location x medication at five as_of days (400, 460, 520, 580, 640 after 2025-01-01) on three fresh seeds (9101-9103; not used by any other evaluation here), 1,350 cases.
- Each policy decides from `Snapshot(ds, as_of)` only (data up to as_of) and proposes one order. Policies: `no_order`; `naive_cover` (order up to mean demand over supplier lead time plus the 7-day review period, no safety stock, no shelf-life cap); `recommended`.
- Replay: stock on hand at as_of; orders already open arrive on their true receipt dates; the new order arrives after the supplier's nominal lead time (rounded, at least 1 day); the true demand of the next 21 days is served day by day.
- Metrics: fill rate (units served / units demanded), share of cases with any unmet demand, share of cases with an order, mean units ordered per case, mean ending stock in days of demand.

## Result (pooled, 1,350 cases, one run, no tuning)
| Policy | Fill rate | Cases with unmet demand | Cases with an order | Units ordered per case | Ending stock (days) |
|---|---|---|---|---|---|
| no_order | 0.737 | 0.696 | 0.000 | 0.0 | 5.9 |
| naive_cover | 0.757 | 0.696 | 0.160 | 4.3 | 5.9 |
| recommended | 0.767 | 0.687 | 0.098 | 6.9 | 5.9 |

Reading it: the recommendation serves about 3 points more of the demand than ordering nothing and 1 point more than the naive rule while ordering in fewer cases (9.8% vs 16%); ending stock is no larger, so
the gain is not bought with extra stock in this replay. The differences are small, from one dataset family and one run; they are not a confidence interval.

## Limitations (read before quoting any number)
- **One-shot stress, not a service level.** The simulated world keeps placing its own replenishment orders after as_of; the replay excludes them (including them would double-count orders the policy would have displaced). That is why about 70% of cases show unmet demand under every policy; absolute fill rates here are not what a pharmacy would see. Only the comparison between policies is meaningful.
- Nominal lead time for the new order (real lead times vary); no expiry or waste, no partial fills, one order per case, one 21-day horizon, three seeds of one synthetic generator.
- Order quantities are small relative to demand because the recommendation orders only when the stockout probability or the lead-time position triggers it (`recommend.py`).
- Synthetic benchmark. It shows how the method behaves on simulated data; it is not evidence of performance on real pharmacy operations, and says nothing about clinical matters. Advice stays advisory and human reviewed.
