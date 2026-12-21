#!/bin/sh
# Run before provisioning an independent PostgreSQL using a named Docker volume.
set -eu
candidate=${1:?Specify a fresh named volume}
case "$candidate" in
    *[!a-zA-Z0-9_.-]*|.*|-*) echo "Use a named Docker volume" >&2; exit 2 ;;
esac
docker info --format '{{.ServerVersion}}' >/dev/null
if docker volume ls --format '{{.Name}}' | awk -v name="$candidate" '$0 == name { found=1 } END { exit !found }'; then
    echo "Refusing an existing volume: $candidate" >&2
    exit 1
fi
echo "Fresh volume name: $candidate"
