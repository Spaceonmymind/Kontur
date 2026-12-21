"""Internal CLI, deliberately not exposed via HTTP."""
import argparse
import time

from redis import Redis
from rq import Queue, Retry
from rq.serializers import JSONSerializer

from kontur.config import load_settings
from tasks import smoke_task


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fail", action="store_true")
    args = parser.parse_args()
    settings = load_settings()
    redis = Redis.from_url(settings.redis_url.get_secret_value(), socket_connect_timeout=2)
    queue = Queue("kontur-technical", connection=redis, serializer=JSONSerializer)
    job = queue.enqueue(smoke_task, fail=args.fail, job_timeout=settings.job_timeout_seconds,
                        retry=Retry(max=settings.job_max_retries) if settings.job_max_retries else None)
    print(f"task_id={job.id}")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        job.refresh()
        status = job.get_status(refresh=False)
        if status in {"finished", "failed"}:
            print(f"status={status}")
            if status == "failed" and args.fail and (job.retries_left or 0) != 0:
                raise SystemExit("failure did not exhaust retries")
            if status == "finished":
                print(f"result={job.result}")
            redis.close()
            if (status == "failed") != args.fail:
                raise SystemExit(1)
            return
        time.sleep(0.25)
    redis.close()
    raise SystemExit("smoke task timed out")


if __name__ == "__main__":
    main()
