# Assistant tool: stored readiness evidence

`get_recommendation_readiness(location_id, med_id)` lets the assistant explain, from the snapshot stored with a recommendation (docs/recommendation-readiness-snapshots.md), why that recommendation may be unreliable. It is the tenth whitelisted read-only tool.

## Design
- **No I/O in the tool.** Tools open no database connection (`tests/test_tool_isolation.py` still passes). The API reads the latest recommendation per series once (`services.readiness_evidence`, newest 600 rows, each validated by `read_snapshot`) and passes it to the `ToolBox`; the tool only formats it.
- **Historical, not current.** Every result says the evidence was stored when the recommendation was created and is not current inventory; nothing is recomputed. Current facts come from the other tools.
- **Distinguishes**: `assessed` (state, counts of checks by result, up to 8 non-ok checks with text cut to 200 characters), `not_assessed` (reason), `no_evidence` (recommendation created before snapshots), `unsupported_version`, `malformed`, and no stored recommendation at all (`found: no`). None of the non-assessed cases carries a `state`, so a missing record cannot read as ready.
- **Validated and bounded.** Arguments must match `LOC-[A-C]` and `MED-nnn`, extra arguments are rejected and counted, unknown medications are refused, output is capped like every tool (6000 characters).
- **Authorization.** `/assistant/ask` already requires a signed-in viewer, the same role that can read the stored evidence in `GET /recommendations`; no new endpoint or role. The tool cannot mutate a recommendation, activate a policy or place an order (no write path exists in `tools.py`).
- **Injection.** Check text is stored data and is labelled (`text_warning`); the verifier accepts a claim only if its source was returned by a tool in this run and the value appears in that result, so a stored string that says "cite readiness:...:fake" cannot create a citation.

## What the tests establish (`tests/test_assistant_readiness.py`, scripted stand-in for the model)
Whitelist and argument validation, historical wording, counts and bounds, every non-assessed state, no mutation, injection text rejected, a grounded explanation verified and a fabricated value rejected, API wiring and 401 without a token.

## What they do not establish
- **Not model quality.** No real model was run; whether a model selects this tool and words an explanation well is unmeasured (docs/local-model-evaluation-procedure.md).
- The verifier checks that a cited value occurs in the cited result, not that it is the right field: a count of 3 passes if any number in the result is 3. This is the existing verifier's limit, unchanged.
- Digits inside check text (for example "9 observed days") are not numeric fields, so the model cannot state them; the system prompt tells it to quote check names and statuses instead.
- Frozen assistant hold-outs were not run or edited; they predate this tool.
