# Development orchestration PoC (measured)

| Check | Ruflo 3.87.0 (CLI, outbound blocked) | Native Claude Code |
|---|---|---|
| Delegation | `task create/assign` -> `in_progress`; ledger only | Agent tool ran a real read-only task: correct result (9 files, 3 largest) |
| Failure handling | `cancel` -> `retry` creates a NEW task id, status `pending` | n/a (single task) |
| Context/memory isolation | Namespaces `agent-a`/`agent-b` isolated; `agent-c` got "not found". Convention, not enforced | Separate context per subagent |
| Termination/cleanup | `agent stop`, `swarm stop`, `memory purge --force` worked; no residual node processes | Subagent exits on completion |
| Latency | 0.42-0.71 s per command (141 ms for `--version`) | 6.4 s for the one task |
| Resources | ~100 MB peak RSS per CLI call; state ~0.2 MB in `.swarm`/`.claude-flow` | 21.5k subagent tokens |
| Tokens | 0 for the CLI itself; ~79k schema tokens if its MCP server is loaded unfiltered | as shown |
| Network | none for coordination; huggingface.co on `memory` commands | n/a |
| Model routing | records preferences; routing needs LLM execution not available here | `model: sonnet` honoured |

Not measured / no claims: token or speed savings (the two systems did different things: one bookkeeps, the other executes; N=1 each).
Conclusion: Ruflo provides a coordination ledger, not execution. Compared with native Claude Code it adds a second state store and a large MCP surface without removing any LLM work. Recommendation: keep it installed but disabled; use native Claude Code + Superpowers for development; revisit Ruflo only if multi-session task tracking becomes a real need.
