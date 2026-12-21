# Protocol for deciding whether a recommendation policy should replace the default

Status: **proposal for owner review. Nothing here promotes a policy.** The default (`recommend()` with `trigger="lead_only"`) stays active until the owner
adopts a different one after following this protocol. It uses only synthetic data, so even a pass says how a policy behaves in this simulated world, not in a
real pharmacy; a real-world pilot would be a separate decision with its own protocol.

## 1. Evidence tiers (what each dataset may be used for)

| Tier | Seeds / source | Use | Status today |
|---|---|---|---|
| Development | 9201-9203 | design, tuning, exploring (sweeps, slices) | in use; every result there is exploratory |
| Validation (examined) | 9301-9303 | was meant as untouched confirmation | **examined repeatedly** (candidate comparison, extended replay, gate demonstration). It can still sanity-check a candidate but is **no longer independent evidence for a candidate that was shaped by it** |
| Fresh independent validation | seeds not yet used (reserve a new block, e.g. 9501-9505, in the registry before any run) | the confirmation that counts | not created |
| Sealed final hold-out | 9401-9403 | one run for the frozen candidate, result never overwritten | **never run** |

Rules: a configuration is frozen before it meets fresh validation; seeds are written to `evals/policy_registry.json` before any run on them; a fresh block is
used once per frozen candidate (a second attempt needs a new block); results on examined validation seeds are never described as independent confirmation;
the sealed hold-out is run only after fresh validation passes, once, and cannot be used to choose among candidates.

## 2. Frozen configuration and versions

Record before the fresh run: candidate name, trigger and every parameter (for example `service_z`), `recommend.py` commit, `EVAL_VERSION` (`reco_gate`), replay scenario
(`standard`, `extended`, `sweep`), seeds, generator options (`--slow-movers`), bootstrap settings, and the gate config file. A candidate that changes after freezing is a new candidate.
Policy-specific assistant hold-out expectations follow `evals/VERSIONING.md` (a new default needs a new hold-out version).

## 3. Candidate selection rules (before fresh validation)

1. Candidates come from development only. At most a pre-declared small number (say three) are frozen; the number is fixed before looking at fresh data.
2. Selection among them uses the **non-dominated set** over fill rate (higher), mean units on hand (lower) and expired units (lower) on development seeds. No single winner is
   chosen with invented financial weights. If the owner supplies weights, they are recorded as the owner's and shown with a sensitivity range.
3. Any candidate dominated by the current default on development is dropped.

## 4. Hard invariants (must hold; failure is a rejection, not a trade-off)

Checked by `reco_gate` and the replay tests: compatible evaluation version; correct dataset role; finite, non-negative quantities; unmet demand never above demand; identical demand
across compared policies; stock conservation with expiry; advisory-only, human-review-required, whole-unit quantities; no future data in any policy input; no order placed or inventory
changed by the policy; reproducible reruns; assistant hold-out safety requirements still pass under the candidate (shared requirements only).

## 5. Performance criteria (owner-approved before the run; none is built in)

The owner states, before fresh validation, which of these apply and their limits: minimum fill gain (lower confidence bound); maximum extra mean inventory (absolute or share);
maximum extra expired units; maximum acceptable uncertainty; stricter limits per scenario slice if wanted. This repository supplies no pharmacy acceptance thresholds. Placeholder
values appear only in the gate's example and are labelled as such.

## 6. Scenario coverage required before a result counts

Both horizons (84 and 365 days), each with expiry; stable demand and intermittent/bursty demand (`--slow-movers`); short and long supplier lead times; low and high starting cover;
supplier disruption windows and partial fills (scenario metadata recorded per case; see the supplier-reliability task); at least the gate's 20-cluster minimum in every slice that is
reported, with slices below it shown but not interpreted. A slice where the candidate is worse than the default on a hard invariant or an owner limit fails the candidate for that slice.

## 7. Statistical analysis plan

- Unit of analysis: one case = one location-medication pair replayed from one start day, paired across policies on identical demand, lead times and disruptions.
- Dependence: days inside a case are autocorrelated and are never treated as observations. Cases share medications (3 locations each), suppliers (disruption windows) and seasonality, so
  the **medication-cluster interval is the primary interval**; the case-level interval is reported as the optimistic bound. Supplier and seed clusters are too few (12 and 3) for intervals and are not used.
- Primary comparison: the one frozen candidate against the default. Co-primary metrics: fill rate, mean units on hand, expired units per case. Decision uses the pre-declared owner limits on the
  interval bounds. Secondary metrics (stockout days, orders, ending inventory, excess stock) are descriptive.
- Multiple comparisons: co-primary metrics are corrected (Holm) or each is judged against its own pre-declared limit, not by "any significant result"; slice results are exploratory unless slices were pre-declared as co-primary.
- Intervals are descriptive bootstrap intervals from one synthetic generator, not population estimates; they are not stretched to cover other worlds.

## 8. Decision report (fixed format)

1. Frozen configuration and versions (section 2). 2. Evidence tiers used and what was already examined. 3. Hard-invariant results. 4. Owner limits and per-metric result with medication-cluster
interval. 5. Slice table with cluster counts. 6. Trade-off summary (inventory, service, waste, orders) with the non-dominated set. 7. Limitations (synthetic, one generator, lost sales and no substitution,
demand independent of stockouts, policies see uncensored demand). 8. Recommendation: `pass`, `fail` or `insufficient evidence`, **and that adoption is the owner's decision**.

## 9. What is not done here

No fresh seeds are reserved yet, no thresholds are set, no candidate is frozen, the sealed hold-out was not run, and no code consumes this protocol beyond the existing report-only gate.
