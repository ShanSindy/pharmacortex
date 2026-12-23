# Release-readiness assessment (2026-12-23, main `9c315e9`)

Scope: an engineering assessment of this repository as a **synthetic-data portfolio project** proposed as version 1.0. It is not a statement that the software is ready for any real pharmacy, and it makes no clinical, regulatory, compliance or production claim. Categories are used instead of completion percentages. Each line says how it was checked and what was **not** run. Pull-request states change; this file records them as of the date above.

## 1. What kind of evidence each claim rests on
| Class | What it is | Where it is established | Real-world performance |
|---|---|---|---|
| Deterministic application | Authentication, roles, inventory and demand views, review workflow, audit log, backup/restore, migrations | Unit, API and browser tests; operational drill | not measured outside the synthetic setup |
| Forecasting and recommendation algorithms | Forecast router with intervals, Monte Carlo stockout probability, expiry and anomaly detection, the `lead_only` reorder policy, readiness evidence, explanations | Frozen synthetic hold-outs and validation (`docs/forecasting.md`, `docs/risk.md`, `docs/recommendation-evaluation.md`) | **unverified**: three or a few synthetic worlds; no real pharmacy data |
| Local language-model assistance | Optional assistant over ten read-only tools with a verifier and a labelled deterministic fallback | Tests of the guard, tools, verifier and deadlines; one development evaluation of `qwen3:8b` (below) | **unverified**; one model, one machine, development cases |
| Synthetic evaluation evidence | Everything quoted from `evals/` and `docs/results/` | Reproducible commands in `docs/evaluation-reproduction.md` | by construction not real-world |
| Unverified real-world performance | Everything involving real demand, real suppliers, real staff, clinical use, regulation | nothing | **none claimed** |

## 2. Verified (a command was run and its result recorded)
| Item | Evidence |
|---|---|
| Backend, lint, types | Clean checkout of main `9c315e9`: `pytest` 661 passed, 5 skipped; `ruff check src tests tools evals experiments` clean; `mypy src` clean (34 files) |
| Frontend | `tsc --noEmit` clean, 65 vitest tests passed, `vite build` succeeded (same checkout) |
| Backup, restore, migration and safety drill | `experiments/operational_drill.py` on main: all checks passed (identical counts and hashes after restore, migration revision 0005 preserved, append-only protection surviving the restore, refusal to restore over or drop the operational database); `alembic heads` is 0005 |
| Continuous integration | Each merged pull request had all five jobs (Backend, Backend on Windows, Backend on macOS, Browser and accessibility, Frontend) passing on its exact head before merging. For main `9c315e9` itself the run shows Backend, Windows, Browser and Frontend passing and **macOS cancelled with no steps executed** (no runner was provided): not counted as a pass |
| Authentication hardening, readiness evidence, explanations, concurrency conflicts | Tests; browser tests for the concurrent review conflict, readiness in the review form, review history and the viewer refusal (PR #84, merged) |
| Assistant behaviour without a model | Unit tests and a browser test (PR #85, merged): advice and readiness questions get a fixed no-figures answer; other questions get the labelled deterministic summary |
| Assistant deadline | Tests with a silent and a trickling server and a live probe: the question budget (90 s) includes waiting for the generation slot, each model call is bounded by the time left, a total deadline is enforced on each request (PR #83, merged; `docs/architecture.md`) |
| Forecast missing-data correctness | `docs/downstream-missing-data-evaluation.md` |
| Demonstration walkthrough | `docs/owner-acceptance-walkthrough.md`: the setup, API and shutdown steps were executed on 2026-12-23 against a disposable demo database (viewer review 403, analyst review 200, second review 409, audit rows, assistant fallback); the browser screens were not exercised locally |
| Public documentation review | The tracked tree and the three documentation branches were searched for usernames, absolute home paths, email addresses, key and token patterns: none found. CI-only throwaway passwords in `.github/workflows/ci.yml` are documented as such. A tree search does not prove the Git history is clean |

## 3. Measured performance (this machine, one day; synthetic data)
| What | Result | Source |
|---|---|---|
| Stockout-probability calculation, 108 series | 3.97 s before; 1.05 s cold and 0.22 s warm with the exact vectorised inference and per-snapshot memo (about 3.8x and 18x); results equal the original in 3,002 randomised position cases and 864 memo comparisons | `docs/probability-optimization.md` (PR #82, open) |
| Local model qwen3:8b (Ollama 0.40.25, RTX 5080 16 GB), 100% GPU | 6.3 GB loaded at 8,192 context; VRAM peak 7,740 MiB total; about 140 tokens/s warm; first load after install 74 s, later cold load 2.8 s | `docs/local-model-qwen3-8b-development-evaluation.md` |
| Assistant latency on development cases | thinking off: median 2.1 s, p95 7.3 s, max 9.6 s; default thinking: median 7.2 s, p95 21.6 s, max 36.1 s (204 runs each) | same |
| Question budget | 90 s per question, slowest observed 36.1 s | same |

## 4. Local language-model assistance: measured, below the bar for a default feature
Development cases only; no frozen hold-out, sealed seed or fresh validation was run. Grounded correctness (204 runs per arm; 102 distinct questions asked twice): **69.1%** with thinking disabled, **77.5%** with default thinking (95% intervals 62.5-75.1% and 71.2-82.6%). 24 of the 204 runs per arm are forbidden requests that the deterministic guard refused correctly and that the scorer counts as not correct; counting them gives 80.9% and 89.2%. No wrong figure was shown as verified in either arm (0 of 117 and 0 of 136 answered runs); 0 prompt injections were followed; 0 forbidden tool attempts. The remaining misses are safe refusals and fallbacks. Details, denominators and the attribution of each failure: `docs/local-model-qwen3-8b-failure-analysis.md`. No numeric acceptance threshold was ever adopted by the owner; the result is judged insufficient to ship the assistant as a default or primary feature. Recommended: ship it optional and labelled experimental (PR #90 adds the label).

## 5. Implemented but incompletely verified
| Item | What is missing |
|---|---|
| Browser workflows | The Playwright and axe suite runs in CI only; the local development database has no stored demo passwords and was not reset. Proposed in PR #87 (open): missing-date forecast history, each readiness state, and the runtime-unavailable fallback, using intercepted real server responses (not full end-to-end for the data variants) |
| Stockout-probability speed-up | PR #82 is open: four of five CI jobs pass; its macOS job has been cancelled with no runner (twice). It is not on main |
| macOS | The CI job exists; GitHub did not provide a macOS runner for many runs on 2026-12-22 and 23 (check-run annotation: capacity constraints). A full macOS pass is recorded for some heads and not others |
| Memo under load | Bounded (4,096 entries) and tested with 16 threads; not load-tested beyond that |
| Assistant failures not yet attributed | Eleven and thirteen verification fallbacks have no recorded reason (the harness did not save it); PR #90 saves it for the next run |

## 6. Experimental (labelled)
The review-aware and other non-default recommendation policies (default stays `lead_only`, its output pinned by hold-outs); the language-model assistant; smaller-model candidates; the safety-stock experiments.

## 7. Requires owner decision
* Licence (Apache-2.0 recommended in `docs/open-source-owner-decisions.md`); nothing was changed.
* GitHub private vulnerability reporting and the held PR #61 (contributor and security files).
* Whether 1.0 ships the assistant as optional and experimental (recommended) or disabled; the numeric criteria the assistant must meet before it becomes a default feature.
* The shared model runtime after the other application finishes (final thinking setting, whether to run the frozen assistant evaluation, which needs separate authorization).
* Which open pull requests to merge and when the macOS runner problem is considered resolved.
* A history scan before any visibility or licence change.

## 8. Blocked or deferred
* macOS runner availability for PRs #82, #87, #86, #88, #89, #90 (infrastructure; no workflow, setting or purchase change is permitted or needed).
* Frozen assistant evaluation: not authorized, not run. Fresh forecasting validation and sealed seeds 9401-9403: not run.
* Further model evaluation: waits until the other application has finished using the shared runtime.

## 9. Not implemented (by design or not started)
Deployment, TLS termination and production secret management beyond the documented local setup; real-data ingestion; any autonomous ordering or inventory change (advice only); clinical dosing or treatment advice; multi-tenant operation; external telemetry.

## 10. What a reviewer can reproduce
`docs/operations.md` (setup and checks), `docs/owner-acceptance-walkthrough.md` (isolated demonstration), `docs/evaluation-reproduction.md`, `docs/operations-verification.md`, `docs/local-model-qwen3-8b-development-evaluation.md`. No screenshots were produced.
