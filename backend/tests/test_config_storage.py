import pytest
from pydantic import ValidationError

from kontur.config import Settings
from kontur.storage import Storage


def test_required_configuration(monkeypatch):
    for key in ('KONTUR_DATABASE_URL', 'KONTUR_REDIS_URL', 'KONTUR_STORAGE_ROOT'):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_production_without_a_budget_is_rejected(settings):
    with pytest.raises(ValidationError):
        Settings(environment='production', database_url=settings.database_url,
                 redis_url=settings.redis_url, storage_root=settings.storage_root)


def test_wildcard_origin_is_rejected(settings):
    with pytest.raises(ValidationError):
        Settings(database_url=settings.database_url, redis_url=settings.redis_url,
                 storage_root=settings.storage_root, cors_origins=['*'])


def test_storage_path_escape_and_symlink(tmp_path):
    root = tmp_path / 'root'
    root.mkdir()
    (root / 'escape').symlink_to(tmp_path, target_is_directory=True)
    storage = Storage(root)
    assert storage.resolve('valid/name').is_relative_to(root)
    for value in ('../outside', '/absolute', 'escape/file'):
        with pytest.raises(ValueError):
            storage.resolve(value)


def test_storage_readiness(tmp_path):
    assert Storage(tmp_path).ready()
    assert not Storage(tmp_path / 'missing').ready()


def test_configuration_error_does_not_expose_secret(monkeypatch, tmp_path):
    from kontur.config import load_settings

    monkeypatch.setenv('KONTUR_DATABASE_URL', 'invalid://supersecret')
    monkeypatch.setenv('KONTUR_REDIS_URL', 'redis://redis:6379/0')
    monkeypatch.setenv('KONTUR_STORAGE_ROOT', str(tmp_path))
    with pytest.raises(RuntimeError) as error:
        load_settings()
    assert 'supersecret' not in str(error.value)
    assert error.value.__suppress_context__


def test_worker_limits_are_bounded(settings):
    with pytest.raises(ValidationError):
        Settings(database_url=settings.database_url, redis_url=settings.redis_url,
                 storage_root=settings.storage_root, job_max_retries=3)
    with pytest.raises(ValidationError):
        Settings(database_url=settings.database_url, redis_url=settings.redis_url,
                 storage_root=settings.storage_root, job_timeout_seconds=61)


def test_storage_root_is_dedicated_and_absolute(settings):
    for value in ('/', 'relative/path'):
        with pytest.raises(ValidationError):
            Settings(database_url=settings.database_url, redis_url=settings.redis_url,
                     storage_root=value)
