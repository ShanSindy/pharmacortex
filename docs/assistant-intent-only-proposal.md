# Proposal: give a small local model less to do

Status: proposal for the maintainer. Nothing here is built. No model was run for this analysis; it re-reads the recorded results of the structured-claims development evaluation (#103, `qwen3:8b`,
41 cases written by the system's author, one run per case). The assistant stays experimental and off by default, and the model is not ready.

## What the recorded failures were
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
The model only proposes **what is being asked**, from a closed list. The application does the rest.

```json
{"category": "expiry", "location_id": "LOC-A", "med_id": "MED-001", "supplier_id": null}
```

1. `category` is one of the guided lookup categories (#109) or `unsupported`.
2. An id is accepted only if it occurs literally in the question, or is the location the user selected. This rules out invented ids such as the `MED-123` seen in run 1.
3. The application shows the reading ("Expiry exposure, MED-001 at LOC-A") by filling in the guided form. **The user presses Show.** Nothing is answered from the model's reading alone.
4. The guided query produces the figures, coverage and evidence, exactly as without a model.

No figure passes through the model, so claim verification is not weakened: there is nothing of the model's to verify. The claim path can stay as it is, or be removed later as a separate decision.

The remaining risk is a **wrong reading** that the user does not notice. Step 3 reduces it; it does not remove it. Without step 3, this design would be no safer than keyword matching.

## Costs
* Narrower: no comparisons or rankings beyond what a category already shows.
* One extra click.
* Whether it helps is unknown. A model that routes tools badly may also classify badly.

## Before any further model run
* A validation set of phrasings written by someone who has not seen the forms or the development cases, frozen first (#97 describes the protocol).
* Gates agreed in advance: share of correct readings, share of unsupported questions read as `unsupported`, and zero accepted ids that are not in the question.
* A baseline without a model (the guided form used by hand, and a literal keyword classifier), so the model has to earn its place.

## Contract (offline, not wired in)
`src/pharmacortex/lookup_intent.py` states the rules for accepting a reading, and `tests/test_lookup_intent.py` checks them with hand-written replies. Nothing
imports the module and no model is called.

* **Division of control:** the model proposes four fields. The application validates them, checks authorization (`known` must hold only ids the user may see),
  and leaves calculation, evidence retrieval and the answer to the guided query.
* **Rejected:** non-JSON, extra or repeated keys, unknown categories or ids, ids the question does not contain (except the selected location), a named id that
  was dropped or swapped, more than one id of a kind, exclusions, over-long or non-ASCII input.
* **On rejection, timeout or a missing model:** show the empty form. Never retry silently, never fall back to a guess.
* **If it is ever enabled:** off by default behind the existing assistant switch; no conversation history; the reply schema constrained at the model call.
