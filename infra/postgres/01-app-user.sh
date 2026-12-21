#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_password="$POSTGRES_APP_PASSWORD" -v migrator_password="$POSTGRES_MIGRATOR_PASSWORD" <<'SQL'
CREATE ROLE kontur_app LOGIN PASSWORD :'app_password';
CREATE ROLE kontur_migrator LOGIN PASSWORD :'migrator_password';
GRANT CONNECT ON DATABASE kontur TO kontur_app, kontur_migrator;
GRANT USAGE ON SCHEMA public TO kontur_app, kontur_migrator;
GRANT CREATE ON SCHEMA public TO kontur_migrator;
ALTER DEFAULT PRIVILEGES FOR ROLE kontur_migrator IN SCHEMA public GRANT SELECT ON TABLES TO kontur_app;
SQL
