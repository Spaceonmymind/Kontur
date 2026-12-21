"""Version 1 of the composed investment DAG."""

from decimal import Decimal

from .workflow_definition import Definition, INVESTMENT_ROLES

VERSION = 1


def template(baseline, alternatives, assignments, *, budget: Decimal, sources=(), review_run=None):
    roles = sorted(INVESTMENT_ROLES)
    return Definition(
        steps=[
            *sources,
            dict(name="inputs", needs=[s["name"] for s in sources], executor=dict(
                kind="investment_input", baseline=baseline, alternatives=alternatives,
                review_run=review_run,
            )),
            *(dict(name=role, needs=["inputs"], executor={
                **assignments[role], "kind": "investment_role", "role": role,
            }) for role in roles),
            dict(name="analysis", needs=["inputs", *roles], executor=dict(kind="investment_result")),
        ],
        max_ai_calls=len(roles),
        budget_rub=budget,
        context_bytes=32000,
        parallelism=4,
    )
