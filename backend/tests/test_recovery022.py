"""Synthetic projects only. Independent closed-form commercial controls."""

from dataclasses import replace
from datetime import date
from pathlib import Path
import pytest
from financial_engine.monetization import Source, Kind, commercial_plan
from kontur import clean_inputs as c
from kontur.finance_adapter import bundle
from kontur.monetization import calculate

PATH = Path(__file__).resolve().parents[2] / "private_reference/f064.json"
if not PATH.exists():
    PATH = Path("/inputs.json")
FIRST = date(2027, 1, 1)
NOW = ((0, 10000),)
ZERO = (0,) * 60


def assumptions(mode="УСН доходы"):
    _, keys = c.layout(bundle(PATH)[0])
    # Explicit test policy: no staff, no assets or external flows.
    values = {k: 0 for k in keys if k.startswith((c.STAFF, c.REPORT, c.CAPEX))}
    values.update({c.CAPEX + f"E{i}": 120 for i in range(7, 15)})
    values.update({c.SALES + f"D{i}": 0 for i in (9, 10, 11, 12, 15, 16, 17, 18, 19)})
    values.update(
        {
            c.SALES + "D9": 10000,
            c.PLAN + "D9": (FIRST - date(1899, 12, 30)).days,
            c.PLAN + "H4": 60,
            c.FUND + "D27": mode,
            c.FUND + "D15": 0,
            c.REPORT + "D51": 0.12,
        }
    )
    return c.Inputs(
        contract=c.VERSION,
        origin="synthetic",
        status="proposed",
        source="control022",
        operands=values,
    )


def src(key, kind, unit, q, p, cost, once=False, **kw):
    return Source(
        key,
        "contract/" + key,
        key,
        Kind(kind),
        "Test " + key,
        unit,
        "B2B",
        date(2027, 3, 1),
        (0, 0, q) + ((0 if once else q),) * 57,
        (p * 100,) * 60,
        (cost * 100,) * 60,
        1,
        NOW,
        NOW,
        "synthetic:" + key,
        "proposed",
        True,
        **kw,
    )


SUB = src("subscription", "SUBSCRIPTION", "seat-month", 10, 3000, 500)
OVER = src(
    "documents",
    "USAGE_BASED",
    "document",
    1200,
    20,
    2,
    package=SUB.id,
    included_per_subscription=100,
)
LIC = src("license", "LICENSE", "license", 2, 15000, 1000, True)
INT = src("integration", "IMPLEMENTATION", "project", 1, 50000, 15000, True)
CM = (SUB, OVER, LIC, INT)
BOT = (src("tasks", "USAGE_BASED", "task", 300, 200, 40), INT)
API = (
    src("api", "SUBSCRIPTION", "client-month", 5, 4000, 300),
    src(
        "requests",
        "USAGE_BASED",
        "request",
        6000,
        3,
        1,
        package="api",
        included_per_subscription=1000,
    ),
    src("dataset", "ONE_TIME_SALE", "dataset", 1, 45000, 5000, True),
)


def run(name, sources, **kw):
    return calculate(
        PATH,
        project="synthetic-" + name,
        revision="v1",
        scenario="base",
        market=kw.get("market", "ИИ и ИИ-агенты"),
        sources=sources,
        inputs=kw.get("inputs") or assumptions(),
        marketing=ZERO,
    )


# Independent monthly amounts in RUB, not read from the generated ledger.
def recurring(amount, first=2):
    return [0] * first + [amount] * (60 - first)


def spike(base, extra):
    result = recurring(base)
    result[2] += extra
    return result


def controls():
    return {
        "Subscription": ((SUB,), recurring(30000), recurring(5000), 0),
        "ContractMind": (CM, spike(34000, 80000), spike(7400, 17000), 0),
        "TaskBot": (BOT, spike(60000, 50000), spike(12000, 15000), 0),
        "DataPulse": (API, spike(23000, 45000), spike(7500, 5000), 0),
        "Zero": ((replace(SUB, volume=ZERO),), recurring(0), recurring(0), 0),
        "Late": (
            (replace(SUB, start=date(2027, 6, 1), volume=tuple(recurring(10, 5))),),
            recurring(30000, 5),
            recurring(5000, 5),
            0,
        ),
        "Price": (
            (replace(SUB, price=(400000,) * 60), OVER, LIC, INT),
            spike(44000, 80000),
            spike(7400, 17000),
            0,
        ),
        "Volume": (
            (replace(SUB, volume=tuple(recurring(12))), OVER, LIC, INT),
            spike(36000, 80000),
            spike(8400, 17000),
            0,
        ),
        "Cost": ((replace(SUB, cost=(90000,) * 60),), recurring(30000), recurring(9000), 0),
        "Advance": (
            (replace(SUB, collections=((-1, 10000),)),),
            recurring(30000),
            recurring(5000),
            -1,
        ),
        "Deferred": (
            (replace(SUB, collections=((1, 10000),)),),
            recurring(30000),
            recurring(5000),
            1,
        ),
        "Five": (
            (*CM, src("support", "SERVICE", "hour", 5, 1000, 300)),
            spike(39000, 80000),
            spike(8900, 17000),
            0,
        ),
        "Custom": (
            (src("custom", "CUSTOM", "session", 20, 2000, 500),),
            recurring(40000),
            recurring(10000),
            0,
        ),
    }


def independent_xirr(flows):
    # Direct annual rate bisection on actual test dates, independent of F-06 log-rate.
    if max(flows) <= 0:
        return None
    years = [(date(2027 + i // 12, 1 + i % 12, 1) - FIRST).days / 365 for i in range(60)]
    if flows[-1] < 0:
        # Distinct sign brackets in the prepaid case. Never select one of them.
        def residual(r):
            return sum(f / (1 + r) ** t for f, t in zip(flows, years, strict=True))

        assert residual(-0.9999999999) < 0 < residual(0) and residual(1e9) < 0
        return "UNCONFIRMED_METHODOLOGY"
    lo, hi = -0.9, 1e9
    for _ in range(150):
        r = (lo + hi) / 2
        if sum(f / (1 + r) ** t for f, t in zip(flows, years, strict=True)) > 0:
            lo = r
        else:
            hi = r
    return lo


def verify(name):
    sources, revenues, direct, lag = controls()[name]
    actual = run(name, sources, market="Данные и API" if name == "DataPulse" else "ИИ и ИИ-агенты")
    receipts = [revenues[i - lag] if 0 <= i - lag < 60 else 0 for i in range(60)]
    margin = [receipts[i] - 10000 - direct[i] for i in range(60)]
    prefix = next((i for i, v in enumerate(margin) if v > 0), 60)
    loan = -sum(margin[:prefix])
    assert actual["need"] == -loan
    launch = 5 if name == "Late" else 2
    balance = net = profit = finance = 0
    flows = []
    for i, m in enumerate(actual["months"]):
        rev = revenues[i]
        cash = receipts[i]
        tax = rev * 0.06
        spend = direct[i] + 10000
        draw = max(-margin[i], 0)
        finance += draw
        repay = loan / (60 - launch) if i >= launch else 0
        flows.append(cash - spend - tax)
        balance += flows[-1] + draw - repay
        profit += rev - spend - tax
        net += rev - cash
        assert (m["revenue"], m["cash"], m["direct"], m["receivable"], m["advance"]) == (
            rev,
            cash,
            direct[i],
            max(net, 0),
            max(-net, 0),
        )
        assert m["funding"][35] == pytest.approx(tax)
        for row, v in {
            9: rev,
            10: -spend,
            16: rev - spend - tax,
            21: cash,
            22: -spend - tax,
            35: draw,
            44: flows[-1] + draw - repay,
            45: balance,
            46: flows[-1],
            47: sum(flows),
        }.items():
            assert m["statement"][row] == pytest.approx(v, abs=1e-7), (i, row)
    expected = dict(
        revenue=sum(revenues),
        direct=sum(direct),
        cash=sum(receipts),
        profit=profit,
        financing=finance,
        closing=balance,
        FCF=sum(flows),
        NPV=sum(v / 1.01**i for i, v in enumerate(flows, 1)),
        ROI=(sum(receipts) / finance - 1) / 12,
        PI=profit / finance,
        PP=next((i for i in range(1, 61) if sum(flows[:i]) > 1), None),
        XIRR=independent_xirr(flows),
    )
    months = actual["months"]
    measured = {k: sum(m[k] for m in months) for k in ("revenue", "direct", "cash")}
    measured.update(
        profit=sum(m["statement"][16] for m in months),
        financing=sum(m["statement"][35] for m in months),
        closing=months[-1]["statement"][45],
    )
    measured.update({k: v["value"] for k, v in actual["metrics"].items()})
    for key, v in expected.items():
        if v == "UNCONFIRMED_METHODOLOGY" or v is None:
            assert actual["metrics"][key] == dict(value=None, error=v or "NO_SOLUTION")
            measured[key] = v
        else:
            assert measured[key] == pytest.approx(v, rel=1e-10, abs=1e-7)
    return expected, measured, actual["digest"]


@pytest.mark.parametrize("name", controls())
def test_controls(name):
    verify(name)


def test_separation():
    r = run("ContractMind", CM)
    assert r["months"] == run("ContractMind", CM, market="Данные и API")["months"]
    assert r["metrics"] != run("TaskBot", BOT)["metrics"]
    assert r["sources"]["documents"]["months"][2]["billable"] == 200
    assert (
        run("zero", [replace(SUB, volume=ZERO)])["sources"][SUB.id]["months"][0]["unit_cost"]
        is None
    )
    assert (
        run("deferred", [replace(SUB, collections=((1, 10000),))])["sources"][SUB.id][
            "future_cash"
        ][0]
        == 3000000
    )


def test_split():
    s = replace(SUB, interval=3, recognition=((0, 5000), (1, 5000)))
    row = commercial_plan(FIRST, [s])[s.id]["months"]
    assert [m["cash"] for m in row[2:5]] == [9000000, 0, 0]
    assert [m["revenue"] for m in row[2:5]] == [1500000, 3000000, 3000000]
    assert row[2]["advance"] == 7500000


@pytest.mark.parametrize(
    "sources",
    [
        (SUB, SUB),
        (SUB, replace(SUB, id="again")),
        (OVER,),
        (SUB, OVER, replace(OVER, id="extra", obligation="other")),
        (replace(SUB, price=(0,)),),
        (replace(SUB, collections=((0, 7000),)),),
        (replace(SUB, volume=(-1,) * 60),),
        (replace(SUB, collections=((-3, 10000),)),),
    ],
)
def test_invalid(sources):
    with pytest.raises(ValueError):
        commercial_plan(FIRST, sources)


@pytest.mark.parametrize(
    "mode,rate", [("ОСН", 0.25), ("УСН доходы минус расходы", 0.15), ("УСН доходы", 0.06)]
)
def test_n35(mode, rate):
    result = run("tax", CM, inputs=assumptions(mode))
    for m in result["months"][9:12]:
        assert m["funding"][35] == pytest.approx(rate * m["statement"][9 if rate == 0.06 else 13])
        assert m["statement"][14] == m["statement"][26] == -m["funding"][35] < 0


if __name__ == "__main__":
    import csv
    import sys

    writer = csv.writer(sys.stdout, delimiter=";")
    writer.writerow(["project", "metric", "expected", "F06", "snapshot_sha256"])
    for case in controls():
        ref, measured, sha = verify(case)
        for key, v in ref.items():
            writer.writerow(
                [
                    case,
                    key,
                    v if v is not None else "NO_SOLUTION",
                    measured[key] if v is not None else "NO_SOLUTION",
                    sha,
                ]
            )


def test_dynamic_and_precision():
    source = replace(
        SUB,
        price=(300000,) * 59 + (300001,),
        cost=(50000,) * 59 + (50002,),
        collections=((0, 3333), (1, 6667)),
    )
    r = run("dynamics", [source])
    assert r["months"][-1]["revenue"] == 30000.10
    assert r["months"][-1]["direct"] == 5000.20
    stream = r["sources"][SUB.id]
    assert sum(m["cash"] for m in stream["months"]) + sum(stream["future_cash"]) == 174000010
    assert r["snapshot"]["sources"][0]["locked"] is True
    assert r["digest"] == run("dynamics", [source])["digest"]
    assert r["digest"] != run("dynamics", [SUB])["digest"]


def test_limit():
    many = [replace(SUB, id=str(i), obligation=str(i)) for i in range(257)]
    assert len(commercial_plan(FIRST, many[:-1])) == 256
    with pytest.raises(ValueError):
        commercial_plan(FIRST, many)


def test_no_defaults(monkeypatch):
    from kontur import monetization
    import copy

    data, sha = bundle(PATH)
    clean = assumptions()
    old = run("id", CM, inputs=clean)
    corrupted = copy.deepcopy(data)
    for k in corrupted["cases"]["baseline"]["parameters"]:
        corrupted["cases"]["baseline"]["parameters"][k] = "POISON"
    monkeypatch.setattr(monetization, "bundle", lambda p: (corrupted, sha))
    assert old == run("id", CM, inputs=clean)
    clean.operands.pop(c.SALES + "D9")
    with pytest.raises(c.Incomplete):
        run("id", CM, inputs=clean)
    clean.operands[c.SALES + "D36"] = 70000
    with pytest.raises(ValueError, match="legacy"):
        run("id", CM, inputs=clean)


def test_opposing_balances():
    late = replace(LIC, collections=((1, 10000),))
    early = replace(INT, collections=((-1, 10000),), volume=(0, 0, 0, 1) + (0,) * 56)
    m = run("two", [late, early])["months"][2]
    assert m["advance"] == 50000 and m["receivable"] == 30000
