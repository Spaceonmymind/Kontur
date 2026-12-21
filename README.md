# КОНТУР

КОНТУР помогает командам IT-продуктов проверить бизнес-гипотезы и сравнить три финансовых сценария. Доступны экспресс-анализ, финансовое планирование, инвестиционный и выборочный анализ. AI готовит предложения и заключения, а ИФТП-2.2 рассчитывает модель. Поддерживаются версии, чат и экспорт XLSX, DOCX и PDF.

## Установка

Нужны Git, Docker Engine с Docker Compose v2 и ключ Polza AI. Все финансовые правила входят в репозиторий. Для новой установки после публикации релиза выполните следующие команды.

```bash
git clone --branch v1.0.2 https://github.com/Spaceonmymind/Kontur.git
cd Kontur
umask 077
test ! -e .env && cp .env.example .env
chmod 600 .env
```

В `.env` задайте три разных пароля PostgreSQL, например с помощью `openssl rand -hex 32`, и ключ `KONTUR_LIVE_AI_POLZA_KEY`. Проверьте накопительный бюджет `KONTUR_AI_BUDGET_RUB` в рублях. Не добавляйте заполненный файл в Git.

```bash
docker compose config -q
docker compose up -d --build --wait
docker compose exec backend python -m kontur.bootstrap
```

Последняя команда создаёт первого администратора и нужна один раз. Откройте [КОНТУР](http://127.0.0.1:13000). Регистрация по умолчанию закрыта. Запуск AI пользователем может повлечь расходы. Для работающего сервера используйте [порядок обновления](docs/OPERATIONS.md#обновление-vps).

## Сопровождение

- [Архитектура](docs/architecture/SYSTEM_ARCHITECTURE.md) и [финансовая методика](docs/model/FINANCIAL_MODEL_SPECIFICATION.md)
- [Эксплуатация, резервное копирование и откат](docs/OPERATIONS.md)
- [Разработка](AGENTS.md) и [история выпусков](CHANGELOG.md)
