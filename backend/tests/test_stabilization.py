"""Portable regressions complementing the private archive replay in universal_lab."""

from types import SimpleNamespace as Record

import pytest

from kontur import analysis_interaction, context_budget, dialogue, pilot_policy, scenario_checks


@pytest.mark.parametrize(
    "role,model,limit",
    [("A-15", pilot_policy.SOL, 16_384), ("ASSISTANT", pilot_policy.CLAUDE, 8_000)],
)
def test_role_profile(monkeypatch, role, model, limit):
    monkeypatch.setenv("KONTUR_MODEL_" + role.replace("-", "_"), model)
    assert pilot_policy.policy(3072, role) == dict(
        model=model, provider="pilot", output_tokens=3072, context_chars=limit
    )
    with pytest.raises(ValueError):
        pilot_policy.policy(128001, role)
    assert pilot_policy.policy(100)["model"] == pilot_policy.MODEL


def test_overflow_preserves_units_periods_and_facts():
    raw = {str(i): dict(rubles_per_query=3.30, month=1 + i) for i in range(60)}
    ctx = dict(metrics=list(raw.values()), pins={"launch": 14})
    context_budget.fit(dict(role="A-15", context=ctx), 50)
    assert ctx["pins"] == {"launch": 14}
    assert [
        dict(zip(ctx["metrics"]["columns"], r, strict=True))
        for r in ctx["metrics"]["rows"].values()
    ] == list(raw.values())


def test_expert_is_optional_and_answer_is_not_asked_again():
    row = dict(state="PARTIAL", snap={})
    result = dict(
        opinion=dict(verdict="CLARIFY"), finding=dict(question="Какая нагрузка?", effect="Сроки")
    )
    slots = {"A-15": dict(state="SUCCEEDED", result=result)}
    form = analysis_interaction.expert_forms(row, slots)["A-15"]
    assert form["expert"] and form["fields"][0]["question"] == result["finding"]["question"]
    row["snap"]["responses_by_role"] = {"A-15": {"context": "Уточним после запуска"}}
    assert not analysis_interaction.expert_forms(row, slots)


@pytest.mark.parametrize(
    "state,gateway,finish,reply,status",
    [
        ("SUCCEEDED", "SUCCEEDED", "length", True, "partial"),
        ("FAILED", "INVALID", "length", False, "empty"),
        ("FAILED", "UNKNOWN", None, False, "unknown"),
        ("SUCCEEDED", "SUCCEEDED", "stop", True, "complete"),
    ],
)
def test_message_state(state, gateway, finish, reply, status):
    assert (
        dialogue.message_status(
            Record(state=state, gateway=gateway, finish=finish, reply=reply, mode=None, error=None)
        )
        == status
    )


def test_units_and_cash_calendar():
    months = [
        dict(volume=2 if m >= 42 else 0, ledger=dict(balance=1 if m < 42 else -m, vat_rate=0.22))
        for m in range(1, 61)
    ]
    volume = scenario_checks.commerce({"deployments": dict(months=months)})["deployments"]
    assert (volume["total"], volume["last"], volume["end"]) == (38, 60, 2)
    assert scenario_checks.cash_facts(months) == dict(
        first_gap=42, peak_gap=60, end_balance=-60, vat_rates=[0.22]
    )
