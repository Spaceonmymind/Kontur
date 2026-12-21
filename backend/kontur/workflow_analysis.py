"""Bind a successful baseline calculation to the project's existing investment DAG."""

from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from sqlalchemy import text

from .ai_execution import selected
from .projects import project, writable
from .workflow_definition import Definition, InvestmentInput, InvestmentResult, InvestmentRole


def prepare_analysis(env, template, calculation):
    from .workflow_api import Create, create, definition, queue_run
    from .workflow_state import event, lock

    row = env.row
    pid, owner = row["project_id"], row["owner_id"]
    key = uuid5(NAMESPACE_URL, f"kontur:investment:{env.token}")
    name = "analysis_" + key.hex[:28]
    try:
        with env.engine.begin() as conn:
            writable(project(conn, pid, owner, lock=True))
            ctx = (conn, owner)
            original = Definition.model_validate(definition(pid, template.name, template.version, ctx))
            inputs = [step for step in original.steps if isinstance(step.executor, InvestmentInput)]
            outputs = [step for step in original.steps if isinstance(step.executor, InvestmentResult)]
            if len(inputs) != 1 or len(outputs) != 1 or inputs[0].executor.alternatives:
                return {"state": "TEMPLATE_REQUIRES_MANUAL_BINDING"}
            # This automatic baseline handoff allows only the analysis DAG and no side effects.
            if any(not isinstance(step.executor, (InvestmentInput, InvestmentRole, InvestmentResult))
                   for step in original.steps):
                return {"state": "TEMPLATE_REQUIRES_MANUAL_BINDING"}
            inputs[0].executor.baseline = calculation
            inputs[0].executor.subject_scenario = row["scenario_id"] is not None
            encoded = Definition.model_validate(original.model_dump()).model_dump_json()
            conn.execute(text("""INSERT INTO workflow_definitions
                VALUES(:p,:name,1,CAST(:graph AS jsonb)) ON CONFLICT DO NOTHING"""),
                dict(p=pid, name=name, graph=encoded))
            ticket = create(pid, Create(name=name, version=1, input_version=row["input_version"],
                                        scenario_id=row["scenario_id"]), key, ctx)
            synthetic = all(
                selected(conn, "role", step.executor.role, step.executor.policy_revision)[1]
                .get("provider") == "mock"
                for step in original.steps if isinstance(step.executor, InvestmentRole)
            )
            state = ticket["state"]
            if state == "CREATED" and synthetic and env.settings.environment == "test":
                child = lock(conn, ticket["id"])
                queue_run(conn, child, original)
                event(conn, child["id"], "START", actor=owner)
                state = lock(conn, child["id"])["state"]
            return {"id": str(ticket["id"]), "state": state,
                    "mode": "SYNTHETIC_TEST" if synthetic else "LIVE_CONSENT_REQUIRED"}
    except (HTTPException, ValueError):
        return {"state": "ANALYSIS_HANDOFF_UNAVAILABLE"}
