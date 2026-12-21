import pytest

from kontur.investment_analysis import assemble_analysis, registered_metrics, validate_opinion


@pytest.mark.parametrize("value", [0.0, -19.0, None])
def test_metric_identity_and_no_fill(value):
    error = "MISSING" if value is None else None
    result = registered_metrics({"NPV": dict(value=value, error=error)})
    assert result["M-NPV"]["value"] is value
    assert result["M-NPV"]["error"] == error
    assert result["M-NPV"]["address"].endswith("D53")


@pytest.mark.parametrize("raw", [
    {"status": "OBSERVED", "code": "METRIC_REVIEW", "references": ["FAKE"]},
    {"status": "OBSERVED", "code": "METRIC_REVIEW", "references": ["M-NPV"], "value": 7},
    {"status": "OBSERVED", "code": "VERIFY_ASSUMPTIONS", "references": ["M-NPV"]},
])
def test_invalid_analytic_claim_rejected(raw):
    with pytest.raises(ValueError):
        validate_opinion("A-18", raw, {"references": ["M-NPV"]})


@pytest.mark.parametrize(("state", "review", "expected"), [
    ("FAILED", None, "FAILED"),
    ("PARTIAL", None, "PARTIAL"),
    ("SUCCEEDED", {"status": "CONFLICTING_EVIDENCE"}, "REQUIRES_REVIEW"),
    ("SUCCEEDED", {"status": "APPROVED_FOR_USER_REVIEW"}, "RESEARCH_ONLY"),
])
def test_status_is_server_derived(state, review, expected):
    snap = dict(id="snapshot", baseline=dict(id="base", state=state, errors=[],
                error_count=0, failure=None, metrics={}, series=[]), alternatives=[],
                comparisons=[], review=review, review_run=None, evidence={})
    result = assemble_analysis(snap, {})
    assert result.overall_status == expected
    assert result.production_approved is False


def test_approval_and_wrong_role_edges_are_rejected():
    from decimal import Decimal
    from uuid import uuid4

    from kontur.investment_analysis import PROMPTS
    from kontur.investment_workflows import template
    from kontur.workflow_definition import Definition

    assignments = {role: dict(prompt="test", prompt_revision=1, policy_revision=1) for role in PROMPTS}
    graph = template(uuid4(), [], assignments, budget=Decimal("1")).model_dump()
    graph["steps"].append(dict(name="approve", needs=["analysis"], executor=dict(
        kind="approval", parameter="proposal", original="", proposed="test",
    )))
    with pytest.raises(ValueError, match="read-only"):
        Definition.model_validate(graph)
    graph["steps"].pop()
    graph["steps"][-1]["needs"].remove("A-22")
    with pytest.raises(ValueError, match="five roles"):
        Definition.model_validate(graph)


def test_investment_findings_preserve_engine_references_and_status():
    from kontur.investment_analysis import investment_metric_findings

    names = ("NPV", "XIRR", "PP", "ROI", "PI", "FCF")
    values = (0, -0.1, None, 0.2, 1, -3)
    metrics = registered_metrics({
        key: dict(value=value, error="UNAVAILABLE" if value is None else None)
        for key, value in zip(names, values, strict=True)
    })
    result = investment_metric_findings(
        dict(id="engine-job", state="PARTIAL", metrics=metrics), [*metrics, "M-FAKE"]
    )
    assert [row["direction"] for row in result] == [
        "ZERO", "NEGATIVE", None, "POSITIVE", "POSITIVE", "NEGATIVE",
    ]
    assert all(row["calculation_id"] == "engine-job" and row["calculation_state"] == "PARTIAL" for row in result)
    assert result[2]["error"] == "UNAVAILABLE"


def test_risk_coverage_and_recommendation_constraints():
    from kontur.investment_analysis import assemble_analysis

    base = dict(id="engine", state="SUCCEEDED", errors=[], error_count=0, failure=None, series=[],
                metrics=registered_metrics({"NPV": dict(value=-1, error=None)}))
    snap = dict(id="snap", baseline=base, alternatives=[], comparisons=[], review_run=None, evidence={},
                review={"status": "APPROVED_FOR_USER_REVIEW"})
    roles = {"A-22": {"id": "a22", "status": "OBSERVED", "references": ["M-NPV"]}}
    result = assemble_analysis(snap, roles)
    assert len({risk.category for risk in result.risks}) == 8
    assert {rec.kind for rec in result.recommendations} == {"CALCULATED", "HYPOTHESIS", "REQUIRES_RESEARCH"}
    snap["review"] = {"status": "CONFLICTING_EVIDENCE"}
    result = assemble_analysis(snap, roles)
    assert result.overall_status == "REQUIRES_REVIEW"
    assert {rec.kind for rec in result.recommendations} == {"USER_DECISION", "HYPOTHESIS", "REQUIRES_RESEARCH"}
    assert all(rec.effect is None for rec in result.recommendations)
