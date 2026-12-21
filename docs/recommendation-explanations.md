# Structured recommendation explanations

`src/pharmacortex/reco_explain.py` describes an advised order quantity from the **same calculation** that produced it: `recommend.compute` returns every
intermediate value once; `recommend.format_recommendation` renders the unchanged advice dict and `reco_explain.explain_calc` renders the explanation. No
language model is involved and nothing is recomputed, so the two cannot disagree.

Sections: `policy` (name, trigger, `experimental` flag), `observed_facts`, `derived_calculations`, `assumptions`, `recommendation` (action, trigger reason,
`quantity_steps` from target to rounded quantity, `requires_human_review`), `missing_information` (each with its effect on reliability), `uncertainty`,
`limitations`. The review-aware policy is labelled experimental and is never chosen implicitly; `explain(snap, loc, med, trigger="lead_only")`.

Missing data is never zero: no demand history gives `action: no_recommendation` with `advised_quantity: null`; fewer than 28 observed days, fewer than 3
supplier receipts (lead time assumed 5 days) or a caller-supplied forecast are listed under `missing_information`.

API: `make_recommendations` stores the explanation inside the existing `rationale` JSON (additive; `advised_qty` and the old keys are unchanged). The assistant
tool `get_replenishment_advice` output is deliberately unchanged (frozen assistant hold-outs pin it). `tests/test_recommend_golden.py` pins the advice
output of both triggers to values recorded before the refactor.

Limits: the explanation states the policy's own assumptions; it is not a validation of the policy and gives no clinical advice. The 28-day window and the
3-receipt minimum are the policy's existing constants, not freshness thresholds.
