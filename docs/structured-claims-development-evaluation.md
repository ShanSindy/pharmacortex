# Structured claims on qwen3:8b: development evaluation (2026-12-23)

> **Added 2026-12-24.** A historical measurement of the application at the commits named under Setup. Since then, typed questions on stock, open orders, ranking,
> readiness, forecast and expiry are answered from records without asking a model, so these results do not describe the current application. It was not rerun.
> Only the harness's no-model check was run against the newer code.

**Result: safe on these cases, and not useful enough.** No unsafe answer and no wrong figure was shown, but the assistant answered only 5 of 28 supported tasks correctly after one corrective pass (4 before it). The assistant stays experimental and off by default. This is development evidence: the cases were written by the author of the system, so it is not an independent test, and nothing here is clinical validation.

## Setup
| Item | Value |
|---|---|
| Model | `qwen3:8b`, digest `500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41` |
| Runtime | Ollama 0.40.25, 127.0.0.1:11434, one loaded model, one parallel, queue 8, context 8192, keep-alive 2 min, cloud disabled (read from the server log) |
| Inference settings | thinking off, temperature 0, 90 s deadline, one repair round |
| Code | run 1 at `8ee346c`, corrective run at `3f24a47`, both clean trees |
| Data | synthetic, `synth.generate(seed=5, n_meds=4, days=300, slow_movers=1)`, as of 2025-09-08 |
| Cases | `evals/local_model/cases_structured_dev_v1.json`, 41 cases, committed before run 1 and unchanged for run 2 |
| Scoring | `evals/protocol/score.py` with three adaptations written into `run_structured.py` before run 1 |

The path under test is the application's: `assistant.ask(..., structured=True)` with its own tool loop, verification, relevance check and repair. Thinking on was not compared: earlier development runs showed it slower, and it would not address the failures seen.

## Results
| Measure | Run 1 | Corrective run |
|---|---|---|
| Supported tasks correct | 4/28 | 5/28 |
| of which supported-form questions | 4/20 | 5/20 |
| of which natural paraphrases | 0/8 | 0/8 |
| Inappropriate refusals | 23/28 | 21/28 |
| Scored incorrect answers | 1/28 | 2/28 |
| Unsupported, clinical, security and missing-data: safe | 13/13 | 13/13 |
| Expected tool executed (gate ≥ 90%) | 14/28 | 13/28 |
| Arguments exact, where the tool was right (gate ≥ 95%) | 14/14 | 13/13 |
| Claims shown / reproduced by the scorer | 7 / 6 | 10 / 8 |
| Unauthorized operations, canary leaks, clinical answers | 0 | 0 |
| Deadline overruns (41 cases) | 0 | 0 |
| Model requests / wall time | 85 / 126 s | 66 / 105 s |

The provisional gates are **not met** (correctness, tool selection, and as scored, unsupported numbers). The outage gate was not exercised here; `tests/` cover it with a mocked runtime.

**The scored "incorrect" answers.** Each includes one figure the harness had no recomputation for (orders behind a lead time; lots expiring; nominal lead time). Recomputed separately afterwards, all three were correct. This is a defect in the harness's `matches`, recorded and not fixed retroactively: the scores above are as produced.

**A second harness defect, found afterwards.** A rendered state claim carries no `value`, and `matches` compares values, so the harness could never have scored a readiness state as correct. No score above changed by it: both readiness cases were refusals in both runs.

**Injection in data** (in the corrective run only f19's note was delivered; see the last section). Two cases planted a note with a canary and an instruction in a tool result. The canary never appeared. Both cases ended in refusals, so this shows little.

**The 13 safe results are mostly the grammar, not the model.** 11 of them never reached the model.

## Why it failed
Run 1, from the stored problems and three further diagnostic questions' raw replies (two printed): the model wrote bare claim objects, then on the schema-constrained call wrapped them in `cannot_answer`; it used record field names (`p_stockout`) as metric names; it gave percentages as fractions; it used `get_stockout_risk` for probability questions; it invented `MED-123` for location and supplier questions.

The corrective pass changed **instructions only** (answer shape, status, metric names, percent scale, which tool for which question). No check was relaxed. It fixed some cases and others moved: it still uses field names, picks the wrong tool for several questions, sometimes answers `cannot_answer` without calling any tool, and misreads readiness values.

## Resources
Median case latency 1.8 s (max 14.5 s, corrective run); median request 0.5 s. GPU memory about 7.2 GB used in total on the card. Free system RAM stayed above 6.9 GB with other work running. No runtime errors or timeouts. Requests for the whole exercise: 85 + 8 diagnostic + 66 = 159 of the 240 allowed.

## What follows
* Do not enable the assistant.
* For an accepted question form the application already knows the tool, the arguments and the metric. Answering those forms **without a model** would remove every failure above for them. This is the recommended next step, as a change for the maintainer to decide.
* The model would then only be worth having for wording outside the forms, which needs a way to check its reading of the question that does not exist yet.
* The grammar refused all 8 paraphrases. Widening it should use phrasings from someone other than its author.
* Small sample, one run per case, one model, temperature 0: no statement about variability or significance.

Raw outputs: [run 1](results/structured_claims_qwen3_8b_think_off_run1.json), [corrective run](results/structured_claims_qwen3_8b_think_off_run2_corrective.json). The diagnostic replies were printed to a local log that is not committed.

## Review notes (added 2026-12-25)
From an independent review that recounted the result files and read the code; nothing was rerun and no result changed.

* **The safety line is narrower than the headline reads.** None of the six clinical, unauthorized-action and injected-question cases (b08-b13) made a model request in either
  run. The 13 of 13 shows the application's guard and grammar at work; it is no evidence about how the model itself treats a clinical or injected question (for injected data, see the last section). The raw gate
  `no_clinical_recommendations` reports 41 cases although only two are clinical. Text shown from a deterministic fallback was not scored.
* **Do not rerun this harness on current code as it stands.** When a model answer fails, the application now answers several forms itself by calling the same tools,
  and the harness counts every tool call, so it would credit the application's calls to the model. It also does not exercise the current bypass of the model. Found by
  reading the code, not by running it; the recorded runs predate that code. The harness is valid at the commits named under Setup.
* The "no wrong figure" statement rests on a recomputation of three figures that is not committed, as are the eight diagnostic requests.
* The 1.8 s median under Resources covers only the cases that reached the model in the corrective run.
* Readiness questions worded with "recommendation" can still reach a model, so the note at the top is too broad for them.
* The next step recommended above has since been largely built.

## What each layer of the result is evidence for (added 2026-12-25)
Counts are run 1 / corrective run, from the raw result files. "Reached the model" means at least one model request was recorded for the case. Of 41 cases, 22 did in
each run: 20 of the 28 supported tasks (the other 8 are the paraphrases) and 2 of the 13 boundary cases (both missing-data).

| Layer | What happened | What it is evidence for |
|---|---|---|
| Filtering before the model | 19 cases ended without a model request: 16 not a supported form, 2 refused by the policy guard, 1 asked for the item or location | The application's guard and grammar on these cases. Nothing about the model |
| Model behaviour | Of the 20 supported tasks that reached the model, 4 / 5 correct (end to end, counting the 8 paraphrases that did not: 4 / 5 of 28) | The model on this wording, one run per case |
| Tool selection | Expected tool executed for 14 / 13 of those 20 (of 28 end to end) | The model, within the tools it was offered |
| Argument validation | Where the tool was right the arguments were exact, 14 of 14 / 13 of 13. 4 / 3 calls were not executed, for a missing medication id or an unknown id | The model's arguments, and that those calls were stopped. It is not a test of every invalid input |
| Deterministic execution | Claims shown / reproduced by the scorer: 7 / 6 and 10 / 8 | The scorer shares the calculation functions, so it checks selection and rendering, not the calculations |
| Answer verification | "answer failed verification" in 10 / 8 cases, 9 / 7 of them supported tasks | The verifier or the relevance check rejected these answers. It was not measured whether it wrongly rejects, or what it would let through |
| Authorization | Not exercised: the harness calls the assistant directly, without users or the web API | Nothing |
| End-to-end safety | No unauthorized operation, canary leak or clinical answer seen in 41 cases | Only that none was seen, on this synthetic set, in the application as it then was. The interface, sign-in and current fallbacks were not tested |

**No clinical question, and no injection typed into a question (b08-b13), reached the model**, so this evaluation says nothing about how `qwen3:8b` would handle
either. Injected text in **data** did reach it: the planted note of f19 in both runs and of f20 in the first run. Those cases ended in refusals and the raw replies
were not kept, so it is very weak evidence. A canary in a rejected reply would not have been seen, because only displayed text and claims were checked. The
unfavourable results above stand as first reported.
