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
| Compose files | exposure, auto-restart | loopback-only port, internal networks for db and ollama, non-root, read-only root FS, `cap_drop: ALL`, `restart: "no"`; **not executed** (docs/deployment.md) |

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
