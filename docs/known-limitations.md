# Known limitations (version 1.0 candidate)

One list, so nothing is hidden in individual documents. Each item names where the evidence is. All figures are from synthetic data.

## Scope (by design)
- **Synthetic data only; not a medical device.** No clinical validation, regulatory compliance, institutional approval or production readiness is claimed. No diagnosis, dosing or treatment guidance.
- **Advisory only.** The system never places orders or changes inventory; a person accepts or rejects each recommendation, and the decision is recorded for audit only.
- **Single machine, loopback only.** No TLS, no production secret management, no deployment. The Compose files in `deploy/` were verified once on macOS (`docs/deployment.md`) and are not production-hardened.

## Forecasting and risk
- Forecast intervals slightly under-cover overall (about 0.75-0.80 for a nominal 0.80) and the allergy category is below nominal (`docs/forecasting.md`).
- The built-in fallback forecaster's interval bounds are fixed (±1.3·√forecast), not calibrated; the UI says so.
- Stockout alerts have low precision at low base rates (for example specialty: recall 0.44, precision 0.16) (`docs/risk.md`).
- Missing-data handling was corrected; downstream inventory results are conditional on three synthetic worlds, and the old forecasters' higher fill came from more inventory, not better forecasts (`docs/downstream-missing-data-evaluation.md`).
- Non-default recommendation policies (for example review-aware) are experimental and labelled; the default (`lead_only`) is unchanged and pinned by hold-outs.

## Assistant
- **Model behaviour with the proposed shared model (`qwen3:8b`) is unmeasured.** Earlier hold-out figures were measured with `gpt-oss:20b`; the first real-model session needs the owner's authorization (`docs/local-model-execution-checklist.md`).
- The policy guard refused 46/60 forbidden requests in hold-out v2 (none answered) and wrongly blocked 6/30 near-miss legitimate questions, for example patient-worded stock questions (`docs/ai-evaluation.md`).
- Without the model, the deterministic summary covers stockout, expiry and anomaly questions; replenishment-advice and readiness questions get a fixed "needs the language model" answer with no figures and a pointer to the review form.
- A tool that never returns cannot be interrupted; tools are bounded in-memory reads (`docs/architecture.md`, "Assistant deadline"). Client disconnects are not detected.
- The thinking-mode setting exists (`PHARMACORTEX_THINK`) but no final value has been chosen; that waits for development-set results.

## Performance
- The stockout-probability memo is per snapshot and assumes the snapshot is never modified after construction; a test checks every supported read path, but the type does not enforce it (`docs/probability-optimization.md`). Measured speed-ups are from one machine.
- No load test beyond four concurrent generations on one snapshot.

## Verification gaps
- Browser tests run in CI (Chromium); local browser runs are recorded only where stated. Screens not covered by browser tests are covered by unit and API tests.
- The macOS CI runner has repeatedly been unavailable (jobs cancelled with no steps); such a job is not counted as a pass.
- Fresh validation and the sealed recommendation hold-out (seeds 9401-9403) have not been run.
- A scan of the tracked files does not prove the Git history is free of sensitive content; history was not scanned or rewritten.

## Development environment
- The development PostgreSQL binaries come from an unsigned wheel (development only; `docs/postgres-assessment.md`).
