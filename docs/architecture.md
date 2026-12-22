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
- **Model calls** are each limited to the smaller of 180 s and the time left (inside `llm.run_agent`); a call is never started with under 2 s left. The tool loop keeps a reserve (15 s, at most a quarter of the budget) for the final answer. A timed-out call is reported as `DeadlineExceeded` and the assistant falls back to the deterministic summary. The timeout is a socket timeout; because replies are not streamed, it bounds the wait for the whole generation.
- **Tool calls** are in-memory lookups on the immutable snapshot (no database, no network). They run inline, because a running thread cannot be killed safely and a detached worker would pile up. One that returns after the deadline fails the run explicitly (`tool <name> returned after the deadline`) and the model is not asked again. A tool that never returns cannot be interrupted and would hold the generation gate; this is a known limit, mitigated by bounded tool inputs and output size.
- **Repair** shares the same budget and is skipped when under 5 s remain.
- **Gate**: held for the whole run, released in `finally` on every path (success, timeout, error), so the next question proceeds. It is not released while a model call is still running.
- **Database**: assistant tools use no database connection, so no statement or lock timeout applies; request-level database timeouts for the API are a separate concern.
- **Client disconnect**: not detected; the run finishes or times out within the budget and its result is discarded. Cancelling an in-flight generation is not attempted.

## Addendum 2026-12-22 (version 1.0 candidate)
- **Snapshot and ownership.** `risk.Snapshot` is built once per data refresh (`api/services.Analytics.refresh` replaces it under a lock) and is never modified afterwards; every risk screen, recommendation, explanation, readiness assessment and assistant tool reads the same snapshot. `tests/test_stockout_probability_memo.py::test_supported_read_paths_never_modify_a_snapshot` checks that invariant; the type does not enforce it.
- **Stockout probability.** `risk_prob.stockout_probability` is memoised per snapshot (bounded LRU, results deep-copied, failures never stored, concurrent identical requests computed once) and the reorder-policy inference has an exact array implementation with the original scan as fallback. Results are identical to the unoptimised calculation; see docs/probability-optimization.md.
- **Recommendation evidence.** Each stored recommendation carries its explanation inputs and a readiness snapshot taken at creation (`reco_readiness`, `reco_explain`); the UI shows them as stored and never recomputes them with newer data.
- **Assistant.** 10 read-only tools. Thinking mode for the local model is explicit through `PHARMACORTEX_THINK` (unset keeps the previous behaviour); reasoning text is never returned, logged or used as an answer. Without the model, stockout, expiry and anomaly questions get the deterministic summary, and replenishment-advice and readiness questions get a fixed answer that says the model is needed, with no figures.
