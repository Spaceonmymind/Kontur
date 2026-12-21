"""Saved structured role responses. No provider traffic."""

from pathlib import Path
import json
import time
from types import SimpleNamespace
import pytest
from sqlalchemy import text
from test_f064 import lab, post, uid  # noqa: F401
from kontur import agent_inputs as a, clean_inputs as c
from kontur.finance_adapter import bundle, calculate, snapshot


PATH = Path(__file__).resolve().parents[2] / "private_reference/f064.json"
if not PATH.exists():
    PATH = Path("/inputs.json")
PRODUCTS = {
    "ContractMind": [
        ("subscription", "SUBSCRIPTION", "client", 30, 18000, 1800),
        ("documents", "USAGE_BASED", "document", 4500, 35, 3),
        ("license", "LICENSE", "license", 3, 140000, 25000),
        ("integrations", "IMPLEMENTATION", "project", 2, 250000, 40000),
    ],
    "TaskBot": [
        ("tasks", "USAGE_BASED", "task", 12000, 60, 8),
        ("deployment", "IMPLEMENTATION", "project", 2, 180000, 50000),
    ],
    "DataPulse": [
        ("subscription", "SUBSCRIPTION", "client", 20, 26000, 3500),
        ("requests", "USAGE_BASED", "request", 50000, 5, 1),
        ("dataset", "ONE_TIME_SALE", "dataset", 3, 120000, 17000),
    ],
}


def fixture(name):
    offers = {}
    for key, kind, unit, q, p, d in PRODUCTS[name]:
        package = key in ("documents", "requests")
        volumes = {"4": dict(pessimistic=q * 2 // 3, base=q, optimistic=q * 3 // 2)}
        if kind in ("LICENSE", "IMPLEMENTATION", "ONE_TIME_SALE"):
            volumes["5"] = dict(pessimistic=0, base=0, optimistic=0)
        offers[key] = dict(
            name=key,
            kind=kind,
            description=name + " " + key,
            unit=unit,
            segment="B2B",
            start=4,
            obligation=key,
            price=p,
            direct=d,
            volumes=volumes,
            price_unit="RUB/" + unit,
            cost_unit="RUB/" + unit,
            interval=1,
            recognition=0,
            cash_lag=1 if kind == "LICENSE" else 0,
            package="subscription" if package else None,
            included={"documents": 100, "requests": 1000}.get(key, 0),
            rationale="Synthetic sales plan for " + name + " " + key,
        )
    declared = {k: v["kind"] for k, v in offers.items()}
    blocks = {
        "A-03": dict(audience="B2B", offers=declared.copy()),
        "A-05": dict(competitors=["synthetic vendor"], limitations="no verified prices"),
        "A-06": dict(
            first="2027-01-01",
            stages=[dict(name="MVP", months=2), dict(name="QA", months=1)],
            launch=4,
        ),
        "A-07": dict(
            assets=dict(
                server=dict(
                    name="server", quantity=2, rub_per_unit=120000, life_months=48, purchase=1
                )
            )
        ),
        "A-08": dict(
            positions=dict(
                engineer=dict(title="engineer", net_rub_month=130000, people={"1": 1, "4": 2}),
                analyst=dict(title="analyst", net_rub_month=82000, people={"1": 0, "3": 1}),
            )
        ),
        "A-09": dict(
            infrastructure_month=15000,
            utilities_month=0,
            telecom_month=4000,
            licenses_year=12000,
            insurance_year=0,
            support_month=16000,
            administration_month=6000,
            other_quarter=0,
            other_year=0,
            marketing_month=15000,
            variable_basis="direct_including_api_ai",
            unit="RUB",
        ),
        "A-10": dict(offers=offers),
        "A-11": dict(regime="УСН доходы"),
        "A-12": dict(
            interest=0.1, discount=0.18, equity_rub=100000, equity_month=1, other_flows="none"
        ),
    }
    for role, block in blocks.items():
        block.update(source="synthetic/" + role, rationale=name + " test assumption " + role)
    return dict(
        market="data_api" if name == "DataPulse" else "ai_agents",
        declared=declared,
        accept_hypotheses=True,
        pins={},
        responses=blocks,
    )


def prepare(f):
    return a.resolve(f["responses"], f["declared"], f["pins"], f["accept_hypotheses"])


@pytest.mark.parametrize("name", PRODUCTS)
def test_mapping(name):
    f = fixture(name)
    roles, conflicts = prepare(f)
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    for case in a.CASES:
        mapped = a.build(bundle(PATH)[0], roles, case, {}, conflicts)
        snap = snapshot(settings, "p", "v", "s", a.CASE, 1, 1, a.Mapped(data=mapped))
        snap["workflow_provenance"] = dict(market=f["market"])
        result = calculate(settings, json.loads(json.dumps(snap, sort_keys=True)))
        assert len(result["series"]) == 60
        assert result["trace"][-1]["months"][0]["statement"][37] == 100000


@pytest.mark.parametrize(
    "bad", ["missing", "format", "cost", "conflict", "omitted", "consent", "units", "time"]
)
def test_fail_closed(bad):
    f = fixture("ContractMind")
    answers = f["responses"]
    if bad == "missing":
        del answers["A-10"]
    if bad == "format":
        answers["A-10"]["NPV"] = 9000
    if bad == "cost":
        del answers["A-09"]["utilities_month"]
    if bad == "conflict":
        answers["A-03"]["offers"]["documents"] = "LICENSE"
    if bad == "omitted":
        for role in ("A-03", "A-10"):
            del answers[role]["offers"]["license"]
    if bad == "consent":
        f["accept_hypotheses"] = False
    if bad == "units":
        answers["A-10"]["offers"]["documents"]["price_unit"] = "USD/document"
    if bad == "time":
        answers["A-07"]["assets"]["server"]["purchase"] = 3
    with pytest.raises(ValueError):
        parsed, conflicts = prepare(f)
        a.build(bundle(PATH)[0], parsed, "base", {}, conflicts)


@pytest.mark.parametrize("name", PRODUCTS)
def test_replay(lab, name):  # noqa: F811
    x = lab
    # The shared F-06 lab starts three reference jobs. Respect its 10/minute cap.
    for _ in range(70):
        with x.engine.connect() as conn:
            recent = conn.execute(
                text("""SELECT count(*) FROM calculation_jobs j JOIN projects p ON j.project_id=p.id
             WHERE p.owner_id=:owner AND j.created_at>now()-interval '1 minute'"""),
                dict(owner=x.s.research_owner),
            ).scalar()
        if recent + (6 if name == "ContractMind" else 3) <= 10:
            break
        time.sleep(1)
    f = fixture(name)
    pid = post(
        x.a, "projects", dict(name=name, description="B2B " + name + " " + ", ".join(f["declared"]))
    ).json()["id"]
    root = "projects/" + pid
    vid = post(x.a, root + "/versions", dict(revision=1)).json()["id"]
    path = root + "/workflows/iftp2-replay/" + vid
    if name == "ContractMind":
        f["pins"] = {"A-10.offers.subscription.price": 19000}
    assert post(x.b, path, f).status_code == 404
    key = uid()
    r = post(x.a, path, f, key)
    assert r.status_code == 201, r.text
    wid = r.json()["id"]
    assert post(x.a, path, f, key).json()["id"] == wid
    url = root + "/workflows/" + wid
    for _ in range(300):
        state = x.a.get(url).json()["state"]
        if state in ("SUCCEEDED", "PARTIAL", "BLOCKED", "FAILED"):
            break
        time.sleep(0.25)
    slots = x.a.get(url + "/steps").json()
    print("STEPS", [(s["name"], s["state"], s["error"]) for s in slots])
    block = next(s["result"] for s in slots if s["name"] == "scenarios")
    assert block and len(block["scenarios"]) == 3, block
    assert state in ("SUCCEEDED", "PARTIAL")
    if name == "ContractMind":
        assert block["conflicts"][0]["locked"] == 19000
    npvs = set()
    with x.engine.connect() as conn:
        for i, s in enumerate(block["scenarios"]):
            snap, series, trace, metrics = conn.execute(
                text("""SELECT i.snapshot,r.series,r.trace,r.metrics
            FROM calculation_jobs j JOIN calculation_inputs i ON i.job_id=j.id JOIN calculation_results r ON r.job_id=j.id
            WHERE j.id=:j AND j.project_id=:p AND j.version_id=:v"""),
                dict(j=s["id"], p=pid, v=block["version_id"]),
            ).one()
            payload = snap["synthetic_inputs"]["data"]
            assert snap["contract"] == "IFTP-2.0-research" and payload["case"] == a.CASES[i]
            assert len(series) == 60 and len(payload["sources"]) == len(PRODUCTS[name])
            assert snap["workflow_provenance"]["run"] == wid
            assert metrics == s["metrics"]
            assert (
                x.a.get(root + "/calculations/" + s["id"] + "/result").json()["metrics"] == metrics
            )
            assert a.provenance(payload, c.STAFF + "K10")["value"] == 2
            assert trace[-1]["months"][3]["statement"]["24"] == pytest.approx(
                -(82000 + 130000 * 2) / 0.87 * 1.302
            )
            assert trace[-1]["months"][0]["statement"]["32"] == -240000
            assert trace[-1]["months"][0]["statement"]["37"] == 100000
            assert payload["proposals"]["A-10"]["offers"].keys() == f["declared"].keys()
            assert metrics["NPV"]["value"] is not None
            npvs.add(metrics["NPV"]["value"])
            print(
                "PROOF",
                json.dumps(
                    [
                        name,
                        a.CASES[i],
                        wid,
                        s["id"],
                        sum(m["revenue"] for m in trace[-1]["months"]),
                        metrics,
                    ]
                ),
            )
    assert len(npvs) == 3
    if name == "ContractMind":
        f["pins"] = {}
        f["responses"]["A-10"]["offers"]["subscription"]["price"] = 26000
        again = post(x.a, path, f)
        assert again.status_code == 201, again.text
        check = root + "/workflows/" + again.json()["id"]
        for _ in range(260):
            if x.a.get(check).json()["state"] in ("SUCCEEDED", "PARTIAL", "BLOCKED", "FAILED"):
                break
            time.sleep(0.25)
        repeated = next(
            s["result"] for s in x.a.get(check + "/steps").json() if s["name"] == "scenarios"
        )
        assert (
            repeated["conflicts"][0]["locked"] == 19000
            and repeated["conflicts"][0]["proposed"] == 26000
        )
        assert {j["metrics"]["NPV"]["value"] for j in repeated["scenarios"]} == npvs
        assert repeated["version_id"] != block["version_id"]
        assert (
            x.a.get(root + "/calculations/" + block["scenarios"][0]["id"] + "/result").json()[
                "metrics"
            ]
            == block["scenarios"][0]["metrics"]
        )


def test_lineage():
    f = fixture("ContractMind")
    f["pins"] = {"A-10.offers.subscription.price": 19000}
    roles, conflicts = prepare(f)
    raw = a.build(bundle(PATH)[0], roles, "base", f["pins"], conflicts)
    fields = {k: a.provenance(raw, k) for k in raw["lineage"]}
    assert all(v["value"] is not None for v in fields.values())
    assert fields["source.subscription.price"]["locked"]
    assert fields[c.SALES + "D10"]["zero"]
    assert fields[c.STAFF + "K8"]["value"] == 1
    assert fields[c.STAFF + "K10"]["value"] == 2
    assert fields[c.PLAN + "H5"]["value"] == 4
    evidence = {
        "A-09.infrastructure_month": dict(
            status="VERIFIED",
            id="sample",
            value=15000,
            period="month",
            unit="RUB",
            title="Price list",
            quote="Price list",
        )
    }
    assert a.provenance(raw, c.SALES + "D9", evidence)["origin"] == "ai_hypothesis"
    evidence["A-09.infrastructure_month"]["quote"] = "Server price 15000 RUB per month"
    assert a.provenance(raw, c.SALES + "D9", evidence)["origin"] == "verified_market"


def test_unavailable(lab):  # noqa: F811
    x = lab
    f = fixture("ContractMind")
    del f["responses"]["A-10"]
    pid = post(
        x.a, "projects", dict(name="Unavailable", description="Test project with subscriptions")
    ).json()["id"]
    root = "projects/" + pid
    vid = post(x.a, root + "/versions", dict(revision=1)).json()["id"]
    r = post(x.a, root + "/workflows/iftp2-replay/" + vid, f)
    url = root + "/workflows/" + r.json()["id"]
    for _ in range(260):
        state = x.a.get(url).json()["state"]
        if state in ("SUCCEEDED", "PARTIAL", "FAILED", "BLOCKED"):
            break
        time.sleep(0.25)
    assert state == "PARTIAL"
    result = next(s["result"] for s in x.a.get(url + "/steps").json() if s["name"] == "scenarios")
    assert result["technical_error"] == "INSUFFICIENT_DATA" and "A-10" in result["missing"]
    with x.engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM calculation_jobs WHERE project_id=:p"), dict(p=pid)
            ).scalar()
            == 0
        )


def test_stage_duration_lock():
    f = fixture("ContractMind")
    path = "A-06.stages.0.months"
    f["pins"] = {path: 1}
    parsed, conflicts = prepare(f)
    assert parsed["A-06"].stages[0].months == 1
    assert conflicts[0]["path"] == path
    for invalid in ("-1", "99", "01"):
        f["pins"] = {path.replace(".0.", f".{invalid}."): 1}
        with pytest.raises(ValueError):
            prepare(f)
