from datetime import date
from dataclasses import replace
import pytest
from financial_engine.monetization import Kind, Source, Terms, commercial_plan
from financial_engine.statements import statements_research, SHEET
from financial_engine.operational import column
from financial_engine.investment import xirr

FIRST = date(2027, 1, 1)


def offer(kind, q, price, cost, interval=1, lag=0):
    return Source(
        kind.value,
        kind.value,
        "test",
        kind,
        "control",
        "unit",
        "B2B",
        FIRST,
        tuple(q + [0] * (60 - len(q))),
        (price * 100,) * 60,
        (cost * 100,) * 60,
        interval,
        ((0, 10000),),
        ((lag, 10000),),
        "control",
        "proposed",
        False,
    )


def calculate(s, t):
    return commercial_plan(FIRST, [s], terms={s.id: t})[s.id]


@pytest.mark.parametrize("kind", [Kind.SUBSCRIPTION, Kind.LICENSE])
def test_annual(kind):
    s = offer(kind, [1] * 12, 4800000, 1200000, 12)
    t = Terms("active", 12, 12, "all", "annual")
    m = calculate(s, t)["months"]
    assert [x["revenue"] for x in m] == [40000000] * 12 + [0] * 48
    assert [x["direct"] for x in m[:12]] == [10000000] * 12
    assert sum(x["cash"] for x in m) == m[0]["cash"] == 480000000
    assert m[0]["advance"] == 440000000 and m[11]["advance"] == 0
    q = calculate(replace(s, interval=3), t)["months"]
    assert [(i + 1, x["invoice"]) for i, x in enumerate(q) if x["invoice"]] == [
        (1, 120000000),
        (4, 120000000),
        (7, 120000000),
        (10, 120000000),
    ]


def test_cohorts():
    s = offer(Kind.LICENSE, [1] * 6 + [2] * 12 + [1] * 6, 4800000, 1200000, 12, 1)
    t = Terms("active", 12, 12, "all", "renew expiring contracts first")
    m = calculate(s, t)["months"]
    assert [i + 1 for i, x in enumerate(m) if x["cash"]] == [2, 8, 14]
    assert [i + 1 for i, x in enumerate(m) if x["new_clients"]] == [1, 7]
    assert m[12]["renewals"] == 1 and m[12]["active_contracts"] == 2
    assert m[0]["receivable"] == 40000000 and m[1]["advance"] == 400000000
    with pytest.raises(ValueError):
        calculate(replace(s, volume=(1,) + (0,) * 59), t)
    with pytest.raises(ValueError):
        calculate(replace(s, collections=((-1, 10000),)), t)


def test_package_cost():
    s = offer(Kind.SUBSCRIPTION, [5], 60000, 18000)
    u = replace(
        offer(Kind.USAGE_BASED, [30000], 12, 3), package=s.id, included_per_subscription=5000
    )
    terms = {
        s.id: Terms("active", 1, 1, "all", "inclusive"),
        u.id: Terms("units", 1, 1, "excess", "base included"),
    }
    p = commercial_plan(FIRST, [s, u], terms=terms)
    assert p[u.id]["months"][0]["billable"] == 5000
    assert sum(x["months"][0]["direct"] for x in p.values()) == 10500000
    assert sum(x["months"][0]["revenue"] for x in p.values()) == 36000000
    assert (
        sum(x["months"][0]["direct"] for x in commercial_plan(FIRST, [s, u]).values()) == 18000000
    )


def test_implementation():
    s = offer(Kind.IMPLEMENTATION, [1], 350000, 200000, 1, 1)
    t = Terms("units", 1, 2, "all", "external")
    m = calculate(s, t)["months"]
    assert [(x["revenue"], x["direct"], x["cash"]) for x in m[:3]] == [
        (17500000, 10000000, 0),
        (17500000, 10000000, 35000000),
        (0, 0, 0),
    ]
    assert calculate(s, replace(t, cost_basis="payroll"))["months"][0]["direct"] == 0
    end = calculate(replace(s, volume=(0,) * 59 + (1,)), t)
    assert end["future_direct"][0] == 10000000 and end["future_cash"][0] == 35000000


def test_investment_controls():
    # 100 out now, 110 one year later. IFTP ROI and PI are workbook ratios.
    assert xirr([-100, 110], [date(2026, 1, 1), date(2027, 1, 1)]) == pytest.approx(0.10, abs=1e-10)
    prefix = SHEET + "!"
    values = {prefix + "D51": 1.2}
    for i in range(60):
        for row, v in {
            46: [-110, 242],
            47: [-110, 132],
            21: [0, 242],
            35: [110],
            16: [0, 55],
        }.items():
            values[prefix + column(i + 4) + str(row)] = v[i] if i < len(v) else 0
    rules = {
        prefix + k: dict(sheet_id="6", shared_master=None, address=k, expanded_formula="control")
        for k in ("D53", "D55", "D56", "D57")
    }
    result = statements_research(values, rules)
    for k, target in zip(rules, [100, 2, 0.1, 0.5], strict=True):
        assert result[k].value == pytest.approx(target, abs=1e-10)
