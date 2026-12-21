"""Private live data stays outside Git. Only expected replay evidence is pinned."""

import json
import os
from pathlib import Path
from types import SimpleNamespace
import pytest
from kontur import agent_inputs as a, partial_answer as p, finance_adapter as fa
from kontur.ai_gateway import analysis_hash
from test_recovery023 import PATH


def test_last_monetization_receipt():
    folder = os.getenv("KONTUR_CAPTURED_MONETIZATION")
    if not folder:
        pytest.skip("private workflow receipt and author results required")
    root = Path(folder)
    raw = json.loads((root / "raw").read_text())["A-10"]
    assert analysis_hash(raw) == "8413c33e6121247d3e3a6c501ebb58d28dcd9d18da6ac431d698b4a5d14da9f2"
    answers = json.loads((root / "answers").read_text())
    inputs = {k: dict(answer=v) for k, v in answers.items()}
    obj, opened, _ = p.decode(raw)
    assert opened == {"bases"}
    with pytest.raises(ValueError) as err:
        a.Sales.model_validate({k: v for k, v in obj.items() if k in a.Sales.model_fields})
    errors = err.value.errors()
    assert len(errors) == 4 and all(
        e["loc"][-1] == "bases" and e["input"] is None and e["type"] == "extra_forbidden"
        for e in errors
    )
    got = p.recover_author("A-10", raw, inputs, "offline", "offline")
    assert len(got["research"]["bases"]) == 1
    assert len(got["answer"]["offers"]) == 4
    for key, offer in got["answer"]["offers"].items():
        assert offer == {k: v for k, v in obj["offers"][key].items() if k != "bases"}
    answers["A-10"] = got["answer"]
    parsed, conflicts = a.resolve(answers, {}, {}, True)
    data, _ = fa.bundle(PATH)
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    for case, expected in zip(a.CASES, [-169460721.82, -125080632.33, -115205727.38], strict=True):
        m = a.build(
            data,
            parsed,
            case,
            {},
            conflicts,
            horizon="2027-01-01",
            method=a.CALENDAR_VERSION,
            live=True,
        )
        s = fa.snapshot(settings, "p", "v", "s", a.CASE, 1, 1, a.Mapped(data=m))
        s["workflow_provenance"] = {"test_fixture": False, "market": "general"}
        result = fa.calculate(settings, json.loads(fa.encode(s)))
        assert len(result["trace"][-1]["months"]) == 60
        assert round(result["metrics"]["NPV"]["value"], 2) == expected


def test_compact_change_points():
    obj = {"offers": {"service": {"volumes": {"3": [1, 2, 3], "6": [4, 5, 6]}, "bases": None}}}
    p.adapt("A-10", obj)
    points = obj["offers"]["service"]["volumes"]
    assert (
        a.expand({int(k): v["base"] for k, v in points.items()}, 3) == (0, 0, 2, 2, 2) + (5,) * 55
    )
    assert points["6"] == {"pessimistic": 4, "base": 5, "optimistic": 6}


def test_extra_operand_and_null_required_still_rejected():
    value = dict(
        assets={
            "x": dict(
                name="Сервер",
                quantity=1,
                rub_per_unit=None,
                life_months=36,
                purchase=1,
                bases=None,
                other_cost=77,
            )
        },
        rationale="План",
        source="Оценка",
    )
    assert p.split("A-07", value, set(), {})[1] == ["assets.x"]
    assert p.recover_author("A-07", json.dumps(value), {}, "offline", "offline") is None
