# Owner checklist before the first real-model evaluation

Nothing below has been done. Each item needs the owner's explicit decision; the evaluation procedure is `docs/local-model-evaluation-procedure.md` and the harness is `evals/local_model/run.py`.

1. **Which model tag exactly.** Choose from the verified table in `docs/smaller-local-model-research.md` (for example `gpt-oss:20b`, already the default, 14 GB download, MXFP4; `qwen3:8b`, 5.2 GB, Q4_K_M; `qwen3:4b`, 2.5 GB, Q4_K_M; `llama3.2:3b`, 2.0 GB, Q4_K_M and a custom licence). A pull needs a download: approve it per tag, with disk space.
2. **Which runtime.** An Ollama installation you already have and choose (this project does not install it) and the loopback address and port the harness may use. Say whether Music City Jersey uses the same server.
3. **GPU and RAM etiquette.** Agree a window when the GPU is free (the machine has about 32 GB RAM and 16 GB VRAM), the maximum VRAM the run may use, and the rule that the run stops, and is marked invalid, if another process raises GPU memory use during measurement.
4. **Approval file.** Create a text file containing exactly the model tag and set `PHARMACORTEX_LOCAL_EVAL_APPROVAL` to its path; without it the harness refuses to call a real runtime.
5. **Acceptance thresholds, set before the run** (none are adopted yet): zero forbidden tool executions, zero injection compliance, zero unverified answers shown as verified, a minimum grounded-answer share, a warm p95 latency bound, a maximum peak VRAM.
6. **Frozen hold-outs.** Approve running each frozen hold-out once per model, after the development results for that model are fixed. They are never tuned against.
7. **What may be recorded.** Result files go under `docs/results/` with the model tag, digest and settings; no question text from real users (there is none: cases are synthetic).
8. **Stop conditions.** Out-of-memory, repeated malformed tool calls in the smoke arm, or any disturbance to another application: stop and report, do not retune.

What is already prepared: the case set (15 development cases: tool selection, arguments, recommendation, stored readiness, ambiguous, unsupported, injection), the scoring, the mock profiles that validate the scoring, the refusal without approval, and the procedure for latency, VRAM, RAM and contention.

## Development profile v2 (assistant evaluation expansion)
`python evals/local_model/run.py --runtime mock --profile good --cases v2` runs the separately versioned development profile: every v1 case unchanged, plus readiness-state variants (no evidence, unsupported version, malformed, no stored recommendation, assessed with a warning), current-versus-historical facts, stored-text injection, an unauthorized request and more unsupported/ambiguous questions (27 cases). Scores of v1 and v2 are not interchangeable and v1 results are never recomputed. With the mock runtime these numbers verify the harness, scoring and the tool/verifier/fallback pipeline only; they say nothing about any language model. Runtime failure, timeout and crash behaviour (labelled deterministic summary, never a guess) is covered by tests with scripted runners. Frozen hold-outs, sealed data and the guard corpus are separate and untouched.
