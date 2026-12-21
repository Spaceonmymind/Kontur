"""Reproduce the demand boundary and validate the sector workflow independently."""

import json
from unittest.mock import Mock
import pytest
from kontur import markets
from kontur.sector_product import checked, refresh, team_estimates
from kontur.project_analysis import market_item
from kontur.research_jobs import commercial_topics


def freeze(m, draft=False):
    conn = Mock()
    markets.freeze(conn, "p", "v", m, draft=draft)
    return json.loads(conn.execute.call_args.args[1]["m"])


@pytest.mark.parametrize("key", markets.PROFILES)
def test_draft_capacity_and_funding(key):
    m = markets.build(markets.Choice(key=key, finance={"clients": 3, "launch": 9}))
    assert set(freeze(m, True)) == {"draft", "choice"}
    assert len(set(commercial_topics(m["query"]))) == 3
    data = freeze(m)
    for c in m["cases"]:
        assert c["years"][0]["units"][3] == 3
        for y in c["years"]:
            assert y["units"][3] <= min(
                y["units"][2], y["inputs"]["SALES_CAPACITY"], y["inputs"]["DELIVERY_CAPACITY"]
            )
    for plan in data["forecast"]["plans"]:
        for case in plan["cases"]:
            assert len(case["months"]) == 60
            for row in case["months"]:
                assert sum(row["income"].values()) == pytest.approx(row["revenue"])
                assert sum(row["costs"].values()) == pytest.approx(row["cost"])
                assert row["cash"]["fcf"] == pytest.approx(
                    row["cash"]["receipts"] - row["cash"]["payments"]
                )
            assert case["investment"]["fcf"] == pytest.approx(
                sum(x["cash"]["fcf"] for x in case["months"]) - case["investment"]["capex"]
            )
            assert case["investment"]["pp"] is None or 1 <= case["investment"]["pp"] <= 60


def test_api_demand_anchor_and_alternative_tariffs():
    data = freeze(
        markets.build(
            markets.Choice(
                key="data_api",
                finance={"clients": 30, "launch": 9},
                overrides=dict(
                    DATA_PRICE_CALL=3,
                    DATA_API_CALLS_CLIENT_MONTH=5000,
                    DATA_USABLE_SHARE=0.9,
                    DATA_SOURCE_COST_SHARE=0.15,
                    DATA_PROCESSING_COST_CALL=0.05,
                    DATA_STORAGE_COST_CLIENT_MONTH=3000,
                ),
            )
        )
    )
    usage, sub = data["forecast"]["plans"]
    stress, base, fast = usage["cases"]
    assert fast["years"][4]["units"] > fast["years"][3]["units"]
    assert fast["years"][4]["units"] == pytest.approx(195.861953558)
    assert base["investment"]["npv"] == pytest.approx(2333674.52, abs=0.01)
    assert stress["months"][10]["revenue"] == 0 and stress["months"][11]["revenue"] > 0
    assert list(sub["cases"][1]["months"][10]["income"]) == ["Подписка"]
    assert usage["cases"][1]["months"][11]["revenue"] == pytest.approx(30 * 5000 * 0.9 * 3)
    assert market_item("https://vds.selectel.ru/", "Цена 150 ₽ за запрос")["tariff"] is None


def test_staff_units_and_precedence():
    base = dict(
        key="t:data:2:4",
        value=170000,
        unit="₽/чел./мес.",
        origin="hypothesis",
        low=150000,
        high=200000,
        basis="Предварительная гипотеза",
    )
    staff = team_estimates([base, dict(base, key="t:qa:1:1", unit="₽/год")])
    data = freeze(refresh(markets.build(markets.Choice(key="data_api")), {}, "test", staff))
    rows = data["forecast"]["plans"][0]["cases"][1]["months"]
    assert (
        len(staff) == 1 and rows[2]["cash"]["payroll"] == 0 and rows[3]["cash"]["payroll"] == 340000
    )
    m = markets.build(markets.Choice(key="data_api", finance={"payroll": 500000}))
    assert not refresh(m, {}, "test", staff).get("proposed_staff")
    assert not checked(m, [dict(base, key="sf_r23", unit="%", value=90, low=80, high=100)])
