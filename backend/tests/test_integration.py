import os
import subprocess

import pytest
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy import create_engine, text

from kontur.config import Settings
from kontur.main import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def integration_url():
    url = os.environ.get('KONTUR_TEST_DATABASE_URL', '')
    if not url.endswith('/kontur_test_f04'):
        pytest.skip('explicit isolated kontur_test_f04 database required')
    return url


def test_postgres_connection_and_repeat_migration(integration_url):
    env = dict(os.environ, KONTUR_DATABASE_URL=integration_url)
    for _ in range(2):
        subprocess.run(['alembic', 'upgrade', 'head'], env=env, check=True, capture_output=True)
    engine = create_engine(integration_url)
    with engine.connect() as conn:
        assert conn.execute(text('select 1')).scalar_one() == 1
        assert conn.execute(text('select version_num from alembic_version')).scalar_one() == '0017_analysis_scope'
        # Both the previous draft storage and the version-scoped analysis contract must survive.
        assert conn.execute(text("""
            SELECT to_regclass('public.project_input_drafts') IS NOT NULL
               AND to_regclass('public.intake_run_context') IS NOT NULL
               AND EXISTS (
                   SELECT 1 FROM pg_constraint
                   WHERE conrelid = 'public.analysis_preferences'::regclass
                     AND confrelid = 'public.project_versions'::regclass
                     AND pg_get_constraintdef(oid) LIKE 'FOREIGN KEY (project_id, version_id)%'
               )
        """)).scalar_one()
    engine.dispose()


def test_real_readiness(settings, integration_url):
    settings = Settings(environment='test', database_url=integration_url,
                        redis_url=os.environ['KONTUR_REDIS_URL'], storage_root=settings.storage_root)
    with TestClient(create_app(settings)) as client:
        assert client.get('/health/ready').status_code == 200
    r = Redis.from_url(os.environ['KONTUR_REDIS_URL'])
    assert r.ping()
    r.close()


def test_real_worker_success(integration_url):
    result = subprocess.run(['python', '-m', 'kontur.smoke'], check=True,
                            capture_output=True, text=True, timeout=40)
    assert 'FINISHED' in result.stdout and "'status': 'ok'" in result.stdout


def test_real_worker_failure_and_bounded_retry(integration_url):
    result = subprocess.run(['python', '-m', 'kontur.smoke', '--fail'], check=True,
                            capture_output=True, text=True, timeout=40)
    assert 'FAILED' in result.stdout


def test_real_worker_failure_without_retry(integration_url):
    env = dict(os.environ, KONTUR_JOB_MAX_RETRIES='0')
    result = subprocess.run(['python', '-m', 'kontur.smoke', '--fail'], check=True,
                            capture_output=True, text=True, timeout=40, env=env)
    assert 'FAILED' in result.stdout
