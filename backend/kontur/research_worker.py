"""Consume only web-research work from the opt-in egress container."""

import logging

from redis import Redis
from rq import Queue
from rq.serializers import JSONSerializer

from .config import load_settings
from .logging import configure_logging
from .research_jobs import QUEUE
from .worker import SafeWorker


def main():
    settings = load_settings()
    if not settings.web_research_available():
        raise SystemExit("Web research disabled")
    configure_logging(settings.log_level)
    logging.getLogger("rq.worker").disabled = True
    with Redis.from_url(settings.redis_url.get_secret_value(), socket_connect_timeout=2) as redis:
        queue = Queue(QUEUE, connection=redis, serializer=JSONSerializer)
        SafeWorker(
            [queue], connection=redis, serializer=JSONSerializer, log_job_description=False
        ).work()


if __name__ == "__main__":
    main()
