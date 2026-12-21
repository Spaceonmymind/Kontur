"""Contract checks and referee precedence for independent review."""

import copy
from types import SimpleNamespace
from uuid import uuid4

import pytest

from kontur.financial_agents import contract, evaluate
from kontur.independent_review import Opinion, arbitration, inspect, snapshot
from kontur.review_workflows import template
from kontur.workflow_definition import Definition


def author_result():
    evidence = {
        "fragment": dict(
            text="Период 12 или 13 месяцев.",
            locator={"line": 1},
            kind="document",
            source="synthetic-document",
            version=1,
            status="UNVERIFIED",
        )
    }
    raw = dict(
        parameter_id="P-1-H4",
        value="12",
        value_type="numeric",
        unit="месяц",
        currency=None,
        region=None,
        applicable_on=None,
        rationale="Синтетический срок",
        sources=[dict(id="fragment", quote="12")],
        uncertainty="HIGH",
    )
    author = evaluate("A-06", dict(status="PROPOSED", observations=[], proposals=[raw]), evidence)
    return author, evidence


@pytest.mark.parametrize(
    ("field", "mutation", "code"),
    [
        ("quote", "fabricated", "QUOTE_MISMATCH"),
        ("id", "missing", "MISSING_SOURCE"),
        ("version", 2, "PROVENANCE_MISMATCH"),
        ("parameter_id", "unknown", "UNKNOWN_PARAMETER"),
        ("unit", "hour", "UNIT_UNVERIFIED"),
        ("value", "NaN", "INVALID_PROPOSAL"),
        ("approved_input", True, "FORBIDDEN_APPROVAL"),
    ],
)
def test_review_deterministic_evidence_and_contract(field, mutation, code):
    author, evidence = author_result()
    proposal = author["proposals"][0]
    target = proposal["sources"][0] if field in {"quote", "id", "version"} else proposal
    target[field] = mutation
    issues, _ = inspect(author, evidence)
    assert any(issue["code"] == code and issue["level"] == "CRITICAL" for issue in issues)


def test_protected_formula_conflicts_and_duplicate_sources():
    author, evidence = author_result()
    evidence["copy"] = {**evidence["fragment"], "source": "synthetic-copy"}
    second = copy.deepcopy(author["proposals"][0])
    second.update(value="13", region="RU", applicable_on="2026-12-01")
    second["sources"][0]["quote"] = "13"
    author["proposals"].append(second)
    issues, conflicts = inspect(author, evidence)
    assert any(issue["code"] == "DUPLICATE_PUBLICATION" for issue in issues)
    assert conflicts == [{"parameter_id": "P-1-H4", "alternatives": [[0], [1]]}]
    protected = next(
        address
        for rule in contract()["FORMULA_CATALOG.json"]["rules"]
        for address in rule["applies_to"]
        if len(address) <= 60
    )
    second["parameter_id"] = protected
    issues, _ = inspect(author, evidence)
    assert any(issue["code"] == "PROTECTED_FORMULA" for issue in issues)
    assert evidence["fragment"]["status"] == "UNVERIFIED"


@pytest.mark.parametrize(
    ("severity", "review_verdict", "expected"),
    [
        ("CRITICAL", "CLEAR", "REJECTED_BY_VALIDATION"),
        ("CLARIFY", "CLEAR", "REQUIRES_CLARIFICATION"),
        ("NOTICE", "CONFLICT", "CONFLICTING_EVIDENCE"),
        ("NOTICE", None, "TECHNICAL_ERROR"),
        ("NOTICE", "CLEAR", "APPROVED_FOR_USER_REVIEW"),
    ],
)
def test_arbitration_precedence(severity, review_verdict, expected):
    author, evidence = author_result()
    verdict = Opinion(verdict="CLEAR", reason="Synthetic").model_dump()
    reviews = [
        dict(id=role, role=role, opinion=verdict, technical_error=None)
        for role in ("A-13", "A-14", "A-15", "A-16")
    ]
    if review_verdict is None:
        reviews[0].update(opinion=None, technical_error="AI_INVALID")
    else:
        reviews[0]["opinion"] = {**verdict, "verdict": review_verdict, "field": "value"}
    snap = dict(
        author=author,
        proposals=author["proposals"],
        evidence=evidence,
        id="snapshot",
        version=1,
        previous_run=None,
        proposal_digest="digest",
        conflicts=[],
        issues=[dict(code="TEST", field="value", level=severity, index=0)],
    )
    result = arbitration(snap, reviews, verdict, review_id="referee")
    assert result["status"] == expected
    assert result["approved_input"] is False
    assert result["real_model_independence_verified"] is False


def test_graph_rejects_referee_and_gate_bypass():
    from decimal import Decimal
    from uuid import uuid4

    role_config = dict(prompt="test", prompt_revision=1, policy_revision=1)
    definition = template(
        [dict(name="source", executor=dict(kind="document", document=uuid4(), version=1))],
        dict(name="author", executor=dict(kind="financial_agent", role="A-06", **role_config)),
        {f"A-{i}": role_config for i in range(13, 18)},
        budget=Decimal("1"),
    )
    graph = definition.model_dump()
    graph["steps"][-1]["needs"] = ["author"]
    with pytest.raises(ValueError, match="requires referee"):
        Definition.model_validate(graph)
    graph = definition.model_dump()
    graph["steps"][-2]["needs"].remove("A-15")
    with pytest.raises(ValueError, match="requires four"):
        Definition.model_validate(graph)


def test_snapshot_preserves_two_independent_author_outputs():
    author, _ = author_result()
    other = copy.deepcopy(author)
    other["proposals"][0]["value"] = "13"
    other["proposals"][0]["sources"][0]["quote"] = "13"
    document = dict(
        classification="UNTRUSTED_PROJECT_DATA",
        version=1,
        document_id="synthetic-document",
        fragments=[dict(id="fragment", body="Период 12 или 13 месяцев.", locator={"line": 1})],
    )
    env = SimpleNamespace(inputs={"a": author, "b": other, "source": document}, token=uuid4())
    result = snapshot(env, SimpleNamespace(previous_run=None))
    assert result["authors"] == [author, other]
    assert result["conflicts"] == [{"parameter_id": "P-1-H4", "alternatives": [[0], [1]]}]
    assert {issue["code"] for issue in result["issues"]} == {"MISSING_APPLICABILITY"}
    assert {finding["status"] for finding in result["applicability"]} == {"INSUFFICIENT_DATA"}

@pytest.mark.parametrize(("metadata", "proposal", "end", "expected"), [
    ({}, {}, None, "CONFIRMED"),
    ({"region": "DE"}, {}, None, "MISMATCH"),
    ({"ends_on": "2025-12-31"}, {}, None, "MISMATCH"),
    ({"published_on": None}, {}, None, "INSUFFICIENT_DATA"),
    ({"published_on": "2026-07-01"}, {}, None, "INSUFFICIENT_DATA"),
    ({}, {"region": None}, None, "INSUFFICIENT_DATA"),
    ({}, {"applicable_on": "2025-12-31"}, "2026-01-03", "INSUFFICIENT_DATA"),
    ({}, {"applicable_on": "2027-01-01"}, None, "MISMATCH"),
    ({"starts_on": "2027-01-01"}, {}, None, "INSUFFICIENT_DATA"),
    ({"currency": "USD"}, {}, None, "MISMATCH"),
    ({"version": 2}, {}, None, "MISMATCH"),
])
def test_applicability_matrix(metadata, proposal, end, expected):
    from kontur.review_applicability import applicability

    record = dict(version=1, retrieved_at="2026-06-01", status="UNVERIFIED")
    record["confirmed_applicability"] = {
        **dict(region="RU", published_on="2025-01-01", starts_on="2025-01-01",
               ends_on="2026-12-31", unit="месяц", currency=None, version=1, basis="manifest"),
        **metadata,
    }
    value = {"region": "RU", "applicable_on": "2026-01-01", "unit": "месяц", "currency": None,
             "value": "12", **proposal}
    if end:
        record["confirmed_applicability"]["starts_on"] = "2026-01-01"
    assert applicability(value, record, period_end=end)[0] == expected
    assert record["status"] == "UNVERIFIED"
