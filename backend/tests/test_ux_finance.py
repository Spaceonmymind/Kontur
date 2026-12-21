from pathlib import Path
import pytest
from kontur.clarifications import summarize
from kontur.finance_adapter import bundle
from kontur.prototype_inputs import scenario_parameters
from kontur.scenario_explanation import explain, _npv

DESCRIPTION = "Разовая лицензия на устройство"


def test_answers():
    info = dict(buyers="2", devices="200", cac="не знаю", launch_month="14")
    before = summarize(DESCRIPTION, info)
    assert before["changes"] == {"P-4-D36": 400, "P-1-H5": 14}
    assert summarize(DESCRIPTION, {**info, "cac": "250000"})["changes"]["P-4-D22"] == 1250
    assert summarize(DESCRIPTION, {**info, "devices": "100"})["changes"]["P-4-D36"] == 200
    assert summarize(DESCRIPTION, {**info, "sales_volume": "55"})["errors"]
    assert summarize(DESCRIPTION, {**info, "launch_month": "10 или 14"})["errors"]
    assert not summarize("Подписка", info)["changes"].get("P-4-D36")
    assert not summarize(DESCRIPTION, {"unit_price": "10000", "payroll": "500000"})["changes"]


def test_inverted_pair_and_lock():
    path = Path(__file__).resolve().parents[2] / "private_reference/f064.json"
    if not path.is_file():
        pytest.skip("pinned workbook data required")
    book = bundle(path)[0]
    cases = scenario_parameters(
        book,
        {"P-4-D39": 0.8},
        {"P-4-D39": {"source": "manual", "locked": True}},
        business_plan=True,
    )
    assert all(v["P-4-D39"] == 0.8 for v, _ in cases)
    base = cases[1][0]
    rows = []
    for expense in (200, 100, 100):
        values = {**base, "P-4-D22": expense}
        rows.append(
            dict(
                inputs=values,
                stale=False,
                metrics=dict(NPV=dict(value=_npv(path, tuple(sorted(values.items()))))),
            )
        )
    explain(path, rows)
    assert rows[0]["sensitivity"]["P-4-D22"] > 0
    assert "sensitivity" not in rows[1]
