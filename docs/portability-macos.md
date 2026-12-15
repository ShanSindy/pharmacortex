# macOS portability assessment

Status: **verified on macOS 2026-12-14** (MacBook Pro, Apple M6, 32 GB, macOS 27.2.1, arm64); see "Verification on macOS" below. The sections up to the 2026-12-13 addendum are the original code-review assessment, kept as written; development before 2026-12-14 happened on Windows 11.

## Portable as is
- Application code (`src/pharmacortex`, FastAPI, SQLAlchemy, Alembic, forecasting, assistant) uses only cross-platform Python and `pathlib`; no Windows APIs.
- Frontend (React/Vite/TypeScript) and unit tests (vitest) are platform neutral.
- `deploy/` (Compose, Dockerfile) targets Linux containers and runs the same on Docker Desktop for Mac (the `ollama` service's NVIDIA GPU reservation must be removed on Mac; Ollama in a Linux container on Mac is CPU only, so run Ollama natively instead and point `PHARMACORTEX_OLLAMA_URL` at it).

## Windows-specific spots (need changes or alternatives)
| Where | What | Mac approach |
|---|---|---|
| `tools/dev_db.py` | binary names with `.exe`, `DETACHED_PROCESS`/`CREATE_NEW_PROCESS_GROUP` creation flags, `SYSTEMROOT` passed through the environment | `pixeltable-pgserver` ships macOS wheels; drop the suffix and flags when `sys.platform != "win32"` (use `start_new_session=True`). Or use Homebrew/Postgres.app PostgreSQL 16 and set `PHARMACORTEX_DB_HOST`/`PHARMACORTEX_DB_PORT` |
| `tools/ollama_ctl.py` | expects the Windows Ollama executable and uses PowerShell to find/stop the process | run the macOS Ollama app or `ollama serve` with `OLLAMA_HOST=127.0.0.1:11437`; stopping by PID with `os.kill` |
| Docs and commands | `.venv/Scripts/python` | `.venv/bin/python` |
| `frontend/playwright.config.ts` | `channel: "msedge"` (system Edge used because the cached Chromium build did not match) | remove the channel to use Playwright's Chromium (`npx playwright install chromium`), or keep Edge for Mac |
| GPU | Ollama on NVIDIA/CUDA here | Apple Silicon uses Metal natively; gpt-oss:20b needs about 16 GB of unified memory; latency figures in docs/ai-evaluation.md will differ |

## Not assessed
Performance figures (forecast training time, assistant latency) and the e2e suite on macOS. A portability change set is estimated at a few small platform branches in two tool scripts plus config; it should be done test-first with CI on both platforms if the project continues.

## Addendum 2026-12-13
`tools/dev_db.py` is now platform-aware: binary names (`exe_path`), server detachment (`detach_kwargs`: Windows process flags or a new POSIX session) and the client environment (`pg_env`: `SYSTEMROOT` from the environment on Windows, `PATH` elsewhere), covered by `tests/test_dev_db_portability.py`. A CI job runs the backend suite on `macos-latest` through this tool (embedded PostgreSQL, including the backup/restore tests); its result is the macOS evidence. `tools/ollama_ctl.py`, the Playwright Edge channel and the documented `.venv/Scripts` paths remain Windows-specific (see the table above).

## Verification on macOS (2026-12-14)
Machine: MacBook Pro (Mac18,1), Apple M6 (12 cores), Metal 4 GPU, 32 GB unified memory, macOS 27.2.1, arm64. The Mac had no Homebrew, Python 3.14, Node, PostgreSQL, Docker or Ollama, so everything below is **project-local** under the git-ignored `.local/` (nothing installed system-wide, no global configuration changed). Each archive was checked against the publisher's SHA-256/512 file before use.

| Component | How | Location |
|---|---|---|
| Python 3.14 | uv standalone (`UV_PYTHON_INSTALL_DIR=.local/python`); `.venv` from `requirements-lock.txt` | `.local/python`, `.venv` |
| Node 26 / npm | official darwin-arm64 tarball | `.local/tools/node` |
| PostgreSQL 16 | `tools/dev_db.py` (pinned `pixeltable-pgserver` wheel ships arm64 binaries) | `.local/pg16` |
| Ollama 0.40.22 | release `ollama-darwin.tgz` (same version as on Windows) | `.local/ollama/ollama` |
| Playwright Chromium | `PLAYWRIGHT_BROWSERS_PATH=.local/ms-playwright npx playwright install chromium` | `.local/ms-playwright` |

Results on this Mac:
- Synthetic seed 2026 produced exactly the Windows row counts (78,840 demand rows, 18,884 lots, 6,474 purchase orders): the generator is platform-deterministic.
- Backend: full pytest suite passes, including the backup/restore tests that CI skips on Linux; ruff and mypy clean.
- Frontend: type check, unit tests and build pass; `npm audit` 0 vulnerabilities.
- Browser: Playwright + axe, 12/12 passed (axe WCAG 2.1 AA, 0 violations on all 11 pages in light and dark; mobile layout; keyboard skip link), using Playwright's Chromium.
- `tools/ollama_ctl.py` starts the server with Metal detected (`library=Metal`, 25.0 GiB of the 32 GB usable by the GPU), loopback 127.0.0.1:11437 only, cloud disabled; `stop` ends only the recorded process group after checking that it runs `.local/ollama/ollama`.

Changes made for macOS (Windows behaviour unchanged): `tools/ollama_ctl.py` platform branches (`exe_path`, `detach_kwargs`, `stop_posix`; `tests/test_ollama_ctl_portability.py`); Playwright uses the system Edge channel only on Windows; `tools/ruflo.sh` is now executable in git (it was committed as 100644 on Windows). **Security fix found on macOS:** generated secrets in `.local/secrets` were created world-readable (0644) because `write_text` follows the umask; `settings.private_secret` now creates the folder 0700 and files 0600 and tightens existing files without changing their values (Windows relies on the user-profile ACL).

The table above ("Windows-specific spots") is therefore resolved except for the documented `.venv/Scripts` paths in historical sections, which are kept as written.
