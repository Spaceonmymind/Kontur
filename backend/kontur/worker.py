import logging

from redis import Redis
from rq import Queue, Worker
from rq.serializers import JSONSerializer

from .config import load_settings
from .logging import configure_logging

logger = logging.getLogger("kontur")


class SafeWorker(Worker):
    def handle_exception(self, job, *exc_info):
        # RQ default handler logs exception text, traceback, arguments and kwargs.
        logger.error(
            "task failure",
            extra={"component": "worker", "event": "task_failed", "task_id": job.id,
                   "error_type": exc_info[0].__name__ if exc_info else "UnknownError"},
        )


def main() -> None:
    settings = load_settings()
    from .finance_adapter import check_runtime
    check_runtime(settings, worker=True)
    configure_logging(settings.log_level)
    logging.getLogger("rq.worker").disabled = True
    redis = Redis.from_url(settings.redis_url.get_secret_value(), socket_connect_timeout=2)
    from .calculation_service import enabled, QUEUE
    queue = Queue(QUEUE if enabled(settings) else "kontur-technical", connection=redis, serializer=JSONSerializer,
                  default_timeout=settings.job_timeout_seconds)
    queues=[queue]
    if enabled(settings):
        from .export_jobs import QUEUE as export_queue
        queues.append(Queue(export_queue, connection=redis, serializer=JSONSerializer))
    from .document_jobs import processing_enabled
    if processing_enabled(settings):
        from .document_jobs import QUEUE as documents
        queues.append(Queue(documents,connection=redis,serializer=JSONSerializer))
    if settings.workflow_enabled:
        from .workflow_jobs import QUEUE as workflow_queue
        queues.append(Queue(workflow_queue,connection=redis,serializer=JSONSerializer))
    try:
        SafeWorker(queues, connection=redis, serializer=JSONSerializer,
                   log_job_description=False).work()
    finally:
        redis.close()


if __name__ == "__main__":
    main()
