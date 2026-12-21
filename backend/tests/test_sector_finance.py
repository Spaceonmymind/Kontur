from copy import deepcopy
from math import isclose
import pytest
from fastapi import HTTPException
from kontur.markets import build, Choice, PROFILES, brief
from kontur.sector_forecast import project
from kontur.sector_finance import attach, metrics


def forecast(key, **values):
    m = build(Choice(key=key, finance=values))
    return attach(m, project(m))


def test_known():
    # 2027, exactly 365 days. -100 followed by 110 at month 12
    f = [-100] + [0] * 11 + [110] + [0] * 48
    r = metrics(f, 0.1)
    assert abs(r["npv"]) < 1e-10 and r["pi"] == pytest.approx(1)
    assert r["xirr"] == pytest.approx(0.1) and r["pp"] == 12 and r["roi"] == 0.1
    f[24] = -5
    assert metrics(f, 0.1)["xirr"] is None and "корней" in metrics(f, 0.1)["reason"]
    assert metrics([-1] * 61, 0)["pp"] is None


@pytest.mark.parametrize("key", PROFILES)
def test_cash(key):
    a = forecast(key)
    b = forecast(key, equity=999999)
    for p, q in zip(a["plans"], b["plans"], strict=True):
        for c, d in zip(p["cases"], q["cases"], strict=True):
            v = c["investment"]
            assert v["npv"] == d["investment"]["npv"]
            wc = 0
            total = -v["capex"]
            for i, r in enumerate(c["months"]):
                t = r["cash"]
                assert t["opex"] == pytest.approx(490000 * v["factor"])
                assert t["tax"] == pytest.approx(max(0, t["ebit"]) * 0.2)
                assert t["fcf"] == pytest.approx(
                    t["ebit"] - t["tax"] + t["depreciation"] - t["wc"] + wc, abs=1e-6
                )
                if i < (3 if key == "govtech_finance" else 1):
                    assert t["receipts"] == 0
                wc = t["wc"]
                total += t["fcf"]
                assert isclose(total, t["balance"], abs_tol=0.0001)
            assert v["fcf"] == pytest.approx(total)
            assert sum(y["cash"]["fcf"] for y in c["years"]) == pytest.approx(total + v["capex"])
            assert sum(y["cash"]["depreciation"] for y in c["years"]) == pytest.approx(v["capex"])


def test_hand():
    m = build(Choice(key="ai_agents", finance={"lag": 0}))
    before = deepcopy(m)
    c = attach(m, project(m))["plans"][0]["cases"][1]
    assert m == before
    t = c["months"][0]
    # 430080 revenue, 3920 processing, 210000 implementation, 490000 overhead
    assert t["cash"]["fcf"] == pytest.approx(-273840)
    assert t["cash"]["tax"] == 0
    assert (
        c["investment"]["npv"]
        != forecast("ai_agents", implementation=0)["plans"][0]["cases"][1]["investment"]["npv"]
    )
    assert forecast("ai_agents", payroll=100000000)["plans"][0]["cases"][1]["investment"]["npv"] < 0
    assert brief(m)["finance_inputs"] == {"lag": 0}
    with pytest.raises(HTTPException):
        forecast("edtech", lag=1.5)
    with pytest.raises(HTTPException):
        forecast("edtech", implementation=3)


def test_unstable(monkeypatch):
    from kontur import sector_finance

    monkeypatch.setattr(sector_finance, "xirr", lambda *_: -0.999)
    result = metrics([-100] + [0] * 59 + [1], 0.2)
    assert result["xirr"] is None and "неустойчиво" in result["reason"]
