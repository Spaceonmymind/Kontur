"""Cross-product checks. See universal_lab for the private receipts and RQ faults."""

import pytest
from kontur import user_terms as u, author_recovery, analysis_interaction, agent_inputs


def snapshot(text):
    return dict(description=text, iftp2=dict(pins={}), horizon="2027-01-01")


@pytest.mark.parametrize(
    "text,month",
    [
        ("Коммерческий запуск — с первого месяца.", 1),
        ("Старт продаж в феврале 2027", 2),
        ("Начало продаж 2028-01", 13),
        ("Коммерческий запуск в 12-м месяце", 12),
        ("Если старт продаж в первом месяце", None),
        ("Старт продаж в первом месяце или во втором месяце", None),
        ("Старт продаж через 7 месяцев", None),
        ("Коммерческий запуск с января 2026", None),
        ("Старт продаж в 61 месяце", None),
    ],
)
def test_launch(text, month):
    assert u.plan_terms(snapshot(text))[1] == month


def test_existing_product_and_owner_update():
    snap = snapshot("Коммерческий запуск с первого месяца.")
    plan = dict(rationale="MVP готов", source="Владелец")
    u.prepare_plan(plan, snap)
    answer, _, _ = author_recovery.validate("A-06", plan, {})
    assert answer["launch"] == 1 and not answer["stages"]
    plan["stages"] = [dict(name="Подготовка", months=1)]
    with pytest.raises(author_recovery.Correction):
        author_recovery.validate("A-06", plan, {})
    snap["responses_by_role"] = {"A-06": dict(context="Старт продаж в феврале 2027")}
    u.prepare_plan(plan, snap)
    assert author_recovery.validate("A-06", plan, {})[0]["launch"] == 2
    snap["iftp2"]["pins"]["A-06.launch"] = 3
    assert u.plan_terms(snap)[1] == 3


def test_funding_source_is_not_an_additional_cash_flow():
    snap = snapshot("- собственные средства — 6 млн рублей в первом месяце;")
    proposal = dict(equity_rub=0, investment={"1": 6000000})
    change = u.allocation(snap, proposal)
    assert change == {"A-12.equity_rub": 6000000, "A-12.equity_month": 1, "A-12.investment.1": 0}
    assert not u.allocation(snap, dict(equity_rub=0, investment={"2": 6000000}))
    assert not u.allocation(snapshot(snap["description"] + "\nВклад инвестора 6 млн"), proposal)
    snap["iftp2"]["pins"]["A-12.investment.1"] = 6000000
    assert not u.allocation(snap, proposal)


def test_questions_and_typed_normalization():
    for role in agent_inputs.ROLES:
        assert analysis_interaction.spec(role, "context", {})["question"].endswith("?")
    values = dict(
        discount="0,15",
        equity_month=1,
        equity_rub=0,
        interest=0,
        other_flows="none",
        source="Предложение",
        rationale="Расчёт",
    )
    parsed, changed = author_recovery.normalize(agent_inputs.CapitalTerms, values)
    assert parsed.discount == 0.15 and changed == ["discount"]
    with pytest.raises(ValueError):
        author_recovery.normalize(agent_inputs.CapitalTerms, dict(values, discount="15%"))
