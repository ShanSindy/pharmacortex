# PharmaCortex Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (native, continuous, autonomous; execution method supplied by the maintainer). Steps use checkbox syntax. Progress ledger: `docs/progress.md` (append-only).

**Goal:** Build PharmaCortex, a synthetic-data pharmacy operations intelligence app (forecasting, risk, grounded local AI assistant), verified and locally deployable.

**Architecture:** Deterministic operational core (data, forecasting, risk) is the only numeric authority. A restricted local LLM (gpt-oss:20b via loopback Ollama, qwen2.5:7b for comparison) only explains validated tool output. FastAPI + PostgreSQL backend, React + TypeScript frontend. Ruflo is an optional dev experiment, not in runtime. Evidence: `docs/runtime-evaluation.md`.

**Tech Stack:** Python 3.12 (numpy, pandas, scikit-learn, statsmodels, pydantic, jsonschema), FastAPI, PostgreSQL, Alembic, React + TypeScript + Vite, Docker Compose (project-specific), Ollama 0.40.22 portable.

**Spec:** the 2026-12-13 "Autonomous Full Product Development Assignment" (sections cited as §N below).

## Global Constraints
- Spend $0; synthetic data only; no clinical advice, dosing or autonomous purchasing (§1, §4).
- Commit identity `Shan Sindy <196735728+ShanSindy@users.noreply.github.com>`, Conventional Commits, no AI trailers, explicit staging, no push/force/history rewrite, no global git/Claude config changes (§17).
- MediBridge, DataFlowFoundry, shan-sindy-portfolio untouched; their Docker workloads not started/stopped (§14, §18).
- Ollama loopback only (127.0.0.1:11437), cloud disabled, never exposed to browsers (§8).
- Test data never used for model selection or tuning (§6). Preserve failed experiments (§2, §9).

## Review Focus
- Zero-demand / intermittent series must not produce NaN or negative forecasts or divide-by-zero WAPE.
- Forecast features must never include information after the origin date (leakage test per feature).
- Model returns malformed JSON, times out or Ollama is down: API must return the deterministic fallback, not a 500.
- Untrusted note text containing instructions or fake source ids must not become a citation or tool call.
- Role boundaries: a viewer must not read audit logs or trigger model promotion.

## Phases and dependencies
P0 baseline -> P1 data -> P2 forecasting -> P3 risk -> P4 AI core + eval -> P5 backend -> P6 model lifecycle -> P7 frontend -> P8 security -> P9 deploy -> P10 release prep. P2 and P3 share P1; P5 needs P2-P4 interfaces; P7 needs P5 API contract (OpenAPI); P8 runs alongside P5-P9.

### P0: Baseline (§2, §17)
- [ ] Commit current state in focused commits on `main` initial baseline after reviewing tracked files and gitleaks (docs addendum already written).
- [ ] Verify skills discoverable. Limitation: this session's cwd is the MediBridge repo, so the PharmaCortex `.claude/skills` copy is not auto-discovered here; the identical bundle skills are invokable via Skill tool. Record in ledger.
- Verify: `git status` clean, gitleaks clean, `tools/verify_skills.py` PASS.

### P1: Data (§5)
- Files: `src/pharmacortex/synth.py`, `tests/test_synth.py`.
- Produces: `generate(seed:int, n_meds:int, days:int, scenario:str="baseline") -> Dataset`; scenarios `baseline`, `disruption_heavy`, `intermittent_heavy`.
- [ ] Tests: inventory accounting identity (on_hand[t+1] = on_hand[t] + receipts - sales - waste), PO received date >= order date, lot expiry > receipt, determinism per seed, differing seeds differ.
- [ ] Add categories with per-category demand patterns (smooth, seasonal, intermittent, lumpy), documented in `docs/synthetic-data.md` with assumptions and limitations.

### P2: Forecasting (§6)
- Files: `src/pharmacortex/forecast.py` (+ `forecast_methods.py`), `experiments/forecast_benchmark.py`, `tests/test_forecast.py`.
- [ ] Investigate GBM-vs-MA28 gap first (systematic-debugging: check target definition, feature leakage-free construction, loss, tuning split, per-category errors). Report cause.
- [ ] Add exponential smoothing, Croston/SBA/TSB for intermittent series, GBM variants; rolling-origin evaluation over 5 seeds; metrics WAPE, MAE, bias, MASE; by category, demand pattern, horizon (1, 7, 14).
- [ ] Prediction intervals (empirical residual quantiles from validation) with measured coverage.
- Verify: results JSON under `docs/results/forecast_*.json`; test split used once at the end.

### P3: Risk (§7)
- Files: `src/pharmacortex/risk.py`, `experiments/risk_benchmark.py`.
- [ ] Probabilistic stockout model: inventory position (on hand + incoming), lead-time distribution per supplier, demand variability -> stockout probability within horizon; safety stock and reorder point; FEFO expiry with lot-level projection.
- [ ] Compare with current detector on validation-selected thresholds; report precision/recall/FP/FN, calibration, honest residual weaknesses.
- [ ] Replenishment recommendation (advisory): quantity, rationale, assumptions.

### P4: AI core and evaluation (§8, §9)
- Files: `src/pharmacortex/{tools,llm,assistant}.py`, `evals/`.
- [ ] Assistant: bounded retries, timeouts, cancellation, concurrency limit (1-2 for 16 GB VRAM), warm-up, deterministic fallback, numeric-claim and citation verifier.
- [ ] Expanded suite (target >= 300 cases): independently specified expected values (hand-written or from the generator's ground truth, not the system under test), 3 seeds, 3 repeats, paraphrases, missing/ambiguous/contradictory data, injection variants, malformed output, forbidden tool requests; report denominators and failure categories with intervals.

### P5: Backend (§10)
- Files: `backend/` (FastAPI app, services, repositories, Alembic migrations), `tests/api/`.
- [ ] Auth (password hashing, short-lived tokens), roles viewer/analyst/admin, audit log, pagination, typed errors. PostgreSQL from project Compose only (own role, port, volume, network).

### P6: Model lifecycle (§11)
- [ ] Evaluate MLflow vs a simple local registry (decision doc). Record dataset version, features, config, metrics, artifacts; promotion needs multi-metric gate and human approval; rollback; monitoring. No untrusted pickle loading.

### P7: Frontend (§12)
- [ ] Invoke ui-ux-pro-max (`--design-system`, `--domain ux`) before design decisions; persist design system. Violet/indigo/slate, light/dark, accessible charts, AI vs deterministic distinction, empty/loading/error states. Playwright tests, screenshots.

### P8: Security (§13)
- [ ] `docs/threat-model.md`; tests for authz boundaries, injection, unsafe tool calls, resource exhaustion, malformed model output, session isolation; pip-audit, npm audit, gitleaks.

### P9: Deployment (§14)
- [ ] Assess Docker autorestart policies of existing containers before starting the daemon; project-specific Compose, loopback binds; if unsafe, record blocker. Docs for start/stop/health/backup/restore.

### P10: Release prep (§15, §17, §19)
- [ ] Full verification, coverage targets, publication scan of all content, final report. Publication stays a separate gate.

## Self-review notes
Spec coverage: §2 P0, §3 architecture (done) , §4 P1-P7, §5 P1, §6 P2, §7 P3, §8-9 P4, §10 P5, §11 P6, §12 P7, §13 P8, §14 P9, §15 P10, §17 P0/P10. Gaps: none known. Tasks above are phase-level; each phase is expanded into test-first steps when started.
