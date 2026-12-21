"""Research annotations must not change validated amounts or historical calendars."""

import json
from types import SimpleNamespace
import pytest
from kontur import agent_inputs as a, finance_adapter as fa, monetization
from kontur.assumption_review import inspect, extract
from financial_engine.monetization import CALENDAR_DRAFT
from test_recovery023 import PATH, PRODUCTS, fixture, prepare


def check(line="120 ₽/услуга", pinned=False, sent=True):
    path = "A-10.offers.crm.price"
    offer = dict(
        name="CRM",
        kind="IMPLEMENTATION",
        unit="услуга",
        price=120,
        direct=40,
        price_unit="RUB/услуга",
        cost_unit="RUB/услуга",
        volumes={"1": dict.fromkeys(a.CASES, 8)},
    )
    p = {
        "A-10": dict(offers={"crm": offer}, rationale="Оценка"),
        "A-08": dict(positions={"dev": dict(title="Инженер", people={"1": 2})}, rationale="Оценка"),
        "A-12": dict(equity_rub=0, rationale="Нет данных"),
    }
    item = dict(kind="research", source="https://example.org", retrieved_at="2026-01-01")
    notes = extract(
        "A-10",
        dict(
            capacity=[dict(offer="crm", position="dev", hours=80, available=160)],
            bases=[
                dict(
                    field="offers.crm.price",
                    basis="Контрольный тариф",
                    evidence="r",
                    quote="120 ₽/услуга",
                    unit="RUB/услуга",
                )
            ],
        ),
    )
    slots = {
        "sources": {
            "result": {
                "items": [
                    dict(item, id="r", text=line),
                    dict(item, id="other", text="130 ₽/услуга"),
                ]
            }
        },
        "A-10": {"result": {"research": dict(notes, sent=["r"] if sent else [])}},
    }
    out = inspect(p, {path: 120} if pinned else {}, slots)
    return out["fields"][path], " ".join(out["issues"])


def test_capacity_and_tariff():
    field, msg = check()
    assert "требуется проверка" in field["origin"] and "разные цены" in msg
    assert "640 ч, доступно 320 ч" in msg and "Собственные средства" in msg
    assert check(pinned=True)[0]["origin"] == "Ввод пользователя"
    assert "url" not in check(sent=False)[0]
    assert inspect({}, {}, {})["issues"]


@pytest.mark.parametrize(
    "line", ["Тарифы", "120 ₽/месяц", "от 120 ₽/услуга", "100–120 ₽/услуга", "120 ₽/услуга/год"]
)
def test_not_evidence(line):
    assert check(line)[0]["origin"] == "Гипотеза AI"


def test_calendar(monkeypatch):
    parsed, conflicts = prepare(fixture(next(iter(PRODUCTS))))
    data = fa.bundle(PATH)[0]
    parsed["A-09"].insurance_year = 12000
    raw = a.build(data, parsed, "base", {}, conflicts, horizon="2027-01-01")
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    s = fa.snapshot(settings, "p", "v", "s", a.CASE, 1, 1, a.Mapped(data=raw))
    s["workflow_provenance"] = {"test_fixture": True, "market": "ai_agents"}
    original = monetization.calculate_profile
    done = []

    def compare(*args, **kwargs):
        old = original(*args, **kwargs)
        new = original(*args, **kwargs, calendar_version=CALENDAR_DRAFT)
        assert old["months"][:59] == new["months"][:59]
        for k in (10, 23):
            assert new["months"][-1]["statement"][k] - old["months"][-1]["statement"][
                k
            ] == pytest.approx(-12000)
        assert old == original(*args, **kwargs)
        done.append(True)
        return old

    monkeypatch.setattr(monetization, "calculate_profile", compare)
    fa.calculate(settings, json.loads(fa.encode(s)))
    assert done


def test_calendar_version_projection():
    from kontur.workspace_rows import project_rows
    from kontur.research_excel import build
    from openpyxl import load_workbook
    from io import BytesIO

    parsed, conflicts = prepare(fixture(next(iter(PRODUCTS))))
    data, sha = fa.bundle(PATH)
    parsed["A-09"].insurance_year = 12000
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    for version in (a.SEMANTIC_VERSION, a.CALENDAR_VERSION):
        raw = a.build(data, parsed, "base", {}, conflicts, horizon="2027-01-01", method=version)
        s = fa.snapshot(settings, "p", "v", "s", a.CASE, 1, 1, a.Mapped(data=raw))
        s["workflow_provenance"] = {"test_fixture": True, "market": "ai_agents"}
        result = json.loads(fa.encode(fa.calculate(settings, json.loads(fa.encode(s)))))
        trace = result["trace"][-1]
        assert trace["address"] == version
        raw = json.loads(fa.encode(raw))
        w = project_rows(data, raw, trace)
        expected = [0] * 11 + [12000]
        assert [x["cost15"] for x in w["months"]] == expected * 4 + (
            expected if version == a.CALENDAR_VERSION else [0] * 7 + [None] * 5
        )
        book = load_workbook(
            BytesIO(
                build(
                    PATH,
                    dict(name="Control", version=1, date="20.12.2026", bundle=sha),
                    raw,
                    [dict(name=k, metrics=result["metrics"]) for k in a.CASES],
                )
            ),
            read_only=True,
        )
        assert book["Расходы и Выручка"]["BL15"].value == (
            '=IF(COUNTBLANK(BL4)=0,IF(MOD(BL5,12)=0,$D$15,0),"")'
            if version == a.CALENDAR_VERSION
            else None
        )
