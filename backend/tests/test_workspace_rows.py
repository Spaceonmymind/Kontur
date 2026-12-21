"""Presentation checks against IFTP 2.1, including all commercial source kinds in replay."""

import json
from types import SimpleNamespace
import pytest
from kontur import agent_inputs as a, finance_adapter as fa
from kontur.workspace_rows import project_rows, aggregate
from test_recovery023 import PATH, PRODUCTS, fixture, prepare


@pytest.mark.parametrize("name", PRODUCTS)
@pytest.mark.parametrize("case", a.CASES)
def test_projection(name, case):
    parsed, conflicts = prepare(fixture(name))
    data = fa.bundle(PATH)[0]
    raw = a.build(data, parsed, case, {}, conflicts, horizon="2027-01-01")
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    s = fa.snapshot(settings, "p", "v", "s", a.CASE, 1, 1, a.Mapped(data=raw))
    s["workflow_provenance"] = {"test_fixture": True, "market": "ai_agents"}
    s = json.loads(fa.encode(s))
    result = json.loads(fa.encode(fa.calculate(settings, s)))
    trace = result["trace"][-1]
    w = project_rows(data, s["synthetic_inputs"]["data"], trace)
    assert w["total"]["46"] == pytest.approx(result["metrics"]["FCF"]["value"], abs=0.00001)
    assert len(w["years"]) == 5
    for i, month in enumerate(w["months"]):
        assert month.items() >= trace["months"][i]["statement"].items()
        assert sum(b["months"][i]["revenue"] for b in w["sources"]) == pytest.approx(
            month["revenue"]
        )
        assert sum(b["months"][i]["cash"] for b in w["sources"]) == pytest.approx(month["21"])
    for i, y in enumerate(w["years"]):
        for key in ("45", "47", "people", "advance", "receivable"):
            assert y[key] == w["months"][i * 12 + 11][key]
        for key in ("9", "16", "21", "24", "32", "46"):
            assert y[key] == pytest.approx(sum(x[key] for x in w["months"][i * 12 : i * 12 + 12]))


def test_unknown_is_not_zero():
    assert aggregate([{"cost": None}, {"cost": 1}])["cost"] is None


def test_gap_and_margin_are_not_added():
    out = aggregate(
        [
            {"gap": 8, "gross": -3, "revenue": 5, "margin": -0.6},
            {"gap": 2, "gross": 1, "revenue": 15, "margin": 1 / 15},
        ]
    )
    assert out["gap"] == 2
    assert out["margin"] == -0.1
    assert aggregate([{"gross": -2, "revenue": 0}])["margin"] is None
