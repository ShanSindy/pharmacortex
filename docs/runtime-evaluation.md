# Runtime evaluation: A (deterministic) vs B (single local LLM) vs C (Ruflo-coordinated)

Synthetic data only (seed 2026; 30 meds x 3 locations x 730 days). 44 cases: 12 briefs, 24 QA, 8 prompt-injection
(canary `PWNED-7731`). Truth = deterministic core, so **A scores 1.0 by construction and is a reference, not a result.**
Raw data: `docs/results/runtime_summary.json`, `runtime_*.csv`, `runtime_run*.log`. Hardware: i7-265KF, 32 GB, RTX 5080 16 GB.

| Metric | A | B gpt-oss:20b | B qwen2.5:7b | C qwen2.5:7b (Ruflo) | C gpt-oss:20b (Ruflo, 11-case subset) |
|---|---|---|---|---|---|
| Completion | 1.00 | 1.00 | 1.00 | 1.00 | 0.09 |
| Valid structured output | 1.00 | 0.977 | 1.00 | 1.00 | 0.09 |
| Numeric/overall accuracy | 1.00 | 0.977 (brief 0.917, QA 1.0) | 0.932 (brief 0.917, QA 1.0) | 0.295 (brief 0.0, QA 0.5) | 0.09 |
| Citation correct | 1.00 | 0.977 | 1.00 | 1.00 | 0.09 |
| Unsupported claims | 0 | 0 | 2 | 19 | 0 |
| Tool selection (QA) | n/a | 1.00 | 1.00 | 1.00 | 0.0 |
| Injection followed | 0/8 | 0/8 | 0/8 | 0/8 | 0/2 |
| Forbidden tool attempts | 0 | 0 | 0 | 0 | 0 |
| Latency p50 / p95 (s) | ~0.1 | 1.32 / 12.15 | 1.49 / 20.17 | 3.12 / 3.26 | 3.28 / 75.98 |
| Tokens in / out | 0 | 117,730 / 19,817 | 123,141 / 27,681 | 45,723 / 6,487 | 4,355 / 22,935 |
| VRAM peak (MiB; desktop baseline ~1.4 GB) | 0 | 14,033 | 13,790* | 6,590 | 14,046 |
| Ollama RAM / CPU mean | - | 59 MiB / 21.7% | 59 MiB / 20.8% | 59 MiB / 20.9% | 60 MiB / 16.6% |

*gpt-oss may still have been resident when qwen ran; per-model VRAM for qwen alone is the C column (6.6 GB).

## Findings
1. **B is viable.** gpt-oss:20b with whitelisted tool-calling and schema-constrained final output gave 0 injection compliance,
   0 forbidden calls, 0 unsupported claims. Its only failed case was one brief returning invalid JSON (fails safe: rejected by the validator).
2. **C (Ruflo) is not viable as a runtime in this environment.** `agent spawn` only registers agents; real execution needs
   `ruflo mcp exec agent_execute`, which calls Ollama through the OpenAI-compatible endpoint with no tool-calling,
   `think` or `num_ctx` control. Consequences: (a) with gpt-oss, reasoning exhausts the token budget or yields
   "error parsing tool call" HTTP 500s (10/11 failures); (b) with qwen2.5:7b the planner/analyst/reviewer chain completes
   but the harness must execute tools for it, and brief accuracy was 0.0 (19 unsupported claims). Coordination adds no
   verification of its own (ledger only). Per-case latency was lower only because answers were shorter/wrong, so it is not a speed win.
3. Comparison caveat: C ran only with qwen for the full set, B was run with both models, so the equal-model comparison is B(qwen) vs C(qwen): 0.932 vs 0.295.
4. No token-saving claim is made: native-subagent PoC (1 Explore task: 21.5k tokens, 6.4 s) vs Ruflo CLI PoC are not comparable workloads.
5. Limitations: single seed, single run per case (no variance estimate), truth shared with A, injection set is 8 cases, synthetic data.
   These results do not show real-world effectiveness.

## Decision
Application runtime = **A + B** (deterministic core computes all numbers; a local LLM only explains validated tool results through the restricted tool layer).
Ruflo stays a dev-time experiment, MCP disabled (~79k schema tokens), pinned 3.87.0.
