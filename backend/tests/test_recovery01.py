"""Only isolated research jobs. No provider, reference workbook or demo DSN."""

import json
import os
import time
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_f064 import lab as research_lab, post  # noqa: F401

from kontur import markets
from kontur.finance_adapter import digest
from kontur.financial_inputs import OPERANDS, Mapping, adapt
from kontur.sector_product import batch_for_market, proposed_inputs
from kontur.workflow_executors import Blocked

VALUES = dict(
    launch_month=4,
    server_quantity=2,
    server_unit_cost=125000,
    employees=2,
    salary=140000,
    server_rent=35000,
    marketing_per_sale=20,
    stock_2_volume=120,
    stock_2_price=900,
)


def sample(pid, vid, sid):
    return dict(
        schema_version="iftp-inputs/1",
        project_id=pid,
        version_id=vid,
        scenario_id=sid,
        inputs=[
            dict(
                parameter=k,
                label=label,
                address=address,
                unit=unit,
                period=period,
                value=VALUES[k],
                source="recovery-01/" + k,
                origin="synthetic",
                confirmation="proposed",
                scenario_id=sid,
                locked=k == "employees",
            )
            for k, (label, address, unit, period) in OPERANDS.items()
        ],
    )


@pytest.mark.parametrize(
    "change",
    [
        {"period": "year"},
        {"unit": "clients"},
        {"address": "Расходы и Выручка!D40"},
        {"label": "invented"},
        {"scenario_id": str(uuid4())},
        {"value": True},
        {"value": 37},
        {"origin": "calculated"},
        {"origin": "ai_hypothesis"},
        {"origin": "verified_market"},
        {"origin": "template"},
        {"confirmation": "confirmed"},
        {"source": " "},
        {"parameter": "salary"},
    ],
)
def test_bad_input(change):
    payload = sample(uuid4(), uuid4(), uuid4())
    payload["inputs"][0].update(change)
    with pytest.raises(ValueError):
        adapt(Mapping.model_validate(payload))


@pytest.mark.parametrize("key", markets.PROFILES)
def test_industry_supplies_inputs_only(key, monkeypatch):
    from kontur import sector_finance

    monkeypatch.setattr(sector_finance, "attach", Mock(side_effect=AssertionError))
    m = markets.build(markets.Choice(key=key))
    slot = {"result": {"sector_items": {"launch": {"value": 4}}}}
    proposal = proposed_inputs(m, {"A-03": slot}, uuid4())
    db = Mock()
    markets.save_inputs(db, "p", "v", proposal)
    saved = json.loads(db.execute.call_args.args[1]["m"])
    assert saved["advice"]["launch"]["value"] == 4 and saved["draft"]
    assert len(saved["cases"]) == 3 and "forecast" not in saved
    assert all(len(c["years"]) == 5 for c in saved["cases"])
    monkeypatch.setattr("kontur.projects.project", lambda *a, **kw: {"revision": 1})
    monkeypatch.setattr("kontur.projects.writable", lambda _: None)
    db.execute.return_value.scalar.return_value = None
    row = dict(id=uuid4(), project_id=uuid4(), owner_id=uuid4(), input_version=uuid4())
    db.execute.return_value.first.return_value = SimpleNamespace(
        id=row["input_version"], project_revision=1
    )
    with pytest.raises(Blocked, match="IFTP_MAPPING_REQUIRED"):
        batch_for_market(db, SimpleNamespace(row=row), m, {"A-03": slot})


@pytest.mark.integration
@pytest.mark.skipif(not os.getenv("F064_HASHES"), reason="requires isolated F-06 lab")
def test_mapped_job(research_lab):  # noqa: F811
    x = research_lab
    pid, sid, vid = x.projects[0]
    data = sample(pid, vid, sid)
    key = str(uuid4())
    path = x.path + "/experiments"
    assert post(x.b, path, data).status_code == 403
    response = post(x.a, path, data, key)
    assert response.status_code == 202, response.text
    jid = response.json()["id"]
    data["inputs"].reverse()
    assert post(x.a, path, data, key).json()["id"] == jid
    data["inputs"][0]["locked"] = True
    assert post(x.a, path, data, key).status_code == 409
    data["inputs"][0]["origin"] = "template"
    assert post(x.a, path, data).status_code == 422
    for _ in range(160):
        status = x.a.get(x.path + "/" + jid).json()["state"]
        if status not in {"WAITING", "RUNNING"}:
            break
        time.sleep(0.2)
    assert status == "SUCCEEDED", status
    result = x.a.get(x.path + "/" + jid + "/result").json()
    assert result["research"] and not result["production_approved"]
    with x.engine.connect() as conn:
        row = conn.execute(
            text("""SELECT j.state,i.snapshot,i.digest,r.trace
          FROM calculation_jobs j JOIN calculation_inputs i ON i.job_id=j.id
          JOIN calculation_results r ON r.job_id=j.id
          WHERE j.project_id=:p AND j.version_id=:v AND j.scenario_id=:s
          AND j.request_key=:k AND j.id=:j"""),
            dict(p=pid, v=vid, s=sid, k=key, j=jid),
        ).one()
    assert row.state == status and digest(row.snapshot) == row.digest == result["digest"]
    assert len({c["address"] for c in row.trace}) == 6674
    provenance = row.snapshot["workflow_provenance"]
    assert len(provenance["inputs"]) == 9
    for item in provenance["inputs"]:
        assert row.snapshot["parameters"][item["address"]] == VALUES[item["parameter"]]
        assert item["locked"] == (item["parameter"] == "employees")
    print(
        "RECOVERY_PROOF", pid, vid, sid, jid, status, row.digest, len(row.trace), result["metrics"]
    )


@pytest.mark.integration
@pytest.mark.skipif(not os.getenv("F064_HASHES"), reason="requires isolated F-06 lab")
def test_historical_sector_is_not_inherited(research_lab):  # noqa: F811
    from uuid import UUID

    x = research_lab
    pid, _, vid = x.projects[0]
    with x.engine.begin() as conn:
        markets.freeze(conn, UUID(pid), UUID(vid), markets.build(markets.Choice(key="ai_agents")))
    root = f"projects/{pid}/versions"
    saved = x.a.get(f"{root}/{vid}/market").json()
    assert saved["forecast"]["profile"] == "SF-1.0"
    newer = post(x.a, root, {"revision": 2}).json()["id"]
    candidate = x.a.get(f"{root}/{newer}/market").json()
    assert candidate["draft"] and "forecast" not in candidate
    assert x.a.get(f"{root}/{newer}/sector.xlsx").status_code == 404
    assert x.a.get(f"{root}/{vid}/market").json() == saved
