# macOS portability assessment

Status: **assessed by code review only; not run on macOS** (no Mac available). Development and all verification happened on Windows 11.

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
