# Shared local runtime: hand-off to the Music City Jersey evaluation (2026-12-22)

For the owner of the other application. Documentation only: nothing in the other repository was read, changed or started. PharmaCortex's inference testing for this session has **finished**; no PharmaCortex process is sending requests. Results and provenance: `docs/local-model-qwen3-8b-development-evaluation.md`; analysis of the failures: `docs/local-model-qwen3-8b-failure-analysis.md`. While the other application is evaluating, PharmaCortex sends no requests and does not stop, restart or reconfigure this runtime. Update 2026-12-23: after the other application finished, PharmaCortex used the runtime for one bounded development-only cycle (failure analysis section 8) and has finished again; the runtime was not stopped or reconfigured.

## What is running now
| Item | Value |
|---|---|
| Ollama | 0.40.25, official `ollama-windows-amd64.zip` (SHA-256 verified), at `<PharmaCortex checkout>\.local\ollama\ollama.exe` (git-ignored; no installer, no system setting) |
| Endpoint | `http://127.0.0.1:11434` (loopback only; listener verified on 127.0.0.1) |
| Model | `qwen3:8b`, digest `sha256:500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41`, 5,225,388,164 bytes, Q4_K_M, 8.2 B parameters, Apache-2.0; the only model present |
| Model files | `<PharmaCortex checkout>\.local\models` (via `OLLAMA_MODELS`); nothing under the user profile except the existing, unused `~/.ollama` key pair |
| Process | started by PharmaCortex tooling for this session; its process id is in `<PharmaCortex checkout>\.local\ollama11434.pid` (at hand-off: 14140). It is the only Ollama process. |
| Configuration (process-scoped environment) | `OLLAMA_HOST=127.0.0.1:11434`, `OLLAMA_NO_CLOUD=1`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_QUEUE=8`, `OLLAMA_CONTEXT_LENGTH=8192`, `OLLAMA_KEEP_ALIVE=2m`, `OLLAMA_MODELS`, `OLLAMA_TMPDIR` under `.local` |

## Measured on this machine (RTX 5080 16 GB, driver 610.88, 32 GB RAM)
* **GPU residency:** `ollama ps` showed 100% GPU, 6.3 GB loaded at context 8,192. Total VRAM in use ranged from 1,111 MiB (idle desktop) to a peak of 7,740 MiB: about 6.6 GB for the model plus KV cache. About 8.5 GB of VRAM is therefore left for another model **only if** `OLLAMA_MAX_LOADED_MODELS` were raised; with it at 1 a second model would evict this one (about 3 s to reload from the file cache, 74 s for the very first load after install).
* **System RAM:** the Ollama process tree reached about 9.4 GB resident; machine-wide free RAM dipped to about 1.3 GB at one point with other applications open. Plan for that.
* **Speed:** about 140 tokens/s warm; one request at a time (a second request queues, up to 8, then gets HTTP 503).
* **Context:** 8,192 tokens. A request with a different `num_ctx` makes Ollama reload the model, so both applications should send the same value (or none and rely on the server default of 8,192).

## Thinking configuration
Thinking is chosen **per request** (`think: true|false` in `/api/chat`), not by the runtime, so the two applications do not have to agree. For `qwen3:8b` the model thinks by default when nothing is sent. PharmaCortex's development evidence (not a recommendation for another application): off was 3-6 times faster (median 1.2-2.1 s against 6.6-7.2 s) and deterministic; on was more accurate in several categories of the larger evaluation and worse in others. PharmaCortex has not chosen a final setting (with the variable unset, qwen3 thinks); the choice is the owner's and waits for further development results. Accepted values of that PharmaCortex variable: `true`, `false`, `low`, `medium`, `high` (case-insensitive) or unset; anything else is a configuration error.

## Using it from the other application (suggested; your repository, your decision)
* Point the client at `http://127.0.0.1:11434`, model name exactly `qwen3:8b`; send an explicit `think` value; keep `stream:false` requests under your own total deadline (the HTTP client's timeout is usually per read, not total).
* Do not pull other models into this runtime without the owner's agreement: it has one loaded model by design.
* Nothing is stored by the runtime except the model files and logs under `.local\logs` of the PharmaCortex checkout (`ollama11434.out.log`, `ollama11434.err.log`); no telemetry or cloud features are enabled (`OLLAMA_NO_CLOUD=1`).

## Start and stop (PowerShell; `<PC>` = the PharmaCortex checkout)
Check first: `Get-NetTCPConnection -State Listen -LocalPort 11434` and `curl http://127.0.0.1:11434/api/version`.
```
# start (only if nothing is listening on 11434)
$env:OLLAMA_HOST="127.0.0.1:11434"; $env:OLLAMA_MODELS="<PC>\.local\models"; $env:OLLAMA_NO_CLOUD="1"
$env:OLLAMA_MAX_LOADED_MODELS="1"; $env:OLLAMA_NUM_PARALLEL="1"; $env:OLLAMA_MAX_QUEUE="8"
$env:OLLAMA_CONTEXT_LENGTH="8192"; $env:OLLAMA_KEEP_ALIVE="2m"; $env:OLLAMA_TMPDIR="<PC>\.local\tmp"
Start-Process -FilePath "<PC>\.local\ollama\ollama.exe" -ArgumentList "serve" -WindowStyle Hidden -WorkingDirectory "<PC>\.local"
# warm-up after any restart (the first-ever load took 74 s; later loads about 3 s)
curl.exe -s http://127.0.0.1:11434/api/chat -d '{"model":"qwen3:8b","stream":false,"think":false,"messages":[{"role":"user","content":"ok"}],"options":{"num_predict":4}}'
# status
<PC>\.local\ollama\ollama.exe ps          # with OLLAMA_HOST set as above
# stop: only the process this document describes (verify the id matches .local\ollama11434.pid and its path is <PC>\.local\ollama\ollama.exe)
Stop-Process -Id (Get-Content <PC>\.local\ollama11434.pid)
```
If you need different limits (for example a larger `OLLAMA_CONTEXT_LENGTH`), restart the one runtime with the new values and tell the PharmaCortex owner, because the setting is shared.
