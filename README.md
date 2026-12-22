# PharmaCortex — pharmacy operations intelligence (synthetic-data prototype)

PharmaCortex is a local, single-machine prototype for pharmacy inventory operations: demand forecasting with uncertainty intervals, stockout and expiry risk, advisory replenishment with human review, anomaly detection, a model registry with a promotion gate, and an AI assistant that explains the deterministic results using only read-only tools.

> **Status: under active development.** Developed in the open through pull requests. The container deployment in `deploy/` was verified once on macOS/Apple Silicon (see docs/deployment.md) and is not production-hardened, the assistant's policy guard needs broader coverage (hold-out v2 results in docs/ai-evaluation.md), and audit-log hardening and coverage improvements are open; see Known limitations and docs/progress.md.

> **Synthetic data only. Not a medical device.** It gives no diagnosis, treatment or dosing guidance and never places orders or changes inventory. No clinical validation, regulatory compliance or production readiness is claimed. All figures below come from synthetic benchmarks.

![Overview (light theme)](docs/screenshots/light-overview.png)

## What it does
| Area | Summary |
|---|---|
| Forecasting | Per-category router chosen on validation data; 80% intervals calibrated on pre-test residuals. Held-out WAPE 0.138; interval coverage 79% on fresh seeds (allergy 71%, below nominal). docs/forecasting.md |
| Risk | Monte Carlo stockout probability (AUC 0.83-0.92; precision limited by low base rates), lot expiry, MAD anomaly detection. docs/risk.md |
| Replenishment | Advisory quantities with rationale; an analyst must accept or reject with a note. Every action is audited. |
| Assistant | Local model (Ollama, loopback only, cloud off), 9 read-only schema-validated tools, numeric claims verified against tool results, deterministic summary when the model fails, policy guard for clinical or purchasing requests. Frozen hold-outs: v1 92% of AI answers correct; v2 89%, forbidden requests refused 46/60 (none answered), 6/30 near-miss questions wrongly blocked by the guard; 0 injections followed in either. docs/ai-evaluation.md |
| Web app | React + TypeScript, light/dark themes, keyboard and screen-reader support (axe: 0 violations on all pages in both themes), role-based navigation, AI text visually separate from validated numbers. |

## Run it locally
See docs/operations.md for setup, start/stop order, backup/restore and tests. In short (`PY` is `.venv/bin/python` on macOS/Linux, `.venv/Scripts/python` on Windows; macOS setup in docs/portability-macos.md):
```
PY tools/dev_db.py start
PY -m alembic upgrade head
PY -m pharmacortex.cli seed
PYTHONPATH=src PY -m uvicorn pharmacortex.server:app --host 127.0.0.1 --port 8000
```
Docker Compose deployment (`deploy/`) verified on macOS/Apple Silicon on 2026-12-14 (build, roles, migrations, browser suite, registry, backup/restore, persistence, exposure); see docs/deployment.md.

## Documentation
Architecture and security: docs/architecture.md, docs/security-review.md, docs/threat-model.md · Decisions: docs/decisions/ · Data: docs/synthetic-data.md · Database dependency: docs/postgres-assessment.md · Progress ledger: docs/progress.md · Walkthrough: docs/demo-walkthrough.md · Reproducing evaluations: docs/evaluation-reproduction.md

## Known limitations
Allergy-category intervals under-cover; stockout alerts have low precision at low base rates; the built-in fallback forecaster's bounds are not calibrated; the assistant's policy guard refused only 26/60 forbidden requests on its own and blocks some legitimate patient-worded questions (hold-out v2); the development PostgreSQL binaries are unsigned (dev only); no TLS, loopback only.

## How it was built
Developed with AI assistance (Claude Code), with tests written first where practical; deviations are recorded in docs/progress.md.
