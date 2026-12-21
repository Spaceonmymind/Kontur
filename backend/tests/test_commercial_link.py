"""Price-linked commercial costs. Private replay never opens a database or provider."""

from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
from types import SimpleNamespace

from openpyxl import load_workbook
import pytest

from kontur import agent_inputs as a, author_recovery, partial_finance, scenario_checks
from kontur import finance_adapter as fa, research_documents, research_excel
from test_recovery023 import PATH, fixture

AUTHOR = "Авторское вознаграждение"
FEES = {AUTHOR: 0.4, "Приём платежа": 0.03}


def commercial():
    proposals = fixture("TaskBot")["responses"]
    for offer in proposals["A-10"]["offers"].values():
        offer.update(price_basis="gross")
    proposals["A-10"]["offers"]["tasks"].update(
        price=500,
        direct=5,
        shares=FEES,
        price_changes={"5": 550},
        volumes={"4": {"pessimistic": 60, "base": 150, "optimistic": 200}},
    )
    return proposals


@pytest.mark.parametrize(
    "price,volume,unit,total",
    [(500, 150, 200, 30000), (550, 150, 220, 33000), (500, 200, 200, 40000), (0, 200, 0, 0)],
)
def test_payment(price, volume, unit, total):
    payout = a.payment_kopecks(price * 100, 0.4)
    assert payout == unit * 100 and volume * payout == total * 100
    assert a.direct_kopecks(price * 100, 5, FEES) == 500 + payout + price * 3
    assert a.direct_kopecks(price * 100, 5, {}) == 500
    assert a.payment_kopecks(100, 0.005) == 1


@pytest.mark.parametrize("rate", [-1, 40, "40%", True, 0.0000001, float("nan")])
def test_invalid_payment(rate):
    with pytest.raises(ValueError):
        a.Offer.model_validate(dict(commercial()["A-10"]["offers"]["tasks"], shares={AUTHOR: rate}))


def validate(p):
    return author_recovery.validate(
        "A-10", deepcopy(p["A-10"]), {k: {"answer": p[k]} for k in ("A-03", "A-06")}
    )[0]


def test_schedule_multi_source_and_partial_report():
    p = commercial()
    assert validate(p)["offers"]["tasks"]["shares"] == FEES
    parsed = a.parse(p)
    plan = parsed["A-06"]
    for case, qty in zip(a.CASES, (60, 150, 200), strict=True):
        sources, terms = a.commercial_inputs(plan, parsed["A-10"], case, {}, True, plan.first)
        result = a.commercial_plan(plan.first, sources, terms=terms)
        assert set(result) == {"deployment", "tasks"}
        assert (
            result["deployment"]["months"][3]["direct"]
            == {"pessimistic": 1, "base": 2, "optimistic": 3}[case] * 50000 * 100
        )
        assert [row["direct"] for row in result["tasks"]["months"][3:5]] == [
            qty * 22000,
            qty * 24150,
        ]
    _, sections = partial_finance.project(
        {k: p[k] for k in ("A-03", "A-06", "A-10")}, {}, str(plan.first)
    )
    rows = {s["title"]: s["rows"] for s in sections}
    assert rows["Выплаты от цены"][0][:4] == ["tasks", AUTHOR, 40, 200]
    assert next(row for row in rows["Тарифы"] if row[0] == "tasks")[4:] == [220, 5]


def test_new_agent_input_cannot_duplicate_sales_as_expense():
    p = commercial()
    p["A-03"]["offers"]["commission"] = "CUSTOM"
    offers = p["A-10"]["offers"]
    offers["commission"] = dict(
        offers["tasks"],
        obligation="fee",
        price=0,
        direct=200,
        price_changes={},
        shares={},
        kind="CUSTOM",
    )
    with pytest.raises(author_recovery.Correction, match="shares"):
        validate(p)
    offers["commission"]["volumes"] = {"4": dict.fromkeys(a.CASES, 10)}
    assert validate(p)["offers"]["commission"]["price"] == 0


def corrected(snapshot, pins=None):
    """Reviewed split of this archived proposal only. No inference from amounts or prose."""
    snap = deepcopy(snapshot)
    raw = snap["synthetic_inputs"]["data"]
    props = raw["proposals"]
    offers = props["A-10"]["offers"]
    fee = offers.pop("author_revenue_share")
    sale = offers["audio_route_purchase"]
    assert fee["price"] == 0 and fee["direct"] == 200 and "40%" in fee["rationale"]
    assert fee["volumes"] == sale["volumes"] and sale["price"] == 500 and sale["direct"] == 20
    del props["A-03"]["offers"]["author_revenue_share"]
    sale.update(
        direct=5,
        shares=FEES,
        rationale="Гипотеза AI. На продажу — 5 ₽ за выдачу контента, от тарифа — 3% за приём платежа и 40% автору.",
    )
    declared = props["A-03"]["offers"]
    snap["workflow_provenance"]["declared"] = declared
    assert validate(props)["offers"]["audio_route_purchase"]["shares"] == FEES
    parsed, conflicts = a.resolve(props, declared, pins or {}, True)
    mapped = a.build(
        fa.bundle(PATH)[0],
        parsed,
        raw["case"],
        pins or {},
        conflicts,
        live=True,
        horizon=raw["horizon"],
        method=raw["method"],
    )
    snap["synthetic_inputs"]["data"] = json.loads(fa.encode(mapped))
    return snap


def test_saved_city_all_scenarios():
    folder = os.getenv("KONTUR_CITY_REPLAY_DIR")
    if not folder:
        pytest.skip("private read-only City v2 snapshots required")
    archive = json.loads((Path(folder) / "one").read_text())
    saved = json.loads((Path(folder) / "snap").read_text())
    assert archive["meta"]["name"] == "Город звучит" and archive["meta"]["version"] == 2
    state = saved["state"]
    path = "A-10.offers.audio_route_purchase."
    basis = state["assumptions"]["fields"][path + "direct"]["basis"]
    assert all(v in basis for v in ("3%", "5 рублей", "40%"))
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    models = deepcopy(archive["models"])
    for i, original in enumerate(saved["snapshots"]):
        snap = corrected(original)
        raw = snap["synthetic_inputs"]["data"]
        before = a.execute(settings, original)
        result = a.execute(settings, snap)
        trace = result["trace"][-1]
        assert result["metrics"] == before["metrics"] == models[i]["metrics"]
        assert trace["months"] == before["trace"][-1]["months"]
        assert not scenario_checks.reconcile(raw, trace)
        assert set(trace["sources"]) == {"audio_route_purchase"}
        for row in trace["sources"]["audio_route_purchase"]["months"]:
            assert row["revenue"] == row["volume"] * 50000
            assert row["direct"] == row["volume"] * 22000
        assert raw["case"] == a.CASES[i]
        section = research_documents.book(archive["meta"], raw, state, archive["snap"], i)[
            "sections"
        ][1]
        assert len(section["table"]) == 2 and section["table"][1][3] == "220,00 ₽"
        assert any("40% тарифа (предложение AI), 200,00 ₽" in line for line in section["lines"])
    assert len(saved["snapshots"]) == 3
    original = saved["snapshots"][1]
    snap = corrected(original)
    raw = snap["synthetic_inputs"]["data"]
    npv = models[1]["metrics"]["NPV"]["value"]
    sensitivities = scenario_checks.sensitivity(settings, snap, npv)
    models[1]["diagnostics"]["sensitivity"] = sensitivities
    for field, value, direct in [
        ("price", 550, 3622500),
        ("volumes.8.base", 200, 4400000),
        ("shares." + AUTHOR, 0.35, 2925000),
    ]:
        revised = corrected(original, {path + field: value})
        result = a.execute(settings, revised)
        step = result["trace"][-1]["sources"]["audio_route_purchase"]["months"][7]
        assert step["direct"] == direct
        if field == "price":
            assert (
                next(item["npv"] for item in sensitivities if item["label"] == "Цены +10%")
                == result["metrics"]["NPV"]["value"]
            )
        proof = a.provenance(
            revised["synthetic_inputs"]["data"], "source.audio_route_purchase.shares." + AUTHOR
        )
        assert proof["origin"] == ("user" if field.startswith("shares.") else "ai_hypothesis")
    wb = load_workbook(BytesIO(research_excel.build(PATH, archive["meta"], raw, models)))
    assert wb["Монетизация"].max_row == 2 and wb["Продажи"].max_row == 61
    assert wb["Выплаты"]["C2"].value == 0.4 and "'Продажи'!D9" in wb["Выплаты"]["L2"].value
    assert "'Выплаты'!L2:L3" in wb["Продажи"]["U9"].value
    assert all("заданные пользователем" not in str(row[5].value) for row in wb["Источники"].rows)
