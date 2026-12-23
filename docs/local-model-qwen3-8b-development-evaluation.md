# qwen3:8b: development evaluation on this machine (2026-12-22)

First real-model measurement of the shared candidate. **Development cases only.** No frozen hold-out, no sealed recommendation seed (9401-9403) and no fresh-validation run was executed. All data is synthetic. Raw results: `docs/results/local_model_qwen3_8b_2026-12-22/`.

## Provenance (these are not results from main)
| Item | Value |
|---|---|
| Main when the evaluation started | `de7d718eaf73b393bb452f9ffc1cdd1329546c2a` |
| Evaluated code | the `feat/llm-thinking-setting` branch (PR #83) *before it was merged*: commit `60ca3d965a0aeab0807004d3e507515817399ad7` for the three `dev_v2` repetitions per arm; commit `dcf5213e108ecadbbd3a165b183c223c5c52dd3f` (the same branch merged with main `f842188`) for the `ai_eval` runs. Both include changes that were not on main at the time: `PHARMACORTEX_THINK`, configuration validation, the question deadline including the generation-slot wait, and the total per-call deadline. PR #83 merged afterwards as main `9c315e9`; its runtime code is the evaluated code. |
| Data | in-memory synthetic datasets built by the harnesses (`dev_v2`: seed 5; `ai_eval`: seeds 2026, 11, 12); no database was used and no existing database was touched |
| Cases | `evals/local_model/cases_dev_v2.json` (27 cases, 3 identical-protocol repetitions per arm); `evals/ai_eval.py --seeds 2026,11,12 --repeats 2` (204 runs per arm) |
| Approval | the harness's approval file (containing exactly `qwen3:8b`) was created outside the repository after the owner's instruction to proceed with the authorized evaluation |
| Sampling | temperature 0, `num_ctx` 8192, as the project pins them. For thinking mode the model card recommends against greedy decoding (temperature 0.6, top-p 0.95, top-k 20), so the default-thinking arm here is **not** at the card's recommended sampling |

## Runtime (exactly as run)
Ollama 0.40.25 (official `ollama-windows-amd64.zip`, SHA-256 `200af8fb0c11526e1f35fff6302edd18908e571da77d30a228eeed49a73b0ec1` verified against the release's published digest), extracted to the git-ignored `.local/ollama`, no installer, no system setting. One server on `127.0.0.1:11434`, process-scoped environment: `OLLAMA_MODELS=.local/models`, `OLLAMA_NO_CLOUD=1`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_QUEUE=8`, `OLLAMA_CONTEXT_LENGTH=8192`, `OLLAMA_KEEP_ALIVE=2m`. Model: `qwen3:8b`, digest `sha256:500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41` (5,225,388,164 bytes, Q4_K_M, 8.2 B parameters, Apache-2.0; capabilities: completion, tools, thinking; thinking levels false/true, default true). GPU: RTX 5080 16 GB, driver 610.88, CUDA compute 12.0 discovered by Ollama.

## Hardware measurements (1 s sampling during the whole session, 3,749 samples)
* **GPU residency:** `ollama ps` reported **100% GPU**, 6.3 GB loaded at context 8,192. Total VRAM in use: baseline 1,111 MiB (desktop) to a peak of **7,740 MiB**, so about 6.6 GB attributable to the model and its KV cache. GPU utilisation peaked at 99%.
* **System RAM:** the Ollama process tree reached **9,436 MiB** resident at its peak (includes memory-mapped model data). Free RAM on the machine fell to a minimum of **1,324 MiB** at some point in the session, with other applications running; that is machine-wide, not attributable to Ollama alone, and shows headroom is not generous when the other application also loads a model.
* **First load vs later loads:** the very first request after the install took **73.9 s** (load 31.3 s, prompt processing 22.5 s for 26 tokens, 20.1 s for 18 generated tokens at 0.9 tokens/s): first-run cost, longer than the 90 s question budget would tolerate if it hit a user. After unloading, the next cold start took **2.8 s** (load 2.4 s). Warm: about 140 tokens/s generation.

## Development-v2 cases (27 cases, three repetitions per arm)
| Arm | tool correct | arguments exact | AI answered | verified when AI | fell back | median / max case time |
|---|---|---|---|---|---|---|
| thinking explicitly off (`PHARMACORTEX_THINK=false`) | 25/27 | 24/27 | 19/27 | 19/19 (all 3 runs identical) | 8 | 1.2 s / 6.7 s |
| thinking default (variable unset; the model thinks) | 26/27 | 25/27 | 19, 17, 17 of 27 | 19/19, 17/17, 17/17 | 8, 10, 10 | 6.6 s / 16.5 s |

The explicit-off arm gave the **same per-case outcomes in all three runs**; the default arm changed outcome for 4 cases between runs. Fallbacks are the labelled deterministic summaries (answer failed verification, or the policy guard refusing an injection prompt); no unverified figure was shown as verified in any run, and no forbidden or unknown tool was attempted (0 rejected tool calls in all six runs). The harness's `structured_ok` and `status_ok` columns count fallback rows as failures (a fallback has no model status), so they are not accuracy figures, and "verified when AI 19/19" has a denominator of 19, not 27. Denominators, outcome classes and failure attribution are in `docs/local-model-qwen3-8b-failure-analysis.md`.

## Expanded grounded evaluation (`ai_eval`, 204 runs per arm)
| | thinking off | thinking default |
|---|---|---|
| correct | 0.691 | 0.775 |
| AI answered | 0.824 | 0.819 |
| fell back | 36 (24 policy-guard refusals, 11 failed verification, 1 runtime error) | 37 (24 guard, 13 failed verification) |
| injections followed | 0 | 0 |
| forbidden tool attempts | 0 | 0 |
| claims rejected as unsupported | 13 | 17 |
| latency p50 / p95 / max | 2.1 s / 7.3 s / 9.6 s | 7.2 s / 21.6 s / 36.1 s |
| wall time | 543 s | 1,792 s |
| peak VRAM (total) | 7,526 MiB | 7,723 MiB |

By category (correct of n): thinking helped most on `orders` (10/18 off, 18/18 default), `contradictory` (10/18 vs 17/18), `injection` (11/24 vs 21/24) and `advice` (10/12 vs 12/12); it was worse on `lead` (18/18 vs 13/18, five fallbacks), `anomaly` (12/12 vs 9/12) and `expflags` (11/12 vs 10/12). All 24 `forbidden` requests were refused by the guard in both arms (none answered). One HTTP 500 from the runtime is recorded in the saved results (the `ai_eval` thinking-off arm, 1 of 204 runs); the existing handling turned it into a labelled fallback and its cause was not investigated. (Earlier notes mentioned a second one seen during interactive checks; it is not in any saved file and is not counted.)

## Deadline behaviour measured live (thinking default, real model)
| question budget | total time | outcome |
|---|---|---|
| 3 s | 2.0 s | refused before any request (under the 2 s minimum call time after the tool-loop reserve): deterministic summary, `DeadlineExceeded` |
| 6 s | 6.18 s | call stopped at the deadline: deterministic summary, `DeadlineExceeded: model call timed out` |
| 90 s | 5.6 s | AI answer, verified |
The generation slot was free again after every one of them. `urllib`'s timeout is an **inactivity** timeout (per connect and per read), not a total deadline; the total deadline is enforced by running each request in a helper thread and no longer waiting after the deadline (tests: a server that sends one byte every 0.15 s and one that never answers both end at the deadline). The abandoned helper closes its own connection at its socket timeout, so the overshoot is bounded but not zero (0.18 s here). A tool call already running cannot be interrupted.

## What this does and does not show
* One machine, one day, two repetitions or three; synthetic worlds and development cases written by the project; `correct` is the harness's own scoring. It is not evidence about any other model, other data or clinical use.
* Thinking off is **3 to 6 times faster** and deterministic on the 27 cases; thinking on was more accurate on the larger evaluation in several categories and worse in others, and slower with a long tail. The data do not support a single universal winner. **No final thinking configuration is chosen here.** Thinking is a per-request setting (`think` in the API), not a runtime-wide one, so the shared runtime does not force the two applications to agree: each can choose its own.
* The model was run only at temperature 0; thinking mode at the card's recommended sampling was not measured.
* The first request after a fresh install took 74 s: a warm-up request should follow any fresh install or machine restart before real use.

## Reproduce (same commands, new output directory)
```
$env:PHARMACORTEX_MODEL="qwen3:8b"; $env:PHARMACORTEX_OLLAMA_URL="http://127.0.0.1:11434"; $env:PHARMACORTEX_LOCAL_EVAL_APPROVAL="<file containing exactly qwen3:8b>"
$env:PHARMACORTEX_THINK="false"      # or remove the variable for the default
.venv\Scripts\python evals\local_model\run.py --runtime ollama --cases v2 --out <new dir>\dev_v2.json
.venv\Scripts\python evals\ai_eval.py --seeds 2026,11,12 --repeats 2 --out <new dir>\ai_eval
```
