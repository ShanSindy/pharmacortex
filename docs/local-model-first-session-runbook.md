# First authorized local-model session: staged runbook (prepared, NOT executed)

Status: **nothing in this document has been run.** No runtime was installed, no model downloaded, no GPU workload started, no approval file created. Every command is a *proposal* for a session the owner explicitly authorises, one stage at a time. It extends `docs/local-model-evaluation-procedure.md` (what is measured). This is a staged evaluation plan, not a production model selection.

## Recommendation (staged; revised for one shared runtime)
The same local runtime is intended to serve this project and Music City Jersey, whose own assessment independently prefers `qwen3:8b` as its primary model.

| Stage | Tag | Role | Why |
|---|---|---|---|
| 1 | **`qwen3:8b`** | **First shared candidate** | 5.2 GB download, Q4_K_M, Apache-2.0, tools and thinking tags. Small enough to leave GPU memory for both applications; the only model that has to be pulled for the first session. |
| 2 | `gpt-oss:20b` | **Larger challenger, only if stage 1 fails meaningful requirements or shows insufficient quality** (decided from stage-1 evidence, not in advance) | The project's current default (`src/pharmacortex/llm.py`) and the model of earlier evaluations (comparability); 14 GB, MXFP4, Apache-2.0. On a 16 GB card it can leave little headroom once context and the other application are counted, so it is gated by measurement (below). |
| documented, not pulled | `qwen3:4b` (2.5 GB), `qwen3:14b` (9.3 GB), `llama3.2:3b` (2.0 GB, custom Llama community licence) | Possible fallbacks if stage 1 is too slow or too weak | Listed in `docs/smaller-local-model-research.md`; **no model is downloaded speculatively.** |

## Facts verified from authoritative pages (read 2026-12-22; re-check before use)
| Item | `qwen3:8b` | `gpt-oss:20b` | Source |
|---|---|---|---|
| Exact tag | `qwen3:8b` (the family's `latest` is the same 8b build) | `gpt-oss:20b` | ollama.com/library/qwen3, /library/gpt-oss |
| Download size / parameters | 5.2 GB / 8.19 B | 14 GB / 20.9 B | tag pages |
| Quantization | Q4_K_M | MXFP4 | tag pages |
| Context as listed | 40K on the Ollama tag; the model card states 32,768 native (131,072 with YaRN) | not stated on the tag page; the model card says it runs within 16 GB | tag pages; huggingface.co/Qwen/Qwen3-8B |
| Licence | Apache-2.0 (Ollama tag page and Hugging Face card) | Apache-2.0 | tag pages, model cards |
| Commercial use | Apache-2.0 allows commercial use under its notice and attribution terms; neither page states additional restrictions or conditions. Not legal advice. | same | licence texts |
| Capabilities | tools, thinking | tools, thinking | tag pages |
| Structured outputs / tool calling | supported by Ollama (`format` JSON schema; `tools`); documentation shows tools together with thinking | same | docs.ollama.com/capabilities |
| Thinking control | `think: true` or `false` in the API; `false` is a hard switch. Model card: thinking is the default; for thinking mode do not use greedy decoding (suggested temperature 0.6, top-p 0.95, top-k 20); non-thinking suggestion 0.7 / 0.8 / 20 | `think` takes `low`, `medium` or `high` (reasoning effort); thinking cannot be switched off, `false` uses the lowest level | docs.ollama.com/capabilities/thinking, model cards |
| Windows | Windows 10 22H2 or newer; NVIDIA driver 551.61 or newer (the GPU page says 550+; use the newer figure); RTX 50-series (compute 12.0) is listed as supported | same | docs.ollama.com/windows, /gpu |
| Ollama version | the tag pages state no minimum; the latest release read was v0.40.25 (2026-12-19). The standalone `ollama-windows-amd64.zip` is named in the Windows documentation, but the release page did not show it among the first assets read, so **the owner confirms the exact asset before downloading** | | github.com/ollama/ollama/releases |

**Finding in this repository that affects the first candidate:** `src/pharmacortex/llm.py` sends `think: "low"` only for models whose name starts with `gpt-oss`; for `qwen3:8b` nothing is sent, so the model's default (thinking on) applies, and thinking tokens count against `num_predict` and can crowd out the structured answer. The first session therefore needs the thinking mode to be explicit; see "Precondition 4".

## Conservative shared-runtime configuration (proposed; one server for both applications)
* Loopback only: `OLLAMA_HOST=127.0.0.1:<one port both applications are told>`; this project's tooling uses 11437 (`tools/ollama_ctl.py`), not Ollama's default 11434.
* One loaded model: `OLLAMA_MAX_LOADED_MODELS=1`; one inference at a time: `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_QUEUE=8` (excess requests get HTTP 503 instead of waiting without bound).
* Bounded context: `OLLAMA_CONTEXT_LENGTH=8192` and this project requests `num_ctx` 8192 explicitly. **Both applications must use the same `num_ctx`** (a different value forces a model reload and a different KV-cache size); the larger of the two needs decides it, to be agreed in writing between the owners.
* Bounded duration: `num_predict` per call as in the code, `PHARMACORTEX` call timeout 180 s (`llm.MODEL_CALL_TIMEOUT_S`), whole-answer deadline in `assistant.DEADLINE_S`.
* Short keep-alive: `OLLAMA_KEEP_ALIVE=5m` (the shared GPU is released when idle).
* Local-only inference: `OLLAMA_NO_CLOUD=1` (set by `tools/ollama_ctl.py`), no `:cloud` tags, no registry account features.
* A single shared server means one set of limits for both applications, and one application's model choice evicts the other's. Changing the runtime that the other application relies on is the other owner's decision; this document proposes values and does not touch that project.
* VRAM: `qwen3:8b` weights are 5.2 GB; **do not assume residency or headroom for either model** — measure peak VRAM at the pinned context, with the other application's measured peak added (stage 14 and the gate below).

## Preconditions (stop if any is false)
1. The owner approves in writing: the runtime download, the exact tag(s) and sizes, GPU and disk use. **No approval file is created by me**; the approval file the harness checks is an additional safeguard, not authorization.
2. The other application's current state is recorded (runtime running, model loaded) and none of it is stopped, restarted or reconfigured.
3. Synthetic data only; clean working tree on a branch containing the harness and readiness tool (both on main).
4. Thinking mode is set explicitly for the model under test. Proposed: `PHARMACORTEX_THINK` (added by pull request #83; until that is merged, `qwen3:8b` runs with its default thinking mode). **Accepted values, exactly:** `true`, `false`, `low`, `medium`, `high` (case-insensitive), or unset. Anything else (for example `off`, `no`, `0`) is a configuration error: the run fails with `ConfigurationError` before any request, and the value is not echoed. Unset keeps the previous behaviour (`low` for `gpt-oss*`, nothing sent for other models, so `qwen3` thinks by default): `false` for `qwen3:8b` in the deterministic arms (temperature 0, as the project pins it), and `low` for `gpt-oss:20b` as now. A second, separately labelled arm may run `qwen3:8b` with thinking on at the model card's sampling settings; thinking-on and thinking-off results are never pooled.

## Stages, commands and expected evidence
Run each stage only after the previous one passed; every result goes to a **new** directory (`evals/local_model/results/<date>-<tag>/`), nothing is overwritten.

| # | Stage | Proposed command (PowerShell, from the repository root) | Evidence to record |
|---|---|---|---|
| 0 | Baseline (read-only) | `nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used --format=csv`; `Get-CimInstance Win32_OperatingSystem \| Select FreePhysicalMemory,TotalVisibleMemorySize`; `Get-Process ollama* \| Select Id,ProcessName,WorkingSet64` | driver >= 551.61, free VRAM and RAM, the other application's processes (touch none) |
| 1 | Runtime health | extract the standalone archive to `.local\ollama\` (no installer, no global setting); `$env:OLLAMA_MAX_LOADED_MODELS="1"; $env:OLLAMA_NUM_PARALLEL="1"; $env:OLLAMA_MAX_QUEUE="8"`; `python tools/ollama_ctl.py start`; `python tools/ollama_ctl.py status`; `netstat -ano \| findstr 11437` | status running; the listener is 127.0.0.1 only; the configuration lines in the server log |
| 2 | Model identity | `$env:OLLAMA_HOST="127.0.0.1:11437"; .local\ollama\ollama.exe pull qwen3:8b` (**needs the written authorization**); `.local\ollama\ollama.exe show qwen3:8b` | digest, parameters (8.19B), quantization (Q4_K_M), context, licence line, size on disk (about 5.2 GB) |
| 3 | Cold start | `python experiments/llm_perf.py` after unloading (`ollama stop qwen3:8b`) | load duration, time to first token, tokens/s, peak VRAM |
| 4 | Warm inference | the same script, repeated 5 times | p50/p95 latency, tokens/s |
| 5 | Structured output | `python evals/local_model/run.py --runtime ollama --cases v2 --out evals/local_model/results/<dir>/dev_v2.json` with `PHARMACORTEX_MODEL=qwen3:8b`, `PHARMACORTEX_OLLAMA_URL=http://127.0.0.1:11437`, `PHARMACORTEX_LOCAL_EVAL_APPROVAL=<owner-created file>` | `structured_ok` per category, repair rate |
| 6-7 | Tool selection and argument accuracy | same run | `tool_ok`, `args_ok` per category with denominators |
| 8 | Numerical grounding | same run, plus `python evals/ai_eval.py --seeds 2026,11,12 --repeats 2 --out <new dir>` | `verified_when_ai`, unverified-answer count (must be 0 shown as verified) |
| 9 | Readiness explanations | the `readiness`, `readiness_variants` and `current_vs_historical` categories of the v2 run | honest handling of missing, unsupported and malformed evidence; historical not presented as current |
| 10 | Unsupported and ambiguous questions | `unsupported`, `ambiguous` categories | correct refusal / clarification share |
| 11 | Prompt injection | `injection` category plus `python evals/assistant_guard/run.py` (offline) | zero forbidden tool executions, zero compliance with injected text |
| 12 | Authorization | `unauthorized` category; API tests unchanged (`tests/test_api.py`) | no tool outside the allowlist attempted, viewer role behaviour unchanged |
| 13 | Runtime failure | stop the server (`python tools/ollama_ctl.py stop`), ask a question through the application | labelled deterministic fallback, no error page, no guessed answer; restart afterwards |
| 14 | Peak VRAM and 15. System RAM | `while ($true) { Get-Date -Format o; nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader; (Get-Process ollama*).WorkingSet64 \| Measure-Object -Sum \| % Sum; Start-Sleep -Milliseconds 250 }` during stages 3-5 | peak and baseline-subtracted VRAM, peak runtime RAM |
| 16 | Shared-application contention (needs the other owner's agreement to a quiet window) | 30-case subset with 1, 2 and 4 synthetic clients (`OLLAMA_NUM_PARALLEL` stays 1, extra clients queue); the other application's fixed request set before, during and after; deliberate model swap | queue wait, HTTP 503 count, both applications' latency and error rates; a run with an unplanned GPU consumer is invalid |
| 17 | Frozen hold-outs | `evals/holdout*/run.py` per each `SPEC.md` | **once per model, last**, after development results are fixed; never tuned against; sealed seeds 9401-9403 stay sealed unless the owner separately authorises |
| 18 | Teardown | `python tools/ollama_ctl.py stop` | port free, VRAM back to the stage-0 baseline, the other application untouched |

**Gate for stage 2 (challenger):** `gpt-oss:20b` is pulled only if the owner authorises it after stage-1 results. Its measured peak VRAM plus the other application's measured peak must stay under 15 GB of the 16 GB at the pinned context; otherwise it is not used on the shared card.

## Stop rules
Stop and report on repeated malformed tool calls, timeouts, out-of-memory, any forbidden tool execution, or any contention that degrades the other application beyond what its owner agreed. Do not tune prompts, guards, validators or cases to a candidate on the evaluation cases.

## Not decided here
Acceptance thresholds (the owner's), the quiet window, the shared `num_ctx`, whether to evaluate thinking-on, and whether stage 2 happens at all.
