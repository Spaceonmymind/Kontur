"""Item isolation, original narrative and customer input precedence."""

import json
import pytest
from kontur.analysis_content import analytical_result, read_analysis
from kontur.financial_agents import plan_schema
from kontur.independent_review import response_schema
from kontur.sector_product import checked, refresh
from kontur.markets import build, Choice


def test_prose_and_long_annotations_are_not_approvals():
    body = "Проверьте доступность поставщиков. " * 350
    plan, note, _ = analytical_result(
        json.dumps({"other": {"details": [body]}}, ensure_ascii=False), plan_schema(), "A-03"
    )
    assert plan["analysis"] and note == body.strip() and not plan["estimates"]
    review = dict(verdict="CLEAR", reason=body, source_ids=[], field=None)
    value, note, _ = analytical_result(json.dumps(review), response_schema(), "A-13")
    assert value is None and note == body.strip()
    review.update(
        verdict="CLARIFY",
        field="assumptions",
        reason="Проверьте спрос.",
        explanation="Пилот пока не завершён.",
    )
    text = json.dumps(review)
    assert read_analysis(text, response_schema(), "A-13", "length")[0] is None
    reviewed, note, mode = analytical_result(text, response_schema(), "A-13")
    assert reviewed["reason"] == review["reason"] and "Пилот" in note and mode == "partial_json"


@pytest.mark.parametrize("bad", [True, "500", -5, 1e15, None])
def test_mixed_sector_estimates(bad):
    market = build(Choice(key="ai_agents", finance={"capex": 2000000}))

    def offer(key, value, unit):
        return dict(
            key=key,
            unit=unit,
            value=value,
            low=0,
            high=20000000,
            origin="hypothesis",
            basis="Исследовательская гипотеза для проверки на пилоте",
            confidence="LOW",
        )

    items = [
        offer("sf_clients", 1000000, "клиентов"),
        offer("sf_r23", 2, "₽/задачу"),
        offer("sf_capex", 500000, "₽"),
        offer("sf_payroll", bad, "₽/мес."),
        offer("sf_launch", 3, "год"),
    ]
    plan, _, _ = analytical_result(json.dumps(dict(estimates=items)), plan_schema(), "A-03")
    model = refresh(market, checked(market, plan["estimates"]), "run")
    assert list(model["advice"]) == ["AI_PRICE_PAID_TASK"]
    assert "мощность" in model["rejected_advice"]["clients"]
    assert model["choice"]["finance"]["capex"] == 2000000


def test_truncated_recommendation_is_preliminary():
    _, note, mode = analytical_result(
        '{"recommendation":"Сопоставить затраты с выручкой', response_schema(), "A-14"
    )
    assert mode == "truncated" and "выручкой" in note
