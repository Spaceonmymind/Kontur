import logging

from rq import get_current_job

logger = logging.getLogger("kontur")


def smoke_task(fail: bool = False) -> dict:
    job = get_current_job()
    task_id = job.id if job else None
    logger.info("smoke", extra={"component": "worker", "event": "smoke_started", "task_id": task_id})
    if fail:
        logger.warning("smoke", extra={"component": "worker", "event": "smoke_failed",
                                       "task_id": task_id, "error_type": "SmokeFailure"})
        raise RuntimeError("technical smoke failure")
    logger.info("smoke", extra={"component": "worker", "event": "smoke_completed", "task_id": task_id})
    return {"status": "ok"}
