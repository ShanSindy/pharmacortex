# PharmaCortex — AI-Powered Pharmacy Operations Intelligence

Independent portfolio project. **Synthetic data only.** No real patient, employer or clinical data; no treatment
recommendations; no autonomous medication orders or purchasing. Initialization milestone: no application code yet.

## Boundaries
- Never touch MediBridge, DataFlowFoundry or shan-sindy-portfolio, their databases, containers, volumes, venvs, secrets or evidence.
- No global installs, no global Claude/npm/git config changes, no permission bypasses, no paid APIs or billing-enabled services.
- No external federation, telemetry, cloud routing or hosted memory. Ruflo runs only from `node_modules/ruflo` (pinned, see docs/ruflo-assessment.md) via `tools/ruflo.sh`. Never `npx ...@latest`.
- Commit only when asked, with explicit paths. No push or publishing until the maintainer approves a finished milestone.

## Who does what (one layer each; no nested orchestration)
- **Claude Code (native)**: the executor. Reads/edits files, runs commands, owns the final result. Native subagents only for read-only research or isolated parallel work the maintainer has approved.
- **Superpowers skills** (`.claude/skills/`): process discipline inside one session: brainstorming/plans, TDD, systematic debugging, verification before completion, code review. They must not dispatch their own agent fleets or commit/push.
- **Ruflo** (MCP `claude-flow`, off until explicitly started): optional coordination ledger (task/agent/memory state) for development, evaluated in docs/. It never replaces Claude Code as executor. It is not exposed to application users.
- **Application runtime** (future, separate from all of the above): restricted agents with whitelisted tools only. No shell, arbitrary SQL, credentials or purchasing.
- Run the full test suite once per change, not once per agent. Discover the repo once; share findings, do not rediscover.
- Default model: Sonnet. Use a stronger model only with a recorded reason.

@docs/skill-policy.md
