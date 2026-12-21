#!/usr/bin/env bash
# Manual use on the existing Ubuntu VPS. Never source the env file or run with xtrace.
set +x
set -Eeuo pipefail
umask 077
export LC_ALL=C
die() { echo "STOP: $*" >&2; exit 1; }
[[ $EUID == 0 && $(uname -s) == Linux ]] || die 'Run with Bash as root on the VPS'
cd /root/Kontur
[[ $(pwd -P) == /root/Kontur && $(git rev-parse --show-toplevel) == /root/Kontur ]] || die 'Directory'
exec 9>/run/lock/kontur-update.lock
flock -n 9 || die 'Another Kontur update in progress'
P=kontur_vps
E=/etc/kontur/kontur.env
F=resources/iftp-runtime.json
A0=c7bec8432f9b77c6a113660bb1efbc79bfcdbf1a
A1=8e21f4327a08dc1a7ef01d8f6ad8d70120425f55
Z=$(git rev-parse HEAD)
tag=$(git describe --exact-match --match 'v[0-9]*' HEAD) || die 'Check out an annotated release tag first'
[[ $tag =~ ^v[0-9]+[.][0-9]+[.][0-9]+$ && $Z != "$A0" && $Z != "$A1" ]] || die 'Expected a newer release'
B=/var/backups/kontur/pre-$tag
H=9df913307b45d47b39e6a2661584107479028509fda9cb1b18494618ea7428f1
[[ -f $E && ! -L $E && $(stat -c %u "$E") == 0 ]] || die 'Protected env'
[[ -z ${DOCKER_HOST:-} && -z ${DOCKER_CONTEXT:-} && $(docker context show) == default ]] || die 'Expected local default Docker'
[[ -z $(git status --porcelain --untracked-files=no) ]] || die 'Tracked changes'
# Do not let exported variables override the protected env.
for key in $(compgen -e); do
  case $key in POSTGRES_*|KONTUR_*|COMPOSE_*|POLZA_API_KEY) unset "$key";; esac
done
dc() { docker compose -p "$P" --env-file "$E" -f compose.yaml "$@"; }
cid() {
  local id
  id=$(docker ps -aq --filter "label=com.docker.compose.project=$P" --filter "label=com.docker.compose.service=$1")
  [[ -n $id && $id != *$'\n'* ]] || die "Expected one $1"
  [[ $(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$id") == "$PWD" ]] || die "Directory of $1"
  echo "$id"
}
verify_volumes() {
  local s v
  for s in postgres redis backend; do
    case "$s" in postgres) v=postgres_data;; redis) v=redis_data;; backend) v=file_storage;; esac
    [[ $(docker volume inspect -f '{{index .Labels "com.docker.compose.project"}}' "${P}_$v") == "$P" ]] || die "Volume $v"
    docker inspect -f '{{range .Mounts}}{{if eq .Type "volume"}}{{println .Name}}{{end}}{{end}}' "$(cid "$s")" | grep -Fx "${P}_$v" || die "Mount $v"
  done
}
sql() { docker exec -i "$(cid postgres)" psql -X -U kontur_bootstrap -d kontur -At -v ON_ERROR_STOP=1 -c "$1"; }
rq() { docker exec "$(cid redis)" redis-cli --raw "$@"; }
idle() {
  local q active
  [[ $(sql 'select version_num from alembic_version') == 0017_analysis_scope ]] || die 'Unexpected migration'
  active=$(sql "SELECT
    (SELECT count(*) FROM workflows WHERE state IN ('QUEUED','RUNNING')) +
    (SELECT count(*) FROM workflow_steps WHERE state IN ('QUEUED','RUNNING')) +
    (SELECT count(*) FROM ai_calls WHERE status='RUNNING') +
    (SELECT count(*) FROM calculation_jobs WHERE state IN ('WAITING','RUNNING')) +
    (SELECT count(*) FROM web_research_jobs WHERE state IN ('WAITING','RUNNING')) +
    (SELECT count(*) FROM export_jobs WHERE state IN ('WAITING','RUNNING')) +
    (SELECT count(*) FROM document_runs WHERE state IN ('WAITING','RUNNING'))")
  [[ $active == 0 ]] || die "Active jobs: $active"
  [[ $(rq PING) == PONG ]] || die Redis
  for q in kontur-research kontur-exports kontur-web-research kontur-workflow kontur-documents kontur-technical; do
    [[ $(rq LLEN "rq:queue:$q") == 0 && $(rq ZCARD "rq:wip:$q") == 0 && $(rq ZCARD "rq:scheduled:$q") == 0 ]] || die "RQ $q"
  done
}
summary="SELECT (SELECT version_num FROM alembic_version), (SELECT count(*) FROM users),
 (SELECT count(*) FROM projects), (SELECT count(*) FROM project_versions),
 (SELECT count(*) FROM calculation_results), (SELECT count(*) FROM workflows),
 count(*), count(*) FILTER(WHERE status='UNKNOWN'), coalesce(sum(charged),0), coalesce(sum(coalesce(charged,reserved)),0) FROM ai_calls"
snapshot() {
  local t
  sql "$summary"
  for t in users projects project_versions workflows workflow_steps calculation_inputs calculation_results ai_calls; do
    printf '%s ' "$t"
    sql "COPY (SELECT md5(row_to_json(t)::text) AS h FROM $t t ORDER BY h) TO STDOUT" | sha256sum
  done
}
check_rules() { echo "$H  $1" | sha256sum -c -; }
old() {
  if [[ -f $B/override ]]; then
    dc -f compose.vps-check.yaml "$@"
  else
    dc "$@"
  fi
}
check_new() {
  check_rules "$F"
  dc config -q
  for s in backend worker; do
    dc exec -T "$s" sha256sum /opt/kontur/iftp-runtime.json | grep -Fx "$H  /opt/kontur/iftp-runtime.json"
  done
  verify_volumes
  dc ps -a
  [[ $(rq PING) == PONG ]] || die Redis
  curl -fsS --max-time 10 http://127.0.0.1:13000/health
  curl -fsS --max-time 12 http://127.0.0.1:18080/health/ready
  dc exec -T worker python - <<'PY'
from kontur.config import load_settings
from kontur.finance_adapter import check_runtime
from kontur.pilot_policy import MODEL
s=load_settings()
check_runtime(s,worker=True)
assert s.environment=='production' and s.live_ai_pilot_budget_rub>0
assert MODEL=='openai/gpt-6.1-sol'
print('Worker OK',MODEL,'budget RUB',s.live_ai_pilot_budget_rub)
PY
  echo 'schema|users|projects|versions|results|workflows|calls|UNKNOWN|charged|accounted'
  sql "$summary"
}
case ${1:-} in
status) check_new; exit;;
cleanup)
  check_new
  [[ ${2:-} == ACCEPTED && -f $B/verified ]] || die 'Require cleanup ACCEPTED after acceptance and rollback window'
  for f in compose.vps-check.yaml scripts/demo/compose.{demo,13423-budget,documents,market-research,polza-egress}.yaml; do
    if [[ -f $f && ! -L $f && $(realpath "$f") == "$PWD/$f" ]] &&
       ! git ls-files --error-unmatch "$f" >/dev/null 2>&1 && git show "$A0:$f" | cmp -s - "$f"; then
      rm -v -- "$f"
    fi
  done
  while read -r id name pin; do
    [[ $id =~ ^sha256:[0-9a-f]{64}$ ]] || die 'Image ID'
    [[ $name =~ ^kontur_vps[-_](worker|frontend|backend|migrate|research-worker)(:latest)?$ ]] || die 'Image name'
    [[ $pin == "${name%:latest}:pre-$tag" ]] || die 'Backup image name'
    [[ $(docker image inspect -f '{{.Id}}' "$pin" 2>/dev/null) == "$id" ]] || continue
    used=$(docker ps -aq --filter "ancestor=$id")
    if [[ -z $used ]]; then docker image rm "$pin"; fi
  done < "$B/images"
  git status --short --ignored; exit;;
rollback)
  [[ -f $B/SHA256SUMS && -f $B/started ]] || die 'Backup unavailable'
  (cd "$B"; sha256sum -c SHA256SUMS)
  verify_volumes
  A=$(cat "$B/commit")
  [[ $A == "$A0" || $A == "$A1" ]] || die 'Unexpected backup version'
  docker start "$(cid redis)" >/dev/null
  for i in {1..30}; do if [[ $(rq PING) == PONG ]]; then break; fi; sleep 1; done
  idle
  while read -r id name pin; do
    [[ $name =~ ^kontur_vps[-_](worker|frontend|backend|migrate|research-worker)(:latest)?$ ]] || die 'Unexpected image name'
    [[ $pin == "${name%:latest}:pre-$tag" && $(docker image inspect -f '{{.Id}}' "$pin") == "$id" ]] || die 'Missing backup image'
  done < "$B/images"
  if [[ $(git rev-parse HEAD) == "$Z" ]]; then
    dc stop frontend backend worker research-worker
    git switch --detach "$A"
  fi
  install -m 0600 "$B/kontur.env" "$E"
  while read -r id name pin; do docker image tag "$pin" "$name"; done < "$B/images"
  old up -d --no-build --wait --no-deps backend
  old up -d --no-build --no-deps --force-recreate --wait worker frontend
  if [[ $A == "$A1" ]]; then old up -d --no-build --no-deps --wait research-worker; fi
  old ps -a; sql "$summary"; exit;;
upgrade) ;;
*) die 'Use upgrade | status | rollback | cleanup ACCEPTED';;
esac
A=$(git rev-parse 'HEAD@{1}')
[[ $A == "$A0" || $A == "$A1" ]] || die 'Expected checkout from v1.0.0 or v1.0.1'
[[ -z $(git status --porcelain) ]] || die 'Untracked files: review them first'
case $(git remote get-url origin) in https://github.com/Spaceonmymind/Kontur|https://github.com/Spaceonmymind/Kontur.git|git@github.com:Spaceonmymind/Kontur.git) ;; *) die 'Origin';; esac
git merge-base --is-ancestor "$A" "$Z"
[[ ! -e $B && ! -L $B ]] || die "Existing backup $B; do not overwrite"
verify_volumes
idle
conf=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.config_files"}}' "$(cid backend)")
[[ $conf == "$PWD/compose.yaml" || $conf == "$PWD/compose.yaml,$PWD/compose.vps-check.yaml" ]] || die 'Unexpected previous Compose files'
research=$(docker ps -q --filter "label=com.docker.compose.project=$P" --filter label=com.docker.compose.service=research-worker)
writers=(backend worker)
if [[ $A == "$A0" ]]; then
  [[ -z $research ]] || die 'Nonstandard old research worker active'
else
  [[ $conf == "$PWD/compose.yaml" && -n $research ]] || die 'Expected standard v1.0.1 services'
  writers+=(research-worker)
fi
check_rules "$F"
images=()
for s in "${writers[@]}" frontend migrate; do
  if [[ $s == migrate && -z $(docker ps -aq --filter "label=com.docker.compose.project=$P" --filter label=com.docker.compose.service=migrate) ]]; then continue; fi
  read -r id name < <(docker inspect -f '{{.Image}} {{.Config.Image}}' "$(cid "$s")")
  [[ $name =~ ^kontur_vps[-_](worker|frontend|backend|migrate|research-worker)(:latest)?$ ]] || die 'Unexpected image name'
  pin="${name%:latest}:pre-$tag"
  if docker image inspect "$pin" >/dev/null 2>&1; then die "Existing backup image $pin"; fi
  docker image inspect "$id" >/dev/null || die "Original image unavailable for $s. Restore it before upgrading."
  images+=("$id $name $pin")
done
mkdir -p -m 700 "$(dirname "$B")"
mkdir -m 700 "$B"
echo "Backup: $B"
if [[ $conf == *,* ]]; then touch "$B/override"; fi
install -m 0600 "$E" "$B/kontur.env"
echo "$A" > "$B/commit"
printf '%s\n' "${images[@]}" > "$B/images"
while read -r id name pin; do
  docker image tag "$id" "$pin"
  [[ $(docker image inspect -f '{{.Id}}' "$pin") == "$id" ]] || die 'Image backup failed'
done < "$B/images"
# Only edit a private copy. Keep all existing credentials, never evaluate shell syntax.
if [[ $A == "$A0" ]]; then
python3 -I - "$B/kontur.env" "$B/staged.env" <<'PY'
import re,sys,pathlib
src,out=map(pathlib.Path,sys.argv[1:])
updates={'KONTUR_AI_BUDGET_RUB':'10000',
'KONTUR_ALLOWED_HOSTS':"""'["localhost","127.0.0.1","backend"]'""",
'KONTUR_CORS_ORIGINS':"""'["http://127.0.0.1:13000"]'""",
'KONTUR_COOKIE_SECURE':'false','KONTUR_ALLOW_REGISTRATION':'false'}
data={}; keep=[]
for line in src.read_text().splitlines():
    if not line.strip() or line.lstrip().startswith('#'):
        keep.append(line); continue
    match=re.fullmatch(r'\s*(?:export\s+)?([\w]+)\s*=\s*(.*)',line)
    if not match: raise SystemExit('Expected one env assignment per line')
    k,v=match.groups()
    if k in data: raise SystemExit('Duplicate env variable: '+k)
    data[k]=v
    if k not in updates: keep.append(line)
for k in ('KONTUR_DATABASE_URL','KONTUR_MIGRATOR_URL','KONTUR_REDIS_URL'):
    if data.get(k,'').strip(" ' \""): raise SystemExit('Review non-default DB/Redis URL before upgrading')
key='KONTUR_LIVE_AI_POLZA_KEY'
if key not in data and 'POLZA_API_KEY' in data:
    keep.append(key+'=${POLZA_API_KEY}')
elif not data.get(key,'').strip(" ' \""):
    raise SystemExit('Expected existing nonempty KONTUR_LIVE_AI_POLZA_KEY')
out.write_text('\n'.join(keep+[k+'='+v for k,v in updates.items()])+'\n')
PY
else
  if grep -Eq '^[[:space:]]*(export[[:space:]]+)?KONTUR_(DATABASE|MIGRATOR|REDIS)_URL[[:space:]]*=[[:space:]]*[^[:space:]#]' "$E"; then
    die 'Check external DB/Redis settings before using the local-volume backup'
  fi
  cp "$B/kontur.env" "$B/staged.env"
fi
docker compose -p "$P" --env-file "$B/staged.env" -f compose.yaml config -q
# Verify all images before stopping the old services.
docker compose -p "$P" --env-file "$B/staged.env" -f compose.yaml build
services() {
  local action=$1 s
  shift
  for s in "$@"; do docker "$action" "$(cid "$s")"; done
}
# No writers while taking the database and volume backups.
restore_on_exit() {
  local rc=$?
  if [[ -n ${tmp:-} ]]; then docker rm -f "$tmp" >/dev/null || true; fi
  if [[ $rc != 0 ]]; then
    echo "Backup interrupted. Restarting original services." >&2
    services start redis "${writers[@]}" frontend || true
  fi
}
tmp=''
trap restore_on_exit EXIT
services stop frontend
idle
services stop "${writers[@]}"
idle
snapshot > "$B/before"
docker exec "$(cid postgres)" pg_dump -U kontur_bootstrap -Fc -d kontur > "$B/db.dump"
docker exec -i "$(cid postgres)" pg_restore -l < "$B/db.dump" > "$B/contents"
rq SAVE | grep -Fx OK
services stop redis
for v in redis_data file_storage; do
  docker run --rm --network none --tmpfs /var/lib/postgresql/data --user 0 --entrypoint tar -v "${P}_$v:/src:ro" postgres:16.8-alpine -C /src -cf - . > "$B/$v.tar"
  tar tf "$B/$v.tar" >/dev/null
done
(cd "$B"; sha256sum db.dump *.tar kontur.env images commit before > SHA256SUMS; sha256sum -c SHA256SUMS)
# Restore into an isolated container without any host volume.
tmp=$(docker run -d --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16.8-alpine)
for i in {1..60}; do if docker exec "$tmp" pg_isready -h 127.0.0.1 -U postgres >/dev/null; then break; fi; sleep 1; done
docker exec "$tmp" psql -h 127.0.0.1 -U postgres -v ON_ERROR_STOP=1 -c 'CREATE ROLE kontur_app; CREATE ROLE kontur_migrator; CREATE ROLE kontur_bootstrap;'
docker exec -i "$tmp" pg_restore --exit-on-error --no-owner --no-acl -U postgres -d postgres < "$B/db.dump"
docker exec "$tmp" psql -U postgres -At -v ON_ERROR_STOP=1 -c "$summary" > "$B/restored"
head -1 "$B/before" | cmp - "$B/restored"
docker rm -f "$tmp" >/dev/null
tmp=''
check_rules "$F"
touch "$B/started"
trap - EXIT
trap 'echo "Update stopped. Check state. Use rollback before reopening access." >&2' ERR
if [[ $A == "$A0" ]]; then install -m 0600 "$B/staged.env" "$E"; fi
dc config -q
dc up -d --no-recreate --wait postgres redis
verify_volumes
idle
dc up --no-deps --exit-code-from migrate migrate
dc up -d --no-deps --wait backend
dc up -d --no-deps --wait --force-recreate frontend worker research-worker
check_new
snapshot > "$B/after"
cmp "$B/before" "$B/after"
touch "$B/verified"
trap - ERR
rm -- "$B/staged.env"
echo "Verified $tag. Test login and project data before allowing other users."
