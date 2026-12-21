import pytest

from kontur.financial_agents import Output, ROLES, evaluate, system_prompt


@pytest.mark.parametrize("role", sorted(ROLES))
def test_specialized_prompt_and_empty_evidence(role):
    assert system_prompt(role).startswith(ROLES[role])
    assert Output.model_json_schema()["additionalProperties"] is False
    result = evaluate(role, dict(status="INSUFFICIENT_DATA", observations=[], proposals=[]), {})
    assert result["role"] == role and result["model_contract"] == "0.1.0-draft"


def proposals(values):
    return dict(
        status="PROPOSED",
        observations=[],
        proposals=[
            dict(
                parameter_id="P-1-H4",
                value=value,
                value_type="numeric",
                unit="месяц",
                currency=None,
                region="RU",
                applicable_on=None,
                rationale="test",
                sources=[dict(id="f", quote=value)],
                uncertainty="HIGH",
            )
            for value in values
        ],
    )


def test_conflicting_proposals_and_provenance():
    refs = {
        "f": dict(
            text="12 или 13 месяцев", locator={"line": 1}, kind="document", source="fixture", version=1
        )
    }
    result = evaluate("A-06", proposals(["12", "13"]), refs)
    assert result["status"] == "CONFLICTING_EVIDENCE"
    assert all(
        not x["approved_input"] and x["review"] == "MAPPED_UNCONFIRMED" for x in result["proposals"]
    )
    assert result["proposals"][0]["sources"][0]["locator"] == {"line": 1}


@pytest.mark.parametrize(
    "key,value,expected",
    [
        ("parameter_id", "made-up", "UNMAPPED"),
        ("parameter_id", "D54", "UNMAPPED"),
        ("unit", "день", "UNIT_UNVERIFIED"),
        ("value", "NaN", None),
        ("value", "Infinity", None),
        ("sources", [dict(id="missing", quote="12")], None),
        ("sources", [dict(id="f", quote="invented")], None),
        ("approved_input", True, None),
    ],
)
def test_proposal_validation(key, value, expected):
    raw = proposals(["12"])
    raw["proposals"][0][key] = value
    refs = {"f": dict(text="12 месяцев", locator={"line": 1})}
    if expected is None:
        with pytest.raises(ValueError):
            evaluate("A-06", raw, refs)
    else:
        assert evaluate("A-06", raw, refs)["proposals"][0]["review"] == expected


@pytest.mark.parametrize(
    "kind",
    ["description", "documents", "parameters", "research", "collect", "conflicts", "approval"],
)
def test_templates(kind):
    from decimal import Decimal
    from kontur.financial_workflows import template

    assignments = {
        role: dict(prompt="test", policy_revision=1, prompt_revision=1) for role in ROLES
    }
    result = template(
        kind,
        [dict(name="source", executor=dict(kind="mock", value="synthetic"))],
        assignments,
        budget=Decimal("1"),
    )
    assert any(step.executor.kind == "financial_agent" for step in result.steps)
    assert (result.steps[-1].executor.kind == "approval") == (kind == "approval")


def test_analysis_retains_verified_items_without_splitting_conflict_set():
    from kontur.financial_agents import evaluate_analysis

    refs = {"f": {"text": "12 или 13 месяцев"}}
    raw = proposals(["12", "13"])
    raw["observations"] = [dict(text=q, category="SOURCE", sources=[dict(id="f", quote=q)])
                           for q in ["12", "14"]]
    with pytest.raises(ValueError):
        evaluate("A-06", raw, refs)
    result = evaluate_analysis("A-06", raw, refs)
    assert result["status"] == "CONFLICTING_EVIDENCE"
    assert [i["text"] for i in result["observations"]] == ["12"]
    assert result["validation_errors"] == ["unverified source"]
    raw["proposals"][1]["value"] = "33"
    result = evaluate_analysis("A-06", raw, refs)
    assert result["status"] == "INSUFFICIENT_DATA" and not result["proposals"]
    assert "number absent from cited evidence" in result["validation_errors"]
    empty = evaluate_analysis("A-06", raw, {})
    assert not empty["observations"] and not empty["proposals"]
