"""Version 1 templates for the existing declarative workflow API."""

from decimal import Decimal
from typing import Literal

from .workflow_definition import Definition

TEMPLATE_VERSION = 1
WorkflowKind = Literal[
    "description", "documents", "parameters", "research", "collect", "conflicts", "approval"
]


def template(kind: WorkflowKind, source_steps, assignments, *, budget: Decimal):
    plans = {
        "description": ["A-03"],
        "documents": ["A-02", "A-03"],
        "parameters": ["A-06", "A-07", "A-08", "A-09", "A-10", "A-11", "A-12"],
        "research": ["A-04", "A-05"],
        "collect": ["A-07", "A-08", "A-09", "A-10"],
        "conflicts": ["A-06", "A-10"],
        "approval": ["A-06"],
    }
    roles = plans[kind]
    inputs = [item["name"] for item in source_steps]
    output = list(source_steps)
    for role in roles:
        output.append(
            dict(
                name=role,
                needs=inputs,
                executor={
                    **assignments[role],
                    "kind": "financial_agent",
                    "role": role,
                },
            )
        )
    if kind == "approval":
        output.append(
            dict(
                name="decision",
                needs=roles,
                executor=dict(
                    kind="approval",
                    parameter="proposal_batch",
                    original="",
                    proposed="См. предложения агента",
                ),
            )
        )
    elif len(roles) > 1:
        output.append(dict(name="collect", needs=roles, executor=dict(kind="verify")))
    return Definition(steps=output, budget_rub=budget, max_ai_calls=len(roles))
