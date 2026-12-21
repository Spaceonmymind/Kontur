"""Offline regression for controlled continuation, report integrity and the original receipts."""

import json
import os
from pathlib import Path
from types import SimpleNamespace
import pytest
from kontur import iftp_provider, report_language, finance_adapter, agent_replay
from kontur.partial_answer import layers


@pytest.mark.parametrize(
    "records, expected",
    [
        ([("UNKNOWN", "A-14")], {"A-13", "A-14"}),
        ([("UNKNOWN", None)], None),
        ([("RUNNING", "A-14")], None),
        ([("UNKNOWN", "wrong")], None),
    ],
)
def test_admission_does_not_forget_inherited_holds(records, expected):
    conn = SimpleNamespace(execute=lambda *_: records)
    row = {"snap": {"held_roles": ["A-13"]}, "id": "run"}
    assert iftp_provider.held_roles(conn, row, {"A-13": {}, "A-14": {}}) == expected


def test_false_claims_do_not_hide_usable_findings():
    facts = dict(
        profit=-200, levies=15, first_nonnegative_ebit_month=None, distribution=0, residual=0
    )
    metrics = dict(GAP=dict(value=20), FCF=dict(value=-100), PP=dict(error="NO_SOLUTION"))
    cases = [
        dict(name=n, actuals=facts, metrics=metrics)
        for n in ("Пессимистичный", "Базовый", "Оптимистичный")
    ]
    bad = "Проект окупается за 5 месяцев. Дефицита нет. Взносы не учтены. "
    assert (
        report_language.reconcile_commentary(bad + "Проверьте спрос.", cases) == "Проверьте спрос."
    )
    assert report_language.prose("Указано до ��ыручки. Уточните спрос.", {}) == "Уточните спрос."


@pytest.mark.skipif(
    not os.getenv("KONTUR_ROUTEIQ_CAPTURE"), reason="requires private saved responses"
)
def test_recorded_run_without_provider():
    folder = Path(os.environ["KONTUR_ROUTEIQ_CAPTURE"])
    saved = json.loads((folder / "saved").read_text())
    graph = json.loads((folder / "graph").read_text())
    groups = layers(SimpleNamespace(steps=[SimpleNamespace(**v) for v in graph["steps"]]))
    assert len(set(sum(groups, []))) == 21
    assert groups[-3:] == [
        ["A-13", "A-14", "A-15", "A-16"],
        ["A-17"],
        ["A-18", "A-19", "A-20", "A-21", "A-22"],
    ]
    for role in ("A-08", "A-09"):
        rec = saved["receipts"][role]
        assert rec["http"] == 200 and rec["finish"] == "stop"
        assert rec["raw"].count("\ufffd") == 2
        text = saved["steps"][role]["answer"]["rationale"]
        assert "\ufffd" in text
        clean = report_language.prose(text, {})
        assert clean and "повреждённый фрагмент" not in clean and "\ufffd" not in clean
    settings = SimpleNamespace(
        environment="test",
        research_experiments_enabled=True,
        research_bundle=Path("private_reference/f064.json"),
    )
    models = json.loads((folder / "models").read_text())
    for case in saved["steps"]["scenarios"]["scenarios"]:
        original = models[case["id"]]
        result = finance_adapter.calculate(settings, original["snapshot"])
        assert result["metrics"] == case["metrics"] == original["metrics"]
        assert agent_replay.finance_facts(result["trace"][-1]["months"])["profit"] < 0
        assert not case["diagnostics"]["issues"]
