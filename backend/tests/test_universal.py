"""Non-provider controls for description-led authoring and the unchanged financial profile."""

import json
from types import SimpleNamespace
import pytest
from kontur import (
    agent_inputs as a,
    author_recovery as recovery,
    assumption_review,
    finance_adapter as fa,
)
from kontur.agent_replay import request_for
from kontur.iftp_provider import financial_request
from test_recovery023 import PATH, fixture


@pytest.mark.parametrize(
    "market,description,kind,unit,period,headcount",
    [
        ("general", "Библиотека шрифтов.", "LICENSE", "семейство", 12, 1),
        ("edtech", "Расписание учебных лабораторий.", "SUBSCRIPTION", "лаборатория", 3, 2),
        ("blockchain", "Подписание документов.", "USAGE_BASED", "подпись", 1, 3),
        ("ai_agents", "Плагин ретуши.", "ONE_TIME_SALE", "копия", 1, 2),
        ("data_api", "Перенос архива.", "IMPLEMENTATION", "архив", 1, 1),
        ("govtech_finance", "Аудит доступности сайтов.", "SERVICE", "аудит", 1, 4),
        ("general", "Вознаграждение за подтверждённый результат.", "CUSTOM", "результат", 1, 2),
    ],
)
def test_universal_profile(market, description, kind, unit, period, headcount):
    # The transport chooses the offer. The market does not map to any numeric driver.
    roles = fixture("TaskBot")["responses"]
    roles["A-03"]["offers"] = {"item": kind}
    item = roles["A-10"]["offers"]["tasks"]
    item.update(
        kind=kind,
        unit=unit,
        price_unit="RUB/" + unit,
        cost_unit="RUB/" + unit,
        obligation="item",
        name=unit,
        description=description,
        recognition=period,
        interval=period,
        price=10,
        direct=30,
        volumes={"4": dict(pessimistic=1, base=2, optimistic=3)},
    )
    roles["A-10"]["offers"] = {"item": item}
    roles["A-05"].update(competitors=[], limitations="Независимых данных нет")
    roles["A-07"]["assets"] = {}
    roles["A-08"]["positions"] = {
        "specialist": dict(title="Специалист", net_rub_month=82000, people={"1": 1, "6": headcount})
    }
    snap = dict(
        product="Без шаблона",
        description=description,
        method=a.CALENDAR_VERSION,
        horizon="2027-01-01",
        iftp2=dict(market=market, pins={}, declared={}, accept_hypotheses=True),
    )
    inputs = {
        k: dict(answer=v) for k, v in roles.items() if k in ("A-05", "A-03", "A-06", "A-08", "A-09")
    }
    req, _ = request_for(snap, inputs, "A-10")
    assumption_review.prepare(financial_request(req, snap, "A-10"), "A-10", inputs)
    assert req["context"]["description"] == description and req["context"]["evidence"] == []
    assert req["context"]["inputs"]["A-03"]["offers"] == {"item": kind}
    assert req["context"]["staff"]["specialist"]["6"] == headcount
    recovery.validate("A-10", roles["A-10"], inputs)
    parsed, conflicts = a.resolve(roles, {}, {"A-10.offers.item.price": 12}, True)
    data, _ = fa.bundle(PATH)
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    for case in a.CASES:
        raw = a.build(
            data,
            parsed,
            case,
            {"A-10.offers.item.price": 12},
            conflicts,
            horizon=snap["horizon"],
            method=a.CALENDAR_VERSION,
        )
        assert raw["sources"][0]["kind"] == kind and raw["sources"][0]["price"][0] == 1200
        s = fa.snapshot(settings, "p", "v", "s", a.CASE, 1, 1, a.Mapped(data=raw))
        s["workflow_provenance"] = {"test_fixture": True, "market": market}
        r = fa.calculate(settings, json.loads(fa.encode(s)))
        assert len(r["trace"][-1]["months"]) == 60 and r["metrics"]["NPV"]["value"] < 0


def test_local_normalization_and_breakdown():
    e = fixture("DataPulse")["responses"]["A-09"]
    e["insurance_year"] = "12000"
    del e["support_month"]
    e["expense_lines"] = [
        dict(category="Модерация", bucket="support_month", rub=8000),
        dict(category="Редактура", bucket="support_month", rub=6000),
    ]
    value, paths, lines = recovery.validate("A-09", e, {})
    assert value["support_month"] == 14000 and paths == ["insurance_year"] and len(lines) == 2
    with pytest.raises(recovery.Correction):
        recovery.validate("A-09", {**value, "support_month": 9, "expense_lines": lines}, {})
    with pytest.raises(recovery.Correction):
        recovery.validate("A-09", {**value, "support_month": "14 тыс."}, {})


def test_reject_unsupported_units():
    r = fixture("TaskBot")["responses"]
    r["A-10"]["offers"]["tasks"]["cost_unit"] = "RUB/человек"
    with pytest.raises(recovery.Correction, match="units_or_start"):
        recovery.validate("A-10", r["A-10"], {k: dict(answer=v) for k, v in r.items()})
