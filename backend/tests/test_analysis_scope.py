"""Plan, historical default and numeric projections, without any outbound calls."""

from copy import deepcopy
from itertools import combinations
from types import SimpleNamespace
import pytest
from pydantic import ValidationError

from kontur import analysis_scope as scope, agent_replay as ar
from kontur.partial_finance import project
from kontur.workflow_definition import Definition
from test_recovery023 import fixture


@pytest.mark.parametrize(
    "mode,ai,total", [("investment", 19, 21), ("planning", 9, 11), ("express", 4, 5)]
)
def test_presets(mode, ai, total):
    p = scope.plan(scope.Intent(mode=mode))
    assert (len(p["roles"]), len(p["nodes"])) == (ai, total)
    if mode == "investment":
        historical = scope.initial(
            SimpleNamespace(execute=lambda *args: SimpleNamespace(scalar=lambda: None)), None
        )
        assert p == scope.plan(historical)
        assert scope.restrict(ar.provider_graph(), p) == ar.provider_graph()
    if mode == "express":
        assert "scenarios" not in p["nodes"]


@pytest.mark.parametrize(
    "spec",
    [
        dict(mode="selective"),
        dict(mode="selective", blocks=["foo"]),
        dict(mode="planning", blocks=["plan"]),
        dict(mode="selective", blocks=["plan", "plan"]),
        dict(mode="express", nodes=["scenarios"]),
        dict(max_ai_calls=21),
    ],
)
def test_no_client_graph(spec):
    with pytest.raises(ValidationError):
        scope.Intent(**spec)


def test_all_block_combinations(monkeypatch):
    # Validate all unique projected graphs, including 14..18 role plans.
    graph = ar.provider_graph()
    monkeypatch.setattr(ar, "provider_graph", lambda: graph)
    checked = set()
    expected = [1, 1, 1, 2, 3, 3, 3, 6, 7, 9, 14, 11, 10, 10, 10]
    for width in range(1, 16):
        for i, blocks in enumerate(combinations(scope.BLOCKS, width)):
            p = scope.plan(scope.Intent(mode="selective", blocks=list(blocks)))
            if width == 1:
                assert len(p["roles"]) == expected[i]
            assert set(blocks) <= p["included"].keys()
            key = tuple(p["nodes"])
            if key in checked:
                continue
            checked.add(key)
            g = scope.restrict(graph.model_copy(deep=True), p)
            g.max_ai_calls = len(p["roles"])
            Definition.model_validate(g.model_dump())
            assert all(set(s.needs) <= set(key) for s in g.steps)
            assert all(s.name in p["roles"] or s.name in {"sources", "scenarios"} for s in g.steps)
            if "scenarios" in key:
                assert ar.a.ROLES.keys() <= set(key)
            if "A-17" in key:
                assert {"A-13", "A-14", "A-15", "A-16"} <= set(key)


def sample():
    f = fixture("DataPulse")["responses"]
    for v in f["A-10"]["offers"].values():
        v["price_basis"] = "net"
    return f


def rows(f, pins=None):
    _, sections = project(f, pins or {}, "2027-01-01")
    return {s["title"]: s["rows"] for s in sections}


def test_known_amounts_and_tax_dependency():
    f = sample()
    original = deepcopy(f)
    data = rows(f)
    assert f == original
    assert data["Команда и выплаты"][3] == ["04.2027", 3, 342000, 393103.45, 511820.69]
    assert data["Капитальные затраты · первичная закупка"] == [["server", 2, 120000, 240000, 48]]
    assert ["Лицензии", "год", 12000] in data["Операционные расходы"]
    assert ["Коммунальные расходы", "месяц", 0] in data["Операционные расходы"]
    assert data["Договорный прогноз · Базовый"][3] == ["04.2027", 1030000, 151000, 1030000]
    assert all(len(v) == 60 for k, v in data.items() if "прогноз" in k)
    partial = rows(
        {k: f[k] for k in ("A-06", "A-08")}, {"A-08.positions.engineer.net_rub_month": 110000}
    )
    assert partial["Команда и выплаты"][3] == ["04.2027", 3, 302000]
    assert "Операционные расходы" not in partial
    assert f == original


def test_missing_is_not_zero():
    f = sample()
    del f["A-09"]["utilities_month"]
    with pytest.raises(ValidationError):
        rows(f)
    f = sample()
    f["A-10"]["offers"]["subscription"]["cost_unit"] = "RUB/task"
    with pytest.raises(ValueError):
        rows(f)
    f = sample()
    del f["A-10"]["offers"]["subscription"]["price_basis"]
    with pytest.raises(ValueError):
        rows(f)


def test_saved_stockpilot_sections():
    import os
    import json
    from zipfile import ZipFile
    from kontur import finance_adapter as fa
    from test_recovery023 import PATH

    archive = os.getenv("KONTUR_STOCKPILOT_AUDIT")
    if not archive:
        pytest.skip("local saved StockPilot inputs required")
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    with ZipFile(archive) as z:
        for i, case in enumerate(ar.a.CASES):
            snap = json.loads(z.read(f"StockPilot/{case}/engine-input.json"))
            snap.update(project_id="StockPilot", version_id="v2", scenario_id=case)
            complete = fa.calculate(settings, snap)["trace"][-1]
            raw = snap["synthetic_inputs"]["data"]
            _, sections = project(raw["proposals"], raw["pins"], raw["horizon"])
            sales = [s for s in sections if "прогноз" in s["title"]][i]["rows"]
            pay = next(s["rows"] for s in sections if s["title"] == "Команда и выплаты")
            assert len(sales) == len(pay) == len(complete["months"]) == 60
            for m, month in enumerate(complete["months"]):
                assert sales[m][1:] == [
                    sum(s["months"][m][k] for s in complete["sources"].values()) / 100
                    for k in ("revenue", "direct", "cash")
                ]
                for k, v in zip(("net", "gross_pay", "payroll"), pay[m][2:], strict=True):
                    assert abs(v - sum(x[k] for x in month["staff"].values())) < 0.01


def test_partial_churn_keeps_missing_distinct_from_zero():
    f = sample()
    f["A-10"]["offers"]["subscription"].update(
        recognition=1, monthly_churn={"base": 0.01, "optimistic": 0}
    )
    result = rows(f)
    series = [r for k, r in result.items() if k.startswith("Подписка ·")]
    assert len(series) == 2 and len(series[0]) == 60 and len(series[1]) == 60
    assert sum(m[4] for m in series[0]) > 0 and not sum(m[4] for m in series[1])
    assert all(m[1] == m[3] + m[5] and m[2] == m[3] + m[4] for s in series for m in s)
