# PharmaCortex architecture (synthetic-data prototype)

Layers (each only trusts the one below):
1. `synth.py` - seeded synthetic generator (ground truth kept apart from observed data).
2. `forecast.py` - chronological 70/15/15 split; baselines vs HistGradientBoosting. Validation WAPE GBM 0.147 / MA28 0.152; **test GBM 0.147 vs MA28 0.138**, so the risk core uses the MA28 trailing mean.
3. `risk.py` - deterministic stockout (precision 0.20 / recall 0.53, weak, disruption driven), expiry (0.857 / 1.0), anomaly MAD (0.525 / 0.802) vs IsolationForest (0.449 / 0.879). Thresholds tuned on validation only.
4. `tools.py` - 5 read-only whitelisted tools, jsonschema-validated args, bounded output, as-of snapshot, free-text notes labelled untrusted, rejected calls logged. No shell, SQL, network, files, or purchasing.
5. `llm.py` / `workflows.py` - loopback Ollama (127.0.0.1:11437, cloud disabled); bounded tool loop (6 steps, at most 8 tool call attempts per run, one overall deadline enforced on every model call and after every tool call; see "Assistant deadline" below), schema-constrained answer; citations (`source_id`) verified against tool results.
No clinical advice and no autonomous inventory or purchasing actions; outputs are decision support to be checked by a person.
Reproduce: `.venv/Scripts/python experiments/evaluate_runtime.py A B` (needs `tools/ollama-start.ps1`).

## Addendum 2026-12-13 (current architecture; the section above is the early-milestone record and is kept as written)
- Correction: `tools/ollama-start.ps1` was removed (blocked by the PowerShell execution policy and superseded). Start the local model with `.venv/Scripts/python tools/ollama_ctl.py start`.
- Layers added since: `api/` (FastAPI, PostgreSQL via SQLAlchemy/Alembic, argon2id + JWT, roles viewer/analyst/admin, append-only audit, JSON model registry with promotion gate, see docs/decisions/0001-model-registry-json-vs-mlflow.md), `lifecycle.py` (per-category forecast router, interval quantiles calibrated on train+validation residuals), `risk_prob.py` (Monte Carlo stockout probability), `recommend.py` (advisory replenishment with human review), `assistant.py` (scope guard → 9 read-only tools → claims verifier → one re-verified repair → deterministic fallback), `server.py` (serves `/api` and the React SPA with a strict CSP), `frontend/` (React 19 + TypeScript SPA, real API only).
- Full diagram, controls and open findings: docs/security-review.md. Operations: docs/operations.md. Container deployment (verified on macOS/Apple Silicon, 2026-12-14): docs/deployment.md.

## Assistant deadline (what is and is not bounded)

One question has one budget (`DEADLINE_S`, 90 s) covering the tool loop, the final answer and the repair round.
- **Model calls** are each limited to the smaller of 180 s and the time left (inside `llm.run_agent`); a call is never started with under 2 s left. The tool loop keeps a reserve (15 s, at most a quarter of the budget) for the final answer. A timed-out call is reported as `DeadlineExceeded` and the assistant falls back to the deterministic summary. Each call is a **total** deadline on a monotonic clock, not only a socket timeout: urllib's timeout limits each connect or read (an inactivity limit), so a server that keeps sending slowly could outlast it. `llm._post_json` therefore runs the request in a helper thread and the caller stops waiting at the deadline (the helper's own socket timeout is the same value, so an abandoned request closes shortly after). The remaining question budget is the real limit: the 180 s figure is only a per-call ceiling, and a call is never started with under 2 s left. Waiting for the generation slot (up to 5 s) is subtracted from the question budget first; the runtime's own queue wait, connection, model loading and generation all happen inside a call and so inside the budget. Tool execution, verification and the repair round are measured against the same budget; a tool that is already running cannot be interrupted (see below).
- **Fallback wording.** When the model is unavailable or its answer fails verification, the deterministic summary is chosen by question type: a risk or stockout list question gets the ranked list, an expiry or anomaly question gets that list, a replenishment or readiness question gets a fixed text that points to the Review form (`ADVICE_FALLBACK_TEXT`), and any other question (a single on-hand, open-order, lead-time or forecast figure) gets a fixed text saying the language model was not used and no figures are given (`NO_MODEL_TEXT`). Earlier, those other questions received an unrelated stockout list. A list is now given only when the whole question matches one of a few written forms per list, so negation, past periods, exclusions, unresolved names and other topics get the fixed text even if they mention risk; a named medication or location limits the list, and the list is headed with its criterion. It refuses many reasonable phrasings by design. Verification itself is unchanged: a figure is accepted only if it appears in a tool result, and digits that occur only inside stored free text (for example the detail of a stored data check) are deliberately not treated as grounded, because that text is untrusted data. The assistant page is labelled experimental.
- **Tool calls** are in-memory lookups on the immutable snapshot (no database, no network). They run inline, because a running thread cannot be killed safely and a detached worker would pile up. One that returns after the deadline fails the run explicitly (`tool <name> returned after the deadline`) and the model is not asked again. A tool that never returns cannot be interrupted and would hold the generation gate; this is a known limit, mitigated by bounded tool inputs and output size.
- **Repair** shares the same budget and is skipped when under 5 s remain.
- **Gate**: held for the whole run, released in `finally` on every path (success, timeout, error), so the next question proceeds. It is not released while a model call is still running.
- **Database**: assistant tools use no database connection, so no statement or lock timeout applies; request-level database timeouts for the API are a separate concern.
- **Client disconnect**: not detected; the run finishes or times out within the budget and its result is discarded. Cancelling an in-flight generation is not attempted.

## Addendum 2026-12-22 (version 1.0 candidate)
- **Snapshot and ownership.** `risk.Snapshot` is built once per data refresh (`api/services.Analytics.refresh` replaces it under a lock) and is never modified afterwards; every risk screen, recommendation, explanation, readiness assessment and assistant tool reads the same snapshot. `tests/test_stockout_probability_memo.py::test_supported_read_paths_never_modify_a_snapshot` checks that invariant; the type does not enforce it.
- **Stockout probability.** `risk_prob.stockout_probability` is memoised per snapshot (bounded LRU, results deep-copied, failures never stored, concurrent identical requests computed once) and the reorder-policy inference has an exact array implementation with the original scan as fallback. Results are identical to the unoptimised calculation; see docs/probability-optimization.md.
- **Recommendation evidence.** Each stored recommendation carries its explanation inputs and a readiness snapshot taken at creation (`reco_readiness`, `reco_explain`); the UI shows them as stored and never recomputes them with newer data.
- **Assistant (experimental, optional; language model off by default).** The API calls the model only when `PHARMACORTEX_ASSISTANT_LLM=on`; otherwise the answer is the labelled deterministic summary and the outcome is counted as `disabled`. Deployments that run the bundled model service must set it. 10 read-only tools. Thinking mode for the local model is explicit through `PHARMACORTEX_THINK` (accepted values `true`, `false`, `low`, `medium`, `high`, case-insensitive, or unset; any other value is a configuration error that is reported and never silently enables thinking; unset sends nothing, so a model that thinks by default does); reasoning text is never returned, logged or used as an answer. One question has one 90 s budget that includes waiting for the generation slot, each model call is limited to the time left and has a total deadline. Without the model, stockout, expiry and anomaly questions get the deterministic summary, and replenishment-advice and readiness questions get a fixed answer that says the model is needed, with no figures. Failure attribution from the first `qwen3:8b` measurement: docs/local-model-qwen3-8b-failure-analysis.md.
- **Evidence-grounded answers.** For the application, the model returns structured claims only and the application renders the text; see docs/evidence-grounded-claims.md.


## Forecast monitoring
`monitoring.forecast_report` recomputes the served forecasts for past windows from the snapshot and the active configuration (read-only, causal, no thresholds); see docs/forecast-monitoring.md.

## Operational workflow (2026-12-26)

Two kinds of information meet here and stay separate. **Model figures** are computed from synthetic inventory data as of its data date. **Recorded work** is what
people entered, as of now. Nothing flows from recorded work back into stock, and no model creates or closes a task.

```mermaid
flowchart LR
  subgraph computed["Computed from synthetic data (read-only)"]
    inv["Inventory, lots, orders, demand"] --> risk["Stockout, expiry and anomaly screens"]
    risk --> reco["Advisory replenishment (accept or reject, recorded only)"]
  end
  subgraph recorded["Recorded by people (location membership enforced)"]
    task["Task: owner, priority, due date, escalation"] --> handoff["Shift handoff: copy of unfinished tasks"]
    handoff --> ack["Acknowledged by another person"]
    handoff --> since["Since the last handoff: compared with tasks as they are now"]
    task --> done["Completed, cancelled or reopened"]
  end
  risk -. "a person raises a follow-up" .-> task
  reco -. "a person raises a follow-up" .-> task
  task --> history["Append-only task history and audit log"]
  handoff --> history
  task --> views["Overview counts and Daily huddle"]
  since --> views
```

- **Authorization.** Tasks, handoffs and every count of them are limited to the reader's locations, checked on each request. Reassigning, completing or cancelling a task is limited to its owner, its
  creator, a supervisor of the location or an administrator. The audit log is for administrators.
- **No inventory effect.** Completing a task records that a person says it was done. An observed discrepancy, its investigation and a confirmed correction remain
  different things; the application records the first two as tasks and has no function that adjusts stock.
