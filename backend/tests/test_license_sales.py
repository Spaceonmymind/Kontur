import json
from pathlib import Path
from types import SimpleNamespace
import httpx
import pytest
from kontur.ai_gateway import Call, Polza, pilot_route
from kontur.analysis_content import analytical_result
from kontur.finance_adapter import bundle, snapshot, calculate, PROTOTYPE
from kontur.financial_agents import plan_schema
from kontur.license_sales import actual, device_project, personalize
from kontur.pilot_policy import MODEL
from kontur.prototype_inputs import scenario_parameters

path = Path(__file__).resolve().parents[2] / "private_reference/f064.json"


if not path.is_file():
    path = Path("/demo/inputs.json")
pytestmark = pytest.mark.skipif(not path.is_file(), reason="requires pinned F-06.4 inputs")


def profile():
    return dict(
        model="device_license_once",
        basis="Гипотеза пилотных сделок с организациями, без услуг.",
        cases=[
            dict(buyers=b, devices=d, cycle_months=c, launch=m, net_price=p, cac=a, trend=t, api=0)
            for b, d, c, m, p, a, t in [
                (1, 100, 6, 16, 4000, 300000, 0),
                (2, 200, 4, 14, 5000, 250000, 0.01),
                (4, 250, 3, 12, 5500, 200000, 0.02),
            ]
        ],
    )


def generate(inputs, origins, sales):
    workbook = bundle(path)[0]
    return personalize(
        workbook,
        scenario_parameters(workbook, inputs, origins, business_plan=True),
        sales,
        "fixture",
    )


def run(inputs):
    settings = SimpleNamespace(prototype_finance_enabled=True, research_bundle=path)
    snap = snapshot(settings, "fixture", "version", None, PROTOTYPE, 1, 1, inputs)
    result = calculate(settings, json.loads(json.dumps(snap)))
    return actual(inputs, result["trace"]), result["metrics"]["NPV"]["value"]


def test_sales():
    assert device_project("Одна лицензия на устройство")
    schema = plan_schema(suggest=True, commercial=True, sales=True)
    body = json.dumps(
        dict(
            sales=profile(),
            estimates=[],
            drivers=[],
            analysis="Лицензии",
            sector="",
            search_topics=[],
            observations=[],
            status="INSUFFICIENT_DATA",
        )
    )

    def respond(request):
        return httpx.Response(
            200,
            json=dict(
                model=MODEL, choices=[dict(message=dict(content=body), finish_reason="stop")]
            ),
        )

    provider = Polza("fixture", transport=httpx.MockTransport(respond))
    try:
        raw = provider.complete(
            Call(
                key="test",
                model=MODEL,
                role="A-03",
                system="IT",
                message="test",
                max_tokens=4096,
                response_schema=schema,
            ),
            pilot_route(MODEL),
        )
    finally:
        provider.client.close()
    value, _, _ = analytical_result(raw["choices"][0]["message"]["content"], schema, "A-03")
    cases = generate({}, {}, value["sales"])
    assert [i["P-4-D36"] for i, _ in cases] == [100, 400, 1000]
    base = cases[1][0]
    facts, npv = run(base)
    assert facts["marketing"] == 1250 and facts["budget"] == 500000
    assert facts["price"] == facts["cost"] * (1 + facts["markup"]) != 5000
    assert run(dict(base, **{"P-4-D36": 500}))[1] != npv
    assert run(dict(base, **{"P-4-D39": 0.5}))[1] != npv
    assert len({run(i)[1] for i, _ in cases}) == 3


@pytest.mark.parametrize(
    "key,value", [("cac", -1), ("cac", True), ("buyers", None), ("devices", 1.5), ("launch", 1)]
)
def test_bad_sales(key, value):
    sales = profile()
    sales["cases"][1][key] = value
    with pytest.raises(ValueError):
        generate({}, {}, sales)


def test_saved_license_review():
    from kontur.independent_review import review_inputs, snapshot as review_snapshot

    cases = generate({}, {}, profile())
    batch = dict(
        kind="prototype_scenario_batch",
        sales=profile(),
        applied_estimates=[
            dict(
                parameter="P-4-D36",
                label="Лицензии",
                unit="шт./мес.",
                value=400,
                rationale="Две закупки",
            )
        ],
        scenarios=[],
    )
    for index, (inputs, _) in enumerate(cases):
        facts, npv = run(inputs)
        batch["scenarios"].append(
            dict(
                id=str(index),
                name=str(index),
                state="SUCCEEDED",
                metrics={"NPV": {"value": npv}},
                license=facts,
            )
        )
    author = dict(kind="financial_agent_result", role="A-03", proposals=[], drivers=[])
    env = SimpleNamespace(
        token="snapshot", inputs={"A-03": author, "scenarios": json.loads(json.dumps(batch))}
    )
    snap = review_snapshot(env, SimpleNamespace(previous_run=None))
    env.inputs = {"review": snap}
    for role in ("A-13", "A-14", "A-15", "A-16"):
        message = review_inputs(env, role)[2]
        context = json.loads(message)
        assert len(message) <= 8000
        assert context["sales"]["actual"][1]["volume"] == 400
        assert context["sales"]["actual"][1]["marketing"] == 1250
        assert len(context["calculated_scenarios"]) == 3
        assert any(i["code"] == "UNVERIFIED_LICENSE_PRICE" for i in context["issues"])

    # Agreement on price alone cannot validate a deal, especially below cost.
    for scenario, offer in zip(batch["scenarios"], batch["sales"]["cases"], strict=True):
        scenario["license"]["price"] = offer["net_price"]
    env.inputs = {"A-03": author, "scenarios": batch}
    snap = review_snapshot(env, SimpleNamespace(previous_run=None))
    env.inputs = {"review": snap}
    issues = {i["code"] for i in json.loads(review_inputs(env, "A-13")[2])["issues"]}
    assert "UNVERIFIED_LICENSE_PRICE" not in issues
    assert {"UNCONFIRMED_LICENSE_DEMAND", "LICENSE_BELOW_COST"} <= issues


def test_locked_volume_and_incompatible():
    with pytest.raises(ValueError):
        generate({"P-4-D36": 100}, {"P-4-D36": {"locked": True, "source": "manual"}}, profile())
    with pytest.raises(ValueError):
        generate({}, {}, dict(profile(), model="monthly_subscription"))
    assert not device_project("Лицензия на устройство по подписке")


def test_isolated_version_reopen_and_export(tmp_path):
    from zipfile import ZipFile
    from io import BytesIO
    from xml.etree import ElementTree as ET
    from kontur.prototype_workbook import render

    template = next(path.parents[1].glob("*ИФТП*.xlsx"), Path("/demo/iftp-template.xlsx"))
    if not template.is_file():
        pytest.skip("requires the verified Excel template")
    settings = SimpleNamespace(prototype_finance_enabled=True, research_bundle=path)
    workbook = bundle(path)[0]
    for index, (inputs, origins) in enumerate(generate({}, {}, profile())):
        version = tmp_path / f"version-{index}.json"
        snap = snapshot(settings, "fixture", "isolated", index + 1, PROTOTYPE, 1, 1, inputs)
        snap["workflow_provenance"] = dict(sales=profile(), input_origins=origins)
        version.write_text(json.dumps(snap))
        restored = json.loads(version.read_text())
        result = calculate(settings, restored)
        plan = restored["workflow_provenance"]["sales"]["cases"][index]
        data = render(
            template.read_bytes(), workbook, restored["prototype_inputs"], result["trace"]
        )
        with ZipFile(BytesIO(data)) as archive:
            root = ET.fromstring(archive.read("xl/worksheets/sheet4.xml"))
            assert (
                float(root.find(".//{*}c[@r='D36']/{*}v").text) == plan["devices"] * plan["buyers"]
            )
            assert root.find(".//{*}c[@r='D40']/{*}f").text == "D38*(1+D39)"
            assert (
                float(root.find(".//{*}c[@r='D40']/{*}v").text)
                == actual(inputs, result["trace"])["price"]
            )


def test_scenario_price_preserves_pins_and_original_inputs():
    from kontur.license_sales import price_hypotheses

    settings = SimpleNamespace(prototype_finance_enabled=True, research_bundle=path)
    sales = profile()
    cases = generate({}, {}, sales)
    key = "P-4-D39"
    cases[0][1][key]["locked"] = True
    old = json.dumps(cases)
    adjusted = price_hypotheses(settings, cases, sales)
    assert adjusted[0] == cases[0]
    assert json.dumps(cases) == old
    for (inputs, origins), offer in zip(adjusted[1:], sales["cases"][1:], strict=True):
        assert abs(run(inputs)[0]["price"] - offer["net_price"]) < 0.005
        assert origins[key]["confirmed"] is False


def test_saved_price_conflict_and_missing_metrics():
    from kontur.scenario_explanation import assess

    settings = SimpleNamespace(prototype_finance_enabled=True, research_bundle=path)
    sales = profile()
    values, origins = generate({}, {}, sales)[1]
    result = calculate(settings, snapshot(settings, "fixture", "v", None, PROTOTYPE, 1, 1, values))
    row = dict(origin=dict(input_origins=origins, sales=sales), inputs=values,
               points=result["trace"], metrics=result["metrics"])
    waiting = dict(row, state="WAITING")
    assess(waiting, 1)
    assert waiting["metrics"] is None
    saved = dict(row, state="PARTIAL")
    assess(saved, 1)
    assert saved["metrics"] == result["metrics"]
    assert any("другой цены" in msg for msg in saved["assessment"]["warnings"])
    assert saved["assessment"]["early"] is not None


def test_matched_price_is_not_validated_demand():
    from kontur.license_sales import price_hypotheses
    from kontur.scenario_explanation import assess

    sales = profile()
    settings = SimpleNamespace(prototype_finance_enabled=True, research_bundle=path)
    before = generate({}, {}, sales)
    for i, (values, _) in enumerate(price_hypotheses(settings, before, sales)):
        saved = calculate(settings, snapshot(settings, "fixture", "v", None, PROTOTYPE, 1, 1, values))
        row = dict(origin=dict(sales=sales), inputs=values, points=saved["trace"],
                   state="PARTIAL", metrics=saved["metrics"])
        assess(row, i)
        checks = row["assessment"]
        facts = checks["commercial"]
        assert not facts["investment_approved"]
        assert abs(checks["price"] - facts["target"]) < 0.005
        assert facts["operating_cost"] > 0 and facts["units"] > 0
        assert any("не подтверждён сделками" in msg for msg in checks["warnings"])
        assert facts["unit_margin"] == pytest.approx(facts["target_margin"])
        if i == 0:
            assert facts["unit_margin"] < 0
            assert facts["gross_margin"] < 0
            assert any("отрицательная" in msg for msg in checks["warnings"])
        if i == 2:
            assert facts["unit_margin"] > 0
