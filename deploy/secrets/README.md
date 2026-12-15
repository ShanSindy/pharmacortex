Create `db_admin_password`, `db_app_password` and `jwt_secret` here (one line each, random, at least 32 characters). Every other file in this
folder is git-ignored. Example (Python): `python -c "import secrets;print(secrets.token_urlsafe(32))" > db_app_password`

`db_admin_password` is the bootstrap superuser's (only the `db` container reads it); `db_app_password` is the application role's.

**Upgrading a volume created before the role split** (where `pharmacortex_app` was the image's superuser): the init script runs only on an
empty volume, so an existing `pharmacortex_pgdata` keeps the old superuser and has no `pharmacortex_admin`. Back it up first
(`pg_dump -Fc`), then either recreate the volume (`docker compose -f deploy/compose.yaml down -v`, start, restore the dump with
`pg_restore --no-owner` as `pharmacortex_app` into the new database) or, as the old superuser, run
`create role pharmacortex_admin superuser login password '<db_admin_password>'` and then, connected as `pharmacortex_admin`,
`alter role pharmacortex_app nosuperuser nocreatedb nocreaterole noreplication nobypassrls`. The init script stops with an error if
`db_app_password` is missing, which leaves the volume uninitialised: create the secrets before the first start.
