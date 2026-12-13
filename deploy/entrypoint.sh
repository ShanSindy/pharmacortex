#!/bin/sh
# Apply database migrations, then start the server. Secrets come from /run/secrets (Docker secrets), never from the image.
set -eu
python -m alembic upgrade head
exec "$@"
