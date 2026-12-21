import json
import logging

from kontur.logging import JsonFormatter


def test_logging_uses_allowlist_and_drops_message_and_secrets():
    record = logging.LogRecord('kontur', logging.ERROR, __file__, 1,
                               'token=supersecret', (), None)
    record.event = 'test'
    record.request_id = 'request-1'
    formatted = JsonFormatter().format(record)
    assert 'supersecret' not in formatted
    assert json.loads(formatted)['request_id'] == 'request-1'


def test_worker_exception_handler_never_logs_exception_message(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from kontur.worker import SafeWorker

    logger = Mock()
    monkeypatch.setattr('kontur.worker.logger', logger)
    job = SimpleNamespace(id='job-1')
    SafeWorker.handle_exception(None, job, RuntimeError, RuntimeError('private-secret'), None)
    assert 'private-secret' not in str(logger.error.call_args)
    assert logger.error.call_args.kwargs['extra']['task_id'] == 'job-1'
