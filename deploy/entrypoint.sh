#!/bin/sh
# Start the given command. Migrations are not run here: the one-shot `migrate` service applies them as the schema owner,
# so the api container holds only the runtime role's password. Secrets come from /run/secrets, never from the image.
set -eu
exec "$@"
