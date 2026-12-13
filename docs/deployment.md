# Container deployment (Docker Compose)

## Verification status: NOT EXECUTED
`deploy/compose.yaml`, `deploy/Dockerfile` and `deploy/entrypoint.sh` were written and **statically validated only**:
`docker compose -f deploy/compose.yaml config --quiet` (and with `--profile ai`) parses and resolves without errors (Docker CLI 29.10.1, Compose v5.8.1; this command does not contact the Docker engine). **No image has been built, no container started, and nothing here has been tested end to end.** Treat the files as a reviewed starting point, not a verified deployment.

**Blocker (recorded 2026-12-13).** On the development machine, starting the Docker engine could automatically restart other projects' containers that use `restart: unless-stopped`; those projects are out of scope and must not be started or changed. Docker was therefore not started. To verify, use a machine or VM without such workloads, or have the maintainer confirm it is safe, then follow "Verification plan".

## Design
| Service | Image | Network | Exposure | Notes |
|---|---|---|---|---|
| `db` | `postgres:16-bookworm` (official) | `backend` (internal) | none | SCRAM, password from a Docker secret, read-only root filesystem, volume `pharmacortex_pgdata` |
| `api` | built from `deploy/Dockerfile` (SPA build stage + Python 3.14 slim, non-root uid 10001) | `edge`, `backend`, `ai` | `127.0.0.1:8180` only | runs `alembic upgrade head` then uvicorn; secrets from `/run/secrets` (`PHARMACORTEX_SECRETS_DIR`), never baked into the image; read-only root FS, all capabilities dropped |
| `ollama` (profile `ai`) | `ollama/ollama` | `ai` (internal) | none | cloud disabled, volume `pharmacortex_ollama`, NVIDIA GPU reservation (remove for CPU) |

All services use `restart: "no"`, project name `pharmacortex`, and project-prefixed volumes, so the stack never auto-starts with the engine and cannot collide with other local stacks. Runtime Python dependencies are the exact pins in `deploy/requirements-runtime.txt` (subset of `requirements-lock.txt`).

## Before first use
1. Pin images by digest: `docker buildx imagetools inspect postgres:16-bookworm` (likewise `node:26-bookworm-slim`, `python:3.14-slim-bookworm`, a tested `ollama/ollama` version) and replace the tags with `name@sha256:...`.
2. Secrets: create `deploy/secrets/db_app_password` and `deploy/secrets/jwt_secret` (random, at least 32 characters; see `deploy/secrets/README.md`). They are git-ignored.
3. Model (optional): the `ai` network is internal, so pull once with egress, e.g. a temporary `docker run --rm -v pharmacortex_ollama:/root/.ollama ollama/ollama pull gpt-oss:20b`, then start with the profile.

## Verification plan (to run on a safe machine)
1. `docker compose -f deploy/compose.yaml build` succeeds; image runs as uid 10001; `docker history` shows no secrets.
2. `docker compose -f deploy/compose.yaml up -d db api`; `db` healthy; `api` healthy; `curl http://127.0.0.1:8180/api/health`.
3. Seed and create users: `docker compose -f deploy/compose.yaml exec api python -m pharmacortex.cli seed`, then `create-user` (password via `PHARMACORTEX_NEW_PASSWORD`).
4. Run the Playwright suite against it: `PHARMACORTEX_E2E_URL=http://127.0.0.1:8180 PHARMACORTEX_E2E_NO_RESEED=1 npx playwright test` (the global re-seed targets the local dev database, so skip it).
5. Confirm nothing listens beyond loopback (`docker compose port api 8000`, `netstat`), the database is unreachable from the host, and `restart` stays `no`.
6. Backup: `docker compose exec db pg_dump -U pharmacortex_app -Fc pharmacortex > backup.dump`; restore into a new database and compare counts as in docs/operations.md.
7. `docker compose -f deploy/compose.yaml down` (keeps volumes) and `down -v` only when the data may be discarded.
Record results in docs/progress.md; until then this document's status line stays "NOT EXECUTED".
