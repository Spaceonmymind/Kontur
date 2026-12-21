"""Platform observations. Project payloads are intentionally outside these queries."""

import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from redis.exceptions import RedisError
from rq import Queue, Worker
from rq.registry import FailedJobRegistry, StartedJobRegistry
from rq.serializers import JSONSerializer
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .auth import StrictModel, admin

router = APIRouter(prefix="/api/v1/admin", tags=["platform-admin"])

Category = Literal["security", "accounts", "gateway", "budgets"]
AUDIT = {
    "auth.login": ("security", "SUCCESS"),
    "auth.login_failed": ("security", "DENIED"),
    "auth.login_rate_limited": ("security", "DENIED"),
    "auth.logout": ("security", "SUCCESS"),
    "auth.password_changed": ("security", "SUCCESS"),
    "auth.session_revoked": ("security", "SUCCESS"),
    "auth.sessions_revoked": ("security", "SUCCESS"),
    "admin.bootstrap": ("accounts", "SUCCESS"),
    "admin.users_viewed": ("accounts", "SUCCESS"),
    "admin.user_blocked": ("accounts", "SUCCESS"),
    "admin.user_activated": ("accounts", "SUCCESS"),
    "admin.sessions_revoked": ("accounts", "SUCCESS"),
    "admin.ai_catalog": ("gateway", "SUCCESS"),
    "admin.ai_prompt": ("gateway", "SUCCESS"),
    "admin.ai_role": ("gateway", "SUCCESS"),
    "admin.ai_budget": ("budgets", "SUCCESS"),
}


class AuditEvent(StrictModel):
    id: uuid.UUID
    actor_id: uuid.UUID | None
    event_type: str
    object_type: str | None
    object_id: uuid.UUID | None
    created_at: datetime
    category: Category
    outcome: Literal["SUCCESS", "DENIED"]


@router.get("/audit")
def audit_events(
    request: Request,
    category: Category | None = None,
    actor_id: uuid.UUID | None = None,
    action: str | None = Query(None, max_length=80),
    outcome: Literal["SUCCESS", "DENIED"] | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    actor=Depends(admin),
) -> list[AuditEvent]:
    events = [
        event for event, (group, result) in AUDIT.items()
        if (category is None or group == category) and (outcome is None or result == outcome)
        and (action is None or event == action)
    ]
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(text("""SELECT id,actor_id,event_type,object_type,object_id,created_at
            FROM audit_events WHERE event_type=ANY(:events)
            AND (CAST(:actor AS uuid) IS NULL OR actor_id=:actor)
            AND (CAST(:since AS timestamptz) IS NULL OR created_at>=:since)
            AND (CAST(:until AS timestamptz) IS NULL OR created_at<:until)
            ORDER BY created_at DESC,id LIMIT :limit OFFSET :offset"""),
            dict(events=events, actor=actor_id, since=since, until=until,
                 limit=limit, offset=offset)).mappings()
        return [AuditEvent(**row, category=AUDIT[row["event_type"]][0],
                           outcome=AUDIT[row["event_type"]][1]) for row in rows]


QueueName = Literal["kontur-technical", "kontur-research", "kontur-documents",
                    "kontur-web-research", "kontur-workflow"]


class QueueStatus(StrictModel):
    name: QueueName
    waiting: int
    started: int
    failed: int
    workers: int


class Signal(StrictModel):
    service: str
    status: Literal["HEALTHY", "DEGRADED", "UNAVAILABLE", "UNKNOWN"]
    version: str | None = None
    signal: str


class Observation(StrictModel):
    checked_at: datetime
    services: list[Signal]
    queues: list[QueueStatus]


@router.get("/operations")
def operations(request: Request, actor=Depends(admin)) -> Observation:
    state = request.app.state
    services = [Signal(service="FastAPI", status="HEALTHY", version=request.app.version,
                       signal="platform API response")]
    queues = []
    try:
        with state.engine.connect() as conn:
            version = conn.execute(text("SHOW server_version")).scalar_one()
        services.append(Signal(service="PostgreSQL", status="HEALTHY", version=version,
                               signal="database query"))
    except SQLAlchemyError:
        services.append(Signal(service="PostgreSQL", status="UNAVAILABLE", signal="database query failed"))
    redis_ready = False
    try:
        state.redis.ping()
        redis_ready = True
        workers = Worker.all(connection=state.redis, serializer=JSONSerializer)
        now = datetime.now(timezone.utc)
        for name in ("kontur-technical", "kontur-research", "kontur-documents",
                     "kontur-web-research", "kontur-workflow"):
            queue = Queue(name, connection=state.redis, serializer=JSONSerializer)
            queues.append(QueueStatus(
                name=name, waiting=queue.count, started=StartedJobRegistry(queue=queue).get_job_count(cleanup=False),
                failed=FailedJobRegistry(queue=queue).get_job_count(cleanup=False),
                workers=sum(name in w.queue_names() and w.last_heartbeat is not None
                            and (now - w.last_heartbeat).total_seconds() <= w.worker_ttl for w in workers),
            ))
        worker_status = "HEALTHY" if any(q.workers for q in queues) else "DEGRADED"
    except RedisError:
        queues = []
        worker_status = "UNKNOWN"
    services.append(Signal(service="Redis", status="HEALTHY" if redis_ready else "UNAVAILABLE", signal="PING"))
    services.append(Signal(service="RQ", status=worker_status, signal="worker heartbeats and queue registrations"))
    observed = {q.name: q.workers for q in queues}
    from .calculation_service import enabled
    research_mode = enabled(state.settings) and state.settings.environment == "test"
    for service, configured, queue in (
        ("Financial Engine", enabled(state.settings), "kontur-research"),
        ("Document Processing", state.settings.document_processing and not research_mode, "kontur-documents"),
        ("Web Research", state.settings.web_research_enabled and not research_mode, "kontur-web-research"),
        ("Workflow Orchestrator", state.settings.workflow_enabled, "kontur-workflow"),
    ):
        status = "UNKNOWN" if not configured or queue not in observed else (
            "HEALTHY" if observed[queue] else "DEGRADED"
        )
        services.append(Signal(service=service, status=status,
                               signal="queue heartbeat" if configured else "disabled in current profile"))
    services.append(Signal(service="AI Gateway", status="UNKNOWN", signal="no live generation probe"))
    return Observation(checked_at=datetime.now(timezone.utc), services=services, queues=queues)


JobKind = Literal["document", "research", "calculation", "workflow", "workflow_step"]


class Job(StrictModel):
    kind: JobKind
    id: str
    workflow_id: uuid.UUID | None
    state: str
    created_at: datetime
    expired: bool
    elapsed_seconds: int | None
    has_error: bool


@router.get("/jobs")
def jobs(
    request: Request,
    kind: JobKind | None = None,
    state: str | None = Query(None, max_length=32),
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    actor=Depends(admin),
) -> list[Job]:
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(text("""WITH observed AS (
            SELECT 'document' AS kind,id::text,NULL::uuid AS workflow_id,state,created_at,
                   state='RUNNING' AND due<clock_timestamp() AS expired,
                   NULL::int AS elapsed_seconds,error IS NOT NULL AS has_error FROM document_runs
            UNION ALL
            SELECT 'research',id::text,NULL,state,created_at,state='RUNNING' AND due<clock_timestamp(),
                   extract(epoch FROM finished_at-created_at)::int,error IS NOT NULL FROM web_research_jobs
            UNION ALL
            SELECT 'calculation',id::text,NULL,state,created_at,state='RUNNING' AND due<clock_timestamp(),
                   NULL,failure IS NOT NULL FROM calculation_jobs
            UNION ALL
            SELECT 'workflow',id::text,id,state,created_at,
                   state IN ('QUEUED','RUNNING') AND coalesce(deadline<clock_timestamp(),false),
                   NULL,state='FAILED' FROM workflows
            UNION ALL
            SELECT 'workflow_step',s.token::text,s.workflow_id,s.state,w.created_at,
                   s.state='RUNNING' AND s.due<clock_timestamp(),NULL,s.error IS NOT NULL
            FROM workflow_steps s JOIN workflows w ON w.id=s.workflow_id
        ) SELECT * FROM observed WHERE (CAST(:kind AS text) IS NULL OR kind=:kind)
          AND (CAST(:state AS text) IS NULL OR state=:state)
          ORDER BY created_at DESC,kind,id LIMIT :limit OFFSET :offset"""),
            dict(kind=kind, state=state, limit=limit, offset=offset)).mappings()
        return [Job(**row) for row in rows]
