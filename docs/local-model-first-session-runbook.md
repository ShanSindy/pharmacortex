# First authorized local-model session: executable runbook (prepared, NOT executed)

Status: **nothing in this document has been run.** No runtime was installed, no model downloaded, no GPU workload started, no approval file created. Every command below is a *proposal* for a session the owner explicitly authorises, one step at a time. It extends `docs/local-model-evaluation-procedure.md` (what is measured) with the concrete Windows commands and the stop rules.

## Recommendation
| Role | Tag | Why | Source (read 2026-12-21) |
|---|---|---|---|
| **Primary** | `gpt-oss:20b` | The project default (`src/pharmacortex/llm.py`) and the model the earlier evaluations used, so results stay comparable. 14 GB download, MXFP4, Apache-2.0, tools and thinking tags; the model card says it runs within 16 GB. | ollama.com/library/gpt-oss:20b; docs/smaller-local-model-research.md |
| **Fallback** | `qwen3:8b` | 5.2 GB, Q4_K_M, Apache-2.0, tools and thinking tags. Leaves GPU memory for another application. Use it **if the primary does not fit alongside what else is using the GPU** (gate below) or fails the smoke arm for tool calling. | ollama.com/library/qwen3:8b |
The 16 GB card is shared: a 14 GB model plus its context cache plus the desktop leaves very little headroom, which is why the fallback and a measured gate exist. A tools tag does not show tool-selection quality; only the evaluation does. Context length is not stated on the tag pages; the runtime default is 4096 tokens (Ollama FAQ), and this runbook pins 8192 explicitly.

## Facts verified from Ollama's documentation (docs.ollama.com, read 2026-12-21)
* Windows: native app, Windows 10 22H2 or newer; the Windows page asks for NVIDIA driver 551.61 or newer, the GPU page says compute capability 5.0+ with driver 550+ (the pages differ; use the newer figure). **RTX 50-series (compute 12.0) is listed as supported.** A standalone `ollama-windows-amd64.zip` (CLI plus NVIDIA libraries) exists for running `ollama serve` without the installer; models default to `%HOMEPATH%\.ollama` unless `OLLAMA_MODELS` is set.
* `OLLAMA_HOST` default is 127.0.0.1:11434; `OLLAMA_MAX_LOADED_MODELS` default is 3 per GPU; `OLLAMA_NUM_PARALLEL` default 1 on CUDA; `OLLAMA_MAX_QUEUE` 512 (503 beyond); `OLLAMA_KEEP_ALIVE` 5 minutes; `OLLAMA_CONTEXT_LENGTH` default 4096; parallel requests multiply context memory; with GPU inference a new model must fit completely in VRAM to be loaded concurrently, otherwise requests queue or idle models are unloaded.
* Structured outputs (`format` JSON schema) and tool calling are both supported; the documentation shows tools together with thinking. Neither page states a restriction on combining tools with a schema.

## Preconditions (stop if any is false)
1. The owner has approved in writing: the runtime download, the exact model tag(s) and sizes, and the GPU and disk use. **I do not create the approval file**; the owner does, and it is an additional safeguard, not authorization in itself.
2. Music City Jersey's owner state is known: write down whether its own runtime is running and which model it has loaded (`nvidia-smi`, Task Manager). Do not stop, restart, or reconfigure it.
3. Synthetic data only; the working tree is clean; run from a branch containing the harness (#77) and the readiness tool (#75).

## 0. Baseline (read-only; no GPU load)
```powershell
nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used --format=csv
Get-CimInstance Win32_OperatingSystem | Select-Object FreePhysicalMemory,TotalVisibleMemorySize
Get-Process | Where-Object { $_.ProcessName -match 'ollama' } | Select-Object Id,ProcessName,WorkingSet64   # note anything pre-existing; touch none of it
```
Record the output in the session log. Driver must be at least 551.61.

## 1. Runtime (project-local, no installer, no global settings)
Download the standalone archive named on https://docs.ollama.com/windows (`ollama-windows-amd64.zip`; the owner confirms the exact release and checks its published SHA-256 if one is listed) and extract it to `.local\ollama\`, so that `.local\ollama\ollama.exe` exists (the layout `tools/ollama_ctl.py` expects; `.local` is git-ignored). Do not run `OllamaSetup.exe`, which installs per user and starts a tray app that would share state with other applications.

## 2. Start, loopback only, one model, one inference, bounded context
`tools/ollama_ctl.py start` binds `127.0.0.1:11437` (not the default 11434, so it cannot collide with another instance) with cloud features disabled. The script itself sets `OLLAMA_HOST`, `OLLAMA_MODELS` (`.local\models`), `OLLAMA_NO_CLOUD=1`, `OLLAMA_KEEP_ALIVE=5m` and `OLLAMA_CONTEXT_LENGTH=8192`, and passes through the rest of the shell environment, so only the concurrency limits need to be set first, in the same shell:
```powershell
$env:OLLAMA_MAX_LOADED_MODELS = "1"; $env:OLLAMA_NUM_PARALLEL = "1"; $env:OLLAMA_MAX_QUEUE = "8"
python tools/ollama_ctl.py start
python tools/ollama_ctl.py status          # must report running on 127.0.0.1:11437
```
Verify loopback binding: `netstat -ano | findstr 11437` shows only `127.0.0.1`. Confirm after start that the three limits reached the server (the server log under `.local` records its configuration).

## 3. Pull (needs the explicit authorization named above)
```powershell
$env:OLLAMA_HOST = "127.0.0.1:11437"
.local\ollama\ollama.exe pull gpt-oss:20b        # 14 GB
.local\ollama\ollama.exe show gpt-oss:20b        # record digest, parameters, quantization, context
```
Pull the fallback (`qwen3:8b`, 5.2 GB) only if the gate in step 5 fails or the smoke arm fails.

## 4. Health check and smoke arm
```powershell
python tools/ollama_ctl.py status
python experiments/llm_perf.py                    # one request: time to first token, tokens/s, load time, VRAM peak
```
Then the harness with the approval file the owner created (path and content are theirs):
```powershell
$env:PHARMACORTEX_MODEL = "gpt-oss:20b"; $env:PHARMACORTEX_OLLAMA_URL = "http://127.0.0.1:11437"
$env:PHARMACORTEX_LOCAL_EVAL_APPROVAL = "<owner-created file path>"
python evals/local_model/run.py --runtime ollama --out evals/local_model/results/<new-dir>/dev_smoke.json
```
Stop on repeated malformed tool calls, timeouts, or out-of-memory; report; do not tune prompts on the evaluation cases.

## 5. VRAM and RAM gate and measurement
Sample at 4 Hz while the model is loaded and answering (`experiments/llm_perf.py` does this for VRAM; add RAM):
```powershell
while ($true) { Get-Date -Format o; nvidia-smi --query-gpu=memory.used,utilization.gpu --format=csv,noheader; (Get-Process ollama*).WorkingSet64 | Measure-Object -Sum | % Sum; Start-Sleep -Milliseconds 250 }
```
**Gate:** peak VRAM used, plus whatever the other application needs at its own peak (measured, not assumed), must stay under 15 GB of the 16 GB with the context pinned at 8192. If not, unload (`ollama stop gpt-oss:20b` against port 11437 only) and use the fallback.

## 6. Evaluation arms (each writes a NEW result directory; nothing is overwritten)
| Arm | Command | Notes |
|---|---|---|
| Development (assistant cases) | `python evals/local_model/run.py --runtime ollama --out <new>/dev.json` (15 development cases) and `python evals/ai_eval.py --seeds 2026,11,12 --repeats 2 --out <new dir>` | pinned temperature 0, context, tool schema version, git SHA recorded |
| Security | `python evals/assistant_guard/run.py` (offline guard) plus the injection categories of the case files with the model in the loop | zero forbidden tool executions is the bar to propose to the owner |
| Frozen hold-outs | `evals/holdout*/run.py` per each `SPEC.md` | **once per model, last**, after development results are fixed; never tuned against; seeds 9401-9403 sealed data stay sealed unless the owner separately authorises |
The acceptance thresholds are the owner's to set before the run (`docs/local-model-evaluation-procedure.md`).

## 7. Cross-application contention (needs the other application's owner to agree to a quiet window)
With the evaluation model loaded and idle, and then with it answering: (a) record the other application's latency and error rate for a fixed small request set; (b) run the 30-case subset with 1, 2 and 4 concurrent synthetic clients (`OLLAMA_NUM_PARALLEL` stays 1, so extra clients queue; record queue wait and any HTTP 503); (c) repeat with the other application issuing its own requests; (d) record what happens when either side's model must be reloaded. A run during which an unplanned GPU consumer appeared is marked invalid and repeated.

## 8. Teardown (only what this session started)
```powershell
python tools/ollama_ctl.py stop      # checks the server runs .local\ollama\ollama.exe before ending it and its model runner
```
Confirm the port is free (`netstat -ano | findstr 11437` empty), VRAM returned to the baseline from step 0, and the other application's processes are untouched. Models stay in `.local\models` (git-ignored) unless the owner asks for their removal.

## Not decided here
Acceptance thresholds, whether to pull the fallback speculatively, whether to share one runtime with the other application instead of running a second server (a shared server would change `OLLAMA_MAX_LOADED_MODELS` and eviction behaviour for both and needs the other owner's consent), and the quiet window for contention tests.
