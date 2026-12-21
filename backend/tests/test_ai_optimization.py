"""Offline role contracts, adapter identity and evidence projection. No provider traffic."""

from copy import deepcopy
from io import BytesIO
import json
from types import SimpleNamespace
import pytest
from openpyxl import load_workbook
from kontur import agent_inputs as a, assumption_review as review, analysis_brief as brief
from kontur import partial_answer as partial, finance_adapter as fa, research_excel
from kontur import author_recovery
from test_recovery023 import PATH, fixture


def test_packet_protects_pins_and_preserves_field_named_title():
    schema = {"properties": {"title": {"title": "Title", "type": "string"}}}
    packet = brief.wire(
        "A-14", "Check", schema, {"checks": ["X" * 300, "a", "a"], "pins": {"n": 0}}, 180
    )
    assert packet["context"] == {"pins": {"n": 0}, "checks": ["a"], "omitted_checks": 1}
    assert packet["schema"] == {"properties": {"title": {"type": "string"}}}
    assert len(brief.TASK) == 19 and len(set(map(brief.system, brief.TASK))) == 19


def test_grouped_basis_and_evidence():
    data = fixture("TaskBot")["responses"]
    paths = ["A-09.telecom_month", "A-09.utilities_month"]
    notes = review.extract("A-09", {"bases": [{"fields": paths, "basis": "Предварительная смета"}]})
    assert len(notes["bases"]) == 1
    slots = {
        role: dict(result={"answer": obj, "research": notes if role == "A-09" else {}})
        for role, obj in data.items()
    }
    fields = review.inspect(data, {paths[1]: 0}, slots)["fields"]
    assert fields[paths[0]]["basis"] == "Предварительная смета"
    assert fields[paths[1]]["origin"] == "Ввод пользователя"
    ex = {"id": "x", "url": "https://example.test", "text": "10 ₽"}
    assert list(brief.ledger([ex, dict(ex, id="y"), dict(ex, id="z", text="20 ₽")])) == [
        ex,
        dict(ex, id="z", text="20 ₽"),
    ]


@pytest.mark.parametrize("bad", [True, 0, 61, 1.2, "4", None])
def test_bad_cycle_cannot_be_applied(bad):
    obj = fixture("TaskBot")["responses"]["A-10"]
    obj["offers"]["tasks"]["volumes"] = dict(start=bad, cycle=[[1, 2, 3]], until=60)
    partial.adapt("A-10", obj)
    with pytest.raises(ValueError):
        a.Sales.model_validate(obj)


def test_extra_terms_are_not_dropped():
    answers = fixture("TaskBot")["responses"]
    obj = answers["A-10"]
    offer = obj["offers"]["tasks"]
    offer.update(bases=None, comment="", change_currency="USD")
    kept, missing = partial.split("A-10", obj, set(), {"A-03": {"answer": answers["A-03"]}})
    assert missing == ["offers.tasks"] and set(kept["offers"]) == {"deployment"}
    del offer["change_currency"]
    offer["price_changes"] = {"4": 200}
    with pytest.raises(author_recovery.Correction):
        author_recovery.validate("A-10", obj, {k: dict(answer=v) for k, v in answers.items()})


def test_seasonal_sales_team_and_price_points():
    data, sha = fa.bundle(PATH)
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    answers = fixture("TaskBot")["responses"]
    fast = deepcopy(answers)
    cycle = [[10, 20, 30], [10, 20, 30], [4, 6, 9]]
    staff = [1, 1, 2, 3]
    fast["A-10"]["offers"]["tasks"].update(
        volumes=dict(start=4, cycle=cycle, until=60), price_changes={"10": 125}
    )
    fast["A-08"]["positions"]["engineer"]["people"] = dict(start=1, cycle=staff, until=60)
    for role in ["A-10", "A-08"]:
        partial.adapt(role, fast[role])
    answers["A-10"]["offers"]["tasks"].update(
        volumes={str(i): dict(zip(a.CASES, cycle[(i - 4) % 3], strict=True)) for i in range(4, 61)},
        price_changes={"10": 125},
    )
    answers["A-08"]["positions"]["engineer"]["people"] = {
        str(i): staff[(i - 1) % 4] for i in range(1, 61)
    }
    models = []
    for case, label in zip(a.CASES, research_excel.CASES, strict=True):
        runs = []
        for responses in [answers, fast]:
            parsed, conflicts = a.resolve(responses, {}, {}, True)
            raw = a.build(
                data, parsed, case, {}, conflicts, horizon="2027-01-01", method=a.CALENDAR_VERSION
            )
            snap = fa.snapshot(settings, "p", "v", "s", a.CASE, 1, 1, a.Mapped(data=raw))
            snap["workflow_provenance"] = dict(test_fixture=True, market="general")
            result = fa.calculate(settings, json.loads(fa.encode(snap)))
            assert (
                list(next(s for s in raw["sources"] if s["id"] == "tasks")["price"])
                == [6000] * 9 + [12500] * 51
            )
            runs.append((result["metrics"], result["trace"][-1]["months"]))
        assert runs[0] == runs[1] and len(runs[0][1]) == 60
        models.append(dict(name=label, metrics=result["metrics"]))
    meta = dict(bundle=sha, name="Calendars", version=1, date="2026-12-20")
    wb = load_workbook(
        BytesIO(research_excel.build(PATH, meta, json.loads(fa.encode(raw)), models))
    )
    sheet = wb["Продажи"]
    assert (
        sheet["O71"].value == 125
        and sheet["O72"].value == "=O71"
        and "D71*O71" in sheet["E71"].value
    )


def test_separate_provenance_by_quote_and_date():
    source = dict(title="Источник", quote="Цена 10 ₽")
    lines = review.citations(
        {"one": source, "two": source, "three": dict(source, published="2026-03-01")}
    )
    assert len(lines) == 2 and "one, two" in lines[0] and "2026-03-01" in lines[1]


def test_archive_all_stages():
    from pathlib import Path
    import os

    archive = os.getenv("KONTUR_OPT_REPLAY")
    if not archive:
        pytest.skip("private 21-step workflow snapshot required")
    steps = json.loads(Path(archive).read_text())["steps"]
    assert set(steps) == set(brief.TASK) | {"sources", "scenarios"}
    for role in brief.TASK:
        saved = steps[role]
        answer = deepcopy(saved.get("answer") or saved["opinion"])
        if role > "A-17":
            answer["summary"] = saved["summary"]
        # Re-validate saved structures, then break only a final, optional annotation.
        obj, opened, _ = partial.decode(json.dumps(answer)[:-1] + ',"comment":')
        accepted, missing = partial.split(role, obj, opened, steps)
        assert not missing and accepted == answer, role
