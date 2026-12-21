# Исторические лабораторные инструкции

Архив методик проверки. Команды относятся к изолированным стендам соответствующих этапов и выполняются из корня репозитория. Доступ к приватным фикстурам и платным операциям не предоставляется. Для новой установки см. README (исторический материал).

## Тесты и качество

Локальные unit-тесты и Python lint (после установки `python -m pip install -r backend/requirements.lock` в Python 3.12 venv):

```bash
cd backend
python -m pytest -q -m 'not integration'
ruff check kontur tests alembic
```

Интеграционные тесты требуют отдельной пустой БД `kontur_test_f04`, не основной `kontur`. При первом запуске убедитесь, что такой БД нет, и только тогда создайте её:

```bash
docker compose -p kontur_f04 exec -T postgres psql -U kontur_bootstrap -d postgres -tAc "SELECT datname FROM pg_database WHERE datname = 'kontur_test_f04'"
docker compose -p kontur_f04 exec -T postgres createdb -U kontur_bootstrap -O kontur_app kontur_test_f04
docker compose -p kontur_f04 exec -T backend sh -c 'export KONTUR_TEST_DATABASE_URL="${KONTUR_DATABASE_URL%/*}/kontur_test_f04"; python -m pytest -q -p no:cacheprovider -m integration'
```

Повторное создание существующей БД не требуется. Тесты не удаляют её и не очищают данные. Frontend проверялся командами `npm ci --no-audit --no-fund`, `npm run lint`, `npm run build -- --outDir /tmp/kontur_f04_frontend` в `app/`; сборка в `/tmp` сохраняет ранее предоставленный `app/dist`.

## Git и исходные материалы


Крупные производные реестры F-00.2.1, F-00.3 и F-00.4 исключены из Git вместе с исходной книгой и ячеечным реестром; сохраняйте их в локальной резервной копии. Для воспроизведения нужны локальные исходники и скрипты аудита.

F-05: **ACCEPTED**, техническая приёмка проводится отдельно. Не размещайте приложение в интернете и не используйте реальные конфиденциальные данные до отдельного production-hardening. Браузерные smoke-проверки создали тестовых пользователей и проекты в локальной БД; они не удалялись.

## Авторизация и первый администратор

Откройте `http://127.0.0.1:13000/` и зарегистрируйте локального пользователя. `KONTUR_ALLOW_REGISTRATION=false` в `.env` выключает регистрацию, по умолчанию в development она включена. Сессии ограничены восемью часами; HttpOnly cookie и серверный отзыв дополняются CSRF-токеном и проверкой Origin. Для будущего HTTPS окружения требуется `KONTUR_COOKIE_SECURE=true` и отдельное проектирование и проверка публичного развёртывания. Разрешённый локальный Origin — `http://127.0.0.1:13000`; `localhost` — другое значение Origin.

Первый администратор создаётся только интерактивно через миграционную роль, без передачи пароля в аргументах или переменных окружения. Команда откажется работать, если администратор уже существует:

```bash
docker compose -p kontur_f04 run --rm --entrypoint python migrate -m kontur.bootstrap
```

Введите email и пароль дважды в терминале. На этом этапе администратор в основной БД автоматически не создан. Демо-модель финансовых экранов работает локально и не является сохранённым расчётом серверного проекта; её эквивалентность Excel не подтверждена.

## Интеграционные тесты F-05

Помимо `kontur_test_f04`, тесты F-05 требуют отдельной БД `kontur_test_f05`, владельцем которой является `kontur_migrator`, а не роль приложения: иначе проверка запрета изменения снимков некорректна. Создавайте её только если такая тестовая БД ещё отсутствует. Тесты добавляют тестовые записи, не очищают БД и используют отдельную Redis DB 15.

```bash
docker compose -p kontur_f04 exec -T postgres psql -U kontur_bootstrap -d postgres -tAc "SELECT datname FROM pg_database WHERE datname = 'kontur_test_f05'"
docker compose -p kontur_f04 exec -T postgres createdb -U kontur_bootstrap -O kontur_migrator kontur_test_f05
docker compose -p kontur_f04 run --rm --no-deps migrate sh -c 'export KONTUR_DATABASE_URL="${KONTUR_DATABASE_URL%/*}/kontur_test_f05"; alembic upgrade head'
docker compose -p kontur_f04 exec -T backend sh -c 'export KONTUR_TEST_DATABASE_URL="${KONTUR_DATABASE_URL%/*}/kontur_test_f04"; export KONTUR_TEST_F05_URL="${KONTUR_DATABASE_URL%/*}/kontur_test_f05"; python -m pytest -q -p no:cacheprovider'
```

Подробнее: `docs/audit/F-05_REPORT.md` и `docs/audit/F-05_VERIFICATION.md`.

## Финансовое ядро F-06.1

Пакет `financial_engine/` работает независимо от backend и frontend. Для установки валидатора JSON Schema и запуска тестов:

```bash
backend/.venv/bin/pip install -r financial_engine/requirements.lock
backend/.venv/bin/python -m pytest -q -p no:cacheprovider tests/financial_engine
backend/.venv/bin/ruff check financial_engine tests/financial_engine
```

Контракт `0.1.0-draft` загружается с проверкой SHA-256, JSON Schema Draft 2020-12 и ссылок реестров; пользовательские входы пока не подтверждены. Команды для извлечения значений и контроль происхождения Excel: `docs/audit/F-06.1_EXCEL_REFERENCE.md`. Большинство сценариев ещё не реализовано; частичная техническая сверка не подтверждает Excel parity.

## Операционная модель F-06.2

F-06.1 принят. F-06.2 принят решением руководителя; F-06 в целом продолжается. Исследовательские функции вычисляют адреса плана, CAPEX, ФОТ, OPEX и трёх товарных рядов и не подключены к пользовательскому API. Неподтверждённые пользовательские параметры по-прежнему запрещены. Указанные вычисления и совпадения на конечном наборе сценариев не подтверждают всю модель Excel.

Защищённая локальная копия пересчитанной книги и сценарии находятся в `private_reference/` (каталог 700, файлы 600), исключённом из Git и Docker. Отчёт `docs/audit/F-06.2_PARITY_RESULTS.json` содержит финансовые значения и также исключён из Git; сохраните эти материалы в защищённой резервной копии. Для воспроизведения нужны локальный формульный реестр F-00.4, эталон и файлы provenance сценариев:

```bash
backend/.venv/bin/python -m pytest -q -p no:cacheprovider tests/financial_engine
backend/.venv/bin/ruff check backend financial_engine tests/financial_engine scripts/financial
PYTHONPATH=. backend/.venv/bin/python scripts/financial/f062_verify.py
```

Отчёт, ограничения и статусы: `docs/audit/F-06.2_REPORT.md`, `docs/audit/F-06.2_VERIFICATION.md`.

## Совместная исследовательская модель F-06.3

**ACCEPTED_WITH_LIMITATIONS** по решению руководителя. Вызов `financial_engine.finance_reference.research_result(root, workbook, expected_sha256, excel_version)` возвращает версию модели, SHA-256 входной книги и неизменяемое отображение адресов с формулами, зависимостями и типизированными результатами. Пользовательский API не подключён. Неподтверждённые входы заблокированы.

Для повторения проверки нужны локальные материалы F-06.2 и пересчитанные копии с файлами происхождения из `private_reference/f063/`. Команды выполняются из корня проекта.

```sh
backend/.venv/bin/python -m scripts.financial.f063_verify
backend/.venv/bin/python -m scripts.financial.f063_root
backend/.venv/bin/python -m pytest -q -p no:cacheprovider tests/financial_engine
backend/.venv/bin/ruff check backend financial_engine tests/financial_engine scripts/financial
```

Команды сравнивают ранее пересчитанные книги. Excel они не запускают. Закрытые результаты `docs/audit/F-06.3_PARITY_RESULTS.json` и `private_reference/f063_xirr.json` исключены из Git. Отчёт (закрытый архив) и матрица проверки (закрытый архив) описывают пределы применимости.

## Ограниченная интеграция F-06.4

Обычный Compose оставляет финансовые запуски закрытыми. Существующий TypeScript-интерфейс выполняет демонстрационные вычисления локально. Семь экранов не подключены к исследовательским результатам. Для локального запуска backend вне Docker из каталога backend добавьте корень репозитория в PYTHONPATH. В Docker код financial_engine копируется отдельно без эталонов.

Для сквозной проверки из корня нужен локальный Docker-контекст, исходные закрытые эталоны F-06.3 и свободная логическая БД Redis 14 для тестов. При использовании Colima задайте `export DOCKER_CONTEXT=colima`. Отдельная база kontur_test_f064 принадлежит kontur_migrator. Команда создания нужна только при её отсутствии. В текущем окружении база уже создана.

```sh
docker compose up -d --build --wait
docker compose exec -T postgres createdb -U kontur_bootstrap -O kontur_migrator kontur_test_f064
docker compose run --rm --no-deps migrate sh -ec 'export KONTUR_DATABASE_URL="${KONTUR_DATABASE_URL%/*}/kontur_test_f064"; alembic upgrade head'
sh scripts/financial/f064_check.sh
```

Скрипт извлекает только неформульные входы и описания правил, рассчитывает независимые контрольные суммы и передаёт закрытый набор через stdin временному контейнеру с правами 600 на файл. Тесты запускают реальный HTTP-сервер и отдельный процесс worker. Тестовые записи остаются в выделенной БД. Не передавайте пакет в образ или Git.

Доступ требует одновременно KONTUR_ENVIRONMENT=test, KONTUR_RESEARCH_ENABLED=true, KONTUR_RESEARCH_OWNER с UUID назначенного владельца, выделенных PostgreSQL kontur_test_f064 и Redis /14, пакета KONTUR_RESEARCH_BUNDLE с закреплённой SHA-256. В тесте создаётся новый владелец. Роль ADMIN сама по себе допуска не даёт. [API](../docs/architecture/API_CATALOG.md), проверки (закрытый архив), итог F-06 (закрытый архив).

## F-07 — локальная обработка документов

[API документов](../docs/architecture/API_CATALOG.md) и ограничения (закрытый архив). Режим предназначен для локальной технической проверки до F-17. Используйте синтетические материалы. Антивирус не подключён, статус NOT_SCANNED. Скачивание оригинала не означает его безопасность. OCR_REQUIRED означает необходимость распознавания вне этого этапа.

Compose использует Linux-контейнер, обычный worker и закрытый том file_storage. Для запуска необходимы libseccomp.so.2 и Landlock ABI 3 или выше на Linux aarch64/x86_64. Установка системных программ на хосте не требуется. Из корня, с настроенным локальным Docker-контекстом и существующим .env, выполните следующие команды. Создание kontur_test_f07 нужно только один раз, в текущем окружении база уже есть.

```sh
docker compose up -d --build --wait
docker compose exec -T postgres createdb -U kontur_bootstrap -O kontur_migrator kontur_test_f07
docker compose run --rm --no-deps migrate sh -ec 'export KONTUR_DATABASE_URL="${KONTUR_DATABASE_URL%/*}/kontur_test_f07"; alembic upgrade head'
sh scripts/f07_check.sh
docker compose exec -T backend python -m kontur.document_storage
```

Скрипт использует выделенную БД, Redis /13 и временный каталог тестового контейнера. После выхода тестовые строки сохраняются, синтетические файлы существуют только в этом временном каталоге. Последняя команда сверяет штатную БД с её томом, выводит UUID недоступных файлов и число незарегистрированных, ничего не удаляет. Если найдены несоответствия, повторите сверку при остановленных загрузках, сопоставьте с резервной копией и восстановите только после проверки хеша. Не удаляйте оригиналы по счётчику.

Compose задаёт KONTUR_DOCUMENT_PROCESSING=true. Для остановки обработки измените это значение в общей конфигурации backend и worker. KONTUR_DOCUMENT_LIMITS передаётся обеим службам как JSON, например `{"pages":50,"files":2,"seconds":10}`. Снижать или повышать лимиты следует согласованно с nginx и KONTUR_MAX_REQUEST_BYTES. Загрузка требует Content-Length и multipart с полем files. Вне Docker используйте обновлённый backend/requirements.lock. Интерфейс проекта в F-07 не менялся.

## F-08 — проверка Polza.ai

Локальный ключ задаётся в .env как POLZA_API_KEY. Отдельная база kontur_test_f08_live должна принадлежать kontur_migrator и иметь текущую ревизию Alembic. Образ backend собирается без .env. CLI получает ключ через stdin. Перед отправкой CLI заново читает официальный каталог, закрепляет маршрут и тариф и резервирует стоимость. Режимы text и schema используют отдельные неизменяемые ключи попыток. Для каждого заполнены записи текущего испытания.

```sh
backend/.venv/bin/python scripts/f08_live.py MODEL_ID ROUTE text
backend/.venv/bin/python scripts/f08_live.py MODEL_ID ROUTE schema
```

MODEL_ID и ROUTE выбираются из официального каталога. Отчёт текущего испытания и остаточные требования описаны в F-08 (закрытый архив).

Актуальный каталог можно обновить без запроса генерации. После миграции используйте режим `catalog` в scripts/f08_live.py с идентификатором модели и маршрута из проверяемого каталога. Обновление сохраняет версию в выделенной БД. Причина прежних 503 не установлена. Сведения о текущем резерве и оставшихся блокерах приведены в отчёте F-08.

## F-09 — web research

По умолчанию обработка отключена. Для локального испытания передайте backend и worker `KONTUR_WEB_RESEARCH_ENABLED=true` и JSON-список разрешённых доменов через `KONTUR_WEB_RESEARCH_HOSTS`. Словарь URL и описаний задаётся в окружении обоих сервисов через `KONTUR_WEB_RESEARCH_INDEX` при использовании локальных переопределений Compose. Для нового задания требуется UUID Idempotency-Key. Публичный egress штатного worker отключён, сквозной тест использует синтетический HTTP-стенд.

Миграция `0008_web_research`. Тест `tests/test_f09.py` включает сквозной сценарий при заданном `F09_TEST_URL`, который должен указывать на выделенную мигрированную базу `kontur_test_f09`. Отчёт (закрытый архив) · [API](../docs/architecture/API_CATALOG.md)

### Исходящий доступ F-09

Исследовательская очередь требует выделенного worker. Для локальной проверки можно включить профиль из корня репозитория.

```sh
KONTUR_WEB_RESEARCH_ENABLED=true KONTUR_WEB_RESEARCH_HOSTS='["example.com"]' \
  docker compose --profile web-research up -d --wait backend worker research-worker
```

Профиль не публикует порты исследовательского worker. Для успешного получения требуется согласованный egress с DNS, возвращающим глобальные адреса. Результат теста в текущей среде указан в отчёте F-09. Чтобы остановить внешние исследования, остановите research-worker и перезапустите backend с выключенным KONTUR_WEB_RESEARCH_ENABLED.

## Workflow F-10

Оркестратор доступен через локальный FastAPI и существующий RQ worker. Настройка KONTUR_WORKFLOW_ENABLED отключает новые изменения и обработку очереди, значение по умолчанию true. Все шаги AI используют синтетического провайдера. Задания веб-исследований и финансовых расчётов требуют допуска соответствующей подсистемы. Для теста F-10 задайте F10_TEST_URL на отдельную мигрированную базу kontur_test_f10. Регрессионный runner сохраняет согласованный критерий XIRR. [Архитектура](../docs/architecture/WORKFLOW_ORCHESTRATOR.md) · [API](../docs/architecture/API_CATALOG.md)

## F-11 — финансовые агенты

[Контракты, промпты и настройки](../docs/architecture/FINANCIAL_AGENTS.md). Роли A-02–A-12 используют существующий Workflow API и Gateway с синтетическим провайдером. Результаты остаются предложениями. Локальный реестр шаблонов создаёт определения для обычного API. Миграция 0011_workflow_polling отделяет опрос дочернего задания от попыток исполнения.

F-12 добавляет контур независимой проверки предложений A-13–A-17 на локальном SyntheticProvider. Арбитраж учитывает обязательные проверки контракта, возвращает замечания и может передать предложение пользователю через существующий Approval Gate. [Архитектура и ограничения](../docs/architecture/INDEPENDENT_REVIEW.md).

F-13 добавляет исследовательский Investment Analysis через существующие workflow и API. Показатели связаны с результатами F-06.4, а интерпретация использует Gateway Synthetic. [Архитектура и ограничения](../docs/architecture/INVESTMENT_ANALYSIS.md).

Для дополнительного экземпляра PostgreSQL используйте `scripts/infra/start-isolated-postgres.sh` с новым уникальным именем и отдельным тестовым паролем. Скрипт проверяет новый том и фактическую точку PGDATA до старта. Экземпляр запускается без сети. Сервис postgres из основного Compose предназначен для одного экземпляра на его томе. Инцидент и режим восстановления (закрытый архив)

Основной Compose также блокирует сам каталог PGDATA до запуска PostgreSQL. Если защищённый экземпляр уже удерживает каталог, второй защищённый запуск завершается кодом 73.

Портал F-14 использует серверные API документов, исследований, workflow, независимой проверки и инвестиционной аналитики. [Карта экранов и безопасный локальный запуск](../docs/architecture/FRONTEND_F14.md).

### Административная панель

Войдите под аккаунтом ADMIN и откройте «Администрирование» в портале. Используйте штатный серверный bootstrap для первичного назначения роли. Испытания панели запускаются на отдельном тестовом PostgreSQL с подтверждённым физическим PGDATA и синтетическими данными. [Экраны, API и ограничения](../docs/architecture/PLATFORM_ADMINISTRATION.md)

### Экспорт документов

В разрешённом исследовательском профиле раздел «Экспорт» сохраняет DOCX, XLSX и PPTX из результатов выбранной версии. [Инструкция, шаблоны и ограничения](../docs/architecture/EXPORTS_F16.md)

### Безопасность

Правила безопасного локального профиля, обязательное сканирование и действующие ограничения задокументированы отдельно. [Профиль безопасности](../docs/architecture/SECURITY_HARDENING.md) · Реестр находок F-17 (закрытый архив)

### Локальная демонстрация F-18

Изолированный исследовательский профиль запускается командой `./scripts/demo/demo.sh start`. Команды, вход и остановка (закрытый архив) · Сценарий демонстрации (закрытый архив)
