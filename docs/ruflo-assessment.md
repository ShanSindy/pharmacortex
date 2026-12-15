# Ruflo assessment (2026-12-12/13)

**Pinned:** `ruflo@3.87.0` (wraps `@claude-flow/cli@3.87.0`), MIT, SLSA provenance + npm signatures (`npm audit signatures`: verified). `npm audit`: 0 vulnerabilities.
Why 3.87.0: all 13 published GitHub advisories (incl. critical browser_open RCE, MCP-bridge RCE) are patched at or before 3.80.3; releases ship almost daily, so the newest attested release is pinned exactly and re-evaluated deliberately, never floated.

## Findings
- **Install scripts:** `ruflo` has none. `@claude-flow/cli` postinstall only patches `agentdb` inside node_modules (benign); preinstall is a no-op. Project `.npmrc` sets `ignore-scripts=true` anyway.
- **Footprint:** 381 packages, ~843 MB node_modules (optional native deps omitted), CLI ~28 MB.
- **`init` side effects** (all mitigated by flags): writes `~/.claude/CLAUDE.md` pointer (`--no-global`), runs `claude plugin install` (`--no-plugin-install`), `npx skills add` (`--no-skills-sh`), signup prompt, Codex detection. Generated project files were hardened (see CONFIG CHANGES).
- **Generated permissions were too broad:** `Bash(npx @claude-flow*)` (runs any floating version) and `mcp__claude-flow__*` (auto-approve all ~400 tools) -> removed. Generated `.mcp.json` used `npx -y` (network fetch each start) -> replaced by the local binary. Statusline pointed at a home-directory helper -> removed. Agent-teams env flag, learning and auto-ADR -> off.
- **Global writes found by testing:** the CLI writes `~/.claude-flow/update-state.json` (update check). Prevented via `CLAUDE_FLOW_AUTO_UPDATE=false` in `tools/ruflo.sh`; the one file created during discovery was deleted. Funnel/consent state defaults to `~/.ruflo`; redirected with `RUFLO_STATE_DIR`.
- **Telemetry/federation:** consent-gated, default off. `ruflo funnel disable` + `funnel telemetry off` applied (state in `.ruflo-state/`). Federation and cloud MCP servers are not registered.
- **Network (observed with `tools/netlog.cjs`):** `doctor` -> registry.npmjs.org. `memory init/store` -> huggingface.co (embedding model download; unrequested). With outbound blocked, memory falls back to hash embeddings (no semantic search) and still works. Source also references x.ruv.io, funnel.ruv.io, cognitum.one, IPFS gateways, a Google Cloud Function registry; none were contacted in tests.
- **MCP cost:** `doctor` reports 400 advertised tools ~ 79k schema tokens if the MCP server is enabled unfiltered. Keep it disabled until a tool subset is configured.
- **Windows:** CLI runs on Node 26/Windows. Optional native modules (ruvector, sharp) are absent with `--omit=optional`; features degrade, do not crash.
- **Agents are records, not workers:** `agent spawn` registers an agent (status `registered`); nothing executes. Execution paths are `hive-mind work` (needs the `claude` CLI, not on PATH here) or Claude Code's own Agent tool.
- **Memory isolation is by namespace convention only** (one SQLite file, one process, same permissions). Not a security boundary. `memory purge` needs `--force` non-interactively (silently does nothing otherwise).
- **Superpowers/native compatibility:** no conflicts. Ruflo's six generated skills were moved to `docs/ruflo-init-originals/` to avoid duplicate discovery.
- **Local inference:** Ruflo's `agent spawn --provider ollama` exists; nothing was run (see runtime-evaluation.md).

## Config changes (all inside this repo)
`.npmrc`, `package.json`/lock, `tools/ruflo.sh`, `tools/netlog.cjs`, `.gitignore`, `.mcp.json` (hardened), `.claude/settings.json` (hardened), `CLAUDE.md` (replaced; Ruflo's original in `docs/ruflo-init-originals/`), `.claude-flow/`, `.swarm/`, `.ruflo-state/`, `.claude/skills/` (11 Superpowers/UI-UX copies, 80/80 hashes verified). Nothing global changed: `~/.claude/settings.json`, `~/.gitconfig` hashes identical; no `~/.ruflo`, `~/.claude-flow`, `~/.swarm`.

## Skills
Bundle copied from a separate local skills folder (original untouched). `verify-local-skills.ps1`: 80/80 hashes, 11/11 folders, policy hash OK, skills path git-ignored. Its only FAIL is "policy import in CLAUDE.local.md": intentional, that policy belongs to another project; PharmaCortex responsibilities live in `CLAUDE.md`.

---
## Addendum 2026-12-13 (append-only): final runtime evaluation and the discarded run

**Final conclusion (evidence: `docs/runtime-evaluation.md`).** Ruflo 3.87.0 is retained pinned as an optional *development* experiment only. It is not in the application runtime. Its only real execution path (`mcp exec agent_execute`) calls Ollama via the OpenAI-compatible endpoint with no control over tool calling, `think` or `num_ctx`. With gpt-oss:20b this produced empty outputs and HTTP 500 "error parsing tool call" (10 of 11 subset cases failed). With qwen2.5:7b the planner/analyst/reviewer chain completed 44/44 but accuracy was 0.295 vs 0.932 for single-model B on the same model, with 19 unsupported claims. Ruflo MCP remains disabled (~79k schema tokens).

**Discarded run (disclosure).** The first full variant-C run on gpt-oss:20b was killed after repeated failures and its summary was discarded from the headline tables. Reason: the failures were partly my harness bugs (greedy JSON extraction -> `JSONDecodeError: Extra data`; Ollama default 4096 context starving the reasoning model; no retry on empty output). They were fixed (`raw_decode`, `OLLAMA_CONTEXT_LENGTH=8192`, retry) and the evaluation was re-run. What survives: `docs/results/runtime_run.log` (5 C lines from the first attempt, JSONDecodeError), and `docs/results/runtime_C.csv` + the `C` key in `runtime_summary.json` (a 3-case partial from the second attempt: 0/3 completed, empty output/500s, latency up to 91 s). Irrecoverable: per-case output of the very first attempt beyond those log lines (the runner overwrote its CSV and I did not keep the process output). These partial files are kept for transparency; they are **not** a full-set result and must not be read as one. The fair C-on-gpt-oss figure is the 11-case stride-4 subset (`runtime_C_stride4.csv`).

**Methodology review.** (1) A's 1.0 is tautological: the answer key is the deterministic core, so the benchmark measures LLM fidelity to the core, not correctness of the core. (2) Single seed (2026), single run per case, so no variance estimate and no confidence intervals; small denominators (8 injection cases; 11 cases for C-gpt-oss). (3) Unequal comparison: B was run with two models, C-on-gpt-oss only on a subset, C-on-qwen on the full set; only B(qwen) vs C(qwen) is like for like. (4) Injection set is narrow and author-written. (5) Case construction and scoring were written by the same agent that wrote the systems. Corrective plan: independently specified expected values, multiple seeds, repeated runs, more varied injections (see `docs/plan.md`, AI evaluation phase).

---
## Addendum 2026-12-14 (append-only): macOS and a cross-platform launcher

- **macOS (Apple M6, macOS 27.2.1, Node 26.15.0 project-local):** `ruflo v3.87.0` runs from `node_modules/ruflo`; no `~/.ruflo` or
  `~/.claude-flow` was created. `tools/ruflo.sh` was not executable in git (fixed in PR #10).
- **Launcher:** `tools/ruflo.py` starts the pinned CLI the same way on Windows, macOS and Linux (no bash or PowerShell needed): Node from
  `PHARMACORTEX_NODE`, else the project-local `.local/tools/node`, else PATH; state in `.ruflo-state/`; update checks and the npm update
  notifier off; a missing install is an error telling you to run `npm ci`, never a download. `tools/ruflo.sh` resolves Node in the same
  order. Tests: `tests/test_ruflo_launcher.py`.
- **Config:** the generated `claudeFlow.platform` block in `.claude/settings.json` claimed `windows/x64/powershell` for every checkout; it was
  removed (it is descriptive only, nothing reads it to choose behaviour in our use). `.mcp.json` is unchanged: `autoStart: false`, the
  pinned local entry point. On this Mac Claude Code reports the `claude-flow` MCP server as failing to start because `node` is not on
  PATH, which keeps it off; enabling it stays a deliberate, recorded decision (79k schema tokens unfiltered).
- **Skills manifest:** the original Windows `verify-local-skills.ps1` 80/80 check depended on the shared bundle's manifest, which is not on
  this Mac; see `tools/verify_skills.py` and docs/progress.md for the macOS check.
