#!/bin/sh
set -eu
docker compose run --rm --no-deps -T -e F07_TEST=1 -e KONTUR_ENVIRONMENT=test backend sh -ec '
export KONTUR_DATABASE_URL="${KONTUR_DATABASE_URL%/*}/kontur_test_f07" KONTUR_REDIS_URL=redis://redis:6379/13
export KONTUR_STORAGE_ROOT=$(mktemp -d)
python -m pytest -q -p no:cacheprovider tests/test_f07.py --tb=short'
