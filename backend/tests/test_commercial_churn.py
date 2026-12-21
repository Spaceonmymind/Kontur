"""Contract, movement, edits and optional read-only replay of real saved answers."""

from copy import deepcopy
from dataclasses import replace
from io import BytesIO
import json
import os
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from financial_engine.monetization import Kind, Terms, commercial_plan
from kontur import agent_inputs as a, assumption_review as research, finance_adapter as fa
from kontur import author_recovery, partial_answer, scenario_checks, research_excel
from kontur.agent_replay import request_for
from kontur.iftp_provider import financial_request, review_context
from kontur.workspace_rows import project_rows
from test_recovery023 import PATH, fixture, prepare
from test_semantic_finance import FIRST, calculate, offer


def terms(rate):
    return Terms("active", 1, 1, "all", "monthly", monthly_churn=rate)


@pytest.mark.parametrize(
    "base,rate",
    [
        ([1] * 60, 0.01),
        ([7] * 60, 0.025),
        (list(range(60)), 0.01),
        ([100, 92, 0, 60] * 15, 0.01),
        ([1] * 60, 1),
        ([17] * 60, 0),
    ],
)
def test_movement(base, rate):
    source = offer(Kind.SUBSCRIPTION, base, 100, 20)
    old = calculate(source, terms(None))["months"]
    new = calculate(source, terms(rate))["months"]
    expired = planned = previous = 0
    for target, row, was in zip(base, new, old, strict=True):
        assert row["active_clients"] == target == row["renewals"] + row["new_clients"]
        assert row["expired"] == previous == row["renewals"] + row["lost"]
        assert row["lost"] == max(previous - target, row["planned_lost"])
        assert row["contraction_lost"] == row["lost"] - row["planned_lost"]
        expired += previous
        planned += row["planned_lost"]
        assert planned == int(expired * rate + 0.5)
        assert abs(row["churn_remainder"]) <= 0.5
        assert all(was[k] == row[k] for k in ("revenue", "direct", "invoice", "cash"))
        assert "monthly_churn" not in was and row["monthly_churn"] == rate
        previous = target
    assert "churn_version" not in terms(None).snapshot()
    assert terms(rate).snapshot()["churn_version"] == "monthly-active/1"


@pytest.mark.parametrize("rate", [-0.01, 1.01, "1%", True, 0.0000001, float("nan")])
def test_bad_rate(rate):
    with pytest.raises(ValueError):
        calculate(offer(Kind.SUBSCRIPTION, [1], 100, 1), terms(rate))


def test_independent_sources_and_ambiguous_evidence():
    s = offer(Kind.SUBSCRIPTION, [1] * 60, 100, 1)
    other = replace(s, id="second", obligation="second")
    rows = commercial_plan(FIRST, [s, other], terms={s.id: terms(0.01), other.id: terms(0.02)})
    assert [
        next(i for i, v in enumerate(rows[k]["months"]) if v["lost"]) for k in (s.id, other.id)
    ] == [50, 25]
    o = dict(kind="SUBSCRIPTION", interval=1, recognition=1)
    proposal = dict(offers={"x": o, "y": o.copy()}, demand={"base": {"monthly_churn": 0.01}})
    notes = research.extract("A-10", proposal)
    assert notes["unmapped_churn"] and notes["monthly_churn"]["base"] == 0.01
    assert all("monthly_churn" not in x for x in proposal["offers"].values())


@pytest.mark.parametrize(
    "kind,duration", [("LICENSE", 1), ("LICENSE", 12), ("SUBSCRIPTION", 12), ("ONE_TIME_SALE", 1)]
)
def test_no_implicit_conversion(kind, duration):
    s = offer(Kind(kind), [10] * 60, 100, 1, duration)
    t = Terms(
        "units" if kind == "ONE_TIME_SALE" else "active", duration, duration, "all", "unchanged"
    )
    assert "monthly_churn" not in calculate(s, t)["months"][0]
    with pytest.raises(ValueError):
        calculate(s, replace(t, monthly_churn=0))


def test_description_schema_and_long_basis():
    f = fixture("ContractMind")
    inputs = {k: {"answer": f["responses"][k]} for k in ("A-03", "A-06")}
    snap = dict(
        iftp2=f,
        product="Product",
        description="Месячный отток 1%.",
        method=a.ECONOMIC_VERSION,
        horizon="2027-01-01",
    )
    req, _ = request_for(snap, inputs, "A-10")
    financial_request(req, snap, "A-10")
    research.prepare(req, "A-10", inputs)
    assert "1%=0.01" in req["system"]
    assert snap["description"] == req["context"]["description"]
    assert "monthly_churn" in req["schema"]["$defs"]["Offer"]["properties"]
    x = "я" * 507
    claim = {"field": "offers.a.price", "basis": x}
    assert research.extract("A-10", {"bases": [claim]})["bases"][0]["basis"] == x
    assert research.extract("A-10", {"bases": [dict(claim, basis=x * 12)]})["invalid_annotations"]


def test_scenario_edit_and_blank():
    f = fixture("ContractMind")
    o = f["responses"]["A-10"]["offers"]["subscription"]
    o.update(recognition=1, monthly_churn=dict(pessimistic=0.03, optimistic=0))
    path = "A-10.offers.subscription.monthly_churn.base"
    before = deepcopy(f["responses"])
    assert a.optional_pin(f["responses"], path)
    assert f["responses"] == before
    f["pins"][path] = 0.02
    parsed, conflicts = prepare(f)
    for case, rate in zip(a.CASES, [0.03, 0.02, 0], strict=True):
        mapped = a.build(
            fa.bundle(PATH)[0], parsed, case, f["pins"], conflicts, horizon="2027-01-01"
        )
        raw = json.loads(fa.encode(mapped))
        assert raw["terms"]["subscription"]["monthly_churn"] == rate
        assert "monthly_churn" not in raw["terms"]["license"]
        proof = a.provenance(raw, "source.subscription.monthly_churn")
        assert proof["value"] == rate
        assert (proof["origin"] == "user") == (case == "base")
    assert f["responses"] == before


def test_stockpilot_replay():
    path = os.getenv("KONTUR_STOCKPILOT_AUDIT")
    if not path:
        pytest.skip("local saved StockPilot receipts required")
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    data, sha = fa.bundle(PATH)
    models = []
    schedules = []
    with ZipFile(path) as archive:

        def read(name):
            return json.loads(archive.read(f"StockPilot/{name}.json"))

        for case in a.CASES:
            snap = read(case + "/engine-input")
            snap.update(project_id="StockPilot", version_id="v2", scenario_id=case)
            old = fa.calculate(settings, snap)
            raw = snap["synthetic_inputs"]["data"]
            source = "monthly_subscription"
            before = read(case + "/source-trace")[source]["months"]
            assert before == old["trace"][-1]["sources"][source]["months"]
            obj = read("A-10.raw")
            partial_answer.adapt("A-10", obj)
            notes = research.extract("A-10", obj)
            assert len(notes["bases"]) == 9 and not notes.get("incomplete")
            assert any(len(x["basis"]) == 507 for x in notes["bases"])
            inputs = {k: {"answer": v} for k, v in raw["proposals"].items()}
            answer, _, _ = author_recovery.validate("A-10", obj, inputs)
            recovered = partial_answer.recover_author(
                "A-10", archive.read("StockPilot/A-10.raw.json").decode(), inputs, "saved", "local"
            )
            assert recovered["answer"] == answer
            parsed, conflicts = a.resolve(
                {**raw["proposals"], "A-10": answer},
                snap["workflow_provenance"]["declared"],
                raw["pins"],
                True,
            )
            prepared = a.build(
                data,
                parsed,
                case,
                raw["pins"],
                conflicts,
                horizon=raw["horizon"],
                method=raw["method"],
                live=True,
            )
            updated = json.loads(fa.encode(prepared))
            trial = deepcopy(snap)
            trial.update(version_id="StockPilot-offline-v3")
            trial["synthetic_inputs"]["data"] = updated
            result = json.loads(fa.encode(fa.calculate(settings, trial)))
            trace = result["trace"][-1]
            assert result["metrics"] == old["metrics"] and result["series"] == old["series"]
            schedules.append(scenario_checks.commerce(trace["sources"]))
            actual = trace["sources"][source]["months"]
            ui = project_rows(data, updated, trace)["sources"][0]["months"]
            expired = lost = 0
            for i, (row, screen, was) in enumerate(zip(actual, ui, before, strict=True)):
                prev = before[i - 1]["active_clients"] if i else 0
                expired += prev
                lost += row["lost"]
                assert row["monthly_churn"] == 0.01
                assert row["expired"] == prev and lost == (expired + 50) // 100
                assert row["active_clients"] == was["active_clients"]
                assert row["new_clients"] == was["active_clients"] - prev + row["lost"]
                assert all(
                    row[k] == screen[k]
                    for k in ("active_clients", "expired", "renewals", "lost", "new_clients")
                )
            if case == "base":
                description = read("A-10.churn-origin")["description_excerpt"]
                slots = {"A-10": {"result": recovered}}
                info = research.inspect(updated["proposals"], {}, slots, description=description)
                rec = info["fields"]["A-10.offers.monthly_subscription.monthly_churn.base"]
                assert rec["origin"] == "Описание продукта" and rec["quote"] == description
                assert not research.stated_churn(description, description, 0.02)
                assert not scenario_checks.reconcile(updated, trace)
                bad = deepcopy(trace)
                bad["sources"][source]["months"][10]["lost"] += 1
                assert any("подписок" in x for x in scenario_checks.reconcile(updated, bad))
                assert (len(actual), expired, lost, actual[-1]["active_clients"]) == (
                    60,
                    6901,
                    69,
                    240,
                )
                assert sum(r["active_clients"] for r in actual) == 7141
                assert sum(r["new_clients"] for r in actual) == 309
                (change,) = scenario_checks.sensitivity(
                    settings, trial, result["metrics"]["NPV"]["value"], factor_only="churn"
                )
                assert change["cohorts"][source] == {"new": 378, "lost": 138}
                assert change["delta"] == 0
            models.append(dict(name=case, metrics=result["metrics"]))
    packet = review_context(
        "A-14",
        dict(
            inputs=updated["proposals"],
            references=[],
            metrics=[x["metrics"] for x in models],
            recorded=schedules,
            method=a.ECONOMIC_VERSION,
            funding_need_rub=[None] * 3,
        ),
        {},
    )
    assert [r["lost"] for r in packet["offers"][source]["cohorts_by_case"]] == [41, 69, 91]
    from kontur import research_documents, context_budget

    meta = dict(
        bundle=sha,
        name="StockPilot",
        version=3,
        date="2026-12-21",
        description=description,
        churn_evidence=info["fields"],
    )
    last = models[-1]
    last["commercial"] = schedules[-1]
    last["months"] = [
        dict(
            month=t["period"],
            profit=t["profit"],
            cash=t["cash"],
            net_sales=m["statement"]["9"],
            expenses=m["statement"]["10"],
            tax=m["statement"]["14"],
            receipts=m["cash"],
            payroll=m["statement"]["24"],
            capex=m["statement"]["32"],
        )
        for t, m in zip(result["series"], trace["months"], strict=True)
    ]
    doc = research_documents.book(
        meta,
        updated,
        dict(models=models, market="general", opinions={}, method=a.ECONOMIC_VERSION),
        {"research": []},
        2,
    )
    chapter = next(x for x in doc["sections"] if x["title"] == "Движение подписок")
    assert chapter["table"][1][2:] == ["315", "9113", "9022", "91", "406"]
    turn = context_budget.dialogue(
        dict(
            question="Сколько новых подключений?",
            case="base",
            inputs=updated["proposals"]["A-10"]["offers"],
            subscription_movements=schedules[1],
        )
    )
    assert turn["inputs"][source]["monthly_churn"] == 0.01
    assert turn["subscription_movements"][source]["new"] == 309
    book = load_workbook(BytesIO(research_excel.build(PATH, meta, updated, models)))
    origins = [
        row
        for row in book["Источники"].values
        if row[0] == "source.monthly_subscription.monthly_churn"
    ]
    assert (
        len(origins) == 1 and origins[0][5] == description and origins[0][7] == "Описание продукта"
    )
    assert book["Монетизация"]["T2"].value == 0.01
    assert book["Продажи"]["J61"].value == "=MIN(D61,I61-Q61)"
    assert "R60" in book["Продажи"]["Q61"].value
