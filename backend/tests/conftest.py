import os
import uuid
import pytest
from fastapi.testclient import TestClient

from kontur.config import Settings
from kontur.main import create_app


class FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def execute(self, query):
        return None


class FakeEngine:
    def connect(self):
        return FakeConnection()

    def dispose(self):
        pass


class FakeRedis:
    def ping(self):
        return True

    def close(self):
        pass


@pytest.fixture
def settings(tmp_path):
    return Settings(environment="test", database_url="postgresql+psycopg://user:pass@db/test",
                    redis_url="redis://redis:6379/0", storage_root=tmp_path)


@pytest.fixture
def client(settings, monkeypatch):
    monkeypatch.setattr("kontur.main.create_engine", lambda *a, **k: FakeEngine())
    monkeypatch.setattr("kontur.main.Redis.from_url", lambda *a, **k: FakeRedis())
    app = create_app(settings)

    @app.get("/test/error")
    def test_error():
        raise RuntimeError("private token must not escape")

    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def f05_context(tmp_path):
    url = os.getenv('KONTUR_TEST_F05_URL', '')
    if not url.endswith('/kontur_test_f05'):
        pytest.skip('explicit isolated kontur_test_f05 required')
    settings = Settings(environment='test', database_url=url, redis_url=os.environ['KONTUR_REDIS_URL'].rsplit('/', 1)[0] + '/15',
                        storage_root=tmp_path)
    app = create_app(settings)
    with TestClient(app, client=(f'test-{uuid.uuid4().hex}', 50000)) as client:
        yield client, app.state.engine
