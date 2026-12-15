#!/bin/sh
# Runs when the postgres image initialises an empty data volume (POSTGRES_USER, pharmacortex_admin, is a bootstrap superuser
# the application never uses). Idempotent: on an existing volume run it once with
#   docker compose -f deploy/compose.yaml exec db sh /docker-entrypoint-initdb.d/10-roles.sh
# then start the migrate service (docs/deployment.md). Passwords reach psql through the environment (never argv or SQL text).
set -eu
for f in db_owner_password db_app_password; do
  [ -s "/run/secrets/$f" ] || { echo "secret $f is missing or empty" >&2; exit 1; }
done
PGPASSWORD="${PGPASSWORD:-$(cat /run/secrets/db_admin_password)}"
PHARMACORTEX_OWNER_PASSWORD="$(cat /run/secrets/db_owner_password)"
PHARMACORTEX_APP_PASSWORD="$(cat /run/secrets/db_app_password)"
export PGPASSWORD PHARMACORTEX_OWNER_PASSWORD PHARMACORTEX_APP_PASSWORD
psql -v ON_ERROR_STOP=1 -X --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v db="$POSTGRES_DB" \
  -f /docker-entrypoint-initdb.d/roles.psql
