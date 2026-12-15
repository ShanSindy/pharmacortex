# Tool and extension capability matrix (read-only inventory, 2026-12-12)

Legend: **Installed** (present on this machine) / **Accessible** (Claude Code can call it from this session) / **Configured** (set up for PharmaCortex) / **Used** (actually used in the work so far).

| Tool / extension | Version | Purpose | I / A / C / U | PharmaCortex relevance | Permissions & security | Use when | Overlap |
|---|---|---|---|---|---|---|---|
| VS Code extension `anthropic.claude-code` | 2.1.345 | Claude Code in the editor (the only VS Code extension installed) | I yes / A yes (this session) / C n.a. / U yes | host of every session | runs with the session's permission mode | always | none |
| Claude Code IDE MCP (`mcp__claude-vscode__*`: getDiagnostics, getOpenEditors, getTerminalCommands) | built in | editor diagnostics and open files | I yes / A yes (deferred tool) / C n.a. / U see ledger | Python diagnostics once files are open in the editor | read-only | to read editor-side diagnostics | ruff/mypy (CLI is the source of truth) |
| Claude Code native agents (Agent tool: general-purpose, Explore, Plan, claude-code-guide, web-fetch) | built in | delegation, read-only research, review | I/A yes / C via `docs/skill-policy.md` / U once (PoC) | narrow research or one independent review | inherit session permissions; subagent output is untrusted text | independent review or read-only search | Ruflo agents, Superpowers dispatch skills |
| Built-in skills (`code-review`, `simplify`, `security-review`, `run`, `init`, `loop`, `schedule`) | built in | review, cleanup, launch | I/A yes / C n.a. / U no | `code-review`/`security-review` before the first publication | act on the git diff; no commits needed for review | before publishing a milestone | Superpowers review skills |
| Plugin `claude-code-setup@claude-plugins-official` | 1.0.1 (scope: local) | recommends Claude Code automations | I yes / A yes (skill `claude-automation-recommender`) / C no / U no | low | none beyond reading the repo | only if automation setup is wanted | none |
| Superpowers skills (10) | bundle v7.0.2 | planning, TDD, debugging, review, verification | I yes (project copies in `.claude/skills/`) / A **only when a session starts in `pharmacortex`** (this session started in another repo, so they are not listed here) / C yes (`docs/skill-policy.md`, `tools/verify_skills.py`: PASS 80/80) / U practices applied; skill tool not invoked | all engineering | MIT; no network | per policy | `code-review` built-in |
| UI/UX Pro Max skill | 2.15.0 | UI design intelligence | same as above | dashboard milestone only | search script runs Python locally; use `--domain` | when the dashboard UI starts | none |
| Ruflo CLI | 3.87.0 pinned | coordination ledger; `agent_execute` for local LLM calls | I yes (project-local) / A via `tools/ruflo.sh` only (MCP server disabled on purpose: ~79k schema tokens) / C hardened / U yes (PoC, variant C) | evaluated, see runtime results | no telemetry/federation; huggingface download in `memory`; no sandbox between agents | explicit experiments | native agents |
| Ollama (portable) | 0.40.22 | local model server | I yes (`.local/ollama`) / A via loopback HTTP :11437 / C `tools/ollama-start.ps1` / U yes | application runtime | 127.0.0.1 only, cloud disabled, models under `.local` | local inference | none |
| Model `gpt-oss:20b` | MXFP4, 13 GB | local LLM | see runtime report | runtime candidate | Apache-2.0 | variants B, C | other open models (not downloaded) |
| Python | 3.14.10 (+ project `.venv`: numpy 2.5.5, pandas 3.1.2, scikit-learn 1.10.0, scipy 1.18.1, statsmodels 0.15.0, pydantic 2.14.4, jsonschema 4.26.0) | ML core | I/A/C/U yes | core | PyPI packages, exact versions in `requirements-lock.txt` | always | none |
| pytest 9.2.0, hypothesis 6.173.2 | project `.venv` | tests | I/A/C/U pytest yes; hypothesis installed, not yet used | core | none | every change | none |
| ruff 0.17.7, mypy 2.4.1 | project `.venv` | lint, types | I/A/C/U yes | core | none | every change | VS Code diagnostics |
| pip-audit | project `.venv` | dependency advisories (queries PyPI advisory data) | I/A/U yes | supply-chain check | outbound HTTPS to PyPI | before publication | `npm audit` for JS |
| Node 26.13.1 / npm 11.20.0 | global | Ruflo tooling only | I/A yes / U yes | tooling | `.npmrc` ignore-scripts | Ruflo only | none |
| Git 2.56 / GitHub CLI 2.105 (logged in as the maintainer) | global | version control; releases metadata | I/A yes / U yes (read-only API calls) | publication later | token in keyring; no push planned | publication step | none |
| gitleaks | winget install | secret scanning | I/A yes / U yes (see ledger) | before publication | local | every milestone | none |
| Docker Desktop 29.10.1 | global | containers | I yes / A CLI yes but **daemon not started** (protected workloads) / C no / U no | possible later packaging | starting it could restart other projects' containers | not now | none |
| nvidia-smi / CUDA driver 610.88 | global | GPU monitoring | I/A/U yes | model sizing | read-only | model benchmarks | none |
| Not installed | n.a. | other VS Code extensions (Python, Pylance, Jupyter, SQL tools), language servers, SQL clients (psql, sqlite3 CLI), semgrep, bandit, trivy, eslint/prettier global | I no | n.a. | n.a. | would add value only if installed with consent | n.a. |

Findings: the machine has far fewer extensions than a typical setup (one VS Code extension, one local plugin, no user MCP servers, no global ML packages). Capability that does not exist was not simulated.

Addendum 2026-12-13: the Ollama control column's `tools/ollama-start.ps1` is superseded by `tools/ollama_ctl.py start|stop|status` (Python; the .ps1 scripts were removed because the execution policy blocks them).

## Addendum 2026-12-14: macOS (MacBook Pro, Apple M6, 32 GB, macOS 27.2.1)
| Tool | Version | I / A / C / U |
|---|---|---|
| VS Code + `anthropic.claude-code` | 1.149.0 / 2.1.339 (only extension) | I/A/C/U yes |
| Claude Code skills: Superpowers (10, tag v7.0.2) + UI/UX Pro Max (tag 2.15.0) | restored from upstream tags into `.claude/skills` (git-ignored), byte-identical to the tag archives; committed manifest `docs/skills-manifest.sha256` (105 files), `tools/verify_skills.py` PASS (docs/skills-provenance.md, PR #20). The Windows bundle's 80-file MANIFEST is not on this Mac, so the two sets cannot be compared file by file | I/C yes; A from the next session started in this folder; U: practices applied, `ui-ux-pro-max` search script used (`--domain ux`) |
| Native agents | built in | U twice, one at a time: two read-only independent reviews by Sonnet subagents (the first macOS branches: portability, secrets, Compose roles, Colima; then the audit-role split, PR #18); every finding verified before acting |
| Ruflo | 3.87.0 (`npm ci --ignore-scripts`) | I/C yes; `tools/ruflo.sh --version` and the cross-platform `tools/ruflo.py --version` work on macOS (PR #19); MCP server not started (it fails to connect without `node` on PATH, which keeps it off); U no |
| Python 3.14.11 (uv 0.13.15), Node 26.15.0 / npm 11.21.3 | project-local | I/A/C/U yes |
| PostgreSQL 16 (pgserver wheel), Ollama 0.40.22 + gpt-oss:20b, Playwright Chromium | project-local | I/A/C/U yes |
| Colima 0.10.3 / Lima 2.3.1 / Docker CLI 29.10.2 / Compose 5.8.1 (engine 29.5.2 in the VM) | project-local (`tools/docker_mac.sh`) | I/A/C/U yes |
| gitleaks 8.30.1, GitHub CLI 2.107.0 | project-local | gitleaks U yes; gh U yes (authenticated by the maintainer on 2026-12-14 with `gh auth setup-git`; used for PRs #9-#23, CI checks and pinned-SHA merges) |
| Not available | Homebrew, global Python/Node, Docker Desktop, NVIDIA tools | n/a |
