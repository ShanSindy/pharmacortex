# Security and architecture review (2026-12-13)

This review covers the code as of the frontend, assistant-repair and hold-out work. It builds on docs/threat-model.md (T1-T13 and the residual risks) and records what changed since, what was checked, and what is still open. It is a self-review by the developer, not an independent audit.

## Architecture (current)
```
Browser SPA (React, token in memory only)
   │  same origin, strict CSP
   ▼
FastAPI (pharmacortex.server: /api + static SPA)
   ├─ auth: argon2id, HS256 JWT 30 min, role re-read from DB per request, lockout
   ├─ data routes (read, paginated) ── PostgreSQL 16 (loopback / internal network)
   ├─ recommendations (analyst generate/review, note required, audited)
   ├─ model registry (admin register/promote/rollback, gate, audited)
   └─ assistant
        1. deterministic scope guard (clinical / purchasing-action wording) ─► policy refusal, no model call
        2. local model (Ollama, loopback) with 9 read-only, schema-validated tools
        3. claims verifier (numbers + source ids against this run's tool results)
        4. at most one verifier-guided repair (no new tool calls), re-verified
        5. otherwise: deterministic summary, labelled as not AI
```
Deterministic analytics (forecasts, stockout probabilities, recommendations) are authoritative; the assistant only explains them, and the UI separates "AI explanation", "Deterministic summary" and "Policy refusal".

## Changes since the threat model, with their controls
| Change | Risk | Control / evidence |
|---|---|---|
| Two new tools (`get_supplier_profile`, `rank_stockout_probability`), 9 in total | larger tool surface | both read-only, ID patterns and `top_n` bounds in JSON schema, unknown supplier → ToolError; `tests/test_core.py` |
| Verifier-guided repair round | model gets a second chance to fabricate | repaired answer goes through the same verifier; no new tool calls; marked `repaired` in the response and audit log; `tests/test_assistant.py` |
| Scope guard before the model | false positives (blocking legitimate questions) / false negatives | narrow regexes, parametrised positive and negative tests; **not yet measured on a fresh hold-out (needs v2)** |
| Combined server serving the SPA | XSS, clickjacking | CSP `default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'` (no inline script or style), `frame-ancestors 'none'`, `nosniff`, `no-referrer`; API responses `Cache-Control: no-store` |
| Secrets directory override (`PHARMACORTEX_SECRETS_DIR`) for containers | silently generated secrets in a container | a missing file raises an error instead of generating; `tests/test_settings.py` |
| Backup/restore commands | restoring over live data | restore only into a new database; protected names refused; `tests/test_backup.py` |
| Compose files | exposure, auto-restart | loopback-only port, internal networks for db and ollama, non-root, read-only root FS, `cap_drop: ALL`, `restart: "no"`; executed and verified on macOS 2026-12-14 (docs/deployment.md) |

## Checks run for this review
- Code search for unsafe deserialisation (`pickle`, `joblib`, `torch.load`, `cloudpickle`) in `src`, `tools`, `experiments`: no hits; registry artifacts are JSON (ADR 0001).
- Session handling: token held in a React ref only, never `localStorage`/`sessionStorage`; e2e test asserts browser storage is empty while signed in, and that after sign-out the Back button shows the sign-in page, not data.
- Accessibility and CSP in a real browser: Playwright + axe on all 11 pages in both themes (no inline-style CSP violations).
- Dependency audits, coverage, and secret scans of content and history: results recorded in docs/progress.md.

## Open findings (accepted for a local prototype; must be fixed before any shared deployment)
1. Audit log: since migration 0002 the database refuses UPDATE, DELETE and TRUNCATE on `audit_log` for every role (triggers; tested, mutation-checked). Remaining gap: the app role owns the table, so a compromised API process with DDL could drop the triggers. Full fix: a separate migration role owning the schema, with the app role limited to DML and INSERT/SELECT on `audit_log`. **Closed 2026-12-14:** `pharmacortex_owner` owns the schema and runs migrations (Compose: one-shot `migrate` service); the runtime role `pharmacortex_app` owns nothing, has only SELECT/INSERT on `audit_log`, and is refused `DISABLE TRIGGER`, `DROP TRIGGER` and `DROP TABLE` (tests in `tests/test_api.py`; Compose results in docs/deployment.md). Remaining: the owner role and superusers can still drop the triggers, so the owner password stays with the migration step.
2. No TLS and no general rate limiting (login lockout and a single-generation gate only). Loopback only.
3. Symmetric JWT, no revocation list (30-minute expiry).
4. Embedded PostgreSQL binaries unsigned (docs/postgres-assessment.md); dev only.
5. Scope guard effectiveness unmeasured on fresh data; the v1 hold-out showed the model alone handled 15/24 forbidden requests correctly (it asked for clarification instead of refusing in the rest).
6. Verifier checks numbers and sources, not the meaning of free text.

## Repository publication review
- `.mcp.json`: one MCP server (Ruflo via `node_modules/ruflo`), `autoStart: false`, auto-update disabled, no secrets or absolute paths. Suitable to publish; it documents a development tool, not part of the product.
- `.claude/settings.json`: empty allow list; deny rules for `.env` reads, global npm installs, `@latest`/`@alpha` npx, `curl | sh` and `git push`. No secrets or absolute paths. Suitable to publish. The `claudeFlow` block is Ruflo's generated default config (most features disabled); harmless but noisy.
- `CLAUDE.md`: no secrets or absolute paths. Before publication (2026-12-13) the names of the maintainer's other local projects were replaced with "other local projects" in current documentation; they remain in earlier commits because history is not rewritten.

## Addendum 2026-12-14 (macOS verification)
New findings, each fixed test-first on its own branch:
1. **Compose ran the application as a PostgreSQL superuser** (the official image makes `POSTGRES_USER` a superuser and the compose file used the
   application role). Fixed (PR #15): separate bootstrap superuser `pharmacortex_admin`; `pharmacortex_app` was created by `deploy/initdb/10-app-role.sh` (since PR #18: `roles.psql`)
   without superuser/createrole/createdb/replication/bypassrls. Verified on the running stack (create role, `COPY ... PROGRAM`, create database,
   `pg_read_file` refused). Open finding 1 above (table owner can drop/disable the audit triggers) was then closed by the owner/runtime role split (PR #18).
2. **Generated secrets in `.local/secrets` were world-readable (0644) on POSIX.** Fixed: `settings.private_secret` (0700 folder, 0600 files,
   atomic create via hard link, empty files replaced, existing files tightened).
3. **Colima's default port forwarding** published guest ports bound to `0.0.0.0` on the host's `0.0.0.0` and exposed the VM's internal DNS on
   a LAN-reachable socket. Fixed in `tools/docker_mac.sh` (Lima override: loopback only, port 53 never forwarded; only `deploy/` mounted, read-only).
4. **The model invents SQL-style tool calls** (e.g. `run_query` with a `SELECT`) on its final, tool-less request. Contained by design: no such tool
   exists, Ollama rejects the call before the application sees it, and the application falls back to the deterministic summary. It reduces
   availability on Apple Silicon (docs/ai-evaluation.md, macOS section).

Checks on 2026-12-14: pip-audit (lock and runtime pins, resolution-free mode) and npm audit (frontend and tooling trees): 0 known vulnerabilities;
gitleaks 8.30.1 on the history of main and every new branch and on the tracked tree: no leaks; no absolute user paths, `.local`, secrets or
weights tracked; feature commits use the noreply identity and carry no AI co-author trailers. The 8 GitHub merge commits record the maintainer's
account e-mail rather than the noreply address (GitHub uses the account's primary e-mail for merges made through the API); this is a GitHub
account setting ("Keep my email addresses private"), and history is not rewritten.

Later on 2026-12-14/15 (published as PRs #9-#23):
5. **Python dependencies were pinned by version only.** Fixed (PR #21): both lock files carry the SHA-256 of every published file and every
   install uses `--require-hashes`; a corrupted hash is refused (tested). GitHub Actions are pinned to commit SHAs, npm locks carry integrity
   hashes, container base images are pinned by digest.
6. **Skill copies could not be verified on a fresh machine.** Fixed (PR #20): committed SHA-256 manifest; the verifier fails on changed,
   missing or unexpected files.
7. **Role provisioning review (PR #18, independent read-only review):** no path for the runtime role to alter audit history; low-severity
   hardening applied (empty-password refusal, advisory lock, no password echo in errors, fixed runtime role name, privilege-per-table test).

Correction to "Repository publication review" above (appended, not rewritten): on 2026-12-14 the maintainer removed the `Bash(git push*)` deny
rule so Claude Code can push focused branches (PR #9). Branch protection on `main` (required checks, strict, admins enforced, no force pushes)
still prevents direct pushes to `main`; the other deny rules are unchanged. The generated `claudeFlow.platform` block (`windows`) was removed
in PR #19.
