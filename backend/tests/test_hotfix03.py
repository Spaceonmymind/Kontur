"""Offline integration of versioned snapshots, commercial pins and review."""

import json
import os
from pathlib import Path
from types import SimpleNamespace
import pytest
from kontur import agent_inputs as a, finance_adapter as fa
from kontur.agent_replay import complete_metrics
from test_recovery023 import PATH


@pytest.mark.parametrize("case", a.CASES)
def test_archived_semantic_snapshot(case):
    path = os.getenv("SUPPORTPILOT_CHECKPOINT")
    if not path:
        pytest.skip("private archive required")
    root = Path(path)
    ref = json.loads((root / "2.1" / (case + ".json")).read_text())
    row = next(
        r
        for r in map(json.loads, (root / "rows").read_text().splitlines())
        if r["id"] == ref["parent"]
    )
    original = row["snapshot"]
    assert fa.digest(original) == ref["snapshot_hash"]
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    assert fa.calculate(settings, original)["metrics"] == row["metrics"]
    raw = original["synthetic_inputs"]["data"]

    def prepared(pins):
        parsed, conflicts = a.resolve(
            raw["proposals"], raw["proposals"]["A-03"]["offers"], pins, True
        )
        mapped = a.build(
            fa.bundle(PATH)[0], parsed, case, pins, conflicts, horizon="2027-01-01", live=True
        )
        s = fa.snapshot(settings, "p", "v", "s", a.CASE, 1, 1, a.Mapped(data=mapped))
        s["workflow_provenance"] = original["workflow_provenance"]
        return json.loads(fa.encode(s))

    s = prepared({})
    assert s["contract"] == a.SEMANTIC_VERSION
    result = fa.calculate(settings, s)
    assert result["metrics"] == ref["new"]["metrics"]
    assert json.loads(fa.encode(result["trace"][-1]["months"])) == ref["new"]["months"]
    assert complete_metrics(
        dict(id="s", state="PARTIAL", metrics=result["metrics"]), result["errors"], 60
    )
    s["contract"] = a.VERSION
    with pytest.raises(ValueError):
        fa.calculate(settings, s)
    pins = {
        "A-06.first": "2027-02-01",
        "A-10.offers.enterprise_license.price": 5000000,
        "A-10.offers.enterprise_license.start": 20,
    }
    modified = prepared(pins)
    data = modified["synthetic_inputs"]["data"]
    assert data["pins"] == pins and data["proposals"]["A-06"]["first"] == "2027-02-01"
    assert fa.calculate(settings, modified)["metrics"] != result["metrics"]
