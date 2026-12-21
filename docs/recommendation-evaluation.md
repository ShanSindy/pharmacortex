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

The standard scenario (84 days from two start days) cannot separate the policies on waste: starting stock dominates expiry, so all four policies expire the same units. The extended scenario replays one start day (day-index 307) for 365 days, so stock the policies order ages and expires. Same cases, engine, lots and expiry model; only start days and horizon differ. Case rows also carry `med_class`, `lead_mean` and `start_cover_days` (analysis labels, never visible to a policy). The standard scenario and its results are unchanged.

Command: `python experiments/reco_longitudinal.py --expiry --scenario extended --candidate review_aware [--role validation]`. 270 cases per role (3 seeds x 90 location-medication pairs, one start day each). The sealed hold-out was not run.

**Correction (appended before merge).** An earlier version of these results was produced with a defect found in methodology review: the demand history a policy sees was cut at day 84 whatever the horizon, so decisions after about day 85 of a 365-day replay forecast from stale demand (about 40 of 52 decisions). That inflated order sizes and expiry (about 44 expired units per case against about 2 here) and overstated how much extra stock the candidate needed. The cut now follows the case horizon (`tests/test_extended_replay.py::test_a_late_decision_sees_demand_up_to_the_decision_day...` fails on the old code); standard 84-day results are unaffected because the horizon equals the old cut. The numbers below are from the corrected rerun; the earlier numbers are superseded and should not be quoted.

| Policy (validation, seeds 9301-9303) | Fill | Stockout days per 100 case-days | Mean on hand | Expired units/case |
|---|---|---|---|---|
| no_order | 0.049 | 93.2 | 4.2 | 1.4 |
| naive_cover | 0.916 | 9.9 | 47.1 | 1.4 |
| recommended (default, `lead_only`) | 0.878 | 12.1 | 68.3 | 2.1 |
| review_aware (candidate) | 0.981 | 2.1 | 89.6 | 1.9 |

Development seeds (9201-9203) give the same ordering and similar size: fill 0.913 / 0.881 / 0.980 (naive / recommended / review_aware), mean on hand 46.1 / 67.1 / 88.1, expired units per case 2.0 / 2.6 / 2.6.

Paired differences, validation, 95% bootstrap intervals over medication clusters (90 clusters; each medication appears at 3 locations, so cases are not independent; the case-level interval is narrower and is the optimistic bound). Stockout days are per case over 365 days.
- review_aware minus recommended: fill +0.1025 [+0.0933, +0.1120]; stockout days -36.6 [-39.6, -33.5]; mean on hand +21.3 [+19.3, +23.3]; expired units -0.17 [-0.59, +0.07] (inconclusive).
- review_aware minus naive_cover: fill +0.0649 [+0.0597, +0.0701]; mean on hand +42.5 [+37.9, +47.3]; expired units +0.47 [+0.02, +1.15] (naive better, borderline).

Reading: over a year the candidate improves service substantially over the current policy with about 21 more units on hand and no clearly different waste; it also holds about 42 more units than naive cover for a smaller fill gain, and may expire slightly more than naive. Whether that inventory is worth it is an owner decision (see the trade-off analysis, the gate and `docs/candidate-selection-protocol.md`).

Limits: one start day per case, so its 365 days are autocorrelated and the effective sample is at most 270 cases, fewer given shared medications, suppliers (12; their disruption windows are shared by about 22 cases each) and seasonality; supplier and seed clusters (12, 3) are too few for intervals, and the three seeds are redrawn catalogs, not a sample of pharmacies; intervals are descriptive for one synthetic generator and are not validated population estimates. Policies observe the uncensored `demanded` series, which a real pharmacy would not (all policies see the same, so comparisons stay paired but absolute levels are optimistic). Lost sales with no substitution; demand does not respond to stockouts or drift. The candidate was designed after looking at development results, and validation seeds 9301-9303 have now been examined several times, so they are not independent confirmation (see the protocol). No claim about a real pharmacy follows. Result files: `docs/results/reco_longitudinal_expiry_extended_review_aware.json` (development), `reco_longitudinal_expiry_extended_validation_review_aware.json` (validation), and for the candidate on the 84-day validation scenario `reco_longitudinal_expiry_validation_review_aware.json` (fill 0.980 vs 0.898 current, 0.928 naive; all four policies expire the same 18.3 units per case there because that horizon is dominated by starting stock).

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

## Service versus inventory: safety-factor sweep and non-dominated configurations (exploratory)

`recommend(..., service_z=...)` (opt-in, default `SERVICE_Z`, bounds 0 to 4; default output byte-identical) lets the safety factor vary. `reco_eval.CANDIDATES` gains `lead_only_z{0.0,0.84,1.28,2.05}` and `review_aware_z{...}` (z of roughly 50%, 80%, 90%, 98% one-sided normal service). Run on development seeds, sweep scenario (one start, 84 days, expiry on, 270 cases): `python experiments/reco_longitudinal.py --expiry --scenario sweep --role development --candidate ...`; slices by `python experiments/reco_slices.py <results> --out <report>`. `reco_stats.non_dominated` returns the configurations not beaten on fill (higher), mean units on hand (lower) and expired units (lower) by any other; point estimates only, no financial weighting, no acceptable level assumed.

| Configuration | Fill | Stockout days/100 | Mean on hand | Expired units/case |
|---|---|---|---|---|
| naive_cover | 0.935 | 8.2 | 58.7 | 0.107 |
| current (lead_only, default z) | 0.899 | 11.6 | 76.5 | 0.163 |
| lead_only z=0 / 0.84 / 1.28 / 2.05 | 0.869 / 0.885 / 0.893 / 0.906 | 14.7 / 13.3 / 12.3 / 10.7 | 64.7 / 70.4 / 73.8 / 79.9 | 0.107 / 0.107 / 0.130 / 0.193 |
| review_aware z=0 / 0.84 / 1.28 / 2.05 | 0.970 / 0.979 / 0.983 / 0.987 | 4.3 / 2.7 / 2.2 / 1.6 | 77.8 / 88.7 / 94.5 / 104.1 | 0.107 / 0.170 / 0.211 / 0.356 |

Findings (development, pooled point estimates, 84-day horizon): every `lead_only` variant, including the default, is dominated by `naive_cover` (higher fill, less stock on hand, no more expired units); that is a statement about these three pooled metrics, not about every case. The non-dominated set is no_order, naive_cover and the four `review_aware` configurations: `review_aware` at z=0 reaches fill 0.970 with 77.8 units on hand, and raising z to 2.05 adds 26 units (104.1) for 0.017 more fill (0.987) and more expiry (0.356 vs 0.107 units per case), so the trigger rather than the safety factor limits service. The same sets hold in every slice except short-lead cases, where `lead_only_z0.0` is also non-dominated (`docs/results/reco_slices_zsweep_development.json`). The 365-day replay (above) is the better test of waste.

Limits: development seeds only and selected after seeing them, so this is exploratory and promotes nothing; with expiry the 84-day horizon barely resolves waste (see the extended-replay section); there is no bursty slice because the standard catalogue has no specialty items (`--slow-movers N` creates them but was not run here); supplier reliability (disruption windows) is not recorded per case so it is not sliced; the split of the four suppliers at 3 days and the median start cover are analysis choices, not thresholds from any pharmacy; slices are post hoc and overlap. Result files: `docs/results/reco_longitudinal_expiry_sweep_zsweep.json` (renamed from the long generated name), `reco_slices_zsweep_development.json`.

## Supplier reliability labels and slices (development scenarios; exploratory)

Replay case rows now also record `lead_sd` and `disrupted_share` (the share of replay days inside the supplier's disruption windows) next to `lead_mean`. They are **evaluation labels**, derived from the same exogenous scenario that drives every policy: a policy sees only the `Observation` (stock, history, orders placed so far with the receipts that already happened); the disruption windows live in `truth`, which the policy's dataset does not contain (`tests/test_supplier_reliability.py`). The realized lead time and fill of an order depend only on the case and the day it was placed, never on the policy or the quantity, so all policies face the same supplier behaviour; policies that order on different days draw from the same per-day stream. In a disruption window lead time and its spread triple and the fill fraction is 0.6 (the generator's model).

`python experiments/reco_slices.py <results>` adds slices for disruption exposure (none/some; and lower/higher than the median exposure), lead variability (sd/mean at most 0.35, which keeps three of the four suppliers together, vs above) and reports units received per unit ordered (units still in transit at the end are not yet received, so values below 1 are not a measure of supplier failure on their own), unmet units, orders, units ordered and ending stock per case.

Result (365-day extended replay, development seeds, 270 cases, expiry on; `docs/results/reco_longitudinal_expiry_extended_development_labelled.json`, `reco_slices_extended_development_labelled.json`):

| Slice (n) | Fill: naive / current / candidate | Mean on hand: naive / current / candidate | Orders per case: naive / current / candidate |
|---|---|---|---|
| all (270) | 0.913 / 0.881 / 0.980 | 46.1 / 67.1 / 88.1 | 51.2 / 26.5 / 49.2 |
| lower disruption exposure, at most 0.049 (156) | 0.915 / 0.909 / 0.986 | 50.2 / 78.7 / 102.6 | |
| higher exposure (114) | 0.911 / 0.837 / 0.971 | 40.4 / 51.1 / 68.2 | |
| lead variability lower (207) | 0.920 / 0.861 / 0.979 | 41.4 / 55.8 / 74.5 | |
| lead variability higher (63) | 0.897 / 0.932 / 0.983 | 61.4 / 104.2 / 132.8 | |

What it shows: the candidate keeps fill above 0.97 in every slice; the current policy loses most fill where the supplier is disrupted for more of the year (0.909 to 0.837) and where lead variability is lower, and on the most variable supplier it holds 104 units to reach 0.932. Naive cover is steadier across supplier slices but sits below the candidate everywhere. Receipts per unit ordered are 0.96-0.99 in all slices, so most of the difference in fill comes from timing, not from permanent shortfall.

Limits (read before quoting): **supplier reliability is a property of four synthetic suppliers**, and each slice is made of whole suppliers, so exposure, lead time and lead variability are confounded with one another and with the medications each supplier serves (the "higher variability" slice is one supplier, 63 cases). Cluster-level intervals by supplier are not computable (4 clusters) and none are given; the figures are descriptive point estimates on development seeds, tuned against nothing here but not independent confirmation. Every supplier has a disruption window somewhere in a 365-day replay starting at day 307, so a "no disruption" slice is empty for this scenario (it is non-empty for the 84-day scenarios). Nothing here describes real pharmacy suppliers.

## Intermittent and bursty (specialty) items in the 365-day replay (development scenarios; exploratory)

The generator's `--slow-movers N` appends N synthetic "specialty" items per catalog: base demand 0.15-1.2 units/day, lumpy, shelf life 90/120/240 days, own random stream (the core demand series are
identical with or without them; `tests/test_intermittent_demand_replay.py`). Tests check that these items are intermittent (more than 30% zero-demand days, a zero stretch of at least 5 days, spikes
at least 3 times the mean) and the core items are not, that stock conservation and expiry accounting hold for every policy over a year, that late decisions see demand up to the decision day (no
recurrence of the day-84 frozen-history defect), and that the scenario is reproducible. Supplier lead times, disruption windows and partial fills (fill 0.6, lead x3 inside a window) apply exactly as for the core items.

Command: `python experiments/reco_longitudinal.py --expiry --scenario extended --slow-movers 6 --candidate review_aware --role development`, then `python experiments/reco_slices.py <results>`.
Result file: `docs/results/reco_longitudinal_expiry_extended_slow6_development.json` (324 cases = 270 core + 54 specialty; seeds 9201-9203; `reco_slices_extended_slow6_development.json`).

Specialty slice (n = 54; 18 item-location pairs x 3 seeds), per case over 365 days:

| Policy | Fill | Stockout days | Unmet units | Mean on hand | Ending on hand | Orders | Units ordered | Expired units |
|---|---|---|---|---|---|---|---|---|
| naive_cover | 0.729 | 6.7 per 100 days | 59.8 | 4.3 | 3.6 | 33.9 | 163 | 0.09 |
| current default | 0.846 | 3.7 | 34.1 | 9.5 | 9.7 | 13.2 | 197 | 2.83 |
| review_aware candidate | 0.894 | 2.5 | 23.4 | 10.6 | 10.4 | 16.0 | 209 | 2.91 |

Core items in the same run behave as before (candidate fill 0.980, current 0.880, naive 0.913).

Reading: on intermittent items the ranking on service is the same (candidate above current above naive cover), but naive cover wastes almost nothing (0.09 units per case) while the current policy and the candidate expire about 2.8-2.9 units each, about 30 times more, and end the year holding two to three times naive's stock. The current policy and the candidate order every week or two in larger lots against a demand level estimated from a 28-day window that is mostly zeros plus a few spikes, so their cover target is large relative to what sells before expiry; the cause was not isolated (that would need a policy-level ablation such as a spike-robust demand level). It is a **candidate-selection concern**: a policy that looks best on core items is not clearly better on intermittent ones once expiry counts. The absolute amounts are a few units per item, and shelf life is 90-240 days in this generator.

Does the scenario favour a policy? It is built independently of every policy, and all see identical demand, lead times, fills and lots. It does favour policies that hold more stock on service, as any lost-sales model with spikes does; it does not reward stock held through expiry beyond what the lot model writes off. The shelf-life draws (35-90% of catalog life on delivery) are an assumption that applies equally to all.

Limits: 6 synthetic items, 3 seeds; 18 item-location clusters (from 6 items x 3 locations), too few for interval estimates, so none are given; development seeds only; no independent confirmation; demand does not respond to stockouts and policies see uncensored demand; the generator does not claim to represent any real medication, and none of this is clinical or real-world evidence. Short-shelf-life scenarios (under 60 days) and partial-fill stress beyond the generator's own windows are not run.

## Frontier refinement on the corrected 365-day replay (development seeds; exploratory, nothing adopted)

Reference: the corrected extended replay (see the correction note above). Question: can a review-aware configuration keep strong service while holding less stock? Interpretable configurations only (no grid):
the default `lead_only` policy, naive cover, `lead_only` at z=0, and `review_aware` at z = 0, 0.84, 1.28 and the candidate's 1.64. Command: `python experiments/reco_longitudinal.py --expiry --scenario extended --role development --candidate review_aware --candidate review_aware_z0.0 --candidate review_aware_z0.84 --candidate review_aware_z1.28 --candidate lead_only_z0.0`; results `docs/results/reco_longitudinal_expiry_extended_development_frontier.json`, slices `reco_slices_extended_development_frontier.json`. 270 cases, seeds 9201-9203, per case over 365 days.

| Configuration | Fill | Unmet units | Stockout days per 100 | Mean on hand | Ending on hand | Expired units | Orders | Units ordered |
|---|---|---|---|---|---|---|---|---|
| naive_cover | 0.913 | 332 | 10.3 | 46.1 | 31.1 | 1.97 | 51.2 | 3477 |
| current default (`lead_only`, z 1.64) | 0.881 | 455 | 12.8 | 67.1 | 52.2 | 2.64 | 26.5 | 3389 |
| lead_only z=0 | 0.846 | 589 | 16.5 | 54.7 | 38.6 | 2.04 | 32.2 | 3233 |
| review_aware z=0 | 0.960 | 154 | 5.2 | 65.8 | 49.5 | 2.09 | 51.5 | 3685 |
| review_aware z=0.84 | 0.972 | 106 | 3.4 | 77.2 | 60.3 | 2.25 | 50.8 | 3749 |
| review_aware z=1.28 | 0.977 | 88 | 2.8 | 83.2 | 66.1 | 2.41 | 49.9 | 3775 |
| review_aware z=1.64 (the candidate) | 0.980 | 77 | 2.4 | 88.1 | 71.0 | 2.62 | 49.2 | 3793 |

Pareto-efficient over fill (higher), mean on hand (lower) and expired units (lower), judged on point estimates (the `non_dominated` helper's contract): no_order (not shown in the table; it is in the set only because it expires 0.004 units per case less than naive cover, one case) , naive_cover and the four `review_aware` configurations. Both `lead_only` configurations, the default included, are dominated on point estimates: naive cover is better on all three
(the default: 0.913 vs 0.881 fill, 46 vs 67 units, 1.97 vs 2.64 expired). On the expiry axis alone the difference is not resolved (naive minus `lead_only` z=0: -0.07 [-0.16, 0.00]). The result is consistent with the earlier 84-day finding on the corrected code, not an independent confirmation (same development seeds and generator) (that sweep used an 84-day horizon, which the stale-history defect did not affect).

Paired, medication-cluster 95% intervals (90 clusters): `review_aware` z=0 minus the current default: fill +0.079 [+0.070, +0.087], stockout days per case over 365 days -27.8 [-30.5, -25.2], mean on hand -1.3 [-1.9, -0.7], expired units -0.56 [-1.26, -0.02]. That is, at about the same stock, more service; the waste difference is unresolved (see the expiry caveat below). `review_aware` z=0 minus naive cover: fill +0.046 [+0.041, +0.051], mean on hand +19.7 [+15.9, +23.8], expired +0.12 [0.00, +0.36] (inconclusive). Candidate (z=1.64) minus z=0: fill +0.020 [+0.018, +0.022], mean on hand +22.3 [+20.4, +24.3], expired +0.53 [+0.04, +1.21]: the last 0.02 of fill costs about 22 more units on hand and some waste.

Intervals are descriptive: 12 comparisons were made without multiplicity correction, and the configurations were chosen after seeing development data; they are not confirmatory. The replay has a single start day (307), so a pair-level cluster equals the case level.

Expiry caveat: expired-unit differences come from 9 cases in 4 medications (one case holds 208 units), and most expiry is starting stock common to all policies (no_order 1.97 per case). Expiry is also cut off at day 365: ending stock (31 units for naive cover, 71 for the candidate) may still expire after the horizon, so higher-stock policies' waste is understated. Treat expiry differences as unresolved.

Reading: the review-aware trigger (together with its higher order frequency, about 51 orders against 26-32) accounts for most of the service gain in this replay, rather than the safety stock; z only moves a configuration along the frontier (each step up in z buys less fill: z 0 to 0.84 gives +0.012 for +11 units, 0.84 to 1.28 +0.005 for +6, 1.28 to 1.64 +0.003 for +5). Where on that line to sit is an owner decision about the price of stock and of a stockout; no service level, financial weight or threshold is assumed here, and no weights are used. Naive cover remains the leanest choice with lower service. A configuration at z=0 is therefore the most informative next candidate to freeze, not a recommendation.

Not covered or limiting: development seeds only, and these configurations were chosen after seeing development and the earlier sweep results; the examined validation seeds 9301-9303 were not used and are not independent evidence anyway; intermittent items (the specialty slice shows current and candidate expiring about 30 times naive's units, see the intermittent-demand section/PR) and supplier slices were examined separately, not re-run for these configurations; ending stock is a sign of excess at the horizon and may still expire after it; the default `recommend()` is unchanged and nothing is promoted; synthetic data, lost sales, uncensored demand, one generator.
