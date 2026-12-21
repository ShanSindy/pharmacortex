# Fresh-validation protocol: review-aware, service factor 0 (PROPOSAL; nothing is run)

Instance of `docs/candidate-selection-protocol.md` for one candidate. **Status: for engineering and owner review. The fresh-validation block must not be run until this protocol and the frozen configuration are approved.** The default policy (`recommend()` with `trigger="lead_only"`, z 1.64) is unchanged; the sealed hold-out (seeds 9401-9403) is not touched; the examined validation seeds 9301-9303 are not treated as independent evidence.

## 1. Frozen configuration (to be recorded at approval, not before)
| Item | Value |
|---|---|
| Candidate | `recommend(snap, loc, med, trigger="review_aware", service_z=0.0)`; registry/evaluation name `review_aware_z0.0` |
| Baselines | (a) current default `recommended` (lead_only, z 1.64); (b) `naive_cover`; (c) `review_aware` at z 1.64 (the existing higher-service candidate, secondary comparison); `no_order` as a floor |
| Evaluation code | `reco_gate.EVAL_VERSION` = 1 (value at proposal time) and the commit SHA of the main branch at freeze; any later change to `reco_longitudinal*.py`, `recommend.py`, `reco_eval.py` or `synth.py` invalidates the freeze |
| Generator | `pharmacortex.synth.generate(seed, slow_movers=N)` at the frozen commit (no separate version string exists; the commit SHA is the version) |
| Replay | `experiments/reco_longitudinal.py --expiry`, weekly review, lot life 35-90 % of catalog shelf life, first-expiring-first-out, realizer keyed by (seed, loc, med, start day, day) |
| Bootstrap | `reco_stats` paired cluster bootstrap, medication cluster primary, `n_boot` 4000, seed 20260101 |

## 2. Dataset roles
Development 9201-9203 (everything below in section 5 comes from here; exploratory). Validation 9301-9303: examined; allowed as a sanity check only, labelled so. **Fresh block: five new seeds (proposed 9501-9505), written to `evals/policy_registry.json` as role `fresh_validation` at approval, before any run; used once for this frozen candidate; a second attempt needs a new block.** Sealed 9401-9403: run only after fresh validation passes, once, for the frozen candidate.

## 3. Seed-selection procedure
The block is a contiguous range above every seed already used (9501-9505), fixed by this document before generation, not chosen after looking at any output; five seeds so that seed-level variation can be shown (it is not used for intervals). No seed is dropped or replaced after the run starts, whatever it shows.

## 4. Scenarios and metrics
Scenarios (each with expiry): `standard` (84 d, starts 419 and 538) and `extended` (365 d, start 307), each with and without `slow_movers=6` (intermittent specialty items). Reported slices (analysis labels, never seen by a policy): demand class (stable vs bursty/specialty), supplier lead (<=3 d vs longer), starting cover (low/high), supplier disruption exposure (none/lower/higher), lead variability, and shelf life (<=90 d vs longer; short-shelf cases are the "short expiration horizon" slice). A slice below 20 medication clusters is shown, not interpreted.
Metrics: fill rate (1 - unmet/demand, pooled), mean units on hand, expired units per case (and its split into starting-stock and replenishment waste, `Trace.expired_start`), stockout days per 100, orders and units ordered, ending stock. Co-primary: fill rate, mean on hand, expired units per case.

## 5. Development evidence for the candidate (all development seeds; unfavorable results kept)
Extended 365-day, regular items (n=270; `docs/recommendation-evaluation.md`, PR #57): z=0 fill 0.960, on hand 65.8, expired 2.09 against default 0.881 / 67.1 / 2.64 and naive 0.913 / 46.1 / 1.97. Standard 84-day, regular catalog (n=540): z=0 0.964 / 77.9 / 7.42 against default 0.897 / 78.0 / 7.47 and naive 0.926 / 60.8 / 7.42; with six intermittent items (n=648): 0.963 / 66.0 / 6.19 against 0.897 / 66.7 / 6.29 and 0.924 / 51.5 / 6.19. Result files: `docs/results/reco_longitudinal_expiry_standard_*_z0.json` and slices.
Competitive in every slice on fill (above default and naive, with on-hand about the default's) **except** the unfavorable ones:
- **Specialty (intermittent) items:** z=0 fill 0.785 (extended) / 0.802 (standard) is below the default's 0.846 / 0.861 and the candidate's 0.894 / 0.897, though above naive's 0.729 / 0.753. z=0 buys little service there; its waste is near naive's (0.15 vs 0.09 per case, extended).
- **More stock than naive cover everywhere:** z=0 holds about 17-20 more units than naive cover on regular items (65.8 vs 46.1 extended; 77.9 vs 60.8 standard) for +0.04 to +0.05 fill.
- **Short shelf life (<=90 d, extended slow6, 126 cases):** expired 4.52 vs naive 4.25 and default 6.50 (z=0 is close to naive; most expiry there is starting stock shared by all policies).
- **Higher lead variability:** expired 8.67 vs naive 8.16, default 11.05 (all policies waste more there).
- Expiry differences are small, concentrated in few cases and mostly starting stock; they are unresolved at development scale (see the Opus review wording in the frontier section).
What the candidate's development case rests on: the service gain over the default at the same stock, not a waste advantage.

## 6. Statistical analysis plan
Primary comparison: frozen candidate vs the current default, paired per case on identical demand, lead times and disruptions; medication-cluster 95 % interval primary, case-level as the optimistic bound. Secondary: candidate vs naive cover and vs `review_aware` z 1.64 (descriptive). Co-primary metrics decided one by one against owner limits with Holm correction at family-wise 5 % over the three; slices exploratory. Judge pooled and per scenario (standard, extended, with/without intermittent items); a pass needs all four scenario cells. No post-hoc metric, slice or seed changes; deviations are reported as deviations. Seed-level results shown, not pooled into intervals.
**Owner limits required before the run (not supplied here):** minimum fill gain (lower bound), maximum extra mean inventory, maximum extra expired units, and any per-slice limit (for example for intermittent items). Without them the report can only say `insufficient evidence`.

## 7. Hard invariants and report
As in `candidate-selection-protocol.md` section 4 (checked by `reco_gate`; conservation also by `tests/test_expiry_decomposition.py`) and the fixed decision-report format of section 8 there: pass / fail / insufficient evidence, adoption the owner's decision.

## 8. Known risks to the design
Same generator for development and validation (a fresh seed is a new draw of the same synthetic world, not a different world); lost sales with no substitution; policies see uncensored demand; the intermittent items are synthetic; four suppliers only. A pass would mean "better in this simulation", nothing more.

## 9. Planned execution (after approval only)
1. Owner approves configuration and limits; registry updated with the fresh block and role; freeze SHA recorded in this document. 2. One run per scenario cell with `--role` for the fresh block (a role entry must be added; the current CLI has none, so that is a small code change reviewed first). 3. Gate, report, decision. Cost: about 1 hour per cell on this machine (extended slow6 cells are the longest).
