#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/../.."
name=kontur-manual-ai-local
state="$HOME/.local/state/$name"
mkdir -p "$state"
test ! -L "$state"
test "$(stat -f '%u %Lp' "$state")" = "$(id -u) 700"
docker_local() { docker --context colima "$@"; }
if ! docker_local container inspect "$name" >/dev/null 2>&1; then
    test ! -e "$state/postgres.env"
    if docker_local volume inspect "$name" >/dev/null 2>&1; then
        exit 1
    fi
    for field in POSTGRES_PASSWORD POSTGRES_APP_PASSWORD POSTGRES_MIGRATOR_PASSWORD; do
        printf '%s=%s\n' "$field" "$(openssl rand -hex 24)"
    done > "$state/postgres.env"
    awk -F= '$1=="POSTGRES_APP_PASSWORD"{print $2}' "$state/postgres.env" > "$state/app-password"
    docker_local run -d --name "$name" --label kontur.manual-ai=true \
        --env-file "$state/postgres.env" -e POSTGRES_USER=kontur_bootstrap -e POSTGRES_DB=kontur \
        -p 127.0.0.1:15487:5432 -v "$name:/var/lib/postgresql/data" \
        -v "$PWD/infra/postgres/01-app-user.sh:/docker-entrypoint-initdb.d/01-app-user.sh:ro" \
        postgres:16.8-alpine >/dev/null
fi
test "$(docker_local inspect -f '{{index .Config.Labels "kontur.manual-ai"}}' "$name")" = true
test "$(docker_local inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}' "$name")" = "$name"
test "$(docker_local port "$name" 5432/tcp)" = "127.0.0.1:15487"
docker_local start "$name" >/dev/null
for attempt in $(seq 1 30); do
    if docker_local exec "$name" pg_isready -h 127.0.0.1 -U kontur_bootstrap -d kontur >/dev/null; then break; fi
    sleep 1
done
migration_password=$(awk -F= '$1=="POSTGRES_MIGRATOR_PASSWORD"{print $2}' "$state/postgres.env")
(
    cd backend
    KONTUR_ENVIRONMENT=test KONTUR_REDIS_URL=redis://localhost/0 KONTUR_STORAGE_ROOT="$state" \
        KONTUR_DATABASE_URL="postgresql+psycopg://kontur_migrator:$migration_password@127.0.0.1:15487/kontur" \
        .venv/bin/alembic upgrade head
)
if test "${1:-}" = --prepare; then exit 0; fi
PYTHONPATH="$PWD/backend" exec backend/.venv/bin/python -m kontur.ai_manual --password-file "$state/app-password" "$@"
