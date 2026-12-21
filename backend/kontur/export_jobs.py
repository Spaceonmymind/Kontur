"""PostgreSQL export outbox. Redis messages carry only an opaque UUID."""

import asyncio
import hashlib
import logging
import os
import tempfile
from uuid import UUID

from redis.exceptions import RedisError
from rq import Queue
from rq.serializers import JSONSerializer
from sqlalchemy import create_engine, text

from .config import load_settings
from .export_templates import CONTRACT, TEMPLATES, render
from .finance_adapter import digest

QUEUE = "kontur-exports"
logger = logging.getLogger("kontur")


def path(root, eid):
    parent = root.resolve() / "exports"
    target = parent / UUID(str(eid)).hex
    if parent.is_symlink() or target.is_symlink():
        raise OSError("invalid path")
    return target


def verified(root, eid, size, sha):
    with os.fdopen(os.open(path(root, eid), os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        data = stream.read(size + 1)
    if len(data) != size or hashlib.sha256(data).hexdigest() != sha:
        raise OSError("integrity")
    return data


def publish(root, eid, data):
    target = path(root, eid)
    target.parent.mkdir(mode=0o700, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".export-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, target)
        fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def dispatch(engine, redis):
    queue = Queue(QUEUE, connection=redis, serializer=JSONSerializer)
    with engine.begin() as conn:
        conn.execute(text("""UPDATE export_jobs SET state='FAILED',error='WORKER_TIMEOUT',finished_at=clock_timestamp()
            WHERE state='RUNNING' AND due<clock_timestamp()"""))
        jobs = conn.execute(text("""SELECT id FROM export_jobs WHERE state='WAITING' AND due<=clock_timestamp()
            ORDER BY created_at,id LIMIT 10 FOR UPDATE SKIP LOCKED""")).scalars().all()
        for eid in jobs:
            try:
                queue.enqueue(process, str(eid), job_timeout=55, ttl=50, result_ttl=0, failure_ttl=0)
            except RedisError:
                break
            conn.execute(text("UPDATE export_jobs SET due=clock_timestamp()+interval '60 seconds' WHERE id=:id"),
                         {"id": eid})


def process(eid):
    settings = load_settings()
    from .calculation_service import enabled
    if not enabled(settings):
        return
    eid = UUID(eid)
    engine = create_engine(settings.database_url.get_secret_value(), hide_parameters=True, pool_pre_ping=True)
    try:
        with engine.begin() as conn:
            row = conn.execute(text("""UPDATE export_jobs SET state='RUNNING',
                due=clock_timestamp()+interval '65 seconds'
                WHERE id=:id AND state='WAITING'
                AND (CAST(:owner AS uuid) IS NULL OR owner_id=:owner)
                AND EXISTS (SELECT 1 FROM projects p WHERE p.id=export_jobs.project_id
                            AND p.owner_id=export_jobs.owner_id)
                RETURNING snapshot,digest,format,template,created_at"""),
                dict(id=eid, owner=None if settings.environment=="production" else UUID(settings.research_owner))).mappings().one_or_none()
        if row is None:
            return
        try:
            if digest(row["snapshot"]) != row["digest"] or row["template"] not in (
                TEMPLATES[row["format"]], *(("research-workbook/1", "financial-report/2") if row["format"] == "xlsx" else ())
            ) or row["template"] != row["snapshot"].get("template") or (
                row["snapshot"]["contract"] != CONTRACT
            ):
                raise ValueError("invalid snapshot")
            snapshot = {**row["snapshot"], "generated": row["created_at"].isoformat()}
            data = render(row["format"], snapshot)
            with engine.begin() as conn:
                active = conn.execute(text("""SELECT id FROM export_jobs WHERE id=:id AND state='RUNNING'
                    AND due>clock_timestamp() FOR UPDATE"""), {"id": eid}).scalar_one_or_none()
                if active:
                    publish(settings.storage_root, eid, data)
                    conn.execute(text("""UPDATE export_jobs SET state='READY',size_bytes=:size,
                        sha256=:sha,finished_at=clock_timestamp() WHERE id=:id"""),
                        dict(id=eid, size=len(data), sha=hashlib.sha256(data).hexdigest()))
        except Exception as exc:
            with engine.begin() as conn:
                conn.execute(text("""UPDATE export_jobs SET state='FAILED',error='EXPORT_FAILED',
                    finished_at=clock_timestamp() WHERE id=:id AND state='RUNNING'"""), {"id": eid})
            logger.warning("export", extra={"event": "export_failed", "task_id": str(eid),
                                            "error_type": type(exc).__name__})
    finally:
        engine.dispose()


async def pump(app):
    while True:
        try:
            await asyncio.to_thread(dispatch, app.state.engine, app.state.redis)
        except Exception as exc:
            logger.warning("export", extra={"event": "export_dispatch_failed", "error_type": type(exc).__name__})
        await asyncio.sleep(.5)
