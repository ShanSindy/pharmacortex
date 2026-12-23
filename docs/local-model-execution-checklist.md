# Local model sessions: state and checklist (updated 2026-12-23)

The runbook with reasons and the facts table is `docs/local-model-first-session-runbook.md`. This page records what has been executed and what remains. Nothing here is done to the other application (Music City Jersey); the runtime is shared by agreement and PharmaCortex sends no requests while the other application evaluates.

## Executed (2026-12-22, owner-authorized)
* Runtime: Ollama 0.40.25 (official `ollama-windows-amd64.zip`, SHA-256 verified) in the git-ignored `.local\ollama`, no installer, no system setting. One server on `127.0.0.1:11434` with `OLLAMA_NO_CLOUD=1`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_QUEUE=8`, `OLLAMA_CONTEXT_LENGTH=8192`, `OLLAMA_KEEP_ALIVE=2m`.
* Model: `qwen3:8b` only, digest `sha256:500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41`.
* Development evaluation, thinking disabled against default thinking, with hardware sampling: `docs/local-model-qwen3-8b-development-evaluation.md`; failure attribution: `docs/local-model-qwen3-8b-failure-analysis.md`; hand-off to the other application: `docs/shared-runtime-handoff.md`.
* Not run: frozen hold-outs, sealed seeds 9401-9403, contention tests with several clients, `gpt-oss:20b`.

## Settings in force (shared runtime) and this application's limits
| Setting | Value |
|---|---|
| Endpoint | `http://127.0.0.1:11434` (set `PHARMACORTEX_OLLAMA_URL`; the code default is `127.0.0.1:11437`) |
| Model | `qwen3:8b` (`PHARMACORTEX_MODEL`; the code default is `gpt-oss:20b`) |
| Context / concurrency / keep-alive | 8192 / one loaded model, one parallel request, queue 8 / 2 minutes |
| Thinking | `PHARMACORTEX_THINK` = `true`, `false`, `low`, `medium`, `high` (case-insensitive) or unset; anything else is a configuration error. No final value is chosen |
| This application's timeouts | 90 s per question including waiting for the generation slot (up to 5 s); each model call limited to the time left (180 s ceiling) with a total deadline; 15 s reserve for the final answer |

## Before any further PharmaCortex inference
1. The other application has **confirmed that its inference is complete**. Until then: no requests, no stop, restart or reconfiguration of the runtime, no model downloads.
2. Check the baseline read-only: `nvidia-smi --query-gpu=memory.total,memory.used --format=csv`; free RAM; `Get-NetTCPConnection -State Listen -LocalPort 11434`.
3. Warm the model with one tiny request (see `docs/shared-runtime-handoff.md`).
4. Development cases only until the owner separately authorizes a frozen evaluation. The approval file for the harness (containing exactly `qwen3:8b`) is created by the owner outside the repository and is never committed.

## Next bounded step (recommended, development cases only)
Rerun `evals/local_model/run.py --runtime ollama --cases v2` and `evals/ai_eval.py` with the instrumentation from PR #90 (each result row then records the model's first call and the verifier's reasons) to attribute the verification failures, then at most one small, measured correction. Commands as in the evaluation document's "Reproduce" section, with a new output directory.

## Later (each separately authorized)
Frozen assistant hold-outs for this model (once, never tuned against); contention test with the other owner's quiet window; whether `gpt-oss:20b` is evaluated at all; teardown of the runtime by its owner (`docs/shared-runtime-handoff.md`).
