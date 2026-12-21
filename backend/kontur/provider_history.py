"""Receipt checks never settle a hold, resubmit a prompt or create a model input."""

from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import create_engine, text

from .workflow_state import event


def lookup(client, call):
    start = call.created_at
    remote = call.details.get("provider_response_id")
    response = client.get(
        "history/generations",
        params=dict(
            requestType="chat",
            limit=100,
            dateFrom=(start - timedelta(seconds=10)).isoformat(),
            dateTo=(start + timedelta(minutes=10)).isoformat(),
        ),
    )
    response.raise_for_status()
    rows = response.json()["items"]
    candidates = []
    for item in rows:
        if item.get("model") != call.model:
            continue
        if remote:
            if remote == item.get("id"):
                candidates.append(item)
        elif abs((datetime.fromisoformat(item["createdAt"]) - start).total_seconds()) <= 5:
            candidates.append(item)
    if len(candidates) != 1 or (not remote and len(rows) >= 100):
        return dict(match="unresolved")
    item = candidates[0]
    if not remote:
        return dict(match="possible")
    result = dict(match="exact")
    if item.get("status") in ("completed", "failed", "pending"):
        result["status"] = item["status"]
    if item.get("cost") is not None:
        cost = Decimal(str(item["cost"]))
        if cost.is_finite() and 0 <= cost <= 1000000000:
            result["cost"] = str(cost)
    return result


def reconcile(call_id):
    from .ai_gateway import Polza
    from .config import load_settings

    settings = load_settings()
    if (
        settings.browser_mock_ai
        or not settings.live_ai_polza_key
        or not settings.live_ai_polza_proxy
    ):
        return
    engine = create_engine(settings.database_url.get_secret_value(), hide_parameters=True)
    try:
        with engine.connect() as conn:
            call = conn.execute(
                text("""select w.id,w.owner_id,a.model,a.created_at,a.details
             from ai_calls a join workflows w on w.id::text=a.workflow
             where a.id=:call and a.status='UNKNOWN' and a.route='pilot'
             and a.user_key=w.owner_id::text and a.project_key=w.project_id::text
             and w.name in ('project_analysis','project_dialogue')"""),
                dict(call=call_id),
            ).first()
        if not call or (settings.environment != "production" and str(call.owner_id) != settings.research_owner):
            return
        import httpx

        try:
            with Polza(
                settings.live_ai_polza_key.get_secret_value(), proxy=settings.live_ai_polza_proxy
            ).client as client:
                result = lookup(client, call)
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, InvalidOperation):
            result = dict(match="unavailable")
        with engine.begin() as conn:
            event(conn, call.id, "PROVIDER_HISTORY", data=dict(call=call_id, **result))
    finally:
        engine.dispose()


def schedule(engine, redis):
    """Bounded, asynchronous GETs on the egress-enabled worker only."""
    from .workflow_jobs import QUEUE
    from rq import Queue
    from rq.serializers import JSONSerializer

    with engine.connect() as conn:
        ids = (
            conn.execute(
                text("""select id from ai_calls a
          where status='UNKNOWN' and route='pilot' and details->>'history_check'='true'
          and created_at>now()-interval '24 hours'
          and (select count(*) from workflow_events e where e.workflow_id::text=a.workflow
               and event='PROVIDER_HISTORY' and e.data->>'call'=a.id)<3
          and not exists(select 1 from workflow_events e where e.workflow_id::text=a.workflow
            and event='PROVIDER_HISTORY' and e.data->>'call'=a.id and e.data->>'match'='exact'
            and e.data->>'status' in ('completed','failed'))
          order by created_at desc limit 4""")
            )
            .scalars()
            .all()
        )
    for key in ids:
        if redis.set("kontur:check:" + key, "1", nx=True, ex=120):
            Queue(QUEUE, connection=redis, serializer=JSONSerializer).enqueue(
                reconcile, key, job_timeout=35, ttl=60, result_ttl=0, failure_ttl=0
            )


def interrupt(conn, row, step):
    """Called under the workflow lock only on expiry, never on a live lease."""
    if row["name"] not in ("project_analysis", "project_dialogue"):
        return False
    return bool(
        conn.execute(
            text("""update ai_calls a set status='UNKNOWN',
        details=details || '{"error":"WORKER_INTERRUPTED","history_check": true}'::jsonb
        where a.workflow=:w and a.status='RUNNING' and a.route='pilot'
          and a.user_key=:u and a.project_key=:p and
          (a.details#>>'{configuration,role}'=:step or a.id=(select token::text from workflow_steps
          where workflow_id=:run and name=:step)) returning a.id"""),
            dict(
                w=str(row["id"]),
                run=row["id"],
                step=step,
                p=str(row["project_id"]),
                u=str(row["owner_id"]),
            ),
        ).first()
    )
