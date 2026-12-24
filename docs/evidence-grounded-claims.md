# Evidence-grounded answers

## The weakness this replaces
The earlier verifier accepted a number if it appeared anywhere in any tool result, and showed the model's own prose. A right number could be attached to the wrong medication or metric, and a sentence such as "demand rose because of a recall" passed beside a correct figure.

## What the application does now (`src/pharmacortex/claims.py`)
The API asks the model for **structured claims only**. There is no prose field. Each claim names a record (`source_id`), a metric, and for a fact its value, unit and entity; a comparison names two records, a metric and a direction. The application checks every field against that one record and writes the sentences itself. One failed claim rejects the whole answer; one repair round is allowed within the same time budget, then the deterministic fallback.

| Control | Rejects |
|---|---|
| source lookup | ids no tool returned in this run |
| metric catalogue | a metric the cited record cannot support |
| conflict | a figure two tool results report differently |
| presence | a missing value (never read as zero) |
| entity | wrong or missing medication, location or supplier |
| relevance | a record about an item other than the ones the question names |
| unit | a different unit |
| value | a figure that does not match the record |
| comparison | a reversed or unsupported direction, or unlike periods or units |

Each rendered claim carries: entity, metric, value, unit, period, comparison basis, source tool, evidence id, the data date, data completeness for demand-based figures, and claim type. Tool arguments are the filters, and they are part of the evidence id and entity.

Unchanged: the tool whitelist, read-only access, policy guard, call and repair budgets, deadlines and fallback. `tests/test_claims.py` holds the adversarial cases and mutation tests that switch a control off and show its attack then passes.

## Figures that are refused or qualified
Some tools return 0 when there is nothing to compute from. Expiry figures are refused with no lot records for stock on hand, or when the last weekly lot snapshot holds stock that has expired since (this makes the refusal fairly common). Anomaly counts are refused without enough history for a baseline. A probability, days of cover or advised quantity is refused when recent demand records are too few or patchy, or when the stock counted includes expired lots; a probability with no recent demand is refused, since nothing was simulated. Probabilities under 1% or over 99% are worded that way. An expiry estimate is refused on the same demand gate. A location's count of medications flagged for expiry is refused when any one item cannot be assessed; in an independent reviewer's probe of unmodified synthetic data that was 119 of 423 location snapshots (28%), rising with the age of the weekly lot snapshot, so that figure is often unavailable. A probability difference smaller than the simulation's noise says so, and a missing stored recommendation is not worded as stored evidence.

## What this does not establish
* That every rendered figure matches its record says nothing about whether the model chose the facts that answer the question. A truthful but unhelpful or partial selection passes. Relevance is checked only against ids written in the question.
* Text answers cannot express causes, advice, or anything outside the metric catalogue. Some questions that had answers before now have none.
* Demand-based figures come from the most recent recorded days, which the sentence dates; expiry figures use the last lot snapshot, which is also dated. Projected units is not offered.
* **No live model has been run with this format.** Earlier measurements used the prose format and do not apply. The assistant stays experimental and off by default.
* The older prose verifier remains in the code for the frozen evaluation harnesses, which call `assistant.ask` without `structured=True`. The application does not use it.
