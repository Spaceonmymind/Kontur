"""Transactional step claims and bounded RQ delivery."""

import asyncio
import logging
from types import SimpleNamespace

from rq import Queue
from rq.serializers import JSONSerializer
from sqlalchemy import create_engine, text

from .config import load_settings
from .projects import project
from .workflow_executors import Blocked, EXECUTORS, Waiting
from .workflow_state import (
    STEP_FINAL,
    TERMINAL,
    encode,
    event,
    graph,
    lock,
    steps,
    sync,
    transition,
)

QUEUE = "kontur-workflow"


def job_seconds(name, definition):
    if name == "project_analysis":
        from .workflow_live import ANALYSIS_JOB_SECONDS
        return ANALYSIS_JOB_SECONDS * (2 if definition.max_ai_calls == 21 else 1)
    if name == "project_dialogue":
        from .workflow_live import CHAT_JOB_SECONDS
        return CHAT_JOB_SECONDS
    return 25


def result_limit(row, definition):
    # The internal analysis retains three layers: authors, review and investment.
    # This never increases the per-step input or provider prompt limits.
    limit = definition.context_bytes
    return 3 * limit if row["name"] == "project_analysis" else limit


QUEUE_LIMIT = 410


def queue_expired(conn, run, name):
    # The admission clock starts once, even across redis errors and slot contention.
    return conn.execute(text("""select clock_timestamp() >=
        min(created_at)+make_interval(secs=>:limit)
        from workflow_events where workflow_id=:id and step=:name and event='QUEUED'"""),
        dict(id=run,name=name,limit=QUEUE_LIMIT)).scalar()


def dispatch(engine, redis):
    pending = []
    with engine.begin() as conn:
        ids = (
            conn.execute(
                text("""SELECT w.id FROM workflows w WHERE w.state NOT IN
            ('CREATED','SUCCEEDED','PARTIAL','FAILED','CANCELLED','BLOCKED')
            AND (deadline<=clock_timestamp() OR EXISTS (
                SELECT 1 FROM workflow_steps s WHERE s.workflow_id=w.id
                AND s.state IN ('QUEUED','RUNNING','WAITING_FOR_INPUT') AND s.due<=clock_timestamp()))
            ORDER BY created_at LIMIT 24 FOR UPDATE SKIP LOCKED""")
            )
            .scalars()
            .all()
        )
        for run in ids:
            row = lock(conn, run)
            definition = graph(conn, row)
            sync(conn, row, definition)
            due = conn.execute(
                text("""SELECT name,attempt,state,delivery,polling FROM workflow_steps WHERE workflow_id=:id
                AND state IN ('QUEUED','RUNNING','WAITING_FOR_INPUT') AND due<=clock_timestamp()
                ORDER BY name"""),
                dict(id=run),
            ).all()
            active = sum(s["state"] in ("QUEUED", "RUNNING") for s in steps(conn, run).values())
            for step in due:
                if step.state == "WAITING_FOR_INPUT" and active >= definition.parallelism:
                    continue
                if conn.execute(
                    text("SELECT clock_timestamp()>=:deadline"), dict(deadline=row["deadline"])
                ).scalar():
                    transition(conn, run, step.name, "BLOCKED", error="DEADLINE")
                    continue
                attempt = step.attempt
                delivery = max(step.delivery, step.attempt) + 1
                analysis = row["name"] in ("project_analysis", "project_dialogue")
                if (analysis and step.state=="QUEUED" and not attempt and not step.polling
                        and queue_expired(conn,run,step.name)):
                    transition(conn,run,step.name,"FAILED",error="QUEUE_TIMEOUT")
                    continue
                params = dict(queue_seconds=QUEUE_LIMIT if analysis else 60, id=run, step=step.name, attempt=attempt, delivery=delivery)
                # Redelivery only for pure replay or a deterministic batch with stable job keys.
                safe = analysis and row["name"] == "project_analysis" and any(
                    getattr(s.executor, "prompt", None) == "iftp2_saved_response"
                    for s in definition.steps
                ) and conn.execute(text("""SELECT EXISTS(SELECT 1 FROM workflow_events
                    WHERE workflow_id=:id AND event='PROJECT_ANALYSIS_CONTEXT'
                    AND data->>'test_fixture'='true' AND data->'snapshot' ? 'iftp2')"""), params).scalar()
                if analysis and step.state=="RUNNING":
                    from .provider_history import interrupt
                    if interrupt(conn,row,step.name):
                        transition(conn,run,step.name,"BLOCKED",error="AI_UNKNOWN")
                        continue
                    # A saved success is replayed with the original immutable key.
                    # Never create a new paid delivery on worker expiry.
                    if attempt==1 and conn.execute(text("""select exists(
                        select 1 from workflow_steps s join ai_calls a on a.id=s.token::text
                        join review_call_results r on r.call_id=a.id where s.workflow_id=:id
                        and s.name=:step and a.workflow=s.workflow_id::text and a.status='SUCCEEDED'
                        and a.route='pilot')"""),params).scalar():
                        safe=True
                if not step.polling and attempt >= (2 if safe else definition.retries + 1):
                    transition(conn, run, step.name, "FAILED", error="ATTEMPT_LIMIT")
                    continue
                conn.execute(
                    text("""UPDATE workflow_steps SET state='QUEUED',attempt=:attempt,delivery=:delivery,
                    due=clock_timestamp()+make_interval(secs=>:queue_seconds)
                    WHERE workflow_id=:id AND name=:step"""),
                    params,
                )
                if step.state == "WAITING_FOR_INPUT":
                    active += 1
                event(conn, run, "DISPATCH", step.name, data={"attempt": attempt})
                pending.append((str(run), step.name, delivery, analysis, job_seconds(row["name"], definition)))
            sync(conn, lock(conn, run), definition)
    queue = Queue(QUEUE, connection=redis, serializer=JSONSerializer)
    for run, name, attempt, analysis, timeout in pending:
        try:
            queue.enqueue(
                execute, run, name, attempt, job_timeout=timeout, ttl=390 if analysis else 20, result_ttl=0, failure_ttl=0
            )
        except Exception:
            with engine.begin() as conn:
                row = lock(conn, run)
                if row["state"] in TERMINAL:
                    continue
                conn.execute(
                    text("""UPDATE workflow_steps SET due=clock_timestamp()+interval '3 seconds'
                    WHERE workflow_id=:id AND name=:step AND delivery=:attempt AND state='QUEUED'"""),
                    dict(id=run, step=name, attempt=attempt),
                )
                event(conn, run, "DELIVERY_UNAVAILABLE", name)


async def pump(app):
    from .provider_history import schedule
    tick=0
    while True:
        try:
            await asyncio.to_thread(dispatch, app.state.engine, app.state.redis)
            tick=(tick+1)%40
            if not tick and not app.state.settings.browser_mock_ai:
                await asyncio.to_thread(schedule,app.state.engine,app.state.redis)
        except Exception:
            logging.getLogger("kontur").warning("workflow dispatch unavailable")
        await asyncio.sleep(0.5)


def execute(run, name, attempt):
    settings = load_settings()
    if not settings.workflow_enabled:
        return
    engine = create_engine(settings.database_url.get_secret_value(), hide_parameters=True)
    params = dict(id=run, step=name, attempt=attempt)
    try:
        with engine.begin() as conn:
            row = lock(conn, run)
            if not row or row["state"] in TERMINAL:
                return
            project(conn, row["project_id"], row["owner_id"])
            definition = graph(conn, row)
            sync(conn, row, definition)
            current = steps(conn, run)
            slot = current.get(name)
            if not slot or slot["state"] != "QUEUED" or slot["delivery"] != attempt:
                return
            if (row["name"] in ("project_analysis","project_dialogue") and not slot["attempt"]
                    and not slot["polling"] and queue_expired(conn,run,name)):
                transition(conn,run,name,"FAILED",error="QUEUE_TIMEOUT")
                sync(conn,lock(conn,run),definition)
                return
            step = next(s for s in definition.steps if s.name == name)
            if hasattr(step.executor, "role"):
                # Claims are serialized only for admission, never across provider I/O.
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('kontur.workflow.admission'))"))
                active = conn.execute(text("""SELECT count(*) FROM workflow_steps s
                    JOIN workflows w ON w.id=s.workflow_id
                    JOIN workflow_definitions d ON d.project_id=w.project_id
                      AND d.name=w.name AND d.version=w.version
                    WHERE s.state='RUNNING' AND EXISTS (
                      SELECT 1 FROM jsonb_array_elements(d.graph->'steps') item
                      WHERE item->>'name'=s.name AND item->'executor' ? 'role')""")).scalar_one()
                if active >= settings.workflow_provider_slots:
                    conn.execute(text("""UPDATE workflow_steps SET due=clock_timestamp()+interval '1 second'
                        WHERE workflow_id=:id AND name=:step"""), params)
                    return
            from .workflow_live import LEASE_MARGIN
            timeout = job_seconds(row["name"], definition)
            params["lease"] = timeout + (LEASE_MARGIN if timeout > 190 else 20)
            transition(conn, run, name, "RUNNING")
            conn.execute(
                text("""UPDATE workflow_steps SET attempt=attempt+CASE WHEN polling THEN 0 ELSE 1 END,due=now()+make_interval(secs=>:lease)
                WHERE workflow_id=:id AND name=:step"""),
                params,
            )
            inputs = {key: current[key]["result"] for key in step.needs}
        env = SimpleNamespace(
            engine=engine,
            settings=settings,
            row=row,
            definition=definition,
            limit=min(2000, definition.context_bytes),
            inputs=inputs,
            token=slot["token"],
        )
        state, result, error = "SUCCEEDED", None, None
        try:
            if len(encode(inputs).encode()) > definition.context_bytes:
                raise Blocked("CONTEXT_LIMIT")
            result = EXECUTORS[step.executor.kind](env, step.executor)
        except Waiting:
            state = "WAITING_FOR_INPUT"
        except Blocked as exc:
            state, error = "BLOCKED", str(exc)
        except Exception:
            state, error = "FAILED", "EXECUTOR_FAILED"
        with engine.begin() as conn:
            row = lock(conn, run)
            if row["state"] in TERMINAL:
                return
            current = steps(conn, run)
            slot = current[name]
            if (
                slot["state"] in STEP_FINAL
                or slot["state"] != "RUNNING"
                or slot["delivery"] != attempt
            ):
                return
            if result is not None:
                used = sum(
                    len(encode(s["result"]).encode())
                    for s in current.values()
                    if s["result"] is not None
                )
                if used + len(encode(result).encode()) > result_limit(row, definition):
                    state, result, error = "BLOCKED", None, "CONTEXT_LIMIT"
            # Admission was refused before dispatch. Defer once (never retry a sent call).
            if (error == "CIRCUIT_OPEN" and step.executor.kind == "controlled_opinion"
                and not slot["polling"] and not conn.execute(text("""select exists(
                    select 1 from ai_calls where workflow=:w and details#>>'{configuration,role}'=:role)"""),
                    dict(w=str(run), role=name)).scalar()):
                state, error = "WAITING_FOR_INPUT", "CIRCUIT_COOLDOWN"
            transition(conn, run, name, state, result=result, error=error)
            if state == "WAITING_FOR_INPUT":
                params["poll"] = 121 if error == "CIRCUIT_COOLDOWN" else 1 if name=="scenarios" and any(
                    getattr(s.executor, "prompt", None)=="iftp2_saved_response" for s in definition.steps
                ) else 5
                conn.execute(
                    text("""UPDATE workflow_steps SET polling=true,due=now()+make_interval(secs=>:poll)
                    WHERE workflow_id=:id AND name=:step"""),
                    params,
                )
            sync(conn, row, definition)
    finally:
        engine.dispose()
