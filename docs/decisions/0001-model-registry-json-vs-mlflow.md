# ADR 0001: Model registry — PostgreSQL JSON registry, not MLflow

- Status: accepted (2026-12-13)
- Context owner: maintainer

## Context
Forecast models must be versioned with dataset version, configuration, metrics and provenance; promotion needs a multi-criteria gate and an audited human approval; rollback must be possible; and no untrusted serialized artifact may ever be loaded. The project runs locally with $0 spend and is a single-user portfolio prototype.

## Options
1. **MLflow tracking server + model registry.** Mature UI, experiment tracking, stage transitions.
   Costs here: another long-running service and backing store; its default model flavours (`mlflow.sklearn`, `pyfunc`) persist and load pickles/cloudpickle, which conflicts with the "no untrusted serialized artifacts" rule unless every model is wrapped as a custom JSON flavour; its permissions are separate from the application's roles, so the promotion gate and audit trail would be split across two systems; large dependency tree added to the lock file and to pip-audit scope.
2. **Registry table in the application database (chosen).** `model_versions` (see `src/pharmacortex/api/models.py`) stores `config` (method names, parameters, interval quantiles), `metrics`, `provenance`, a content `fingerprint`, status (`candidate|active|retired|rejected`, CHECK constraint) and promoter/note. Artifacts are plain JSON validated against an allow-list of method names at registration and load (`src/pharmacortex/lifecycle.py`).

## Decision
Option 2. The model artifact is a small JSON config, so a full artifact store adds nothing; keeping the registry next to users, roles and the audit log means promotion (admin only; `promotion_gate` in `src/pharmacortex/api/main.py`: matches the MA28 baseline, interval coverage within 10 points of nominal, absolute bias at most 10%, no WAPE regression against the active model, note of at least 10 characters, optional audited override) and rollback are single transactions with one audit trail. Verified end to end: a trained router was registered and promoted through the API with all four gate checks passing (docs/progress.md).

## Consequences
- No experiment-tracking UI; experiment results live as versioned JSON in `docs/results/` and are reproducible from `experiments/`.
- If models ever become binary (e.g. neural weights), revisit: use a format without code execution (safetensors/ONNX) with hash pinning, and reconsider MLflow or a similar store with a custom loader. Do not adopt pickle-based flavours.
- Migrating later is cheap: each row already holds everything an MLflow run would (params, metrics, tags, provenance).
