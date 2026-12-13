# PostgreSQL distribution: assessment of pixeltable-pgserver (development only)

## What is used now
Development and tests use PostgreSQL **16.15** binaries shipped inside the Python wheel `pixeltable-pgserver==0.7.2` (pinned in `requirements-lock.txt`), started by `tools/dev_db.py` with its own data directory (`.local/pg16`), port 54329 on 127.0.0.1 only, SCRAM-SHA-256 authentication, a non-superuser application role and git-ignored generated secrets.

## Findings (2026-12-13)
| Area | Finding |
|---|---|
| Provenance | Published on PyPI by Pixeltable, Inc. (metadata: author Pixeltable, homepage pixeltable.com); a packaging of upstream PostgreSQL binaries for embedding. Not an official PostgreSQL Global Development Group distribution. Wheel SHA-256 `87a509a17d88f4de6dd01163e925a8feaf1fff60b5bae717615398a542736478` was recorded at install time. |
| Integrity | Windows executables are **not Authenticode-signed** (`Get-AuthenticodeSignature`: NotSigned for `postgres.exe`, `pg_dump.exe`). All 3,384 hashed files in the installed wheel match its `RECORD` (no change after install). This shows the files are what the wheel contained; it does not establish that the wheel's binaries match an upstream build. |
| Licensing | Wheel: Apache-2.0 (LICENSE in dist-info). Bundled PostgreSQL is under the PostgreSQL License, which requires the copyright notice to accompany copies; **no PostgreSQL license/copyright file was found in the bundled `pginstall` tree**. The project does not redistribute these binaries, so this is noted, not blocking. |
| Security | Loopback-only listener, SCRAM auth, no trust auth, non-superuser app role, separate port and data directory from every other local project. Patch level depends on the wheel maintainer re-packaging upstream releases; there is no automatic security update path. The wheel also contains PostgreSQL 18 binaries (`pginstall18`), unused. |
| Footprint | ~44 MB (PG16) + ~50 MB (PG18) inside the venv; nothing installed system-wide; no Windows service. |

## Decision
Acceptable as a **temporary development dependency** for a synthetic-data prototype on a single machine: isolated, loopback-only, reproducible, and verifiable against its own manifest. **Not acceptable for any shared or production deployment.** The deployment path uses the **official PostgreSQL image** (`postgres:16-bookworm`, Docker Official Image, pinned by digest before first use) in `deploy/compose.yaml`; a native install would use the PostgreSQL project's own installers or the OS distribution's signed packages.

## Replacing it locally (when Docker or a native install is available)
1. `PY tools/dev_db.py backup` (current data).
2. Start the official server (Compose `db` service or a native PostgreSQL 16 with SCRAM, listening on 127.0.0.1).
3. Restore with `pg_restore --no-owner --role=pharmacortex_app` into an empty `pharmacortex` database owned by the app role.
4. Point the app at it with `PHARMACORTEX_DATABASE_URL` (or `PHARMACORTEX_DB_HOST/PORT` + secrets directory), run `alembic upgrade head`, then the test suite.
5. Remove the wheel from the development environment once nothing uses it.
