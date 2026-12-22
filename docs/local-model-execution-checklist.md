# First real-model session: final execution checklist (prepared, NOT executed)

A one-page checklist for the session defined in `docs/local-model-first-session-runbook.md` (the runbook has the reasons and the facts table). Nothing below has been run. **Every step from 2 onward needs the owner's explicit authorization**, and nothing is done to the other application (Music City Jersey) except as agreed in writing with its owner.

State on 2026-12-22: no Ollama runtime and no model are present in this checkout (`.local/ollama` and `.local/models` do not exist).

## 0. Agree with Music City Jersey (documentation only) before anything runs
| Setting | Proposed value | Why |
|---|---|---|
| One shared server | loopback `127.0.0.1:11437` (this project's port; the other application is told the same address) | one runtime, one GPU owner |
| Model | `qwen3:8b` only (5.2 GB, Q4_K_M, Apache-2.0); `gpt-oss:20b` only after stage-1 evidence and a separate authorization | smallest shared footprint |
| Context | `OLLAMA_CONTEXT_LENGTH=8192`, both applications request `num_ctx` 8192 | a different `num_ctx` forces a reload; **8,192 is provisional**: confirm from the measured prompt sizes (step 5, `tokens_in` per case) and the measured VRAM (step 7) |
| Concurrency | `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_QUEUE=8` | one request at a time; a full queue answers 503 instead of waiting without bound |
| Keep-alive | `OLLAMA_KEEP_ALIVE=5m` | the GPU is released when idle |
| Thinking | `PHARMACORTEX_THINK=false` for the deterministic arm (temperature 0); a separate labelled arm with `true` only if the owner wants it, at the model card's sampling settings; never pooled | the final setting is chosen **after** the development-set results, not before |
| Timeouts (this application) | 180 s per model call, 90 s per question (`assistant.DEADLINE_S`), 15 s reserve for the final answer | unchanged; thinking cannot extend them |
| Local only | `OLLAMA_NO_CLOUD=1` (set by `tools/ollama_ctl.py`), no `:cloud` tags, no account sign-in | no data leaves the machine |
| Quiet window | a time when the other application's owner agrees to contention tests | step 9 only |

## 1. Baseline (read-only, allowed now)
```
nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used --format=csv
Get-CimInstance Win32_OperatingSystem | Select FreePhysicalMemory,TotalVisibleMemorySize
Get-Process ollama* -ErrorAction SilentlyContinue | Select Id,Path,WorkingSet64
```
Record: driver >= 551.61, free VRAM, free RAM, any other Ollama process (do not touch it).

## 2. Runtime (needs authorization: download and place the runtime)
Owner confirms the exact Windows archive asset on the Ollama release page, then extracts it to `.local\ollama\` (no installer, no system setting). Then, in PowerShell from the repository root:
```
$env:OLLAMA_MAX_LOADED_MODELS="1"; $env:OLLAMA_NUM_PARALLEL="1"; $env:OLLAMA_MAX_QUEUE="8"
.venv\Scripts\python tools/ollama_ctl.py start
.venv\Scripts\python tools/ollama_ctl.py status
netstat -ano | findstr 11437
```
Expect: running; listener on 127.0.0.1 only.

## 3. Model (needs authorization: 5.2 GB download)
```
$env:OLLAMA_HOST="127.0.0.1:11437"
.local\ollama\ollama.exe pull qwen3:8b
.local\ollama\ollama.exe show qwen3:8b
```
Record digest, 8.19B parameters, Q4_K_M, licence line, size on disk.

## 4. Performance (needs authorization: GPU use)
```
.venv\Scripts\python experiments/llm_perf.py qwen3:8b
```
Record cold load, time to first token, tokens/s, peak VRAM/RAM (run twice; the first is cold).

## 5. Development evaluation (needs the owner-created approval file containing exactly `qwen3:8b`)
```
$env:PHARMACORTEX_MODEL="qwen3:8b"; $env:PHARMACORTEX_OLLAMA_URL="http://127.0.0.1:11437"; $env:PHARMACORTEX_THINK="false"
$env:PHARMACORTEX_LOCAL_EVAL_APPROVAL="<path of the owner's file>"
.venv\Scripts\python evals/local_model/run.py --runtime ollama --cases v2 --out evals/local_model/results/2026-12-qwen3-8b/dev_v2_think_false.json
.venv\Scripts\python evals/ai_eval.py --seeds 2026,11,12 --repeats 2 --out evals/local_model/results/2026-12-qwen3-8b/ai_eval
.venv\Scripts\python evals/assistant_guard/run.py --out evals/local_model/results/2026-12-qwen3-8b/guard.json
```
Record per category: structured output, tool choice, arguments, grounding (no unverified figure shown as verified), readiness and historical-versus-current honesty, refusals, injection, and `tokens_in` (sets the context decision).

## 6. Runtime failure
`.venv\Scripts\python tools/ollama_ctl.py stop`, ask a question in the app: expect the labelled deterministic summary (for readiness or advice questions, the fixed "needs the language model" text), no error page, no figures guessed. Restart afterwards.

## 7. VRAM and RAM sampling (during steps 4-5, separate PowerShell window)
```
while ($true) { Get-Date -Format o; nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader; (Get-Process ollama* | Measure-Object WorkingSet64 -Sum).Sum; Start-Sleep -Milliseconds 250 }
```

## 8. Decide (owner)
Pass/fail against the owner's thresholds; `num_ctx` confirmed or changed (and agreed with the other owner); thinking setting chosen from the development results; whether `gpt-oss:20b` is evaluated at all (only if its measured peak VRAM plus the other application's measured peak stays under 15 GB).

## 9. Contention (needs the other owner's quiet window)
30-case subset with 1, 2 and 4 clients; the other application's fixed requests before, during and after. Record queue wait, 503 count, both applications' latency and errors.

## 10. Frozen hold-outs (last, once, per their SPEC files and a separate owner decision)
The existing hold-outs were frozen for `gpt-oss:20b`; running them for another model is a new, separately recorded measurement and is never tuned against. Sealed recommendation seeds 9401-9403 stay sealed.

## 11. Teardown
`.venv\Scripts\python tools/ollama_ctl.py stop`; confirm the port is free and VRAM is back to the step-1 baseline; the other application is untouched.
