# PharmaCortex — pharmacy operations intelligence (synthetic-data prototype)

PharmaCortex is a local, single-machine prototype for pharmacy inventory operations: demand forecasting with uncertainty intervals, stockout and expiry risk, advisory replenishment with human review, anomaly detection, a model registry with a promotion gate, and an AI assistant that explains the deterministic results using only read-only tools.

> **Status: version 1.0 candidate (synthetic-data portfolio release; not tagged).** Developed in the open through pull requests. What is verified, what is only partly verified and what needs an owner decision: docs/release-readiness.md. Every known limitation in one place: docs/known-limitations.md. The language-model assistant is **optional and experimental**: it was measured once with `qwen3:8b` on synthetic development cases (grounded correctness 69.1% with thinking disabled, 77.5% with default thinking), which is below what a default feature should meet; the rest of the application does not depend on it.

> **Synthetic data only. Not a medical device.** It gives no diagnosis, treatment or dosing guidance and never places orders or changes inventory. No clinical validation, regulatory compliance or production readiness is claimed. All figures below come from synthetic benchmarks.

![Overview (light theme)](docs/screenshots/light-overview.png)

## What it does
| Area | Summary |
|---|---|
| Forecasting | Per-category router chosen on validation data; 80% intervals calibrated on pre-test residuals. Held-out WAPE 0.138; interval coverage 79% on fresh seeds (allergy 71%, below nominal). docs/forecasting.md |
| Risk | Monte Carlo stockout probability (AUC 0.83-0.92; precision limited by low base rates), lot expiry, MAD anomaly detection. docs/risk.md |
| Replenishment | Advisory quantities from the deterministic `lead_only` policy, each with a structured explanation ("Why this quantity") and the data-readiness evidence stored when it was created; an analyst must accept or reject with a note, a concurrent decision is reported as a conflict, and every action is audited. Experimental policies are labelled and never the default. docs/recommendation-explanations.md, docs/recommendation-readiness-snapshots.md |
| Assistant (experimental, optional, language model off by default) | Local model (Ollama, loopback only, cloud off; used only with `PHARMACORTEX_ASSISTANT_LLM=on`), 10 read-only schema-validated tools (including replenishment advice and stored readiness), numeric claims verified against tool results, labelled deterministic summary when the model is unavailable or its answer fails verification, policy guard for clinical or purchasing requests. Measured with `gpt-oss:20b` on frozen hold-outs: v1 92% of AI answers correct; v2 89%, forbidden requests refused 46/60 (none answered), 0 injections followed. Measured with `qwen3:8b` on development cases only (docs/local-model-qwen3-8b-development-evaluation.md, docs/local-model-qwen3-8b-failure-analysis.md): 69.1% / 77.5% correct (thinking off / default), no wrong figure shown as verified, 0 injections followed, median 2.1 s / 7.2 s. docs/ai-evaluation.md |
| Operational tasks | Nonclinical follow-up records per location (assign, claim, escalate, complete, history), visible and writable only to a location's team. A task never changes stock, orders or recommendations. docs/operational-tasks.md |
| Web app | React + TypeScript, light/dark themes, keyboard and screen-reader support (axe: 0 violations on all pages in both themes), role-based navigation, AI text visually separate from validated numbers. |

## What the evidence is (and is not)
| | |
|---|---|
| Deterministic application | Authentication, roles, inventory and demand views, review workflow, audit log, backup/restore: covered by unit, API and browser tests and an operational drill (docs/release-readiness.md). |
| Forecasting and recommendation algorithms | Forecast intervals, stockout probability, expiry and anomaly detection and the default `lead_only` policy: evaluated on **synthetic** hold-outs and validation worlds (docs/forecasting.md, docs/risk.md, docs/recommendation-evaluation.md). |
| Local language-model assistance | Optional and experimental; behaviour measured on synthetic development cases for one model on one machine. |
| Synthetic evaluation evidence | Every number in this README comes from generated data. |
| Real-world performance | **Unverified.** No real pharmacy data, no clinical validation, no regulatory or compliance claim, no production readiness. |

Measured speed and resources (one machine, synthetic data): the stockout-probability calculation for 108 series took 3.97 s before and 0.22 s warm after the optimisation (docs/probability-optimization.md); `qwen3:8b` ran 100% on the GPU at 6.3 GB loaded context 8,192, about 140 tokens/s warm, first load after install 74 s.

## Run it locally
See docs/operations.md for setup, start/stop order, backup/restore and tests. In short (`PY` is `.venv/bin/python` on macOS/Linux, `.venv/Scripts/python` on Windows; macOS setup in docs/portability-macos.md):
```
PY tools/dev_db.py start
PY -m alembic upgrade head
PY -m pharmacortex.cli seed      # WARNING: replaces the data in this database and DELETES all tasks and their history
PYTHONPATH=src PY -m uvicorn pharmacortex.server:app --host 127.0.0.1 --port 8000
```
Docker Compose deployment (`deploy/`) verified on macOS/Apple Silicon on 2026-12-14 (build, roles, migrations, browser suite, registry, backup/restore, persistence, exposure); see docs/deployment.md.

## Documentation
Architecture and security: docs/architecture.md, docs/security-review.md, docs/threat-model.md · Decisions: docs/decisions/ · Data: docs/synthetic-data.md · Database dependency: docs/postgres-assessment.md · Progress ledger: docs/progress.md · Walkthrough: docs/demo-walkthrough.md · Reproducing evaluations: docs/evaluation-reproduction.md · Release: docs/release-readiness.md, docs/known-limitations.md, docs/v1-release-checklist.md · Try it in isolation: docs/owner-acceptance-walkthrough.md · Local model: docs/local-model-qwen3-8b-development-evaluation.md, docs/local-model-qwen3-8b-failure-analysis.md, docs/shared-runtime-handoff.md, docs/local-model-execution-checklist.md · Performance: docs/probability-optimization.md, docs/operations-verification.md

## Known limitations
The full list is docs/known-limitations.md. In short: synthetic data only and advisory only; allergy-category intervals under-cover and the fallback forecaster's bounds are not calibrated; stockout alerts have low precision at low base rates; the assistant is experimental (grounded correctness 69.1-77.5% on development cases, safe refusals and fallbacks for the rest, guard blocks some legitimate patient-worded questions); no TLS, loopback only, no deployment.

## How it was built
Developed with AI assistance (Claude Code), with tests written first where practical; deviations are recorded in docs/progress.md.
