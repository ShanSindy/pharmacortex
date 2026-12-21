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

## Longitudinal (closed-loop) replay - development scenarios
The one-shot replay above cannot say how a policy behaves when it keeps deciding. `src/pharmacortex/reco_longitudinal.py` (pure engine) and
`reco_longitudinal_eval.py` (bridge to `Snapshot` and the same three policies) replay 84 days with a decision every 7 days (day 0 included):
realized demand is served from stock (unmet demand is a lost sale), earlier orders arrive after their **realized** lead time and fill (3x lead and
60% fill inside the supplier's disruption windows, as in `synth.generate`), repeated decisions see the orders they already placed and the receipts
that have happened. Run: `PYTHONPATH=src python experiments/reco_longitudinal.py` (about 4.5 minutes; writes `docs/results/reco_longitudinal.json`
including per-case rows). Tests: `tests/test_reco_longitudinal.py` (engine arithmetic: arrival before/after demand, open orders, partial fill, zero
demand, stockout runs, repeated decisions, variable lead times, conservation, determinism, no future information in the Observation) and
`tests/test_reco_longitudinal_eval.py` (shared starting state, snapshots contain nothing after the decision day, replacing future demand does not
change earlier decisions, supply realization is independent of the policy).

Starting conditions are identical for every policy of a case (stock at t0, the orders already in transit with their true arrival, the same history).
A policy sees history up to the decision day plus its own orders and receipts so far; it never sees future demand, nor the lead time or fill of an order
still in transit. Lead time and fill for an order placed on day d come from randomness keyed to (seed, location, medication, start, d), so all policies face
the same supply behaviour. The Snapshot also filters demand by date itself, so the bridge's own truncation is a second guard that the tests cannot isolate.

### Result: development scenarios (seeds 9201-9203, starts at day 419 and 538, 540 cases, one run, no tuning)
| Policy | Fill rate | Cases with a stockout day | Stockout days per 100 | Mean longest stockout (days) | Mean units on hand | Orders per case | Units ordered per case |
|---|---|---|---|---|---|---|---|
| no_order | 0.224 | 0.948 | 73.0 | 50.5 | 29.4 | 0.00 | 0.0 |
| naive_cover | 0.928 | 0.900 | 8.1 | 3.6 | 64.1 | 9.79 | 649.5 |
| recommended | 0.899 | 0.909 | 10.5 | 4.4 | 81.0 | 5.13 | 647.3 |

Reading it, honestly: with repeated decisions the current recommendation does **not** beat the naive cover rule here. It has about 3 points lower fill, more stockout
days and a longer longest stockout, while holding about 17 more units on hand and ordering about half as often for the same total units. The direction is the same on
each of the three seeds (fill 0.871/0.900/0.924 vs 0.904/0.930/0.948) and naive cover has less unmet demand in 352 cases against 146 (42 ties). This contrasts with the one-shot result
above, where the recommendation was slightly ahead; the one-shot design could not show the effect of triggering late and then ordering in larger batches, which is the likely mechanism (not yet tested).
No policy change is made in this PR.

### Limitations
- Synthetic data from one generator; three seeds, two start days per seed and 90 location-medication pairs per seed. Cases from the same pair and seed are not independent, and no
  confidence interval is reported here (a paired, cluster-aware interval belongs to the evaluation methodology work). Do not read the third decimal.
- These are development scenarios. They are not a hold-out: anything tuned against them must be confirmed on fresh seeds.
- The world's own (s, S) reordering is replaced by the evaluated policy, so the levels are not a service level of any real pharmacy. No expiry or waste yet (stacked follow-up); lost sales rather than backorders; one order per decision.
- Lead-time noise is the generator's own normal model with its disruption windows; the policies estimate lead time from history that includes those windows.

## Evaluation roles and comparison methodology
**Roles.** Scenario seeds have a role, and the role decides what a result may be used for:
| Role | Seeds | Use |
|---|---|---|
| development | 9201-9203 | already examined (they exposed the closed-loop problem); used to find problems and debug, never to claim a result |
| validation | 9301-9303 | choose between candidate policies and fix their parameters; may be run repeatedly |
| hold-out | 9401-9403 | sealed. Evaluate **one frozen** policy, once, after all choices are made. `experiments/reco_longitudinal.py --role holdout --final-holdout` is required and refuses to overwrite an earlier hold-out file. Not run for any policy yet |

(The one-shot replay seeds 9101-9103 are a separate, earlier experiment.)

**Hard invariants and safety invariants are not statistics.** They are tests that must pass on every build: stock conservation, no unmet demand counted as served, no future data in what a policy reads
(`tests/test_reco_longitudinal*.py`); recommendations stay advisory and human-reviewed, with inputs/reasons/assumptions recorded (`tests/test_recommend.py`, `tests/test_api.py`).

**Comparative performance** is a paired comparison (`src/pharmacortex/reco_stats.py`, `experiments/reco_compare.py`):
- Pairing: every policy is replayed on the same starting state, demand and supply realization, so the difference is computed within each case.
- Dependence: cases are not independent. The default unit is a cluster of one seed + location + medication pair (its two start days share a demand process); sensitivity clusters group by seed + medication and by seed + supplier
  (shared disruption windows). The bootstrap resamples whole clusters (4,000 resamples, percentile interval, fixed random seed), never single cases or days. Fewer than 20 clusters reports `insufficient_evidence`
  instead of an interval; 20 is a conservative guard on whether a percentile bootstrap says anything, not a statistical rule.
- Verdicts: `a_better` / `b_better` only when the interval excludes zero, otherwise `inconclusive`. For trade-off quantities with no inherent good direction (stock on hand, order count, units ordered) the verdict is `a_lower` / `a_higher`.
  No significance claim is made beyond that, no multiple-comparison correction is applied across the metrics (read the table as descriptive), and no performance threshold is invented.
- Operational trade-offs are reported next to outcomes (fill, stockout days, stock held, orders, units ordered, expired units), not collapsed into one score.

**Quality-gate status: report, not enforce.** The model registry gate still checks forecast quality only. A gate on recommendation quality would need a target someone has chosen for a real reason (an acceptable stockout rate,
an acceptable amount of stock held); there is no such target in this repository, and the synthetic world cannot supply one. `reco_compare.py` is therefore a reproducible comparison report. If a gate is wanted later,
it should be defined as "not worse than the incumbent policy on validation scenarios by more than a margin the owner chooses", evaluated with this machinery, and the margin written down before it is run.

### Existing recommendation vs naive cover, paired (recommended minus naive_cover; pair clusters; 270 clusters, 540 cases)
| Metric | Development (9201-9203) | Validation (9301-9303) |
|---|---|---|
| Fill rate | -0.029 [-0.036, -0.022] | -0.030 [-0.038, -0.022] |
| Share of cases with a stockout | +0.009 [-0.011, +0.030] (inconclusive) | +0.030 [+0.007, +0.052] |
| Stockout days per case | +2.04 [+1.58, +2.48] | +1.44 [+0.88, +1.99] |
| Mean units on hand | +17.0 [+15.1, +19.0] (higher) | +16.8 [+15.1, +18.5] (higher) |
| Orders per case | -4.66 [-4.78, -4.54] (lower) | -4.59 [-4.73, -4.46] (lower) |
| Units ordered per case | -2.1 [-10.3, +6.1] (inconclusive) | -5.2 [-14.3, +3.9] (inconclusive) |
Pooled validation fill rates: no order 0.226, naive cover 0.932, recommended 0.902. The finding replicates on independent seeds: on synthetic data and in this closed-loop design, the current recommendation fills about
3 points less demand than a simple cover rule, with more stockout days, while holding about 17 more units and ordering about half as often for the same total quantity. Seed-level intervals are not available (three clusters).
These results compare policies in one simulated world; they say nothing about a real pharmacy. Results files: `docs/results/reco_longitudinal.json`, `reco_longitudinal_validation.json`, `reco_compare_validation_recommended_vs_naive.json`.
## Expiry, waste and inventory efficiency - development scenarios (stacked on the closed-loop replay)
Fill rate alone hides what a policy costs. `experiments/reco_longitudinal.py --expiry` (about 4 minutes; `docs/results/reco_longitudinal_expiry.json`) replays the **same 540 cases** with lots:
the dataset's real lot snapshot at the start day gives the starting lots and their expiry; each delivered order forms a new lot whose remaining life is 35-90% of the catalog shelf life
(the generator's own assumption, drawn per order independently of the policy); each day arrivals are added, expired lots are written off, and demand is served first-expiring-first-out.
Starts are on lot-snapshot days (day index mod 7 = 6) because that is the only time the dataset records lots; a pair with zero stock and no lots is a valid start. Expiry periods and
costs are **synthetic**: no real medication, storage or expiry requirement is modelled, nothing here is a saving in money, and `unit_cost` (synthetic catalog value) is used only to put
units on one scale, never by a policy and never with a holding-cost rate.

| Policy | Fill rate | Expired units per case | Expired, % of units available | Average stock value per case | Ending cover (days) | Turnover (sold / average stock) | Share of stock value in top 10% of cases |
|---|---|---|---|---|---|---|---|
| no_order | 0.217 | 7.42 | 3.87 | 343.7 | 0.4 | 15.8 | 0.534 |
| naive_cover | 0.926 | 7.42 | 0.90 | 749.0 | 3.9 | 14.5 | 0.383 |
| recommended | 0.897 | 7.47 | 0.91 | 949.0 | 6.1 | 10.5 | 0.379 |

Reading it: over this 84-day horizon expiry does not separate the policies. Waste is about 7.4 units per case for every policy, including ordering nothing, so it comes almost entirely from stock
that was already on the shelf at the start; the units a policy orders rarely expire inside the horizon (shelf lives are 60-365 days). Fill rates barely move compared with the no-expiry replay
(0.928 / 0.899 for naive / recommended without expiry). What does separate them is excess stock: the recommendation holds about 27% more stock value than naive cover, ends with 6.1 instead of
3.9 days of cover and turns its stock over less (10.5 vs 14.5), while filling less demand. "Top 10% share" is the share of average stock value held by the largest tenth of cases (a concentration
measure of this experiment's own definition); both ordering policies spread stock similarly. A longer horizon (so ordered lots can age) is the obvious next question and has not been run.

Limitations: development scenarios, three seeds, no confidence intervals; waste differences of 0.05 units per case are noise at this sample size and are not interpreted. Order quantities, review cadence and service
are one design (7-day review, lost sales). The excess-stock figures say nothing about real holding costs, which this repository has no data for.

### Correction to the expiry section above
That section calls a waste difference of about 0.05 units per case "noise". The paired cluster bootstrap now available says otherwise: recommended minus naive cover, expired units per case, +0.052 [+0.009, +0.111] (270 pair clusters, development scenarios). The interval excludes zero, so the difference is small but not noise: the current recommendation expires slightly more, consistent with its higher stock. It is tiny against about 7.4 units per case that expire for every policy, including no ordering. The earlier text is left as written; this corrects its reading.

## Candidate: review-aware reorder trigger (opt-in; not adopted)
**Diagnosis.** `recommend()` sizes an order to cover the supplier's p90 lead time **plus** the 7-day review period plus safety stock, but its default trigger ("lead_only") orders only when the inventory position no
longer covers the lead time (or the 7-day stockout probability is >= 15%). With a weekly review the position can therefore sit below the order-up-to level for a whole cycle and then order late. That is the likely mechanism
behind the closed-loop result above (3 points less fill than naive cover with half the orders); the candidate tests it directly.

**Candidate.** `recommend(..., trigger="review_aware")` uses the reorder point `forecast x (lead p90 + review days)` instead of `forecast x lead p90`. Everything else is identical: the probability trigger, the order-up-to quantity, the shelf-life cap, the
advisory and human-review flags. Its inputs record `trigger` and `reorder_point` and its reason names the reorder point. The default (`lead_only`) output is byte-identical to before (tested), because the frozen assistant hold-outs (`evals/holdout*/cases.json`,
about 40 "advice" cases) hold `advised_qty` values computed with it; changing the default would silently make those expected values stale, and frozen files are not rewritten. **Nothing in the API or the assistant uses the candidate.**

**How it was chosen.** Two variants were tried on the development seeds only (the other, ordering whenever the position is below the order-up-to level with no probability trigger, gave the same fill, 0.982, with 0.6 more orders per case and is not
included). The smaller change was kept. It was then run **once** on the validation seeds (9301-9303); the hold-out was not used.

| Validation (seeds 9301-9303, 540 cases) | Fill rate | Cases with a stockout day | Stockout days per 100 | Mean units on hand | Orders per case | Units ordered per case |
|---|---|---|---|---|---|---|
| no_order | 0.226 | 0.943 | 73.2 | 36.4 | 0.0 | 0.0 |
| naive_cover | 0.932 | 0.889 | 8.0 | 71.7 | 9.73 | 653.7 |
| recommended (current, `lead_only`) | 0.902 | 0.919 | 9.7 | 88.5 | 5.13 | 648.5 |
| **review_aware** | **0.982** | **0.365** | **1.7** | 108.1 | 9.75 | 739.9 |

Paired differences (candidate minus other, 270 pair clusters, 95% cluster-bootstrap interval; the medication clusters agree):
| | vs current recommendation | vs naive cover |
|---|---|---|
| Fill rate | +0.080 [+0.074, +0.087] | +0.050 [+0.046, +0.055] |
| Share of cases with a stockout day | -0.554 [-0.598, -0.509] | -0.524 [-0.570, -0.478] |
| Stockout days per case | -6.68 [-7.12, -6.23] | -5.24 [-5.63, -4.84] |
| Mean units on hand | +19.6 [+18.1, +21.2] (higher) | +36.4 [+33.6, +39.4] (higher) |
| Orders per case | +4.61 [+4.47, +4.75] (higher) | +0.02 [-0.06, +0.10] (inconclusive) |
| Units ordered per case | +91.4 [+82.5, +100.9] (higher) | +86.2 [+78.7, +94.8] (higher) |

**Trade-off, stated plainly.** The candidate buys its service with stock: about 20 more units on hand than the current policy and 36 more than naive cover (about +22% and +51%), and about 14% more units ordered over 84 days. Whether that is
the right trade is a decision for the owner of the policy; this repository has no holding or stockout cost to weigh it. It restores what the policy's own design implies (a ~95% cycle service level target) instead of adding a new objective.

**Not evaluated, so not claimed:** expiry and waste for the candidate (the expiry replay is in the stacked expiry PR; with 60-365 day shelf lives and an 84-day horizon waste did not separate the existing policies, but extra stock is exactly what could change that,
so run `experiments/reco_longitudinal.py --expiry --candidate review_aware` after both are merged); demand shapes outside the generator (intermittent, slow movers beyond the catalog's specialty class); a different review period; real lead-time data; and the sealed hold-out.
**Adoption is not done and not requested by this change.** If adopted, the default switch needs: an explicit owner decision on the stock-versus-service trade-off, the expiry check above, a final hold-out run of the frozen candidate, and new assistant hold-out versions
for advice questions (the existing ones stay as they are).


## Extended 365-day replay (opt-in scenario `--scenario extended`)

The standard scenario (84 days from two start days) cannot separate the policies on waste: starting stock dominates expiry, so all four policies expire the same units. The extended scenario replays one start day (day-index 307) for 365 days, so the stock the policies themselves ordered ages and expires. It uses the same cases, engine, lots and expiry model; only start days and horizon differ. Case rows now also carry `med_class`, `lead_mean` and `start_cover_days` (analysis labels, never visible to a policy). The standard scenario and its result files are unchanged.

Command: `python experiments/reco_longitudinal.py --expiry --scenario extended --candidate review_aware [--role validation]`. 270 pair cases per role (3 seeds x 90 pairs), so the unit of replication is the pair, not the day. The sealed hold-out was not run.

| Policy (validation, seeds 9301-9303) | Fill | Stockout days/100 | Mean on hand | Expired units/case |
|---|---|---|---|---|
| no_order | 0.049 | 93.2 | 4.2 | 1.4 |
| naive_cover | 0.906 | 11.3 | 63.4 | 23.1 |
| recommended (default, `lead_only`) | 0.881 | 12.4 | 82.7 | 44.5 |
| review_aware (candidate) | 0.966 | 4.2 | 110.8 | 44.9 |

Development seeds (9201-9203) agree in direction and size (fill 0.882 / 0.965 for recommended / review_aware; expired 24.4 / 26.4 per case).

Paired, validation, pair-cluster bootstrap (95% intervals): review_aware minus recommended: fill +0.0844 [+0.0789, +0.0904], stockout days -29.9 [-31.7, -28.3], mean on hand +28.1 [+25.6, +30.7], expired units +0.4 [-5.8, +6.0] (inconclusive). review_aware minus naive_cover: fill +0.0602 [+0.0549, +0.0656], mean on hand +47.4 [+43.3, +51.8], expired units +21.8 [+12.2, +33.0] (naive better).

Reading: over a year the candidate improves service over the current policy at no clearly different waste but with about 28 more units on hand; the current policy and the candidate both waste about twice what the naive cover policy wastes. The candidate's service gain therefore costs inventory; whether that is acceptable is an owner decision (see the trade-off analysis and the gate). Waste is units written off at expiry in a model where shelf life is drawn at 35-90% of the catalogue value; the share of units available that expire is 0.4-0.7%, so absolute loss is small in this world.

Limits: one start day per pair, so within a pair the 365 days are autocorrelated and the effective sample is the 270 pairs; supplier and seed clusters (12, 3) are below the minimum for an interval, so only pair and medication clusters are reported; the replay uses a synthetic generator whose demand does not drift or respond to stockouts (lost sales, no substitution); the candidate was designed after seeing development results and is evaluated on validation here, neither is the sealed hold-out. No claim about a real pharmacy follows. Result files: `docs/results/reco_longitudinal_expiry_extended_review_aware.json` (development), `reco_longitudinal_expiry_extended_validation_review_aware.json` (validation); the 84-day validation run with expiry for the candidate is `reco_longitudinal_expiry_validation_review_aware.json` (fill 0.980 vs 0.898 current, 0.928 naive; all four policies expire the same 18.3 units per case there, because that horizon is dominated by starting stock).
## Recommendation evaluation gate (report only; nothing consumes it)
`src/pharmacortex/reco_gate.py` and `experiments/reco_gate.py` judge a candidate policy against a baseline from a per-case results file. It is separate from the model registry's forecast gate, which
checks forecast quality and says nothing about what a recommendation does to stock and service. **It never promotes, activates or changes a policy**: the report says so, no application code reads it, and adoption stays a human decision.

**Hard invariants** (a violation is `fail`; missing information is `insufficient_evidence`; neither can pass): compatible evaluation version (`eval_version`, written by `experiments/reco_longitudinal.py`; older files only with an explicit `allow_legacy_version`);
dataset role equals the required role (default `validation`; the sealed hold-out is never gated); for every case and policy, finite non-negative quantities, unmet demand not above demand, identical demand across the two policies, and (with expiry) stock conservation
`start + received = sold + expired + ending`; enough scenarios (at least 20 clusters, plus any `min_cases` / `min_seeds` the owner sets). `check_advisory_contract` checks one recommendation: advisory only, human review required, a whole non-negative quantity, assumptions and reasons recorded.
`check_reproduced` compares two runs case by case. Correct treatment of outstanding orders and the absence of future data are enforced by the replay engine's own tests, not re-derived from results.

**Performance criteria are the owner's.** There are no built-in standards: no service level, inventory cap or waste limit is universal, and a synthetic world cannot supply one. The config sets any of `min_fill_gain` (lower bound of the paired fill difference must reach it; `0.0` means "not worse than the baseline"),
`max_inventory_increase_fraction` (upper bound of the extra mean units on hand, as a share of the baseline's), `max_expired_units_increase` (upper bound of extra expired units per case; needs expiry results), `max_ci_halfwidth_fill` (acceptable uncertainty). Criteria are judged on the bounds of the paired cluster bootstrap, not on
point estimates. An invalid config fails before any data is read; a config with no performance criterion cannot pass (no requirements is not evidence); a criterion that cannot be evaluated is `insufficient_evidence`.

Example on the real validation results, with **placeholder** thresholds that are not recommendations (`{"min_fill_gain": 0.0, "max_inventory_increase_fraction": 0.3, "allow_legacy_version": true}`, review_aware vs the current policy): the gate reports PASS: fill gain lower bound +0.074, and the upper bound of the inventory increase is +24% of the baseline's 88.5 units.
That shows the machinery, not that 30% is an acceptable increase; with a limit of 20% the same results fail. Waste was not part of that run. Statistical limits are those of the comparison report (no multiplicity correction; one synthetic generator).

