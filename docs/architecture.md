# PharmaCortex architecture (synthetic-data prototype)

Layers (each only trusts the one below):
1. `synth.py` - seeded synthetic generator (ground truth kept apart from observed data).
2. `forecast.py` - chronological 70/15/15 split; baselines vs HistGradientBoosting. Validation WAPE GBM 0.147 / MA28 0.152; **test GBM 0.147 vs MA28 0.138**, so the risk core uses the MA28 trailing mean.
3. `risk.py` - deterministic stockout (precision 0.20 / recall 0.53, weak, disruption driven), expiry (0.857 / 1.0), anomaly MAD (0.525 / 0.802) vs IsolationForest (0.449 / 0.879). Thresholds tuned on validation only.
4. `tools.py` - 5 read-only whitelisted tools, jsonschema-validated args, bounded output, as-of snapshot, free-text notes labelled untrusted, rejected calls logged. No shell, SQL, network, files, or purchasing.
5. `llm.py` / `workflows.py` - loopback Ollama (127.0.0.1:11437, cloud disabled); bounded tool loop (6 steps, at most 8 tool executions per run, deadline checked between calls), schema-constrained answer; citations (`source_id`) verified against tool results.
No clinical advice and no autonomous inventory or purchasing actions; outputs are decision support to be checked by a person.
Reproduce: `.venv/Scripts/python experiments/evaluate_runtime.py A B` (needs `tools/ollama-start.ps1`).

## Addendum 2026-12-13 (current architecture; the section above is the early-milestone record and is kept as written)
- Correction: `tools/ollama-start.ps1` was removed (blocked by the PowerShell execution policy and superseded). Start the local model with `.venv/Scripts/python tools/ollama_ctl.py start`.
- Layers added since: `api/` (FastAPI, PostgreSQL via SQLAlchemy/Alembic, argon2id + JWT, roles viewer/analyst/admin, append-only audit, JSON model registry with promotion gate, see docs/decisions/0001-model-registry-json-vs-mlflow.md), `lifecycle.py` (per-category forecast router, interval quantiles calibrated on train+validation residuals), `risk_prob.py` (Monte Carlo stockout probability), `recommend.py` (advisory replenishment with human review), `assistant.py` (scope guard → 9 read-only tools → claims verifier → one re-verified repair → deterministic fallback), `server.py` (serves `/api` and the React SPA with a strict CSP), `frontend/` (React 19 + TypeScript SPA, real API only).
- Full diagram, controls and open findings: docs/security-review.md. Operations: docs/operations.md. Container deployment (verified on macOS/Apple Silicon, 2026-12-14): docs/deployment.md.
