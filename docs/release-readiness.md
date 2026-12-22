# Release-readiness assessment (2026-12-22, main `de7d718`)

Scope: an engineering assessment of this repository as a **synthetic-data portfolio project**. It is not a statement that the software is ready for any real pharmacy, a clinical, regulatory or institutional claim, or an endorsement. Categories are used instead of completion percentages. Each line says how it was checked, and what was *not* run.

## Verified (a command was run on the stated main and its result recorded)
| Item | Evidence |
|---|---|
| Backend test suite, lint, types | On a clean checkout of main `de7d718`: `pytest` 634 passed, 5 skipped; `ruff check src tests tools evals experiments` clean; `mypy src` clean (34 files) |
| Frontend type check, unit tests, production build | `tsc --noEmit` clean, 64 vitest tests passed, `vite build` succeeded (same checkout) |
| Backup, restore, migration and safety drill | `experiments/operational_drill.py` on main: all checks passed, including identical row counts for 15 tables, identical recommendation/audit/user hashes after restore, migration revision 0005 preserved, append-only protection surviving the restore, and refusal to restore over or drop the operational database (`docs/operations-verification.md`) |
| Continuous integration on merged heads | Pull-request heads merged only with all five jobs (Backend, Backend on Windows, Backend on macOS, Browser and accessibility, Frontend) passing on the exact head. Post-merge run of `1b08fab` passed all five. Runs of `461d11a` and `7b659a4` show the macOS job cancelled with no steps executed (runner unavailable, an infrastructure cancellation, not a test failure) and the other four passed; a cancelled job is **not** counted as passing. The run for `de7d718` was still queued when this was written |
| Deterministic recommendation, readiness evidence and explanations | Unit and API tests; hold-out and validation evaluations recorded in `docs/recommendation-evaluation.md` (synthetic worlds only) |
| Authentication hardening (throttling, verification concurrency, unparsed proxy sources) | Tests plus the documents named `docs/auth-*.md` |
| Forecast missing-data correctness | Corrected forecasters track their complete-data outcome (`docs/downstream-missing-data-evaluation.md`); the old forecasters' higher fill came from about 25% more inventory, which that document keeps as an unfavourable result |

## Implemented but incompletely verified
| Item | What is missing |
|---|---|
| Browser workflows | Existing Playwright and axe suite runs in CI; most workflows were not run locally in this session (the local dev database has no demo users). The concurrent-review conflict test is proposed in PR #84 and is CI-only. Not browser-tested: missing-date forecast history, readiness snapshot variants, runtime-unavailable assistant fallback (covered by unit and API tests) |
| Stockout-probability speed-up | Exact vectorised policy inference plus a bounded per-snapshot memo (PR #82, not merged): results equal the original on all tested series and 12,000 randomised frames in independent review; 3.4x cold and 17.8x warm on 108 series in one machine's benchmark. Not yet merged or run in CI as merged code |
| Assistant with ten read-only tools | Deterministic tool path, guards and the labelled fallback are tested; **no real model has been run in this session or recorded against the version-2 profile**, so model behaviour is unmeasured |
| macOS | CI job exists; its runner has been repeatedly unavailable, so a full macOS pass is recorded for some heads and not others |
| Memory and concurrency of the memo under production-like load | Bounded (4,096 entries, about 10-47 KiB of stored results per 48-216 series) and tested under 4 concurrent generations; not load-tested beyond that |

## Experimental (labelled in the product and documents)
The review-aware and other non-default recommendation policies (default stays `lead_only`; the default output is pinned by hold-outs), the smaller-model candidates, and the safety-stock experiments. Their results are synthetic and conditional on the generated worlds.

## Requires owner decision
* Licence: Apache-2.0 is recommended in `docs/open-source-owner-decisions.md`; nothing was changed.
* Enabling GitHub private vulnerability reporting and merging the held PR #61 (contributor and security files).
* Local model: whether to authorise the staged first session (qwen3:8b first, gpt-oss:20b challenger), the shared `num_ctx`, acceptance thresholds and the quiet window with the other application (`docs/local-model-first-session-runbook.md`).
* Whether to merge PRs #82 (probability optimisation), #83 (thinking setting), #84 (browser test), #85 (example questions) and the documentation PR carrying this file.
* Any history scan before changing visibility settings (a tracked-tree scan does not prove history is clean).

## Blocked
* Real-model evaluation: needs the owner's authorisation, the runtime download and GPU time; nothing was installed or downloaded.
* Fresh-validation and sealed hold-out execution (seeds 9401-9403): not authorised, not run.
* Full macOS confirmation for every head: depends on runner availability.

## Not implemented (by design or not started)
Deployment, TLS termination and production secret management beyond the documented local setup; real-data ingestion; any autonomous ordering or inventory change (the system advises only); clinical dosing or treatment advice; multi-tenant operation; external telemetry. The deployment document describes what a deployment would need; none exists.

## What a reviewer can reproduce
`docs/operations.md` (setup and checks), `docs/demo-walkthrough.md` (what was executed through the HTTP API and what was not shown in a browser), `docs/evaluation-reproduction.md` (commands per evaluation), `docs/operations-verification.md` (drill and latency). No screenshots are included in this document; none were produced for it.
