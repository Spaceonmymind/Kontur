"""PostgreSQL job ledger doubles as an outbox. Redis carries only ID and attempt."""

import asyncio
import time
import logging
from uuid import uuid4

from fastapi import HTTPException
from rq import Queue
from rq.serializers import JSONSerializer
from sqlalchemy import create_engine, text
from rq.timeouts import JobTimeoutException

from . import clean_inputs, agent_inputs
from .config import load_settings
from .finance_adapter import calculate, digest, encode, snapshot
from .projects import project, writable
from .prototype_inputs import CASE as PROTOTYPE
from .research_inputs import Assumptions, CASE
from pydantic import ValidationError

QUEUE = "kontur-research"


def enabled(s):
    return s.environment == "production" or (
        s.environment == "test"
        and s.research_enabled
        and bool(s.research_owner)
        and s.database_url.get_secret_value().endswith("/kontur_test_f064")
        and s.redis_url.get_secret_value().endswith("/14")
    )


def reference_lab(settings):
    return (settings.environment == "test" and settings.reference_fixtures_enabled
            and not settings.prototype_finance_enabled and not settings.live_ai_polza_key)


def require_clean():
    raise HTTPException(422, {"state":"INSUFFICIENT_DATA", "required":clean_inputs.VERSION})


def start(conn, settings, owner, pid, vid, sid, key, case, assumptions=None, provenance=None, *,
          draft_revision=None):
    if draft_revision is not None and (case not in {CASE, PROTOTYPE} or assumptions is not None or provenance is not None):
        raise ValueError("Invalid saved draft calculation")
    if settings.environment == "production":
        if case != agent_inputs.CASE or not provenance or provenance.get("test_fixture") is not False:
            raise HTTPException(403)
    elif not enabled(settings) or str(owner) != settings.research_owner:
        raise HTTPException(403)
    if settings.environment != "production" and case in {CASE, clean_inputs.CASE, agent_inputs.CASE} and not settings.research_experiments_enabled:
        raise HTTPException(403)
    if case == PROTOTYPE and not settings.prototype_finance_enabled:
        raise HTTPException(403)
    row = project(conn, pid, owner, lock=True)
    params = dict(pid=pid, vid=vid, sid=sid, key=key, id=uuid4())
    existing = (
        conn.execute(
            text("""SELECT j.*,i.snapshot FROM calculation_jobs j JOIN calculation_inputs i ON i.job_id=j.id
        WHERE project_id=:pid AND request_key=:key"""),
            params,
        )
        .mappings()
        .first()
    )
    if existing:
        if (existing["version_id"], existing["scenario_id"], existing["snapshot"]["case"]) != (
            vid,
            sid,
            case,
        ):
            raise HTTPException(409)
        if assumptions is not None and existing["snapshot"].get("synthetic_inputs") != assumptions.model_dump(mode="json"):
            raise HTTPException(409)
        if existing["snapshot"].get("draft_revision") != draft_revision:
            raise HTTPException(409)
        if existing["snapshot"].get("workflow_provenance") != provenance:
            raise HTTPException(409)
        return existing["id"]
    if case == agent_inputs.CASE and (not sid or not isinstance(assumptions,agent_inputs.Mapped) or not provenance):
        require_clean()
    if case not in {clean_inputs.CASE, agent_inputs.CASE} and not reference_lab(settings):
        require_clean()
    if case == clean_inputs.CASE and (not sid or not isinstance(assumptions, clean_inputs.Inputs)):
        require_clean()
    writable(row)
    revision = conn.execute(
        text("SELECT project_revision FROM project_versions WHERE id=:vid AND project_id=:pid"),
        params,
    ).scalar()
    if revision is None:
        raise HTTPException(404)
    scenario_revision = None
    if sid:
        scenario_revision = conn.execute(
            text(
                "SELECT scenario_revision FROM version_scenarios WHERE version_id=:vid AND scenario_id=:sid"
            ),
            params,
        ).scalar()
        if scenario_revision is None:
            raise HTTPException(404)
    if case not in {CASE, PROTOTYPE, clean_inputs.CASE, agent_inputs.CASE} and (case == "baseline") != (sid is None):
        raise HTTPException(422)
    if draft_revision is not None:
        from .project_inputs import read, scope_params

        # The project lock also serializes writes to the selected draft.
        scope = scope_params(conn, pid, vid, "finance", sid)
        if case == PROTOTYPE:
            scope["scope"] = "prototype:" + scope["scope"]
        draft = read(conn, scope)
        if draft["revision"] != draft_revision:
            raise HTTPException(409, "Saved inputs changed")
        try:
            assumptions = draft["data"] if case == PROTOTYPE else Assumptions.model_validate(draft["data"])
        except ValidationError:
            raise HTTPException(422, "Complete all research inputs before calculation") from None
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:owner))"), {"owner": str(owner)})
    if (
        conn.execute(
            text("""SELECT count(*) FROM calculation_jobs j JOIN projects p ON p.id=j.project_id
        WHERE p.owner_id=:owner AND (j.state IN ('WAITING','RUNNING') OR j.created_at>now()-interval '1 minute')"""),
            {"owner": owner},
        ).scalar()
        >= 10
    ):
        raise HTTPException(429)
    try:
        snap = snapshot(settings, pid, vid, sid, case, revision, scenario_revision, assumptions)
    except clean_inputs.Incomplete as error:
        raise HTTPException(422, {"state":"INSUFFICIENT_DATA","missing":error.missing}) from None
    except ValueError as error:
        if case not in {PROTOTYPE, clean_inputs.CASE, agent_inputs.CASE}:
            raise
        raise HTTPException(422, str(error)) from None
    if draft_revision is not None:
        snap["draft_revision"] = draft_revision
    if provenance is not None:
        snap["workflow_provenance"] = provenance
        if case == agent_inputs.CASE and provenance.get("test_fixture") is False:
            snap["origin"] = "IFTP2_PROVIDER_RESEARCH"
    if case in {CASE, clean_inputs.CASE, agent_inputs.CASE}:
        from .auth import audit
        audit(conn, "calculation.research_created" if provenance and provenance.get("test_fixture") is False else "calculation.synthetic_created", owner, "calculation", params["id"])
    conn.execute(
        text("""INSERT INTO calculation_jobs(id,project_id,version_id,scenario_id,request_key)
         VALUES(:id,:pid,:vid,:sid,:key)"""),
        params,
    )
    conn.execute(
        text("INSERT INTO calculation_inputs VALUES(:id,:digest,CAST(:snap AS json))"),
        dict(id=params["id"], digest=digest(snap), snap=encode(snap)),
    )
    return params["id"]


def dispatch(engine, redis, settings):
    queue = Queue(QUEUE, connection=redis, serializer=JSONSerializer)
    with engine.begin() as conn:
        rows = conn.execute(
            text("""SELECT j.id,j.attempt FROM calculation_jobs j JOIN projects p ON j.project_id=p.id
            WHERE state IN ('WAITING','RUNNING') AND due<=now() AND (CAST(:owner AS uuid) IS NULL OR p.owner_id=:owner)
            ORDER BY due LIMIT 10 FOR UPDATE OF j SKIP LOCKED"""),
            dict(owner=None if settings.environment == 'production' else settings.research_owner),
        ).all()
        pending = []
        for jid, attempt in rows:
            if attempt >= 3:
                conn.execute(
                    text(
                        "UPDATE calculation_jobs SET state='FAILED',failure='INFRASTRUCTURE' WHERE id=:id"
                    ),
                    dict(id=jid),
                )
            else:
                conn.execute(
                    text("""UPDATE calculation_jobs SET state='WAITING',attempt=attempt+1,
                    due=now()+interval '90 seconds' WHERE id=:id"""),
                    dict(id=jid),
                )
                pending.append((str(jid), attempt + 1))
    for jid, n in pending:
        try:
            queue.enqueue(
                execute,
                jid,
                n,
                job_timeout=settings.job_timeout_seconds,
                ttl=85,
                result_ttl=0,
                failure_ttl=0,
            )
        except Exception:
            with engine.begin() as conn:
                conn.execute(
                    text("""UPDATE calculation_jobs SET due=now()+interval '5 seconds'
                    WHERE id=:id AND attempt=:n AND state='WAITING'"""),
                    dict(id=jid, n=n),
                )


async def pump(app):
    while True:
        try:
            await asyncio.to_thread(dispatch, app.state.engine, app.state.redis, app.state.settings)
        except Exception:
            logging.getLogger("kontur").warning("dispatch unavailable")
        await asyncio.sleep(1)


def execute(jid, n):
    s = load_settings()
    if not enabled(s):
        return
    engine = create_engine(s.database_url.get_secret_value(), hide_parameters=True)
    params = dict(id=jid, n=n, owner=None if s.environment == 'production' else s.research_owner)
    try:
        with engine.begin() as conn:
            snap = conn.execute(
                text("""UPDATE calculation_jobs j SET state='RUNNING',due=now()+interval '90 seconds'
                FROM calculation_inputs i,projects p WHERE j.id=:id AND j.attempt=:n AND j.state='WAITING'
                AND i.job_id=j.id AND p.id=j.project_id AND (CAST(:owner AS uuid) IS NULL OR p.owner_id=:owner) RETURNING i.snapshot,i.digest"""),
                params,
            ).first()
        if not snap:
            return
        try:
            if digest(snap.snapshot) != snap.digest:
                raise ValueError()
            begin = time.monotonic()
            result = calculate(s, snap.snapshot)
            engine_ms = round((time.monotonic()-begin)*1000, 3)
            payload = {k: encode(v) for k, v in result.items()}
        except JobTimeoutException:
            raise
        except Exception:
            with engine.begin() as conn:
                conn.execute(
                    text("""UPDATE calculation_jobs SET state='FAILED',failure='CALCULATION'
                    WHERE id=:id AND attempt=:n AND state='RUNNING'"""),
                    params,
                )
            return
        with engine.begin() as conn:
            if not conn.execute(
                text(
                    "SELECT 1 FROM calculation_jobs WHERE id=:id AND attempt=:n AND state='RUNNING' FOR UPDATE"
                ),
                params,
            ).scalar():
                return
            conn.execute(
                text("""INSERT INTO calculation_results(job_id,metrics,series,errors,trace)
                VALUES(:id,CAST(:metrics AS json),CAST(:series AS json),CAST(:errors AS json),CAST(:trace AS json))"""),
                dict(id=jid, **payload),
            )
            if snap.snapshot.get("case") == "iftp2_agent_research":
                from .workflow_state import event
                event(conn, snap.snapshot["workflow_provenance"]["run"], "ENGINE_TIME",
                      data=dict(job=str(jid), ms=engine_ms))
            conn.execute(
                text("UPDATE calculation_jobs SET state=:state WHERE id=:id"),
                dict(id=jid, state="PARTIAL" if result["errors"] else "SUCCEEDED"),
            )
    finally:
        engine.dispose()
