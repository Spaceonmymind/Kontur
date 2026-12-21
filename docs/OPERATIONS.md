# Эксплуатация КОНТУРа

## Правила и конфигурация

В поставку исходного кода не входят ключи и закрытые данные. Для работы нужен один внешний финансовый файл `iftp-runtime.json`. Получите его у владельца эталона. В авторизованной локальной копии он находится в private_reference. При необходимости владелец заново формирует его из проверенного закрытого источника в свободный путь.

```sh
umask 077
python3 scripts/financial/prepare_runtime.py private_reference/f064.json private_reference/iftp-runtime.json
shasum -a 256 private_reference/iftp-runtime.json
```

Контрольная сумма SHA-256 файла правил — `9df913307b45d47b39e6a2661584107479028509fda9cb1b18494618ea7428f1`. Файл содержит правила и адреса без сценарных значений. Исходный f064.json, рабочие книги, выгрузки пользователей, журналы и тестовые ответы на сервер не передаются. После допуска к обновлению используйте SSH с проверенным ключом хоста. На сервере заранее создайте каталог /etc/kontur с правами 0700. Перед загрузкой убедитесь, что путь назначения с суффиксом .new свободен. Пример передачи с компьютера владельца для новой версии файла приведён ниже.

```sh
scp private_reference/iftp-runtime.json "root@${VPS_HOST:?}:/etc/kontur/iftp-runtime.json.new"
```

На сервере выполните проверку и установку. Для rootful Docker контейнеры читают файл от UID 10001. При отображении UID через user namespaces настройте соответствующего владельца на хосте.

```sh
set -eu
cd /etc/kontur
echo '9df913307b45d47b39e6a2661584107479028509fda9cb1b18494618ea7428f1  iftp-runtime.json.new' | sha256sum -c -
test ! -e iftp-runtime.json
install -m 0400 -o 10001 -g 10001 iftp-runtime.json.new iftp-runtime.json
cmp -s iftp-runtime.json.new iftp-runtime.json && rm -- iftp-runtime.json.new
chmod 600 kontur.env
```

При повторном использовании уже установленного файла сверяйте его SHA-256. Образ получает файл по абсолютному пути только для чтения. Ошибка чтения или контрольной суммы останавливает запуск. При local bind на Linux используйте 10001 и для локального файла.

В конфигурации задайте POSTGRES_BOOTSTRAP_PASSWORD, POSTGRES_APP_PASSWORD и POSTGRES_MIGRATOR_PASSWORD. Для существующей установки оставьте исходные значения. Смена переменной не изменяет пароль в действующей БД. Для нового экземпляра используйте случайные значения без специальных символов URL. По умолчанию используются встроенные postgres и redis. При подключении внешних сервисов KONTUR_DATABASE_URL и KONTUR_MIGRATOR_URL должны указывать на одну БД с соответствующими ролями. KONTUR_REDIS_URL указывает на выделенную очередь. Не подключайте к ней другие экземпляры. Внешние сервисы требуют собственной проверки готовности и резервного копирования. Процедура ниже рассчитана на встроенные сервисы.

- IFTP_RULES_FILE указывает на /etc/kontur/iftp-runtime.json. KONTUR_LIVE_AI_POLZA_KEY хранится в защищённом файле и передаётся только основному worker. Не выводите полную конфигурацию Compose или окружение.
- KONTUR_AI_BUDGET_RUB определяет общий накопительный лимит экземпляра в рублях. Например, 10000. Перезапуск и смена пользователя не сбрасывают сумму. Gateway под блокировкой учитывает подтверждённую стоимость либо резерв при отсутствии списания. UNKNOWN остаётся в учёте. Резерв 3,80 ₽ за запрос не гарантирует верхний тариф провайдера. Дополнительные административные лимиты и пределы плана действуют одновременно. При снижении лимита ниже суммы учтённых расходов новые обращения останавливаются.
- KONTUR_WORKFLOW_PROVIDER_SLOTS по умолчанию 2. Очередь также ограничена числом процессов worker и параллелизмом графа. Для параллельного исполнения можно указать `--scale worker=2` при up после проверки памяти. С одним worker задания могут ожидать в очереди. KONTUR_LOG_LEVEL по умолчанию INFO.
- Frontend и API привязаны к 127.0.0.1 на портах 13000 и 18080. PostgreSQL и Redis не публикуются. Публичный reverse proxy направляйте только на frontend и сохраняйте Host. Для HTTPS задайте KONTUR_COOKIE_SECURE=true и соответствующий Origin. В KONTUR_ALLOWED_HOSTS перечислите хосты без портов, включая 127.0.0.1 для проверки готовности. KONTUR_CORS_ORIGINS содержит точные адреса браузера без завершающего слеша. Не используйте звёздочки.
- Для закрытой проверки с IP предпочтителен туннель `ssh -N -L 13000:127.0.0.1:13000 root@${VPS_HOST}` и локальный адрес из README. При проксировании на частном IP разрешите доступ только из VPN или доверенной сети. Например, задайте `KONTUR_ALLOWED_HOSTS='["127.0.0.1","backend","10.0.0.10"]'`, `KONTUR_CORS_ORIGINS='["http://10.0.0.10"]'`, `KONTUR_COOKIE_SECURE=false`. Не используйте HTTP в открытой сети. Регистрацию открывайте только при необходимости.
- Исходящий HTTPS необходим worker к polza.ai, отдельному research-worker к разрешённым публичным источникам и службе разрешения адресов. Проверьте перечень KONTUR_WEB_RESEARCH_HOSTS. Защита загрузок включает ограничения типа и размера. В стандартном Compose нет антивируса. Для недоверенной среды отдельно оцените необходимость антивирусной проверки.

## Обновление с 1.0.0

Выполняйте только после утверждения версии и публикации тега. Нужен Bash с правами администратора. Закройте внешний вход на время обслуживания. Сверьте фактический каталог, проект, ветку, метки и тома. При расхождении остановитесь. Команды для старой версии предполагают запуск с compose.vps-check.yaml. Если он не использовался, воспроизведите действительный старый набор файлов в функции old. Не меняйте имя проекта. Новая версия использует только compose.yaml.

```bash
set -euo pipefail
umask 077
cd /root/Kontur
E=/etc/kontur/kontur.env
B=/var/backups/kontur/$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p -m 700 "$B"
test -z "$(git status --porcelain)"
git fetch origin tag v1.0.1
test "$(git rev-parse HEAD)" = "$(git rev-parse 'v1.0.0^{commit}')"
git merge-base --is-ancestor HEAD 'v1.0.1^{commit}'
git rev-parse HEAD > "$B/commit"
cp -p "$E" "$B/kontur.env"
chmod 600 "$B/kontur.env"
dc() { docker compose -p kontur_vps --env-file "$E" -f compose.yaml "$@"; }
old() { docker compose -p kontur_vps --env-file "$B/kontur.env" -f compose.yaml -f compose.vps-check.yaml "$@"; }
old ps -a
old images > "$B/images"
for v in postgres_data redis_data file_storage; do
  test "$(docker volume inspect -f '{{index .Labels "com.docker.compose.project"}}' "kontur_vps_$v")" = kontur_vps
done
db() { dc exec -T postgres psql -U kontur_bootstrap -d kontur -At -v ON_ERROR_STOP=1 -c "$1"; }
test "$(old exec -T postgres psql -U kontur_bootstrap -d kontur -Atc "select count(*) from workflows where state in ('RUNNING','QUEUED')")" = 0
for table in calculation_jobs document_runs web_research_jobs export_jobs; do
  test "$(old exec -T postgres psql -U kontur_bootstrap -d kontur -Atc "select count(*) from $table where state in ('WAITING','RUNNING')")" = 0
done
test "$(old exec -T postgres psql -U kontur_bootstrap -d kontur -Atc "select count(*) from ai_calls where status='RUNNING'")" = 0
old stop frontend backend worker
if old ps --services --status running | grep -qx research-worker; then old stop research-worker; fi
old exec -T postgres pg_dump -U kontur_bootstrap -Fc -d kontur > "$B/db.dump"
old exec -T postgres pg_restore -l < "$B/db.dump" > "$B/contents"
old exec -T redis redis-cli SAVE
old stop redis
for v in file_storage redis_data; do
  docker run --rm --network none --user 0 --entrypoint tar -v "kontur_vps_$v:/src:ro" postgres:16.8-alpine -C /src -cf - . > "$B/$v.tar"
  tar tf "$B/$v.tar" >/dev/null
done
(cd "$B" && sha256sum db.dump *.tar kontur.env > SHA256SUMS && sha256sum -c SHA256SUMS)
```

Проверьте восстановление дампа на отдельном экземпляре, не выдавая ему рабочие тома. Достаточность памяти и свободного места проверьте заранее. Скопируйте защищённый комплект резервных данных в отдельное хранилище. В последующих резервных копиях сохраняйте также файл правил и замените old на dc.

```bash
check=$(docker run -d --network none --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16.8-alpine)
for i in {1..60}; do
  docker exec "$check" pg_isready -h 127.0.0.1 -U postgres >/dev/null && break
  sleep 1
done
docker exec "$check" pg_isready -h 127.0.0.1 -U postgres
docker exec "$check" psql -U postgres -v ON_ERROR_STOP=1 -c 'CREATE ROLE kontur_app; CREATE ROLE kontur_migrator; CREATE ROLE kontur_bootstrap;'
docker exec -i "$check" pg_restore --exit-on-error --no-owner --no-acl -U postgres -d postgres < "$B/db.dump"
docker exec "$check" psql -U postgres -c 'SELECT version_num FROM alembic_version; SELECT count(*) FROM projects;'
docker rm -f "$check"
```

Сохраните прежние пароли и ключ. Через защищённый редактор внесите недостающие переменные из примера. Добавьте KONTUR_AI_BUDGET_RUB, IFTP_RULES_FILE, настройки разрешённых хостов, Origin, cookie и регистрации. Не копируйте шаблон поверх файла.

```bash
git switch --detach v1.0.1
${EDITOR:-vi} "$E"
chmod 600 "$E"
dc config -q
dc build
dc up -d --wait
dc restart frontend
dc up -d --wait --no-deps frontend
dc ps -a
db 'SELECT version_num FROM alembic_version'
db 'SELECT count(*) FROM users UNION ALL SELECT count(*) FROM projects UNION ALL SELECT count(*) FROM project_versions UNION ALL SELECT count(*) FROM calculation_results UNION ALL SELECT count(*) FROM ai_calls'
curl -fsS http://127.0.0.1:13000/health
curl -fsS http://127.0.0.1:18080/health/ready
```

Ожидается 0017_analysis_scope. Сверьте версии, результаты, расходы и UNKNOWN с копией. Проверьте вход, доступ пользователя к своим данным и отсутствие доступа к чужим проектам. Открывайте доступ после приёмки. Новые генерации требуют согласия.

## Откат и восстановление

Обе версии используют 0017. При исправных данных откатите только приложение до повторного открытия доступа. Из того же Bash выполните следующие команды.

```bash
dc stop frontend worker research-worker backend
git switch --detach "$(cat "$B/commit")"
old config -q
old build
old up -d --wait
old restart frontend
old ps -a
```

Функция old читает сохранённое окружение, не перезаписывая действующий файл. Для локального восстановления данных поднимите отдельную сеть и новый экземпляр PostgreSQL с ролями из infra/postgres, восстановите в пустую БД через pg_restore --exit-on-error с правами владельца, распакуйте архивы только в новые пустые тома. Подключайте восстановленные файлы и очередь одного момента времени. Проверьте права, контрольные суммы, журнал ai_calls и все незавершённые работы до включения worker. При расхождении с историей Polza заблокируйте повторные генерации до сверки. Рабочие тома оставляйте на месте. Переключение на восстановленную БД требует отдельного решения.

## Очистка после приёмки

Git удаляет отслеживаемые устаревшие файлы при переключении версии. Предварительно оцените список оставшихся файлов. Не очищайте неизвестные каталоги. Ниже удаляются только совпадающие с v1.0.0 остатки старых конфигураций. На этапе отката эти команды не выполняются.

```bash
cd /root/Kontur
test "$(git rev-parse HEAD)" = "$(git rev-parse 'v1.0.1^{commit}')"
git status --short --ignored
for f in compose.vps-check.yaml scripts/demo/compose.{demo,13423-budget,documents,market-research,polza-egress}.yaml; do
  if test -f "$f" && ! test -L "$f" && ! git ls-files --error-unmatch "$f" >/dev/null 2>&1 &&
     test "$(realpath "$f")" = "$PWD/$f" && git show "v1.0.0:$f" | cmp -s - "$f"; then
    rm -- "$f"
  fi
done
docker image ls --no-trunc --filter label=com.docker.compose.project=kontur_vps
```

После окончания периода отката выберите один проверенный ID старого образа из списка. Сопоставьте его с сохранённым перечнем. Следующие команды допускают удаление только неиспользуемого образа без тегов. Образы без однозначной метки оставьте для отдельной проверки.

```bash
(
  set -eu
  id=${OLD_IMAGE_ID:?}
  test "$(docker image inspect -f '{{.Id}}' "$id")" = "$id"
  test "$(docker image inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$id")" = kontur_vps
  test "$(docker image inspect -f '{{len .RepoTags}}' "$id")" = 0
  test -z "$(docker ps -aq --filter ancestor="$id")"
  docker image rm "$id"
)
```

Оставьте защищённое окружение, резервные копии по политике хранения, правила и тома. Не используйте массовую очистку Docker.
