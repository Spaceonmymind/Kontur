"""Export a real controlled input set, never accepting calculated figures from the client."""

from io import BytesIO
import json
from types import SimpleNamespace
import pytest
from openpyxl import load_workbook
from test_recovery023 import PATH, fixture, prepare
from kontur import agent_inputs as a, research_excel as x
from kontur.finance_adapter import bundle, calculate, encode, snapshot


@pytest.fixture(scope="module")
def exported():
    f = fixture("ContractMind")
    parsed, conflicts = prepare(f)
    data, sha = bundle(PATH)
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    models = []
    for case, label in zip(a.CASES, x.CASES, strict=True):
        raw = a.build(data, parsed, case, {}, conflicts)
        snap = snapshot(settings, "p", "v", "s", a.CASE, 1, 1, a.Mapped(data=raw))
        snap["workflow_provenance"] = dict(market=f["market"])
        result = calculate(settings, json.loads(encode(snap)))
        models.append(dict(name=label, metrics=result["metrics"]))
    meta = dict(bundle=sha, name="=NOT_A_FORMULA()", version=4, date="2026-12-18")
    return load_workbook(BytesIO(x.build(PATH, meta, json.loads(encode(raw)), models))), models


def test_dynamic_sources(exported):
    wb, _ = exported
    assert wb["Обзор"]["B2"].data_type == "s"
    assert wb["Монетизация"].max_row == 5
    assert wb["Продажи"].max_row == 241
    assert "LOOKUP" in wb["Продажи"]["C2"].value
    assert "C182" in wb["Продажи"]["D2"].value
    assert "SUMIF" in wb["Расходы и Выручка"]["E51"].value
    assert "SUMIF" in wb["ОФР + ОДДС"]["D21"].value
    assert wb["Финансирование и Налоги"]["N35"].data_type == "f"
    assert not any(c.data_type == "f" for row in wb["Источники"] for c in row)


def test_comparison_and_ambiguity(exported):
    wb, models = exported
    assert wb["Обзор"]["B5"].value == 3
    for i, model in enumerate(models, 7):
        assert abs(wb["Обзор"][f"B{i}"].value - model["metrics"]["NPV"]["value"]) <= 0.01
    assert wb["Обзор"]["C8"].value == "Неоднозначно"
    assert wb["Обзор"]["D8"].value == "Нет за 60 мес."
    assert wb["ОФР + ОДДС"]["D53"].value == "=NPV(D51/12,D46:BK46)"
