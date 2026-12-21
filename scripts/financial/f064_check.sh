#!/bin/sh
# Run from repository root with a local Docker context and the isolated migrated DB.
set -eu
umask 077
python=backend/.venv/bin/python
"$python" -m scripts.financial.f064_prepare
hashes=$("$python" -m scripts.financial.f064_expected)
owner=$("$python" -c 'import uuid; print(uuid.uuid4())')
docker compose run -T --rm --no-deps -e KONTUR_ENVIRONMENT=test -e KONTUR_REFERENCE_FIXTURES_ENABLED=true \
  -e KONTUR_RESEARCH_ENABLED=true -e KONTUR_RESEARCH_OWNER="$owner" \
  -e KONTUR_RESEARCH_BUNDLE=/tmp/inputs.json -e F064_HASHES="$hashes" \
  backend sh -ec 'umask 077
    cat > /tmp/inputs.json
    export KONTUR_DATABASE_URL="${KONTUR_DATABASE_URL%/*}/kontur_test_f064"
    export KONTUR_REDIS_URL=redis://redis:6379/14
    python -m pytest -q -p no:cacheprovider tests/test_f064.py --tb=short' \
  < private_reference/f064.json
