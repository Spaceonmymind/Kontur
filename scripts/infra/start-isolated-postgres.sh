#!/bin/sh
# Provision an independent test container with a fresh PGDATA volume.
set -eu
name=${1:?Specify a unique container and volume name}
: "${POSTGRES_PASSWORD:?Set a test-only bootstrap password}"
export POSTGRES_PASSWORD
dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
"$dir/check-postgres-volume.sh" "$name"
if docker container inspect "$name" >/dev/null 2>&1; then
    echo "Container name already exists: $name" >&2
    exit 1
fi
docker create --name "$name" --network none \
    --mount "type=volume,source=$name,target=/var/lib/postgresql/data" \
    -e POSTGRES_PASSWORD -e POSTGRES_USER=kontur_bootstrap \
    -e POSTGRES_DB=kontur postgres:16.8-alpine >/dev/null
mounted=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}' "$name")
test "$mounted" = "$name"
test "$(docker ps -aq --filter "volume=$mounted" | wc -l | tr -d ' ')" = 1
docker start "$name"
