"""Release checks using only resources from the public checkout."""

import hashlib
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from financial_engine.contract import load_contract
from financial_engine.operational import capex, project_plan
from kontur import clean_inputs, finance_adapter

ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "resources/iftp-runtime.json"


def test_release_bundle_covers_reference_without_scenario_data():
    settings = SimpleNamespace(environment="production", research_bundle=RULES)
    finance_adapter.check_runtime(settings)
    data, digest = finance_adapter.bundle(RULES)
    assert (
        digest
        == hashlib.sha256(RULES.read_bytes()).hexdigest()
        == finance_adapter.RUNTIME_SHA
    )
    assert set(data) == {"records", "addresses"}
    assert len(set(data["addresses"])) == len(data["addresses"]) == 2381
    assert len(clean_inputs.layout(data)[1]) == 910
    records = data["records"]
    assert len(records) == 6538
    assert all(
        k == row["cell_id"] and row["expanded_formula"] for k, row in records.items()
    )
    catalog = load_contract(ROOT / "docs/model")["formulas"]["rules"]
    expected = {cell for rule in catalog for cell in rule["applies_to"]}
    plan = project_plan(
        {"План проекта!H4": 60, "План проекта!D9": 46023, "План проекта!D10": 1}
    )
    assets = capex(
        {f"Капитальные затраты!{col}{row}": 1 for row in range(7, 15) for col in "CDE"}
    )
    assert (len(plan), len(assets), len(expected)) == (118, 18, 6674)
    assert records.keys() | plan.keys() | assets.keys() == expected
    assert expected.isdisjoint(data["addresses"])


@pytest.mark.parametrize("damage", ["missing", "truncated", "modified"])
def test_invalid_rules_stop_production(tmp_path, damage):
    target = tmp_path / "iftp-runtime.json"
    if damage == "truncated":
        target.write_bytes(RULES.read_bytes()[:-1])
    elif damage == "modified":
        target.write_bytes(RULES.read_bytes().replace(b"true", b"null", 1))
    settings = SimpleNamespace(environment="production", research_bundle=target)
    with pytest.raises(RuntimeError, match="SHA-256"):
        finance_adapter.check_runtime(settings)


def test_build_and_deployment_pin_same_rules():
    script = ROOT / "scripts/deploy/vps.sh"
    subprocess.run(["bash", "-n", str(script)], check=True)
    for source in (script, ROOT / "backend/Dockerfile"):
        assert finance_adapter.RUNTIME_SHA in source.read_text()
    assert "resources/iftp-runtime.json" in (ROOT / "backend/Dockerfile").read_text()
    assert "/opt/kontur/iftp-runtime.json" in (ROOT / "compose.yaml").read_text()
