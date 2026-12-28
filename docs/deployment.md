# Container deployment (Docker Compose)

## Verification status: VERIFIED on macOS/arm64 (2026-12-14), `db` + `api`; the `ai` profile container is not verified
See "Verification results (macOS, 2026-12-14)" below. The paragraphs up to "Verification plan" are the original Windows-era record, kept as written.

### Original status (2026-12-13): NOT EXECUTED
`deploy/compose.yaml`, `deploy/Dockerfile` and `deploy/entrypoint.sh` were written and **statically validated only**:
`docker compose -f deploy/compose.yaml config --quiet` (and with `--profile ai`) parses and resolves without errors (Docker CLI 29.10.1, Compose v5.8.1; this command does not contact the Docker engine). **No image has been built, no container started, and nothing here has been tested end to end.** Treat the files as a reviewed starting point, not a verified deployment.

**Blocker (recorded 2026-12-13).** On the development machine, starting the Docker engine could automatically restart other projects' containers that use `restart: unless-stopped`; those projects are out of scope and must not be started or changed. Docker was therefore not started. To verify, use a machine or VM without such workloads, or have the maintainer confirm it is safe, then follow "Verification plan".

## Design
| Service | Image | Network | Exposure | Notes |
|---|---|---|---|---|
| `db` | `postgres:16-bookworm` (official) | `backend` (internal) | none | SCRAM, password from a Docker secret, read-only root filesystem, volume `pharmacortex_pgdata` |
| `migrate` | same image as `api` | `backend` (internal) | none | one-shot `alembic upgrade head` as the schema owner `pharmacortex_owner` (only secret: `db_owner_password`), then exits; `api` starts only after it succeeds |
| `api` | built from `deploy/Dockerfile` (SPA build stage + Python 3.14 slim, non-root uid 10001) | `edge`, `backend`, `ai` | `127.0.0.1:8180` only | uvicorn as the runtime role `pharmacortex_app` (owns nothing; secrets `db_app_password`, `jwt_secret` from `/run/secrets`, never baked into the image); read-only root FS, all capabilities dropped. Until 2026-12-14 the entrypoint ran the migrations itself |
| `ollama` (profile `ai`) | `ollama/ollama` | `ai` (internal) | none | cloud disabled, volume `pharmacortex_ollama`, NVIDIA GPU reservation (remove for CPU) |

All services use `restart: "no"`, project name `pharmacortex`, and project-prefixed volumes, so the stack never auto-starts with the engine and cannot collide with other local stacks. Runtime Python dependencies are the exact pins in `deploy/requirements-runtime.txt` (subset of `requirements-lock.txt`).

## Before first use
1. Pin images by digest: `docker buildx imagetools inspect postgres:16-bookworm` (likewise `node:26-bookworm-slim`, `python:3.14-slim-bookworm`, a tested `ollama/ollama` version) and replace the tags with `name@sha256:...`.
2. Secrets: create `deploy/secrets/db_admin_password`, `db_owner_password`, `db_app_password` and `jwt_secret` (random, at least 32 characters; see `deploy/secrets/README.md`, which also covers upgrading an existing volume). They are git-ignored.
3. Model (optional): the `ai` network is internal, so pull once with egress, e.g. a temporary `docker run --rm -v pharmacortex_ollama:/root/.ollama ollama/ollama pull gpt-oss:20b`, then start with the profile.

## Verification plan (to run on a safe machine)
1. `docker compose -f deploy/compose.yaml build` succeeds; image runs as uid 10001; `docker history` shows no secrets.
2. `docker compose -f deploy/compose.yaml up -d db api`; `db` healthy; `api` healthy; `curl http://127.0.0.1:8180/api/health`.
3. Seed and create users: `docker compose -f deploy/compose.yaml exec api python -m pharmacortex.cli seed`, then `create-user` (password via `PHARMACORTEX_NEW_PASSWORD`).
4. Run the Playwright suite against it: `PHARMACORTEX_E2E_URL=http://127.0.0.1:8180 PHARMACORTEX_E2E_NO_RESEED=1 npx playwright test` (the global re-seed targets the local dev database, so skip it).
5. Confirm nothing listens beyond loopback (`docker compose port api 8000`, `netstat`), the database is unreachable from the host, and `restart` stays `no`.
6. Backup: `docker compose exec db pg_dump -U pharmacortex_admin -Fc pharmacortex > backup.dump`; restore into a new database and compare counts as in docs/operations.md. (Originally written with `-U pharmacortex_app`, before the role split.)
7. `docker compose -f deploy/compose.yaml down` (keeps volumes) and `down -v` only when the data may be discarded.
Record results in docs/progress.md.

## Migration 0008 (discrepancy resolutions): upgrade and rollback
Back up first. 0008 only adds a table, so upgrading changes no existing row, and a failed upgrade leaves the database at 0007. Migrate before starting the new
application: it cannot open a discrepancy task without the table. Rolling back:
- **Application only, keeping schema 0008:** the previous application works against it and the resolutions stay, but its `alembic upgrade head` **fails**, because
  that release does not know revision 0008. Both documented start-ups run it first (Compose's `migrate` service and `tools/demo.py`), so start the previous `api`
  without the migration step (Compose: `up -d --no-deps api` with `db` already healthy; not drilled). That release does not know resolutions: an owner or creator
  who is not a supervisor can again reopen a resolved task.
- **`alembic downgrade 0007`:** run it with the **new** release, after stopping the application (the old release lacks the file). It drops the table **and every
  resolution**; tasks, history and audit entries remain.
- **Restoring a backup** taken before the upgrade returns schema 0007 and also discards everything recorded since it was taken.

None of these is a lossless rollback: each keeps an application that cannot run its usual start-up, or discards recorded data. Prefer to fix and roll forward on
0008, and keep a backup taken before any upgrade.

Drilled on throwaway local databases on 2026-12-27 (forced failure part way, `pg_dump -Fc` and restore with `--no-owner --role=pharmacortex_owner`, restore of a 0007
backup then upgrade, downgrade and upgrade): data and the append-only privileges were as expected each time. Not drilled on a container deployment.

## Verification results (macOS, 2026-12-14)
Host: MacBook Pro, Apple M6, 32 GB, macOS 27.2.1. Engine: Colima 0.10.3 (Lima 2.3.1, Apple Virtualization.framework, 4 CPU / 6 GB / 40 GB VM)
running Docker Engine 29.5.2 (arm64); Docker CLI 29.10.2 and Compose 5.8.1, all project-local under `.local/` (`tools/docker_mac.sh`).
This Mac had no other Docker workloads, so the Windows-era blocker (engine start could restart other projects' containers) did not apply.

| Check | Result |
|---|---|
| Build | `pharmacortex/app:local` builds for arm64 (176 MB); runs as uid 10001 `app`; `docker history` contains no secret values; root filesystem read-only (writes to `/app`, `/usr` refused), all capabilities dropped, `no-new-privileges` |
| Base images | pinned to the multi-arch index digests that were tested (compose `db`, Dockerfile `web`/`app` stages); rebuilding with the pins gives the identical image ID |
| Startup | `db` healthy, then `api` healthy; entrypoint ran `alembic upgrade head` (head `0002`, append-only audit) |
| Synthetic data | `cli seed` in the container: 78,840 demand rows, 18,884 lots, 6,474 purchase orders (identical to the native runs on Windows and macOS) |
| Database roles | **Found and fixed:** the api connected as a superuser because the image makes `POSTGRES_USER` a superuser. Now `pharmacortex_admin` is the bootstrap superuser (own secret, read only by `db`) and `deploy/initdb/10-app-role.sh` creates `pharmacortex_app` without superuser/createrole/createdb/replication/bypassrls. Verified: create role, `COPY ... TO PROGRAM`, create database and `pg_read_file` are refused for the app role |
| Append-only audit | UPDATE, DELETE and TRUNCATE on `audit_log` refused by the database for the app role; survives backup/restore. Residual: as table owner the app role can still `ALTER TABLE ... DISABLE TRIGGER` (shown inside a rolled-back transaction); closing that needs a separate migration role |
| Authentication and roles | no token / tampered token 401; viewer and analyst 403 on audit, analyst 403 on model registration, viewer 403 on generating recommendations; admin 200 |
| Frontend + backend | Playwright + axe suite against `http://127.0.0.1:8180`: 12/12 passed (axe 0 violations on 11 pages in both themes), before and after the role fix |
| Model registry | `cli train-model` in the container (test WAPE 0.138, interval coverage 0.795), registered via the API, all 4 gate checks passed, promoted; forecasts cite the active version; a second version promoted, then rollback restored v1; non-schema configuration rejected (422); every step audited |
| AI off by default | the application calls the model only with `PHARMACORTEX_ASSISTANT_LLM=on`; a deployment that runs a model service must set it (the Compose file passes it through from the shell; statically edited, not run) |
| AI unavailable | with no model reachable, the assistant returned the labelled deterministic summary (e2e test 8) |
| Local AI | `deploy/compose.macos.yaml` points the api at the native Metal Ollama via `host.docker.internal:11437`; the container reached Ollama 0.40.22 while Ollama stayed bound to host 127.0.0.1. Model results: docs/ai-evaluation.md |
| Backup and restore | `pg_dump -Fc` from the running stack (872 KB); restored into a new database created by the admin role and owned by the app role; row counts identical in all 14 tables and MD5 of ordered rows identical for `demand_daily`, `lots` and `audit_log`; scratch database dropped |
| Restart and persistence | identical data fingerprint after `compose restart`, after `down` + `up` (volume kept) and after a full VM stop/start; after the VM restart both containers stayed `Exited` until started explicitly (`restart: "no"`) |
| Exposure | only `127.0.0.1:8180` on the host; database port not reachable from the host; `backend` and `ai` networks internal (database container has no egress: connect to an internet address fails "Network is unreachable"); `edge` has egress for the api |
| VM port forwarding | **Found and fixed:** Colima's defaults forward guest ports bound to `0.0.0.0` to the host's `0.0.0.0`, and the VM's internal dnsmasq (`[::1]:53`) appeared on a wildcard host socket reachable from the LAN. `tools/docker_mac.sh` writes a Lima override that ignores guest port 53 and forwards everything else to host 127.0.0.1 only; verified with a container published on `0.0.0.0` (reachable on host loopback, not on the LAN address) |

Not verified: the `ollama` container (`--profile ai`, NVIDIA reservation; not useful on a Mac), image signing/SBOM, TLS (loopback only by design),
Windows or Linux hosts (CI builds nothing with Docker). Operational note: on a slow network the VM's boot-time package index update can exceed
Lima's 10-minute start timeout; the VM finishes booting afterwards (`tools/docker_mac.sh status`).

### macOS usage
```
tools/docker_mac.sh start                       # project-local VM; first start downloads the VM image
eval "$(tools/docker_mac.sh env)"
docker compose -f deploy/compose.yaml -f deploy/compose.macos.yaml build
docker compose -f deploy/compose.yaml -f deploy/compose.macos.yaml up -d db api
```
Secrets: `deploy/secrets/{db_admin_password,db_owner_password,db_app_password,jwt_secret}` (0600). Restore into a new database: as
`pharmacortex_admin`, `create database <new> owner pharmacortex_owner`, then `pg_restore --no-owner --role=pharmacortex_owner` (the dump's
grants give `pharmacortex_app` its data privileges back). Until 2026-12-14 the restored database was owned by `pharmacortex_app`.

## Owner and runtime roles (macOS, 2026-12-14)
The audit residual above (the app role owned `audit_log`, so it could disable its triggers) is closed by splitting the database roles.
`deploy/initdb/roles.psql` (run by `10-roles.sh` on an empty volume, and by `tools/db_roles.py` for the dev database and CI) creates
`pharmacortex_owner`, which owns the database and every schema object and is used only by the `migrate` service, and `pharmacortex_app`, the
runtime role, which owns nothing. Migration `0003` grants the runtime role SELECT/INSERT/UPDATE/DELETE on operational tables, only SELECT and
INSERT on `audit_log`, only SELECT on `alembic_version`, and default privileges for later tables. `migrations/env.py` refuses to run as the
runtime role. The append-only triggers from `0002` stay as a second layer that also binds the owner.

| Check (same Colima VM and engine as above) | Result |
|---|---|
| Upgrade of the existing volume | before: database owned by `pharmacortex_app`, head `0002`, 17 audit rows. `exec db sh /docker-entrypoint-initdb.d/10-roles.sh` created `pharmacortex_owner` and reassigned every object; `up migrate` exited 0 at head `0003`; the api came up healthy with the data intact (78,840 demand rows) |
| Runtime role, inside the stack | refused: UPDATE, DELETE and TRUNCATE on `audit_log` (permission denied); `ALTER TABLE audit_log DISABLE TRIGGER ALL`, `DROP TRIGGER`, `DROP TABLE audit_log` (must be owner); `CREATE TABLE` (no CREATE on schema `public`); writing `alembic_version`. Login, overview and audit reads work |
| Owner role | `DELETE FROM audit_log` refused by the append-only trigger |
| Fresh volume | `down -v`, then `up -d db api`: the init script created both roles, `migrate` ran before `api` (exit 0), api healthy; `roles.psql` is not executed directly by the image (only via the script) |
| Backup and restore | dump of the upgraded database (878 KB) restored into a new database owned by `pharmacortex_owner`: counts identical (demand 78,840, lots 18,884, purchase orders 6,474, users 3, audit 18, model versions 0); tables owned by the owner; runtime grants restored (INSERT but not UPDATE on `audit_log`); both triggers present; scratch database dropped |
| Frontend + backend | after `cli seed` and three demo users with random passwords, the Playwright + axe suite against `http://127.0.0.1:8180`: 12/12 passed |

Residual: the owner role can still drop the triggers (it owns the table), so its password must stay with the migration step only; a
superuser can do anything. Neither is reachable from the api container, which holds only the runtime password.
