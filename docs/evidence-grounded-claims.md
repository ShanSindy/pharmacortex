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

Unchanged: the tool whitelist, read-only access, policy guard, call and repair budgets, deadlines and fallback. `tests/test_claims.py` and `tests/test_intent.py` hold the adversarial cases and mutation tests that switch a control off and show its attack then passes.

## Question relevance (`src/pharmacortex/intent.py`)
A claim can be correct and still not answer the question. The application reads the request from the question itself, never from anything the model says about it, and only whole questions written in a small set of forms are accepted: one item's stockout probability, stock on hand, open orders, forecast, days of cover, expiry exposure, demand anomalies, replenishment advice or stored readiness; supplier lead time; a two-item comparison; a location's stockout ranking or anomalies. There is no "what needs attention" form: the location flag counts use the days-of-cover rule and name no item, so they can show none while the simulated probability is above the alert level.

| Question | Result |
|---|---|
| one of the forms, complete | answered by the application where a guided lookup covers it, or for expiry; otherwise the model, if enabled, is asked and every claim must match the requested item, location or supplier, metric and operation |
| one of the forms, location missing | the application asks for it; no model call |
| anything else (another horizon, negation, "why", two requests at once) | no model call; the deterministic list if the question is one of its forms, otherwise a plain non-answer |

Where the records hold a more informative figure, a weaker true one does not stand in for it: a stored readiness state cannot be replaced by "evidence found", a not-ready or ready-with-warnings state comes with its check count, and an observed lead time is not replaced by the catalogue value. A ranking answer must be the top of the ranking, in order, of the length the question gives (five if it gives none), and says how many were ranked. A model's claims about a forecast must come from the one calculation the check names; the application itself uses the served forecast (below).

Figures are refused where the tool's zero means "nothing to compute from": expiry with no lot records for stock on hand, or a lot snapshot holding stock that has since expired (the weekly snapshot makes this refusal fairly common), and anomaly counts without a baseline.

Costs of this choice: many reasonable phrasings are refused, and the list questions no longer call the model at all. The forms were written by someone who had seen the development cases and the page's examples, so results on those are not independent evidence of coverage. It is not language understanding.

For an accepted form the application already knows which evidence answers it, so it can answer with no model (below).

## Figures that are refused or qualified
Some tools return 0 when there is nothing to compute from. Expiry figures are refused with no lot records for stock on hand, or when the last weekly lot snapshot holds stock that has expired since (this makes the refusal fairly common). Anomaly counts are refused without enough history for a baseline. A probability, days of cover or advised quantity is refused when recent demand records are too few or patchy, or when the stock counted includes expired lots; a probability with no recent demand is refused, since nothing was simulated. Probabilities under 1% or over 99% are worded that way. An expiry estimate is refused on the same demand gate. A location's count of medications flagged for expiry is refused when any one item cannot be assessed; in an independent reviewer's probe of unmodified synthetic data that was 119 of 423 location snapshots (28%), rising with the age of the weekly lot snapshot, so that figure is often unavailable. A probability difference smaller than the simulation's noise says so, and a missing stored recommendation is not worded as stored evidence.

## Direct answers (`src/pharmacortex/direct.py`)
For a complete question in a supported form, the application already knows the item, figure and operation. It answers itself when the model is off, busy, fails or does not pass verification, and always for the kinds listed below. Where no guided lookup covers the question it picks the records and runs them through the same `claims.verify` and `intent.check` a model's claims pass, so the same figures are refused for the same reasons. The answer is labelled a deterministic summary, not AI. Questions outside the forms get the fixed list or non-answer as before.

**Where a guided lookup answers the same question** (stock on hand, open orders, stockout ranking, current data readiness, forecast), the typed question is answered by that
lookup, with its gaps and "check first" lines, and in the application the model is not asked (nor for expiry, whose lot-record caveats are applied by this code). A forecast is the served model's figure, as on the Forecast page. A readiness
question that names the recommendation gets the evidence stored with it; one that does not gets the current data.

**Location and two-site forms**, answered only by the guided lookups and never put to a model: recorded waste for a stated period of 7 to 180 days ("waste at LOC-A in the
last 30 days"), missing records ("which records are missing at LOC-A"), open orders ("open purchase orders at LOC-A"), and one medication's stock on hand or open orders
compared across two locations ("compare the stock on hand of MED-001 at LOC-A and LOC-B"). The answer carries the lookup's summary and limitations. A waste question without
a usable period is asked back; no period is assumed. Estimates (probability, cover, expiry, forecast) are not compared across locations.

**The other forms** (stockout probability, days of cover, expiry, anomalies, replenishment advice, lead time, stored readiness) go through claims. They use the same evidence
gates; expiry also says when some stock has no lot record. `tests/test_typed_and_guided_agree.py` checks typed against guided answers on complete and gappy data.

**Known differences.** Lead time uses all received orders, the guided supplier view a chosen period. Anomaly counts use the last 14 records, the Risks page 14 calendar
days. "Recommended quantity" without "order" is not accepted, because it can be a dosing question.

**What a typed question cannot say.** Only recorded waste takes a period, counted back from the data date; there are no start and end dates. Every other figure has one fixed horizon, and a question naming another is refused. Medication and location are
filters; a question naming two of either beyond a two-item or two-location comparison, or adding any condition, is not one of the forms. A location chosen beside the question is used only when
the question names none. Anyone who can sign in may ask: the application has no per-location permissions.

Measured before the guided lookups took over part of these forms, and not rerun since; on the development cases' expectations (no model involved): 18 of 20 supported-form questions scored correct; the other two were read by hand and are correct (the scorer cannot compare a state). All 8 paraphrases were refused and all 13 boundary cases showed no figure. This is by construction more than evidence: the forms and the answers have the same author.

## What this does not establish

* That every rendered figure matches its record says nothing about whether the model chose the facts that answer the question. Relevance is checked separately (above), only for the supported forms; a selection can match the form and still leave out context a person would want.
* Text answers cannot express causes, advice, or anything outside the metric catalogue. Some questions that had answers before now have none.
* Demand-based figures come from the most recent recorded days, which the sentence dates; expiry figures use the last lot snapshot, which is also dated. Projected units is not offered.
* **No live model has been run with this format.** Earlier measurements used the prose format and do not apply. The assistant stays experimental and off by default.
* The older prose verifier remains in the code for the frozen evaluation harnesses, which call `assistant.ask` without `structured=True`. The application does not use it.
