"""Version 1 of the parameterized proposal review DAG."""

from decimal import Decimal
from uuid import UUID

from .workflow_definition import Definition, REVIEW_ROLES

VERSION = 1


def template(
    source_steps,
    author,
    assignments,
    *,
    budget: Decimal,
    previous_run: UUID | None = None,
    approval: bool = True,
):
    sources = [entry["name"] for entry in source_steps]
    authors = [author] if isinstance(author, dict) else author
    author_names = [entry["name"] for entry in authors]
    inputs = [*sources, *(["feedback"] if previous_run else [])]
    reviewers = sorted(REVIEW_ROLES)
    return Definition(
        steps=[
            *source_steps,
            *(
                [
                    dict(
                        name="feedback",
                        executor=dict(kind="review_feedback", previous_run=previous_run),
                    )
                ]
                if previous_run
                else []
            ),
            *({**entry, "needs": inputs} for entry in authors),
            dict(
                name="snapshot",
                needs=[*author_names, *sources],
                executor=dict(kind="review_snapshot", previous_run=previous_run),
            ),
            *(
                dict(
                    name=role,
                    needs=["snapshot"],
                    executor={**assignments[role], "kind": "financial_review", "role": role},
                )
                for role in reviewers
            ),
            dict(
                name="A-17",
                needs=["snapshot", *reviewers],
                executor={**assignments["A-17"], "kind": "financial_review", "role": "A-17"},
            ),
            *(
                [
                    dict(
                        name="decision",
                        needs=["A-17"],
                        executor=dict(
                            kind="approval",
                            parameter="proposal_batch",
                            original="",
                            proposed="См. проверку",
                        ),
                    )
                ]
                if approval
                else []
            ),
        ],
        max_ai_calls=5 + len(authors),
        budget_rub=budget,
        parallelism=4,
    )
