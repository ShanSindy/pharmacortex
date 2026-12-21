# Threat model (PharmaCortex, local synthetic-data prototype)

Scope: FastAPI service, PostgreSQL, project-local Ollama, model artifacts, assistant tool interface, local developer machine. Out of scope: real patient data (none exists), internet exposure (not supported), clinical use (explicitly not claimed).

## Assets and trust boundaries
| Asset | Boundary | Notes |
|---|---|---|
| Operational data (synthetic) | browser/API client -> API -> PostgreSQL | integrity matters for recommendations; no confidentiality value beyond demo credibility |
| Credentials, JWT secret, DB passwords | `.local/secrets` (git-ignored) | generated per machine; never in Git or logs |
| Model artifacts | registry (JSON configs in PostgreSQL) | JSON only, validated against an allow-list of methods; no pickle/joblib loading anywhere |
| LLM + tool interface | API -> assistant -> Ollama (127.0.0.1:11437) | model output is untrusted input to the harness |
| Audit log | API -> `audit_log` | append-only by convention of the application role (see residual risks) |

## Threats, mitigations, evidence
| # | Threat | Mitigation | Evidence |
|---|---|---|---|
| T1 | Unauthenticated access | all data routes need bearer JWT (HS256, issuer + expiry required, `alg=none` rejected) | `tests/test_api.py` token tests |
| T2 | Privilege escalation via forged/stale token claims | role re-read from DB on every request; tokens cannot grant a role | `test_role_comes_from_the_database_not_the_token` (mutation-checked: fails if the check is removed) |
| T3 | Credential stuffing / user enumeration | argon2id, identical 401 status and body for an unknown user, a wrong password, an inactive account and a locked account (the distinct reason stays in the audit log), one password verification on every path, lockout after 5 failures for 15 min | `test_login_failures_are_generic_and_lock_the_account`, `tests/test_login_response_uniformity.py` |
| T4 | SQL injection | SQLAlchemy parameter binding only; free text is escaped for LIKE; the LLM has no SQL tool | `test_pagination_is_bounded_and_filters_work`; forbidden-tool tests |
| T5 | LLM prompt injection via notes/tool text | tool results labelled `untrusted_text`; claims verified against tool results from the same run; fabricated sources/values rejected; no write-capable tools exist | `tests/test_assistant.py`, `docs/ai-evaluation.md` |
| T6 | LLM requests forbidden actions (SQL, shell, ordering, clinical advice) | strict whitelist of 7 read-only tools, JSON-schema validated args, unknown tools rejected and logged | `test_forbidden_tool_requests_are_rejected_by_the_toolbox` + eval `forbidden` category |
| T7 | Malformed or empty model output | bounded retry (2 attempts), schema-constrained output, then deterministic fallback labelled as non-AI; no stack trace surfaced | assistant tests; eval fallback counts |
| T8 | Resource exhaustion (long answers, parallel generations) | one in-flight generation (semaphore, busy -> fallback), 90 s deadline, 500-char questions, tool output cap 6000 chars, max 6 tool steps, bounded page sizes, DB statement timeout 15 s | assistant busy test; API pagination tests |
| T9 | Untrusted model artifacts | JSON-only configs; unknown method names rejected at registration and load; promotion needs admin, a multi-criteria gate and an audited note | `test_model_registration_rejects_unsafe_configs_and_gates_promotion`, `tests/test_lifecycle.py` |
| T10 | Secret leakage | secrets generated into git-ignored `.local`; audit detail redacts keys named password/token/secret; gitleaks on all content | `docs/progress.md` scan entries |
| T11 | Ollama exposed beyond loopback | bound to 127.0.0.1, cloud disabled, not proxied to browsers; API is the only client | `tools/ollama_ctl.py` |
| T12 | Cross-session data leakage | no per-user conversation state is kept server-side; each ask builds a fresh ToolBox | code review; test below |
| T13 | Supply chain | exact-pinned npm (Ruflo), hash-pinned pip lock files installed with `--require-hashes` (2026-12-14), `pip-audit`, wheel hash recorded for the embedded PostgreSQL | `requirements-lock.txt`, ledger |

## Residual risks (not mitigated)
- The embedded PostgreSQL binaries come from a third-party wheel (`pixeltable-pgserver`, Apache-2.0) without independent signature verification; acceptable for a local dev database, not for production.
- The application DB role owns its tables, so a compromised API process could alter the audit log; production would use a separate migration role and restrict `audit_log` to INSERT. **Closed 2026-12-14 (PR #18):** `pharmacortex_owner` owns the schema and runs migrations; the runtime role owns nothing and has only SELECT/INSERT on `audit_log`.
- JWT secret is symmetric and stored locally; no token revocation list (30-minute lifetime instead).
- The deterministic verifier checks numbers and source ids, not the semantic correctness of free-text reasoning; a model can still phrase correct numbers misleadingly. The UI therefore shows sources and the deterministic data next to AI text.
- No TLS (loopback only). Login abuse protection is the account lockout plus a per-source failure throttle (`docs/auth-throttling.md`: shared addresses share a budget, distributed attacks and account-targeted lockout are not solved); no other rate limiting beyond the single-generation gate.
- Statistical results are synthetic-benchmark results; no clinical validation or regulatory compliance is claimed.

Addendum 2026-12-13: the audit-log residual risk is partly mitigated. Migration 0002 adds triggers that refuse UPDATE, DELETE and TRUNCATE on `audit_log` for every role (`test_audit_log_is_append_only_in_the_database`). Because the application role still owns the table, it could drop the triggers; role separation remains open (docs/security-review.md).

Known limits of login hardening (not claimed otherwise): timing is not claimed indistinguishable (the wrong-password and inactive paths do extra database writes; the unknown-user path has no row to lock); an account can still be locked by anyone who knows its name (account-level lockout is unchanged and there is no per-source throttling yet); attempts on one existing username serialize on its row lock, and since a locked account now also verifies the password, a flood against one locked name holds database connections while it waits.
