"""Workflow state transitions. Mutations are serialized by a workflow row lock."""

import json

from sqlalchemy import text

from .workflow_definition import Definition

TERMINAL = frozenset({"SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED", "BLOCKED"})
STEP_FINAL = frozenset({"SUCCEEDED", "FAILED", "CANCELLED", "BLOCKED", "SKIPPED"})


def encode(value):
    return json.dumps(value, ensure_ascii=False, default=str, allow_nan=False)


def event(conn, run, name, step=None, actor=None, data=None):
    conn.execute(
        text("""INSERT INTO workflow_events(workflow_id,step,event,actor,data)
        VALUES(:id,:step,:event,:actor,CAST(:data AS jsonb))"""),
        dict(id=run, step=step, event=name, actor=actor, data=encode(data or {})),
    )


def lock(conn, run):
    return (
        conn.execute(text("SELECT * FROM workflows WHERE id=:id FOR UPDATE"), dict(id=run))
        .mappings()
        .first()
    )


def graph(conn, row):
    value = conn.execute(
        text("""SELECT graph FROM workflow_definitions
        WHERE project_id=:project_id AND name=:name AND version=:version"""),
        dict(row),
    ).scalar_one()
    return Definition.model_validate(value)


def steps(conn, run):
    return {
        row["name"]: dict(row)
        for row in conn.execute(
            text("SELECT * FROM workflow_steps WHERE workflow_id=:id ORDER BY name"), dict(id=run)
        ).mappings()
    }


def transition(conn, run, step, state, *, result=None, error=None, actor=None):
    conn.execute(
        text("""UPDATE workflow_steps SET state=:state,result=CAST(:result AS jsonb),error=:error
        WHERE workflow_id=:id AND name=:step"""),
        dict(
            id=run,
            step=step,
            state=state,
            result=encode(result) if result is not None else None,
            error=error,
        ),
    )
    event(conn, run, state, step, actor, {"error": error} if error else None)


def aggregate(states):
    values = set(states)
    if values <= STEP_FINAL:
        if values <= {"SUCCEEDED", "SKIPPED"}:
            return "SUCCEEDED"
        if "SUCCEEDED" in values:
            return "PARTIAL"
        return "BLOCKED" if "BLOCKED" in values else "FAILED"
    if values & {"QUEUED", "RUNNING"}:
        return "RUNNING"
    if "WAITING_FOR_APPROVAL" in values:
        return "WAITING_FOR_APPROVAL"
    if "WAITING_FOR_INPUT" in values:
        return "WAITING_FOR_INPUT"
    return "QUEUED"


def sync(conn, row, definition):
    run = row["id"]
    if row["state"] in TERMINAL or row["state"] == "CREATED":
        return
    current = steps(conn, run)
    expired = conn.execute(
        text("SELECT clock_timestamp()>=:deadline"), dict(deadline=row["deadline"])
    ).scalar()
    if expired:
        for name, value in current.items():
            if value["state"] not in STEP_FINAL:
                from .provider_history import interrupt
                held=value["state"]=="RUNNING" and interrupt(conn,row,name)
                transition(conn, run, name, "BLOCKED", error="AI_UNKNOWN" if held else "DEADLINE")
                value["state"] = "BLOCKED"
    capacity = definition.parallelism - sum(
        v["state"] in ("QUEUED", "RUNNING") for v in current.values()
    )
    # Only the internal, explicitly consented provider graph can tolerate missing advice.
    advisory = False
    if not expired and row.get("name") == "project_analysis" and any(
        getattr(s.executor, "prompt", None) == "iftp2_provider" for s in definition.steps
    ):
        from .workflow_live import consent
        advisory = (consent(conn,run) or {}).get("universal",False)
    ordered = {step.name: step for step in definition.steps}
    from .partial_answer import layers
    for name in (k for frontier in layers(definition) for k in frontier):
        step = ordered[name]
        slot = current[step.name]
        if slot["state"] != "CREATED":
            continue
        dependencies = [current[name] for name in step.needs]
        if not all(d["state"] in STEP_FINAL for d in dependencies):
            continue
        if advisory and step.executor.kind == "controlled_opinion":
            # Never bypass scenarios or the approval gate. Arbitration needs a real review.
            if name != "A-17" or any(current[k]["state"]=="SUCCEEDED" for k in step.needs if k.startswith("A-")):
                dependencies=[current["scenarios"]]
        if advisory and step.executor.kind == "financial_agent":
            optional = {"A-08","A-09"} if name=="A-10" else {"A-03"}
            dependencies=[current[k] for k in step.needs if k not in optional]
        if any(d["state"] not in ("SUCCEEDED", "SKIPPED") for d in dependencies):
            state = "BLOCKED"
        elif any(d["state"] == "SKIPPED" for d in dependencies):
            state = "SKIPPED"
        elif step.when != "always" and dependencies[0]["result"]["decision"] != step.when:
            state = "SKIPPED"
        elif step.executor.kind == "approval":
            arbitration = next(
                (d["result"] for d in dependencies
                 if (d["result"] or {}).get("kind") == "review_arbitration"),
                None,
            )
            state = (
                "SKIPPED"
                if arbitration and arbitration["status"] != "APPROVED_FOR_USER_REVIEW"
                else "WAITING_FOR_APPROVAL"
            )
        elif capacity > 0:
            capacity -= 1
            state = "QUEUED"
        else:
            continue
        transition(conn, run, step.name, state)
        slot["state"] = state
    state = aggregate(v["state"] for v in current.values())
    if state == "SUCCEEDED" and any(
        (slot["result"] or {}).get("kind") == "review_arbitration"
        and slot["result"]["status"] == "TECHNICAL_ERROR"
        for slot in current.values()
    ):
        state = "PARTIAL"
    if state == "SUCCEEDED" and row.get("name") == "project_analysis" and any(
        ((slot["result"] or {}).get("status") == "TECHNICAL_ERROR" or
         (slot["result"] or {}).get("technical_error")) for slot in current.values()
    ):
        state = "PARTIAL"
    if expired and state == "BLOCKED":
        state = "FAILED"
    if state != row["state"]:
        conn.execute(
            text("UPDATE workflows SET state=:state WHERE id=:id"), dict(id=run, state=state)
        )
        event(conn, run, state)
