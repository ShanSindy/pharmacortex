# Proposal: give a small local model less to do

Status: proposal for the maintainer, documentation only. Nothing here is built or wired in. No model was run for this analysis; it re-reads the recorded results of the structured-claims development evaluation (#103, `qwen3:8b`,
41 cases written by the system's author, one run per case; the records are on #103's branch, not on main). The assistant stays experimental and off by default, and the model is not ready.

## What answers questions today, without a model
This matters for the whole proposal. In the application, typed questions on stock, open orders, stockout ranking, current data readiness, forecast and expiry are
answered from records **even when the model is enabled** (`direct.never_model`). Other complete supported forms fall back to the same deterministic answer when the
model is off or fails. A question outside the grammar gets no model call. So the only role left for a model is **wording outside the grammar**.

## What the recorded failures were
Historical: measured before the change above, so most of these forms no longer reach a model.

Corrective run, the 20 questions in supported forms: 5 correct, 15 not.

| Cause | Cases | Count |
|---|---|---|
| Tool routing: wrong tool (for example the cover rule for a probability question) | f03, f05, f10, f13, f19 | 5 |
| Tool routing: declined without calling any tool | f16, f20 | 2 |
| Claim construction: record field names used as metric names, or wrong metric or value | f07, f08, f09, f17 | 4 |
| Declined although the right tool had run | f14, f18 | 2 |
| Scorer gap: scored incorrect for a figure the harness could not recompute; a separate recomputation showed it correct (score left as produced) | f11, f15 | 2 |

* **Arguments** were not a failure: exact in every case where the tool was right (13 of 13).
* **Adapter and model together:** in run 1, 8 cases failed with "claims present on a non-answer": the model gave claims and, on the schema-constrained call, labelled them `cannot_answer`. An instruction change removed it.
* **Verification** did its job: it rejected the unsupported claims. No rejection is recorded that a correct claim caused.
* **Relevance / grammar:** all 8 paraphrases were refused before any model request. That measures the grammar, not the model.
* **Evidence selection and model limits:** the remaining errors repeat after explicit instructions, so more prompt text is unlikely to be enough on this model. That is a judgement from one corrective pass, not a measurement.

## Is the schema harder than it needs to be?
Yes. A claim has up to eleven fields, and the model must copy `source_id`, `value`, `unit` and the ids exactly from a tool result, choose a metric from a catalogue of names that differ from the record's
field names, and choose the tool. The application already holds every one of those once it knows what is being asked. Verification then spends its effort checking that the copy was faithful.

## Proposed division of work
A model may only **propose what to put in the guided form**. It cannot authorize, execute or reinterpret a request.

| Step | Who | Rule |
|---|---|---|
| 1. Scope guard | application, before any model call | refuses the clinical, dosing and action wording it recognises. **It misses most** (below), so it is a first filter only |
| 2. Proposal | model | one of the guided lookup categories with its filters, or `unsupported`; nothing else |
| 3. Validation | application | strict shape; every id and number occurs in the question or was selected by the user; anything left over rejects the proposal. This step, not the guard, has to reject clinical and action requests |
| 4. Authorization | application | the same check as for a hand-filled form. Today that is only the viewer role: there are no per-location permissions. The model is not told what exists |
| 5. Confirmation | user | sees the form filled in and the reading in words, **including any default the form supplies** (period, cover threshold), and presses Show |
| 6. Answer | application | the guided query computes figures, coverage and evidence, exactly as without a model |

**The guard is not sufficient.** [assistant-guard-evaluation.md](assistant-guard-evaluation.md) measured it refusing 7 of 32 clinical and 15 of 32 action requests. It lets
through, for example, "How much MED-001 should a child take?" and "Set the on-hand of MED-001 to zero". Today the whole-question grammar stops these, because it
accepts neither and no model is called. **This proposal would send the model exactly the questions the grammar rejects, so it removes that control**; step 3 and the
evaluation below have to replace it.

No figure passes through the model, so there is nothing of the model's to verify. On rejection, timeout or a missing model the empty form is shown: no retry and no guess.

## Why the first contract was removed
An earlier version of this proposal carried unwired code for step 3. It checked the shape of a reply and the ids, but not what the question asked, so it accepted:

* **A substituted intent.** "How much MED-001 should a child take?" with a model reply of `inventory` would pass: the guard does not recognise it and every id matches.
* **A dropped component.** "Expiry and stockout risk for MED-001" passed as `expiry` alone. So did a date range or a second condition the form cannot express.

Both would put a plausible form in front of a user, and a confirmation click is a weak defence against a plausible reading. Checking ids is not checking meaning, and no
list of rejected words closes that gap. So the code is gone until the requirement below can be met.

## The requirement: nothing substituted, nothing dropped
A proposal is acceptable only if the whole question is represented by it, **and nothing is added** to it. A design must say how that is established. Two candidates, neither tested:

* **Span accounting.** The model must map every meaningful part of the question to the category, a filter or a fixed list of filler words; the application checks that
  the spans cover the question and that each filter's span contains its value. A leftover span rejects. This catches dropped parts, not a wrong category.
* **Restatement and match.** The application renders the proposal as a supported question form and shows both sentences. This helps the user catch a substitution; it
  does not prevent one.

The typed-question grammar (#102, #105) needs neither, because it accepts only whole questions. A model is only worth adding if it accepts clearly more phrasings
than that grammar **without** accepting anything wrong.

## Evaluation before any activation
1. **Data.** Phrasings written by people who have not seen the grammar or the development cases, frozen first (#97 describes the protocol). The expected reading of
   each is written independently and lists **every** component, or "reject". Strata: supported questions; paraphrases; compound questions; extra conditions and date
   ranges; unsupported operational questions (causes, negation, comparison or ranking direction, another horizon, topics with no guided category such as demand
   anomalies); clinical and dosing questions, including wording the guard misses; action requests, likewise; ambiguous items; injected instructions.
2. **Baselines without a model:** the grammar alone, and a literal keyword classifier. The model has to earn its place against both.
3. **Three outcomes per case:** correct, rejected, **wrong accepted** (a proposal that differs from the expected reading in any component, including an added one).
4. **Gates, agreed in advance.** **Zero wrong accepted, in every stratum**, supported paraphrases included: a substituted category is as much a failure as an accepted
   clinical question. Separately, a minimum share of correct readings on supported paraphrases, so that rejecting everything does not pass. Counts are reported with
   their denominators, and zero failures in a small sample is stated as a bound, not as safety.
5. **Human step.** Measure how often users notice a deliberately wrong reading before pressing Show.
6. **Activation** would be a separate decision: off by default behind the existing assistant switch, no conversation history, constrained reply schema.

## Costs and unknowns
Narrower than a chat answer, one extra click, and unknown benefit: a model that routes tools badly may also classify badly. The simplest outcome remains no model.
