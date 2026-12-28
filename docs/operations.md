# Operations: local start, stop, backup, restore, tests

Verified on Windows 11 (PowerShell execution policy unchanged; all tooling is Python) and on macOS 27 / Apple Silicon (2026-12-14). Commands run from the repository root.
`PY` below means `.venv/Scripts/python` (Windows) or `.venv/bin/python` (macOS/Linux; see docs/portability-macos.md).

## First-time setup
1. Python 3.14 venv: `python -m venv .venv`, then `PY -m pip install --require-hashes -r requirements-lock.txt` (exact versions and file hashes) and `PY -m pip install -e .`.
2. Frontend: `cd frontend && npm ci` (`.npmrc`: exact versions, install scripts disabled), then `npm run build`. In Windows PowerShell write `npm.cmd` where script files are not allowed, and run the commands one at a time (Windows PowerShell 5.1 does not accept `&&`).
3. Database: `PY tools/dev_db.py start` creates `.local/pg16` (PostgreSQL 16, 127.0.0.1:54329, SCRAM), the database `pharmacortex` and two roles: `pharmacortex_owner` owns the schema and runs migrations; `pharmacortex_app` is the runtime role and owns nothing (`deploy/initdb/roles.psql`, via `tools/db_roles.py`). Each start re-applies the role script, which also upgrades a database created before the split. Note: the script's `REASSIGN OWNED` also hands over any *other* database in the same cluster that the runtime role owned (a shared object), but not the tables inside it; run the role script in each such database before using it (`tools/dev_db.py` does this for `pharmacortex`, `pharmacortex_test` and restore targets). Secrets are generated into `.local/secrets` (git-ignored).
4. Schema and data: `PY -m alembic upgrade head` (connects as `pharmacortex_owner`; set `PHARMACORTEX_MIGRATION_DATABASE_URL` for another server; it refuses to run as the runtime role), then `PY -m pharmacortex.cli seed` (synthetic data, default seed 2026; runs as the runtime role). A seed replaces the data and **deletes all operational tasks and their history**.
5. Users: `PHARMACORTEX_NEW_PASSWORD=<pw> PY -m pharmacortex.cli create-user <name> viewer|analyst|admin` (or omit the variable to be prompted).
6. Optional, for operational tasks: `PY -m pharmacortex.cli grant-tasks <name> LOC-A` adds a user to that location's task team, who may read and write its tasks (`--supervisor` to manage others' tasks; `revoke-tasks` removes; administrators need no grant). See [operational-tasks.md](operational-tasks.md).
7. Optional forecasting model: `PY -m pharmacortex.cli train-model --out .local/router.json`, then register and promote it as an admin on the Models page (paste the JSON) or via `POST /api/models` and `POST /api/models/{id}/promote`. Without it the API uses the built-in fallback forecaster with uncalibrated interval bounds.
8. Optional local model (experimental, **off by default**; the application calls it only with `PHARMACORTEX_ASSISTANT_LLM=on`): Ollama portable in `.local/ollama`, model `gpt-oss:20b` (docs/capability-matrix.md).

## Start (in this order)
| Step | Command | Check |
|---|---|---|
| Database | `PY tools/dev_db.py start` | `PY tools/dev_db.py status` -> running |
| Local model (optional) | `PY tools/ollama_ctl.py start` | `... status` -> running; loopback 127.0.0.1:11437 only |
| App (API + UI) | `PY -m uvicorn pharmacortex.server:app --host 127.0.0.1 --port 8000` with `PYTHONPATH=src` | `http://127.0.0.1:8000/api/health` -> `{"status":"ok"}`; UI at `http://127.0.0.1:8000/` |
| Frontend dev server (optional) | `cd frontend && npm run dev` | Serves http://127.0.0.1:5183 (override with `PHARMACORTEX_UI_PORT`; fails if the port is taken). Vite proxies `/api` to 127.0.0.1:8000 |

Without the local model, or without `PHARMACORTEX_ASSISTANT_LLM=on`, the assistant still works: every answer is the labelled deterministic summary. The model is experimental and measured only on synthetic development cases.

## Stop (reverse order)
Stop uvicorn (Ctrl+C or end the process), then `PY tools/ollama_ctl.py stop`, then `PY tools/dev_db.py stop` (fast shutdown, consistent).

## Backup and restore (verified 2026-12-13)
- Backup: `PY tools/dev_db.py backup [db]` writes `.local/backups/<db>-<UTC timestamp>.dump` (pg_dump custom format, consistent snapshot while running).
- Restore: `PY tools/dev_db.py restore <dump> <new_db>` creates a **new** database owned by the schema owner role, provisions the roles in it and restores into it as the owner (the dump's grants restore the runtime role's privileges). Existing or protected names (`pharmacortex`, `postgres`, templates) are refused, so a restore can never overwrite live data. To switch the app to the restored copy, point `PHARMACORTEX_DATABASE_URL` at it, or stop the app and rename databases manually with psql after checking the copy.
- Evidence: `tests/test_backup.py` (dump, restore into a new database, identical row counts, refusal cases) runs in the normal suite. A drill on the dev database (2026-12-13) restored 78,840 demand rows, 18,884 lots, 6,474 purchase orders, 3 users, 148 audit rows, 1 model version and 5 recommendations with identical counts; the scratch copy was then dropped.
- Not covered: role passwords (re-create users or set passwords after restoring into a fresh server), the `.local/secrets` folder (back it up separately and protect it), point-in-time recovery (no WAL archiving in development).

## Tests and checks
| What | Command |
|---|---|
| Backend tests (real PostgreSQL, one disposable test database per checkout) | `PY -m pytest -q` (with coverage: `--cov=pharmacortex`) |
| Lint / types | `PY -m ruff check src tests tools evals experiments`, `PY -m mypy src` |
| Frontend unit tests / types / build | `cd frontend && npm test`, `npx tsc --noEmit -p .`, `npm run build` (coverage: `npm run coverage`) |
| Browser + accessibility (axe) | start the app on 127.0.0.1:8000, then `cd frontend && npx playwright test`. Global setup **re-seeds the synthetic data in the dev database** (recommendations are cleared; users, audit log and model versions are kept); set `PHARMACORTEX_E2E_NO_RESEED=1` to skip. Uses the system Microsoft Edge channel. Screenshots: `PHARMACORTEX_SHOTS=../docs/screenshots`. |
| Dependency audit | `npm audit` (frontend), `PY -m pip_audit -r requirements-lock.txt` |
| AI evaluation | development: `evals/ai_eval.py`; frozen hold-out v1 has been run and refuses to run again (evals/holdout/SPEC.md) |

### Before pushing
1. `git fetch origin main` (the check compares against the main you last fetched), commit, then `PY tools/check.py && git push ...`. It refuses to run while anything is uncommitted or untracked, because the tests would then run against files you are not pushing (`--dirty` is for checks while working). Chain the push with `&&`, never `;` or a new line; `set -e` does not protect a line inside every shell wrapper.
2. What runs: documentation runs only the tests that name it; a frontend change runs its type check, unit tests and build (and backend tests that read the changed file); everything else runs ruff, mypy and the whole backend suite, about five minutes; CI configuration and anything unrecognised run both sides.
3. Before asking for review or merge: `PY tools/check.py --full`. For a page change, also run the browser tests (table above); this check never runs them.
4. Stage files by name. A pass here does not install from the lock files or audit dependencies, and does not replace the required CI checks on the pull request.

### Test databases
The tests migrate their database from scratch every session, so two checkouts on different migration revisions must not share one. `PY tools/dev_db.py test-db-name` prints this checkout's database: `pharmacortex_test` in the primary checkout (and in CI), `pharmacortex_test_<8 hex of the path>` in a linked `git worktree`. Set `PHARMACORTEX_TEST_DB_NAME=pharmacortex_test_<a-z0-9>` to give a second session in the same checkout its own. Only names matching `pharmacortex_test[_suffix]` are accepted, for both the local database and `PHARMACORTEX_TEST_DATABASE_URL` / `..._MIGRATION_DATABASE_URL`; until the database fixture runs, the runtime URL points at an unreachable sentinel, so a test cannot reach the operational `pharmacortex` database by mistake. `PY tools/dev_db.py drop-test-db <name>` drops a test database and refuses any other name. Nothing is dropped automatically; a leftover test database is only disk space, and it is re-migrated from scratch on its next use.

## Troubleshooting
- `data_loaded: false` in `/api/health` is normal until the first data request; a 503 "no data loaded" means the seed step was not run.
- Assistant always shows "Deterministic summary": the local model is stopped or failed; check `PY tools/ollama_ctl.py status`.
- Port 54329/8000/11437 already in use: another instance of this project is running; these ports are project-specific and not shared with other local projects.

## Continuous integration (GitHub Actions)
`.github/workflows/ci.yml` runs on every pull request and on pushes to `main`: ruff, mypy, pytest against a disposable `postgres:16-bookworm` service container (`PHARMACORTEX_TEST_DATABASE_URL`), pip-audit, then the frontend type check, unit tests, build and `npm audit --audit-level=high`. Two further backend jobs run the whole suite, including backup/restore, against the project-local PostgreSQL from `tools/dev_db.py` on macOS and on Windows (`windows-latest`, no service container). A third job runs the Playwright + axe suite against the combined server on a seeded service-container database, with demo users whose random passwords exist only for that job (`PHARMACORTEX_E2E_CHANNEL=chromium` selects Playwright's Chromium; locally the system Edge is used). Not in CI: the backup/restore tests (they drive the project-local PostgreSQL binaries and are skipped there) and anything needing the local model (the assistant e2e test accepts the labelled deterministic summary).

## macOS (Apple Silicon) setup, verified 2026-12-14
Everything project-local under the git-ignored `.local/`; no Homebrew or system-wide installs needed (docs/portability-macos.md lists sources and checksums).
- Python: uv standalone with `UV_PYTHON_INSTALL_DIR=.local/python UV_CACHE_DIR=.local/uv-cache`; `uv python install 3.14`, `uv venv --python 3.14 .venv`,
  `uv pip install --python .venv/bin/python --require-hashes -r requirements-lock.txt` and `--no-deps -e .` (or plain `pip install --require-hashes`). uv also places a `python3.14` launcher in `~/.local/bin`;
  the venv does not use it and it can be deleted.
- Node 26: official darwin-arm64 tarball in `.local/tools/node`; put `.local/tools/node/bin` first on `PATH` for `npm ci` and the frontend commands.
- Local model: Ollama 0.40.22 `ollama-darwin.tgz` extracted to `.local/ollama`; `PY tools/ollama_ctl.py start|stop|status` (Metal; `stop` ends the
  server and its model runner after checking they run `.local/ollama/ollama`). Pull with `OLLAMA_HOST=127.0.0.1:11437 .local/ollama/ollama pull gpt-oss:20b`.
  Outside the project, `ollama serve` creates an identity key pair in `~/.ollama/` (`id_ed25519`, 0600) regardless of `OLLAMA_MODELS`; it is used
  only for ollama.com registry features, which this project does not use, and can be deleted (it is recreated on the next start). Colima keeps
  about 20 KB of configuration and socket links in `~/.colima` even with `COLIMA_HOME` set.
- Browser tests: `PLAYWRIGHT_BROWSERS_PATH=.local/ms-playwright npx playwright install chromium`, then run as above (Chromium is the default off Windows).
- Containers: `tools/docker_mac.sh` (docs/deployment.md, "macOS usage").
- Measured here: backend suite incl. backup/restore, frontend unit tests, Playwright + axe 12/12, Compose stack, assistant on Metal (docs/ai-evaluation.md).
