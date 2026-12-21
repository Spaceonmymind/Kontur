"""Tests for the explicit IFTP prototype profile against mounted reference artifacts."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from kontur.config import load_settings
from kontur.finance_adapter import bundle, calculate, snapshot
from kontur.prototype_inputs import CASE, apply, fields
from kontur.prototype_workbook import render


def test_prototype_calculates_only_verified_constants_and_preserves_formulas():
    if not Path("/demo/inputs.json").is_file() or not Path("/demo/iftp-template.xlsx").is_file():
        pytest.skip("isolated demo reference artifacts required")
    settings = load_settings()
    if not settings.prototype_finance_enabled:
        pytest.skip("prototype profile required")
    source = bundle(settings.research_bundle)[0]
    assert len(fields(source)) == 86
    with pytest.raises(ValueError):
        apply(source, {"P-4-D40": 1})
    with pytest.raises(ValueError):
        apply(source, {"P-4-E40": "100 USD"})
    with pytest.raises(ValueError):
        apply(source, {"P-4-E40": True})
    base = {"P-4-E36": 800, "P-4-E40": 250}
    alternative = {**base, "P-4-E40": 350}
    results = [calculate(settings, snapshot(settings, "p", "v", None, CASE, 1, None, inputs))
               for inputs in (base, alternative)]
    assert results[0]["metrics"]["NPV"] != results[1]["metrics"]["NPV"]
    original = settings.excel_template.read_bytes()
    personalized = render(original, source, alternative)
    with ZipFile(BytesIO(original)) as a, ZipFile(BytesIO(personalized)) as b:
        assert set(a.namelist()) == set(b.namelist())
        assert all(a.read(name) == b.read(name) for name in a.namelist()
                   if name not in {"xl/workbook.xml", "xl/worksheets/sheet4.xml"})
        worksheet = b.read("xl/worksheets/sheet4.xml")
        assert b"D38*(1+D39)" in worksheet
        assert b"<v>350</v>" in worksheet


def test_scenario_parameters_keep_locked_values_and_explicit_excel_origins():
    from kontur.prototype_inputs import scenario_parameters

    reference = Path(__file__).resolve().parents[2] / "private_reference/f064.json"
    if not reference.is_file():
        reference = Path("/demo/inputs.json")
    if not reference.is_file():
        pytest.skip("pinned prototype inputs required")
    source = bundle(reference)[0]
    saved = {"P-4-E36": 800, "P-4-D22": 100, "P-4-D9": 10000, "P-2-D7": 40000}
    origins = {"P-4-D22": {"source": "manual", "locked": True}}
    cases = scenario_parameters(source, saved, origins)
    assert [values["P-4-E36"] for values, _ in cases] == [640, 800, 960]
    assert [values["P-4-D9"] for values, _ in cases] == [9500, 10000, 10500]
    for values, metadata in cases:
        assert len(values) == len(metadata) == 86
        assert values["P-4-D22"] == 100
        assert metadata["P-4-D22"] == origins["P-4-D22"]
        assert metadata["P-4-E40"] == {"source": "excel"}


def test_contractflow_prototype_does_not_vary_the_marketing_price_dependency():
    from types import SimpleNamespace
    from kontur.prototype_inputs import scenario_parameters

    reference = Path(__file__).resolve().parents[2] / "private_reference/f064.json"
    if not reference.is_file():
        reference = Path("/demo/inputs.json")
    if not reference.is_file():
        pytest.skip("pinned prototype inputs required")
    settings = SimpleNamespace(prototype_finance_enabled=True, research_bundle=reference)
    source = bundle(reference)[0]
    cases = scenario_parameters(source, {"P-4-E36": 800, "P-4-E40": 250}, {})
    assert {values["P-4-D22"] for values, _ in cases} == {100}
    results = [calculate(settings, snapshot(settings, "p", "v", None, CASE, 1, None, values))
               for values, _ in cases]
    low, middle, high = (result["metrics"]["NPV"]["value"] for result in results)
    assert low < middle < high


def test_evidence_bound_prototype_proposal_respects_saved_and_locked_values():
    from kontur.prototype_inputs import apply_agent_proposals

    reference = Path(__file__).resolve().parents[2] / "private_reference/f064.json"
    if not reference.is_file():
        reference = Path("/demo/inputs.json")
    if not reference.is_file():
        pytest.skip("pinned prototype inputs required")
    source = bundle(reference)[0]
    proposal = dict(
        parameter_id="P-4-F40", value="900", value_type="numeric",
        unit="₽/шт.", currency=None, review="MAPPED_UNCONFIRMED",
        sources=[{"quote": "900 ₽ за единицу", "status": "UNVERIFIED"}],
        rationale="Прототипная оценка",
    )
    values, origins = apply_agent_proposals(source, {}, {}, [proposal])
    assert values == {"P-4-F40": 900}
    assert origins["P-4-F40"]["confirmed"] is False
    assert origins["P-4-F40"]["sources"][0]["status"] == "UNVERIFIED"
    locked = {"P-4-F40": {"source": "manual", "locked": True}}
    assert apply_agent_proposals(source, {"P-4-F40": 100}, locked, [proposal]) == ({"P-4-F40": 100}, locked)
    assert apply_agent_proposals(source, {}, {}, [proposal, proposal]) == ({}, {})
    assert apply_agent_proposals(source, {}, {}, [{**proposal, "unit": "₽/мес."}]) == ({}, {})


def test_mvp_economic_origins():
    from kontur.prototype_inputs import complete_plan, scenario_parameters
    if not Path("/demo/inputs.json").is_file():
        pytest.skip("isolated demo reference artifacts required")
    workbook = bundle(load_settings().research_bundle)[0]
    for topic, key, count in (("персонал", "P-3-D38", 2), ("CRM", "P-3-D28", 4), ("договоры", "P-3-D24", 3)):
        values, origins = complete_plan(workbook, {"P-3-E20": 400001},
                                        {"P-3-E20": {"source": "ai_estimate"},
                                         "P-2-C7": {"source": "manual", "locked": True}}, "SaaS " + topic)
        assert values[key] == count and origins[key]["significant"]
        assert not origins["P-3-E20"]["significant"] and "P-2-C7" not in values
        assert origins[key]["source"] == "planning" and not origins[key]["confirmed"]
        assert len(scenario_parameters(workbook, values, origins, business_plan=True)) == 3
    assert complete_plan(workbook, {}, {}, "Неопределённый продукт") == ({}, {})
