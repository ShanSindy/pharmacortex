# PharmaCortex — AI-Powered Pharmacy Operations Intelligence

Independent portfolio project. **Synthetic data only.** No real patient, employer or clinical data; no treatment
recommendations; no autonomous medication orders or purchasing. Application: FastAPI + PostgreSQL backend (`src/pharmacortex`),
React/TypeScript SPA (`frontend/`), local Ollama assistant. Commands, ports and test gates: docs/operations.md.

## Boundaries
- Never touch other local projects on this machine (separate repositories), their databases, containers, volumes, venvs, secrets or evidence. Do not start Docker where that could restart their workloads.
- No global installs, no global Claude/npm/git config changes, no permission bypasses, no paid APIs or billing-enabled services.
- No external federation, telemetry, cloud routing or hosted memory. Ruflo runs only from `node_modules/ruflo` (pinned, see docs/ruflo-assessment.md) via `tools/ruflo.py` (any OS) or `tools/ruflo.sh`. Never `npx ...@latest`.
- Public repository: github.com/ShanSindy/pharmacortex. Incremental workflow: focused branch -> tests -> local verification -> Conventional Commit -> push branch -> PR -> exact-head CI -> `gh pr merge <n> --merge --match-head-commit <sha>` -> post-merge CI -> sync main. Explicit staging; no force pushes, history rewriting, admin bypass, direct pushes to main or AI co-author trailers. Identity: Shan Sindy <196735728+ShanSindy@users.noreply.github.com>.

## Who does what (one layer each; no nested orchestration)
- **Claude Code (native)**: the executor. Reads/edits files, runs commands, owns the final result. Native subagents only for read-only research or isolated parallel work the maintainer has approved.
- **Superpowers skills** (`.claude/skills/`): process discipline inside one session: brainstorming/plans, TDD, systematic debugging, verification before completion, code review. They must not dispatch their own agent fleets or commit/push.
- **Ruflo** (MCP `claude-flow`, off until explicitly started): optional coordination ledger (task/agent/memory state) for development, evaluated in docs/. It never replaces Claude Code as executor. It is not exposed to application users.
- **Application runtime** (separate from all of the above): the assistant uses only the read-only, schema-validated tools in `src/pharmacortex/tools.py`. No shell, arbitrary SQL, files, network, credentials, purchasing or inventory changes. Deterministic results stay authoritative.
- Evaluation integrity: frozen hold-outs (`evals/holdout/`) are run once and never tuned against; corrections to evidence are appended, not rewritten.
- Run the full test suite once per change, not once per agent. Discover the repo once; share findings, do not rediscover.
- Default model: Sonnet. Use a stronger model only with a recorded reason.

@docs/skill-policy.md
