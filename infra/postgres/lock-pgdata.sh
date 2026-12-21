#!/bin/sh
# Lock the mounted directory itself, without adding files to PGDATA.
set -eu
: "${PGDATA:=/var/lib/postgresql/data}"
exec 9<"$PGDATA"
if ! flock -n 9; then
    echo "PostgreSQL startup refused: PGDATA already locked" >&2
    exit 73
fi
exec /usr/local/bin/docker-entrypoint.sh "$@"
