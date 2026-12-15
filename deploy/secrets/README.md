Create `db_admin_password`, `db_owner_password`, `db_app_password` and `jwt_secret` here (one line each, random, at least 32 characters).
Every other file in this folder is git-ignored. Example (Python): `python -c "import secrets;print(secrets.token_urlsafe(32))" > db_app_password`

| Secret | Role | Read by |
|---|---|---|
| `db_admin_password` | `pharmacortex_admin`, the image's bootstrap superuser | `db` only (init scripts) |
| `db_owner_password` | `pharmacortex_owner`, owns the database and schema; runs migrations | `db` (init) and the one-shot `migrate` service |
| `db_app_password` | `pharmacortex_app`, runtime role; owns nothing, data privileges only, SELECT/INSERT on `audit_log` | `db` (init) and `api` |
| `jwt_secret` | token signing key | `api` |

The init scripts run only on an empty volume and stop with an error if a secret is missing, which leaves the volume uninitialised: create
all four secrets before the first start.

**Upgrading an existing volume.** Back it up first (`pg_dump -Fc`, docs/operations.md).
- Volume created before the owner/runtime split (2026-12-14; the runtime role owned the database): create `db_owner_password`, then run the
  idempotent role script once and apply the migrations as the owner:
  `docker compose -f deploy/compose.yaml up -d db`,
  `docker compose -f deploy/compose.yaml exec db sh /docker-entrypoint-initdb.d/10-roles.sh` (creates `pharmacortex_owner`, hands it every
  object `pharmacortex_app` owned, and resets both role passwords from the secrets),
  `docker compose -f deploy/compose.yaml up migrate`, then start `api`.
- Volume created before the admin/application split (where `pharmacortex_app` was the image's superuser and there is no
  `pharmacortex_admin`): recreate the volume (`down -v`, start, restore the dump with `pg_restore --no-owner --role=pharmacortex_owner`
  as `pharmacortex_admin`), or, as the old superuser, `create role pharmacortex_admin superuser login password '<db_admin_password>'`,
  then connected as `pharmacortex_admin`, `alter role pharmacortex_app nosuperuser nocreatedb nocreaterole noreplication nobypassrls`, and
  continue with the step above.
