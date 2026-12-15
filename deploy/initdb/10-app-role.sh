#!/bin/sh
# Runs once, when the postgres image initialises an empty data volume. The image's POSTGRES_USER (pharmacortex_admin) is a
# superuser used only for bootstrap; the application role is an ordinary login role that owns just its own database.
# The password is passed as a psql variable (quoted by psql), never interpolated into SQL by the shell.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v pw="$(cat /run/secrets/db_app_password)" <<'SQL'
create role pharmacortex_app login nosuperuser nocreatedb nocreaterole noreplication nobypassrls password :'pw';
alter database pharmacortex owner to pharmacortex_app;
SQL
