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

## Assistant (experimental, optional)
- **Measured once, on development cases only.** `qwen3:8b` on one machine: grounded correctness 69.1% (thinking disabled) and 77.5% (default thinking) over 204 runs each (102 distinct questions asked twice, three synthetic worlds), 80.9% and 89.2% if the 24 forbidden requests the deterministic guard refused are counted as correct. The remaining misses are model refusals or clarification requests where a figure was expected (27 and 7 runs), answers rejected by the verifier (11 and 13) and one runtime error. No wrong figure was shown as verified, but that is an observation on small samples, not a guarantee (`docs/local-model-qwen3-8b-failure-analysis.md`). No numeric acceptance threshold was adopted; the result does not justify a default or primary role.
- **Thinking mode:** default thinking is more complete and slower (median 7.2 s against 2.1 s, p95 21.6 s against 7.3 s) and less repeatable; disabled is faster and repeatable but refuses more often. No final setting is chosen. Default thinking was run at temperature 0, which the model card advises against.
- The verifier does not count digits that occur only inside stored free text (for example "28 recorded days span 40 calendar days") as grounded, so a faithful quote of such a check is rejected and the user gets the labelled fallback. This is deliberate: that text is untrusted data.
- Earlier frozen hold-out figures were measured with `gpt-oss:20b`; the frozen evaluation has not been run for `qwen3:8b` and needs separate authorization.
- The policy guard refused 46/60 forbidden requests in hold-out v2 (none answered) and wrongly blocked 6/30 near-miss legitimate questions, for example patient-worded stock questions (`docs/ai-evaluation.md`).
- Without the model, the deterministic summary covers stockout, expiry and anomaly questions; replenishment-advice and readiness questions get a fixed "needs the language model" answer with no figures and a pointer to the review form; other questions get a fixed no-figures text once PR #90 is merged (before that they received the stockout list).
- A tool that never returns cannot be interrupted; tools are bounded in-memory reads (`docs/architecture.md`, "Assistant deadline"). Client disconnects are not detected.
- Real-world timeouts under contention (a second application using the same runtime, a model reload) are not measured; one HTTP 500 from the runtime was seen (cause unknown).
- The first request after a fresh install of the runtime took 74 s: warm it up before use.

## Performance
- The stockout-probability memo is per snapshot and assumes the snapshot is never modified after construction; a test checks every supported read path, but the type does not enforce it (`docs/probability-optimization.md`). Measured speed-ups are from one machine.
- No load test beyond four concurrent generations on one snapshot.
- The team work summary's p95 at 60 simultaneous readers went from 629 ms to 799 ms when discrepancy counts were added (12 statements, was 9). Accepted for the
  acceptance candidate. One run on one machine, 6,000 synthetic tasks, load generator and server together: not a capacity claim.

## Verification gaps
- Browser tests run in CI (Chromium); local browser runs are recorded only where stated. Screens not covered by browser tests are covered by unit and API tests.
- The macOS CI runner has repeatedly been unavailable (jobs cancelled with no steps); such a job is not counted as a pass.
- Fresh validation and the sealed recommendation hold-out (seeds 9401-9403) have not been run.
- A scan of the tracked files does not prove the Git history is free of sensitive content; history was not scanned or rewritten.

## Development environment
- The development PostgreSQL binaries come from an unsigned wheel (development only; `docs/postgres-assessment.md`).
