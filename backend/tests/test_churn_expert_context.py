"""Exercise the actual expert path up to packet encoding, without a provider call."""

from contextlib import nullcontext
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from kontur import agent_replay as ar, assumption_review, iftp_provider, review_evidence
from kontur import analysis_brief, partial_answer, scenario_checks
from kontur.finance_adapter import encode


def test_churn_expert_context(monkeypatch):
    from test_recovery023 import fixture

    proposals = fixture("ContractMind")["responses"]
    proposals["A-10"]["offers"]["subscription"].update(recognition=1, monthly_churn={"base": 0.01})
    path = "offers.subscription.monthly_churn.base"
    description = "Ежемесячный отток клиентов — 1%."
    claim = dict(field=path, basis="Указано владельцем", evidence="description", quote=description)
    slots = {"A-10": {"result": {"research": {"bases": [claim]}}}}
    snap = dict(description=description, provider_path=True, iftp2=dict(declared={}))
    raw = dict(proposals=proposals, pins={}, facts={}, funding_need=None)
    cases = [dict(id=str(n), metrics={"NPV": {"value": 0}}) for n in range(3)]
    result = capture(monkeypatch, "A-13", snap, slots, [raw] * 3, cases, 8000)
    checks = result["context"]["checks"]
    assert any(
        "A-10." + path in s and description in s and "Описание продукта" in s for s in checks
    )
    assert not any("Сверьте месячный отток" in s for s in checks)
    raw["pins"]["A-10." + path] = 0.01
    claim["field"] = "demand.base.monthly_churn"
    pinned = capture(monkeypatch, "A-13", snap, slots, [raw] * 3, cases, 8000)
    assert any(description in s for s in pinned["context"]["checks"])
    raw["pins"]["A-10." + path] = 0.02
    proposals["A-10"]["offers"]["subscription"]["monthly_churn"]["base"] = 0.02
    changed = capture(monkeypatch, "A-13", snap, slots, [raw] * 3, cases, 8000)
    assert not any(description in s for s in changed["context"]["checks"])
    raw["pins"].clear()
    proposals["A-10"]["offers"]["subscription"]["monthly_churn"]["base"] = 0.01
    snap["description"] = "Ежемесячный отток клиентов — 2%."
    changed = capture(monkeypatch, "A-13", snap, slots, [raw] * 3, cases, 8000)
    assert any("Сверьте месячный отток" in s for s in changed["context"]["checks"])


def capture(monkeypatch, role, snap, slots, rows, cases, limit):
    class Captured(Exception):
        pass

    row = dict(id="offline", project_id="local", name=ar.NAME)
    needs = next(s.needs for s in ar.graph().steps if s.name == role)
    inputs = {k: slots[k]["result"] for k in needs if k in slots}
    inputs["scenarios"] = dict(scenarios=cases)
    env = SimpleNamespace(row=row, inputs=inputs, engine=SimpleNamespace(connect=nullcontext))
    packets = []

    def boundary(env, role, context, instruction, schema, **kw):
        packet = analysis_brief.wire(role, instruction, schema, context, limit)
        packets.append(packet)
        raise Captured

    monkeypatch.setattr(ar, "stored", lambda *_: dict(snapshot=snap))
    monkeypatch.setattr(ar, "steps", lambda *_: slots)
    monkeypatch.setattr(review_evidence, "restore", lambda *_: None)
    monkeypatch.setattr(ar, "checked_inputs", lambda *_: rows)
    monkeypatch.setattr(iftp_provider, "ask", boundary)
    with pytest.raises(Captured):
        ar.evaluate(env, SimpleNamespace(role=role))
    (packet,) = packets
    assert len(encode(packet)) <= limit
    return packet


@pytest.mark.parametrize("manual", [False, True])
def test_saved_stockpilot_contexts(monkeypatch, manual):
    from kontur import finance_adapter as fa
    from test_recovery023 import PATH

    source = os.getenv("KONTUR_CHURN_CONTEXT")
    if not source or not os.getenv("KONTUR_STOCKPILOT_AUDIT"):
        pytest.skip("local StockPilot context and saved A-10 receipt required")
    original = json.loads(Path(source).read_text())
    snap, slots = original["snap"], original["steps"]
    snap["provider_path"] = True
    models = PATH.parent / "stockpilot-churn-v3"
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    data, _ = fa.bundle(PATH)
    rows, cases = [], []
    for case in ar.a.CASES:
        v = json.loads((models / (case + ".json")).read_text())
        result = v["result"]
        if manual:
            old = {r: slots[r]["result"]["answer"] for r in ar.a.ROLES}
            pins = {"A-10.offers.monthly_subscription.monthly_churn." + k: 0.01 for k in ar.a.CASES}
            parsed, conflicts = ar.a.resolve(old, old["A-03"]["offers"], pins, True)
            trial = v["snapshot"]
            trial["synthetic_inputs"]["data"] = json.loads(
                encode(
                    ar.a.build(
                        data,
                        parsed,
                        case,
                        pins,
                        conflicts,
                        horizon=snap["horizon"],
                        method=snap["method"],
                        live=True,
                    )
                )
            )
            result = json.loads(encode(fa.calculate(settings, trial)))
            assert result["trace"][-1]["sources"] == v["result"]["trace"][-1]["sources"]
            assert result["metrics"] == v["result"]["metrics"]
        raw = v["snapshot"]["synthetic_inputs"]["data"]
        trace = result["trace"][-1]
        months = trace["months"]
        facts = ar.finance_facts(months)
        facts["stable"] = {k: r["stable"] for k, r in review_evidence.recovery(months, raw).items()}
        rows.append(
            dict(
                raw,
                facts=facts,
                schedule=scenario_checks.commerce(trace["sources"]),
                balances=scenario_checks.cash_facts(months),
                funding_need=abs(trace["need"]),
            )
        )
        cases.append(
            dict(
                id=slots["scenarios"]["result"]["scenarios"][len(cases)]["id"],
                metrics=result["metrics"],
                diagnostics=scenario_checks.assess(
                    settings, v["snapshot"], trace, result["metrics"]
                ),
            )
        )
    inputs = {
        k: deepcopy(slots[k]["result"]) for k in ("sources", "A-05", "A-03", "A-06", "A-08", "A-09")
    }
    with ZipFile(os.environ["KONTUR_STOCKPILOT_AUDIT"]) as z:
        receipt = z.read("StockPilot/A-10.raw.json").decode()
        quote = json.loads(z.read("StockPilot/A-10.churn-origin.json"))["description_excerpt"]
    if not manual:
        slots["A-10"]["result"] = partial_answer.recover_author(
            "A-10", receipt, inputs, "saved", "offline"
        )
    assert quote in snap["description"]
    for role in ["A-10", *[f"A-{n}" for n in range(13, 23)]]:
        limit = original["limits"][role]
        if role == "A-10":
            req, _ = ar.request_for(snap, inputs, role)
            iftp_provider.financial_request(req, snap, role)
            assumption_review.prepare(req, role, inputs)
            packet = analysis_brief.wire(role, req["system"], req["schema"], req["context"], limit)
            assert quote in packet["context"]["description"]
            assert "monthly_churn" in packet["schema"]["$defs"]["Offer"]["properties"]
        else:
            packet = capture(monkeypatch, role, snap, slots, rows, cases, limit)
            checks = packet["context"].get("checks", [])
            assert not any("Сверьте месячный отток" in x for x in checks)
            if role == "A-13":
                assert any(quote in x and "Описание продукта" in x for x in checks)
        print(role, len(encode(packet)), limit, packet["context"].get("omitted_checks", 0))
        assert len(encode(packet)) <= limit
