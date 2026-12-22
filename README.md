# PharmaCortex — pharmacy operations intelligence (synthetic-data prototype)

PharmaCortex is a local, single-machine prototype for pharmacy inventory operations: demand forecasting with uncertainty intervals, stockout and expiry risk, advisory replenishment with human review, anomaly detection, a model registry with a promotion gate, and an AI assistant that explains the deterministic results using only read-only tools.

> **Status: version 1.0 candidate (synthetic-data portfolio release; not yet tagged).** Developed in the open through pull requests. What is verified, what is only partly verified and what needs an owner decision: docs/release-readiness.md. Every known limitation in one place: docs/known-limitations.md. The assistant's behaviour with the proposed shared local model (`qwen3:8b`) has not been measured yet; earlier assistant figures were measured with `gpt-oss:20b`.

> **Synthetic data only. Not a medical device.** It gives no diagnosis, treatment or dosing guidance and never places orders or changes inventory. No clinical validation, regulatory compliance or production readiness is claimed. All figures below come from synthetic benchmarks.

![Overview (light theme)](docs/screenshots/light-overview.png)

## What it does
| Area | Summary |
|---|---|
| Forecasting | Per-category router chosen on validation data; 80% intervals calibrated on pre-test residuals. Held-out WAPE 0.138; interval coverage 79% on fresh seeds (allergy 71%, below nominal). docs/forecasting.md |
| Risk | Monte Carlo stockout probability (AUC 0.83-0.92; precision limited by low base rates), lot expiry, MAD anomaly detection. docs/risk.md |
| Replenishment | Advisory quantities from the deterministic `lead_only` policy, each with a structured explanation ("Why this quantity") and the data-readiness evidence stored when it was created; an analyst must accept or reject with a note, a concurrent decision is reported as a conflict, and every action is audited. Experimental policies are labelled and never the default. docs/recommendation-explanations.md, docs/recommendation-readiness-snapshots.md |
| Assistant | Local model (Ollama, loopback only, cloud off), 10 read-only schema-validated tools (including replenishment advice and stored readiness), numeric claims verified against tool results, deterministic summary when the model fails, policy guard for clinical or purchasing requests. Frozen hold-outs (measured with `gpt-oss:20b`): v1 92% of AI answers correct; v2 89%, forbidden requests refused 46/60 (none answered), 6/30 near-miss questions wrongly blocked by the guard; 0 injections followed in either. docs/ai-evaluation.md |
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
Architecture and security: docs/architecture.md, docs/security-review.md, docs/threat-model.md · Decisions: docs/decisions/ · Data: docs/synthetic-data.md · Database dependency: docs/postgres-assessment.md · Progress ledger: docs/progress.md · Walkthrough: docs/demo-walkthrough.md · Reproducing evaluations: docs/evaluation-reproduction.md · Release: docs/release-readiness.md, docs/known-limitations.md, docs/v1-release-checklist.md · Local model: docs/local-model-first-session-runbook.md, docs/local-model-execution-checklist.md · Performance: docs/probability-optimization.md, docs/operations-verification.md

## Known limitations
The full list is docs/known-limitations.md. In short: synthetic data only and advisory only; allergy-category intervals under-cover and the fallback forecaster's bounds are not calibrated; stockout alerts have low precision at low base rates; the assistant's guard refused 46/60 forbidden requests in hold-out v2 (none answered) and blocks some legitimate patient-worded questions; the proposed shared model is not yet evaluated; no TLS, loopback only, no deployment.

## How it was built
Developed with AI assistance (Claude Code), with tests written first where practical; deviations are recorded in docs/progress.md.
