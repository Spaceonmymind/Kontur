"""Owner-scoped read model, derived only from persisted records."""

from sqlalchemy import text
from .workflow_state import steps, STEP_FINAL, TERMINAL


def issue(status, details):
    http = details.get("http_status")
    error = details.get("error") or ""
    if http == 429:
        return "RATE_LIMIT"
    if http == 503:
        return "SERVICE_UNAVAILABLE"
    if "Timeout" in error or "TIMEOUT" in error:
        return "TIMEOUT"
    if status == "INVALID":
        return "INVALID_RESPONSE"
    if "Connect" in error or "Network" in error:
        return "NETWORK"
    return error or status


def outcome(s):
    missing = {k: v["error"] for k, v in (s.get("metrics") or {}).items() if v.get("error")}
    expected = {
        "PP": {"NO_SOLUTION"},
        "XIRR": {"NO_SOLUTION", "UNCONFIRMED_METHODOLOGY", "MULTIPLE_ROOTS"},
    }
    if "INV_XIRR" in (s.get("metrics") or {}):
        expected.update(DPP={"NO_SOLUTION"},INV_XIRR=expected["XIRR"]|{"NOT_APPLICABLE"},
            INV_NPV={"NOT_APPLICABLE"},PI={"NOT_APPLICABLE"},ROI={"NOT_APPLICABLE"})
    diagnostic = bool(missing) and all(v in expected.get(k, set()) for k, v in missing.items())
    return dict(
        job=s["id"],
        stored_state=s["state"],
        unavailable=missing,
        technical="COMPLETED"
        if s["state"] == "SUCCEEDED" or s["state"] == "PARTIAL" and diagnostic
        else s["state"],
        npv=(s.get("metrics") or {}).get("NPV", {}).get("value"),
    )


def read(conn, row):
    run = row["id"]
    slots = steps(conn, run)
    events = conn.execute(
        text("""select step,event,created_at,data from workflow_events
        where workflow_id=:id order by id"""),
        dict(id=run),
    ).all()
    calls = conn.execute(
        text("""select status,charged,reserved,coalesce(details,'{}'::jsonb) as details from ai_calls
        where workflow=:run and project_key=:pid order by attempt_order"""),
        dict(run=str(run), pid=str(row["project_id"])),
    ).all()
    now = conn.execute(text("select clock_timestamp()")).scalar_one()
    from .workflow_jobs import QUEUE_LIMIT
    stages = []
    for name, s in slots.items():
        history = [e for e in events if e.step == name]
        reused = any(e.event == "REUSED" for e in history)
        r = s["result"] or {}
        why = s["error"] or r.get("technical_error") or r.get("error") or r.get("reason")
        state = s["state"]
        if r.get("status") == "UNAVAILABLE" or why == "CIRCUIT_OPEN":
            state = "RETRY_REQUIRED"
        elif why in ("INSUFFICIENT_DATA","EMPTY_PROPOSAL","INVALID_PROPOSAL") or r.get("status") == "INSUFFICIENT_DATA":
            state = "WAITING_FOR_INPUT"
        elif state == "BLOCKED" and not why:
            state = "DEPENDENCY_BLOCKED"
        elif (why or r.get("status") == "TECHNICAL_ERROR") and state == "SUCCEEDED":
            state = "PARTIAL"
        begin = next((e.created_at for e in history if e.event == "RUNNING"), None)
        finish = next((e.created_at for e in reversed(history) if e.event in STEP_FINAL), None)
        queue = next((e.created_at for e in history if e.event == "QUEUED"), None)
        stages.append(
            dict(
                name=name,
                state=state,
                severity=("WARNING" if state=="PARTIAL" and r.get("kind")=="market_unavailable"
                          else "CRITICAL" if r.get("missing") or why in ("INTEGRITY","UNAUTHORIZED","ACCESS_DENIED")
                          else "RECOVERABLE" if why or state=="FAILED" else None),
                reason=why,
                started=begin,
                finished=finish,
                duration_s=max(0, ((finish or now) - begin).total_seconds()) if begin else None,
                queue_limit=QUEUE_LIMIT if s["state"]=="QUEUED" and not s["attempt"] and not s["polling"] else None,
                queue_s=max(0, ((begin or now) - queue).total_seconds()) if queue else None,
                attempts=s["attempt"],
                reused=reused,
                profile=r.get("profile") if r.get("kind") in {"saved_response","controlled_opinion"} else None,
            )
        )
    batch = slots.get("scenarios", {}).get("result") or {}
    end = next((e.created_at for e in reversed(events) if not e.step and e.event in TERMINAL), None)
    ai = [
        dict(
            role=(c.details.get("configuration") or {}).get("role"),
            status=c.status,
            reason=issue(c.status, c.details),
            cost=c.charged,
            **{
                k: c.details.get(k)
                for k in (
                    "prompt_tokens",
                    "completion_tokens",
                    "provider_ms",
                    "validation_ms",
                    "duration_ms",
                    "http_status",
                )
            },
        )
        for c in calls
    ]
    results = []
    for scenario in batch.get("scenarios", []):
        if not isinstance(scenario, dict) or not scenario.get("id"):
            continue
        record = conn.execute(
            text("""select r.errors from calculation_jobs j join calculation_results r
            on r.job_id=j.id where j.project_id=:pid and j.id::text=:job"""),
            dict(pid=row["project_id"], job=str(scenario["id"])),
        ).first()
        if not record:
            continue
        view = outcome(scenario)
        view["errors"] = record.errors
        expected = {"ОФР + ОДДС!D54": "XIRR", "ОФР + ОДДС!D55": "PP"}
        if "INV_XIRR" in scenario.get("metrics",{}):
            from financial_engine.profile22 import NAMES
            expected={f"ОФР + ОДДС!D{i}":k for i,k in enumerate(NAMES,53)}
        if len(record.errors)!=len(view["unavailable"]) or any(
            not isinstance(e, dict)
            or not e.get("code")
            or view["unavailable"].get(expected.get(e.get("address"))) != e["code"]
            for e in record.errors
        ):
            view["technical"] = scenario["state"]
        results.append(view)
    return dict(
        state=row["state"],
        started=row["created_at"],
        finished=end,
        duration_s=((end or now) - row["created_at"]).total_seconds(),
        steps=stages,
        completed=sum(t["state"] == "SUCCEEDED" for t in stages),
        total=len(stages),
        reused=sum(t["reused"] for t in stages),
        calls=ai,
        call_count=len(ai),
        charged_rub=sum(c.charged for c in calls if c.charged is not None),
        unknown=sum(c.status == "UNKNOWN" for c in calls),
        unknown_reserved_rub=sum(
            c.reserved for c in calls if c.status == "UNKNOWN" and c.charged is None
        ),
        engine=[e.data for e in events if e.event == "ENGINE_TIME"],
        missing=batch.get("missing", []),
        scenarios=results,
        inputs="VALIDATED"
        if results
        else "INCOMPLETE"
        if batch.get("missing")
        else "NOT_EVALUATED",
        input_tokens_known=sum(c["prompt_tokens"] or 0 for c in ai),
        output_tokens_known=sum(c["completion_tokens"] or 0 for c in ai),
        usage_incomplete=any(
            c["prompt_tokens"] is None or c["completion_tokens"] is None for c in ai
        ),
        can_resume_saved=any(
            e.event == "PROJECT_ANALYSIS_CONTEXT" and e.data.get("snapshot", {}).get("iftp2")
            for e in events
        )
        and row["state"] in {"FAILED", "PARTIAL", "BLOCKED"}
        and not batch.get("scenarios")
        and not ai
        and not conn.execute(
            text("""SELECT EXISTS(SELECT 1 FROM calculation_inputs
            WHERE snapshot#>>'{workflow_provenance,run}'=:run)"""),
            dict(run=str(run)),
        ).scalar(),
    )
