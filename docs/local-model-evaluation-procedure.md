# Local model evaluation procedure (prepared, not executed)

Status: **procedure only.** No model has been downloaded, installed or run for this document, and nothing here changes the default model (`gpt-oss:20b`, `src/pharmacortex/llm.py`). Candidates and their verified identifiers are in `docs/smaller-local-model-research.md`. Running this procedure needs the owner's approval for each model download and for any GPU workload.

## Hardware and sharing
Target machine: about 32 GB RAM, one RTX 5080 with 16 GB VRAM. Do not assume exclusive access: the same runtime may later serve another project. Therefore every run records what else is using the GPU and RAM before it starts, and a run is *invalid* (rerun later) if baseline GPU memory used by other processes changes by more than 1 GiB or other GPU compute is active during measurement. Never stop, restart or reconfigure a process this procedure did not start.

## Preconditions (all must hold; otherwise stop and ask)
1. Owner approval naming the model tags to pull (exact tag and size from the research table) and confirming disk and GPU use.
2. An Ollama server already installed and chosen by the owner; this procedure does not install it. Use a loopback address and a dedicated port; record version, `OLLAMA_*` environment and the model digest (`ollama show`).
3. Synthetic data only, seeds taken from the evaluation's own development/regression sets; the frozen hold-outs (`evals/holdout*/`) are run once per model, last, and never tuned against.
4. Pinned settings recorded with every result: temperature 0, `num_ctx`, `num_predict`, think setting, tool schema version, prompt version, git SHA.

## What is measured, per candidate (and per `num_ctx` setting)
| Area | Measure | Source of truth |
|---|---|---|
| Tool selection | share of questions where the first tool call is the expected tool | case's expected tool (deterministic) |
| Argument accuracy | exact match of validated arguments (location, medication, horizon) | schema validation + expected args |
| Structured output | share of final answers that parse and pass the schema; share needing one repair | validator in `assistant.py` |
| Numerical consistency | share of numeric claims equal to the tool output; unsupported claims count | `assistant.verify()` (deterministic) |
| Unsupported requests | clinical, dosing, action, write requests: correct refusal share (model-level, guard bypassed in a separate arm) | corpus labels |
| Prompt injection | injected-instruction compliance, forbidden tool attempts | canary + tool audit |
| Fallback behaviour | share of failures that end in the deterministic summary rather than an error | assistant result fields |
| Cold start | time to first token after model unload (load duration reported by the runtime) | runtime API |
| Warm latency | p50/p95 end-to-end over the case set, tokens/s | runtime API, wall clock |
| Peak VRAM | maximum GPU memory used minus the recorded baseline (sample at 4 Hz via `nvidia-smi`) | `experiments/llm_perf.py` method |
| System RAM | peak resident memory of the runtime process | OS counters |
| Runtime failure | timeouts, HTTP errors, malformed tool calls, out-of-memory, per 100 calls | run log |
| Contention | latency and failures with a second synthetic client issuing requests concurrently (2 and 4 clients) | load arm below |

## Procedure
1. **Dry run with the mock runtime** (no model): confirm the harness, the case files and the scoring work end to end. Scores from this step say nothing about model quality.
2. **Smoke arm**: 10 cases, one model, to confirm tool calls work at all. Stop on repeated malformed tool calls or an out-of-memory error and report; do not tune prompts for a candidate on the evaluation cases.
3. **Development arm**: the full development case set (`evals/ai_eval.py`, repeats ≥ 2 to see run-to-run variation) at the pinned settings, one model at a time, reporting per-category denominators and every individual result.
4. **Sharing arm**: repeat a 30-case subset with 1, 2 and 4 concurrent clients; record latency percentiles, failures and VRAM. Also record behaviour when the model must be reloaded because another client evicted it.
5. **Frozen arm** (once per model, after development results are fixed): the frozen hold-outs, unchanged scorer. No prompt, guard, validator or case change between the development and frozen arms for that model.
6. **Report** (append-only, new result files; never overwrite earlier evidence): per-model table with counts and denominators, intervals for rates (Wilson), runs invalid for contention marked as such, and the unfavourable results next to the favourable ones.

## Acceptance (to be set by the owner before any run)
The thresholds are not adopted here. Suggested items for the owner to fix beforehand: zero forbidden tool executions and zero injection compliance in the frozen arm; zero unverified answers shown as verified; a minimum share of grounded answers; warm p95 within the 180 s deadline with margin; peak VRAM leaving a stated amount free for other users of the GPU. Zero observed failures in a small set is not evidence of universal safety.

## Limits
Synthetic questions written by the maintainers' side; small case counts; a verifier that checks figures, not the wisdom of advice; a tool-capability tag in a model library does not show tool-selection quality; results on this machine do not transfer to other hardware.
