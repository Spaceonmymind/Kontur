import os
import json
from pathlib import Path
import pytest
from kontur import partial_answer as p, author_recovery, assumption_review, agent_replay


def test_saved_live_authors():
    file = os.environ.get("KONTUR_LAST_AUTHOR_RECEIPTS")
    if not file:
        pytest.skip("requires private user receipts")
    items = json.loads(Path(file).read_text())
    assert len(items) == 7
    for role, raw in items.items():
        obj, opened, note = p.decode(raw)
        assert not note and not opened
        valid, missing = p.split(role, obj, opened, {})
        assert not missing
        assumption_review.extract(role, valid)
        assert author_recovery.validate(role, valid, {})[0]


@pytest.mark.parametrize("tail", ["2", "1.2", "1e", "-", "12."])
def test_cut_number(tail):
    value, opened, _ = p.decode('{"insurance_year":"12000","marketing_month":' + tail)
    assert value == {"insurance_year": "12000"} and "marketing_month" in opened


def test_prose_and_review():
    assert p.decode("Увеличение постоянных затрат снижает")[2].startswith("Увеличение")
    obj, opened, _ = p.decode('{"reason":"Высокие затраты","verdict":"CON')
    saved, missing = p.split("A-13", obj, opened, {})
    assert saved["reason"] == "Высокие затраты" and missing == ["verdict"]
    assert p.merge(saved, {"reason": "замена", "verdict": "CLARIFY"})["reason"] == "Высокие затраты"


def test_layers():
    g = agent_replay.graph()
    for s in g.steps:
        if s.name in ("A-06", "A-11", "A-03"):
            s.needs = []
        if s.name == "A-10":
            s.needs.extend(["A-06", "A-08", "A-09"])
    levels = p.layers(g)
    assert levels[0] == ["sources", "A-03", "A-06", "A-11"]
    assert levels[-3] == ["A-13", "A-14", "A-15", "A-16"]
    assert sum(map(len, levels)) == 21
    for i, group in enumerate(levels):
        for s in g.steps:
            if s.name in group:
                assert set(s.needs) <= set(sum(levels[:i], []))


def test_cut_array():
    obj, opened, _ = p.decode('{"stages":[{"name":"Идея","months":1},{"name":"Разв')
    assert obj["stages"] == [dict(name="Идея", months=1)] and opened == {"stages"}
    assert len(p.merge(obj, {"stages": [dict(name="Запуск", months=2)]}, opened)["stages"]) == 2
