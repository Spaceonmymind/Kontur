#!/bin/sh
set -eu
umask 077
action=${1:-start}
case "$action" in start|stop|status|logs|credentials|polza-egress|ai-pilot) ;; *) echo "Usage: $0 [start|stop|status|logs|credentials|polza-egress|ai-pilot]" >&2; exit 2 ;; esac
root=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
port="${KONTUR_DEMO_PORT:-13421}"
case "$port" in
    13421) default_state="$HOME/.local/state/kontur-demo-f18"; experiments=false ;;
    13423) default_state="$HOME/.local/state/kontur-coffee-lab"; experiments=true ;;
    *) echo "Use port 13421 for the original demo or 13423 for the synthetic finance lab." >&2; exit 2 ;;
esac
export DEMO_PORT="$port" DEMO_EXPERIMENTS="$experiments"
state="${KONTUR_DEMO_STATE:-$default_state}"
case "$state" in /*) ;; *) echo "Demo state must be an absolute path" >&2; exit 2 ;; esac
if test -L "$state"; then exit 2; fi
if test "$action" = start; then mkdir -p "$state"; fi
test -d "$state"
test "$(stat -f '%u %Lp' "$state")" = "$(id -u) 700"
if ! mkdir "$state/lock" 2>/dev/null; then echo "Another demo action is active." >&2; exit 2; fi
trap 'rmdir "$state/lock"' EXIT
export DOCKER_CONTEXT="${DOCKER_CONTEXT:-colima}"
docker compose version >/dev/null
docker info --format '{{.ServerVersion}}' >/dev/null
for tool in python3 openssl shasum curl; do command -v "$tool" >/dev/null; done
export DEMO_BUNDLE="$root/private_reference/f064.json" DEMO_SEED="$root/scripts/demo/seed.py"
if test "$action" = start; then
    test -f "$DEMO_BUNDLE"
    test "$(shasum -a 256 "$DEMO_BUNDLE" | awk '{print $1}')" = "064cf4efb26455895db55b02451c19041d07b6b64df77cdc70242b52b105e33c"
fi
settings="$state/demo.env"
if test ! -f "$settings"; then
    test "$action" = start
    project="kontur_demo_f18_$(openssl rand -hex 6)"
    "$root/scripts/infra/check-postgres-volume.sh" "${project}_postgres_data"
    DEMO_PROJECT="$project" python3 - >"$state/setup.tmp" <<'PY'
import ipaddress as ip
import json
import os
import secrets
import subprocess
import uuid

ids = subprocess.check_output(["docker", "network", "ls", "-q"], text=True).split()
networks = json.loads(subprocess.check_output(["docker", "network", "inspect", *ids]))
used = [ip.ip_network(item["Subnet"], strict=False) for n in networks
        for item in (n["IPAM"].get("Config") or []) if item.get("Subnet") and ":" not in item["Subnet"]]
choices = (ip.ip_network(f"10.252.{group}.{block}/28")
           for group in range(128, 256) for block in range(0, 256, 16))
free = (net for net in choices if not any(net.overlaps(existing) for existing in used))
print(f"DEMO_PROJECT={os.environ['DEMO_PROJECT']}")
print(f"DEMO_PORT={os.environ['DEMO_PORT']}")
print(f"DEMO_INTERNAL_SUBNET={next(free)}")
print(f"DEMO_EDGE_SUBNET={next(free)}")
for name in ("POSTGRES_BOOTSTRAP_PASSWORD", "POSTGRES_APP_PASSWORD", "POSTGRES_MIGRATOR_PASSWORD",
             "DEMO_PASSWORD", "DEMO_ADMIN_PASSWORD"):
    print(f"{name}={secrets.token_hex(24)}")
for name in ("DEMO_OWNER_ID", "DEMO_ADMIN_ID"):
    print(f"{name}={uuid.uuid4()}")
PY
    mv "$state/setup.tmp" "$settings"
fi
test ! -L "$settings"
test "$(stat -f '%u %Lp' "$settings")" = "$(id -u) 600"
initialized_port=$(awk -F= '$1=="DEMO_PORT"{print $2}' "$settings")
test "${initialized_port:-13421}" = "$port"

project=$(awk -F= '$1=="DEMO_PROJECT"{print $2}' "$settings")
printf '%s\n' "$project" | grep -Eq '^kontur_demo_f18_[0-9a-f]{12}$'
volume="${project}_postgres_data"
egress="$state/polza-egress.subnet"
transit="$state/polza-transit.subnet"
if test -f "$egress" && test -f "$transit"; then
    test "$port" = 13423
    test ! -L "$egress" && test ! -L "$transit"
    DEMO_POLZA_SUBNET=$(cat "$egress")
    DEMO_POLZA_TRANSIT_SUBNET=$(cat "$transit")
    export DEMO_POLZA_SUBNET DEMO_POLZA_TRANSIT_SUBNET
fi
compose() {
    if test "$port" = 13423 && test "$project" = kontur_demo_f18_f3c80556966d; then
        set -- -f "$root/scripts/demo/compose.13423-budget.yaml" "$@"
    fi
    if test "${KONTUR_DEMO_MARKET_RESEARCH:-0}" = 1; then
        test "$port" = 13423
        set -- -f "$root/scripts/demo/compose.market-research.yaml" "$@"
    fi
    if test "${KONTUR_DEMO_DOCUMENTS:-0}" = 1; then
        test "$port" = 13423
        set -- -f "$root/scripts/demo/compose.documents.yaml" "$@"
    fi
    if test -f "$egress" && test -f "$transit"; then
        set -- -f "$root/scripts/demo/compose.polza-egress.yaml" "$@"
    fi
    env -u POSTGRES_BOOTSTRAP_PASSWORD -u POSTGRES_APP_PASSWORD -u POSTGRES_MIGRATOR_PASSWORD \
      -u DEMO_OWNER_ID -u DEMO_INTERNAL_SUBNET -u DEMO_EDGE_SUBNET -u COMPOSE_PROFILES \
      docker compose --env-file "$settings" --project-directory "$root" -p "$project" \
      -f "$root/compose.yaml" -f "$root/scripts/demo/compose.demo.yaml" "$@"
}
guard() {
    id=$(compose ps -aq postgres)
    test -n "$id"
    test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$id")" = "$project"
    test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}' "$id")" = "$volume"
    test "$(docker volume inspect -f '{{index .Labels "com.docker.compose.project"}}' "$volume")" = "$project"
    test "$(docker ps -aq --filter "volume=$volume" | wc -l | tr -d ' ')" = 1
}
case "$action" in
    ai-pilot)
        test "$port" = 13423
        guard
        test -f "$egress" && test -f "$transit"
        test -n "${KONTUR_LIVE_AI_PILOT_BUDGET_RUB:-}"
        test -n "${KONTUR_LIVE_AI_POLZA_KEY:-}"
        pending=$(compose exec -T postgres psql -U kontur_bootstrap -d kontur_test_f064 -XAtqc             "SELECT count(*) FROM workflows WHERE state IN ('QUEUED','RUNNING','WAITING_FOR_INPUT')")
        test "$pending" = 0
        compose config --quiet
        compose up -d --wait --no-deps backend worker
        if test "${KONTUR_DEMO_MARKET_RESEARCH:-0}" = 1; then
            compose up -d --no-deps research-worker
        fi
        ;;
    polza-egress)
        test "$port" = 13423
        guard
        test ! -L "$egress" && test ! -L "$transit"
        for subnet_file in "$egress" "$transit"; do
            if test ! -f "$subnet_file"; then
                subnet=$(python3 - "$egress" "$transit" <<'PYNET'
import ipaddress as ip
import json
from pathlib import Path
import subprocess as sp
import sys

ids = sp.check_output(["docker", "network", "ls", "-q"], text=True).split()
networks = json.loads(sp.check_output(["docker", "network", "inspect", *ids]))
used = [ip.ip_network(item["Subnet"]) for n in networks
        for item in n["IPAM"].get("Config", []) or [] if ":" not in item["Subnet"]]
used.extend(ip.ip_network(p.read_text().strip()) for p in map(Path, sys.argv[1:]) if p.is_file())
for subnet in ip.ip_network("10.252.0.0/17").subnets(new_prefix=28):
    if not any(subnet.overlaps(other) for other in used):
        print(subnet)
        break
else:
    raise SystemExit("No isolated demo subnet available")
PYNET
)
                printf '%s\n' "$subnet" > "$subnet_file"
            fi
        done
        DEMO_POLZA_SUBNET=$(cat "$egress")
        DEMO_POLZA_TRANSIT_SUBNET=$(cat "$transit")
        export DEMO_POLZA_SUBNET DEMO_POLZA_TRANSIT_SUBNET
        compose config --quiet
        compose up -d --wait --no-deps polza-egress
        compose up -d --build --wait --no-deps worker
        ;;
    start)
        compose config --quiet
        if test -z "$(compose ps -aq postgres)"; then
            "$root/scripts/infra/check-postgres-volume.sh" "$volume"
            compose create postgres
        fi
        guard
        compose up -d --no-recreate --wait postgres redis
        if test "$(compose exec -T postgres psql -U kontur_bootstrap -d kontur -Atqc             "select 1 from pg_database where datname='kontur_test_f064'")" != 1; then
            compose exec -T postgres createdb -U kontur_bootstrap -O kontur_migrator kontur_test_f064
        fi
        compose up -d --build --no-recreate --wait
        compose exec -T postgres psql -U kontur_bootstrap -d kontur_test_f064 -Atqc 'select version_num from alembic_version' |
            grep -Fxq '0015_exports'
        demo_pw=$(awk -F= '$1=="DEMO_PASSWORD"{print $2}' "$settings")
        admin_pw=$(awk -F= '$1=="DEMO_ADMIN_PASSWORD"{print $2}' "$settings")
        admin_id=$(awk -F= '$1=="DEMO_ADMIN_ID"{print $2}' "$settings")
        DEMO_PASSWORD="$demo_pw" DEMO_ADMIN_PASSWORD="$admin_pw" DEMO_ADMIN_ID="$admin_id" \
          compose exec -T -e DEMO_PASSWORD -e DEMO_ADMIN_PASSWORD -e DEMO_ADMIN_ID \
          -e DEMO_PORT -e KONTUR_DEMO_SCOPE=isolated-f18 -e PYTHONPATH=/srv/kontur backend python /demo/seed.py >"$state/seed.tmp"
        mv "$state/seed.tmp" "$state/seed.json"
        curl -fsS "http://127.0.0.1:$port/health" >/dev/null
        printf 'Portal: http://127.0.0.1:%s\n' "$port"
        ;;
    stop) guard; compose stop ;;
    status) guard; compose ps; test ! -f "$state/seed.json" || cat "$state/seed.json" ;;
    logs) guard; compose logs --tail=80 backend worker ;;
    credentials)
        printf 'Research user: research-demo@example.test\n'
        awk -F= '$1=="DEMO_PASSWORD"{print "Password: " $2}' "$settings"
        printf 'Administrator: admin-demo@example.test\n'
        awk -F= '$1=="DEMO_ADMIN_PASSWORD"{print "Password: " $2}' "$settings"
        ;;
esac
