"""Owner clarification, archived partials and project/investor separation."""

from pathlib import Path
import os
import json
from types import SimpleNamespace
import pytest
from kontur import analysis_interaction as i, partial_answer as p, author_recovery, finance_adapter


class DB:
    def __init__(self, *events):
        self.events = events

    def execute(self, *args):
        return self.events


def pending(*events):
    return i.pending(
        DB(*events),
        dict(id=1, snap={"iftp2": {"accept_hypotheses": True}}),
        {role: dict(state="BLOCKED", error="INVALID_PROPOSAL") for role, _ in events},
    )


def terms(**values):
    form = pending(("A-12", dict(fields={"question": "капитал?"}, missing=[])))["A-12"]
    return i.funding(i.validate("A-12", form, values))


@pytest.mark.parametrize(
    "extra",
    [
        dict(equity_month=61),
        dict(equity_rub=True),
        dict(equity_rub=None),
        dict(discount=None),
        dict(interest=-0.1),
        dict(draw={"0": 500}),
        dict(investment={"61": 0}),
        dict(repayment={"1": 100}),
        dict(interest=0.1),
        dict(x=0),
        dict(discount="0.35"),
        dict(interest=None, draw={"1": 10}),
    ],
)
def test_bad_capital(extra):
    with pytest.raises(i.InputProblem):
        terms(**(dict(equity_rub=0, discount=0.2) | extra))


def test_optional_absent_and_zero():
    assert terms(equity_rub=0, discount=0, investor_discount=None) == terms(
        equity_rub=0, discount=0
    )
    assert terms(equity_rub=0, discount=0, investor_discount=0)["investor_discount"] == 0
    assert (
        terms(equity_rub=0, discount=0.2, draw={"2": 500}, interest=0, repayment={"3": 500})[
            "interest"
        ]
        == 0
    )


def test_role_isolation():
    questions = [
        dict(id="marketing_month", type="text", required=False, minimum=-10),
        dict(id="fake"),
    ]
    forms = pending(
        ("A-09", dict(fields={}, questions=questions, missing=[])),
        ("A-06", dict(fields={}, questions=[dict(id="launch"), dict(id="first")], missing=[])),
    )
    assert not i.spec("A-11", "fake", {})
    (q,) = forms["A-09"]["fields"]
    assert q["type"] == "money" and q["required"] and q["minimum"] == 0
    assert i.validate("A-09", forms["A-09"], {"marketing_month": 0}) == dict(marketing_month=0)
    assert i.validate("A-06", forms["A-06"], dict(launch=7, first="2027-01-01"))["launch"] == 7
    with pytest.raises(i.InputProblem):
        i.validate("A-09", forms["A-09"], {})
    with pytest.raises(i.InputProblem):
        i.validate("A-06", forms["A-06"], dict(launch=5, first="2027-01-02"))
    assert not forms["A-06"]["estimate"]


def test_no_source_does_not_invent_flows():
    snap = dict(iftp2=dict(accept_hypotheses=True))
    for obj in ({}, dict(discount=0, draw=None, repayment=None, investment=None)):
        inputs = i.preliminary(obj, snap, "Источники?", [])
        assert inputs["interest"] == inputs["equity_rub"] == 0
        assert not any(inputs.get(k) for k in i.FLOWS)
    assert i.preliminary({}, snap, "", []) == {}
    assert i.preliminary({}, snap, "", [{"id": "equity_rub"}]) == {}
    assert i.preliminary({"discount": 0}, snap, None, [])["discount"] == 0


@pytest.mark.skipif(
    not os.getenv("KONTUR_INTERACTION_CAPTURE"), reason="requires private archived replies"
)
def test_real_correction_and_current_reply():
    folder = Path(os.environ["KONTUR_INTERACTION_CAPTURE"])
    a, b = json.loads((folder / "saved").read_text())
    part = next(e[2] for e in b["events"] if e[1] == "ANSWER_FRAGMENT")
    for run in (a, b):
        reply = p.decode(run["receipts"][-1]["raw"])[0]
        bad = p.merge(part["fields"], reply, part["missing"])
        with pytest.raises(author_recovery.Correction, match="question extra_forbidden"):
            author_recovery.validate("A-12", bad, {})
        fixed=p.merge(p.operands(part["fields"]),reply,part["missing"])
        assert fixed==reply
        author_recovery.validate("A-12", fixed, {})
    assert reply["equity_rub"] == 30000000 and not reply.get("investment")
    form = pending(("A-12", part))["A-12"]
    values = dict(
        equity_month=1,
        equity_rub=30000000,
        investment={"12": 70000000, "24": 50000000},
        discount=0.25,
        investor_discount=0.35,
        interest=0,
        draw={},
        repayment={},
        distribution={},
    )
    stage = i.prepare(i.Reply(role="A-12", values=values), form, {}, b["snap"])
    assert stage["answer"]["investment"] == values["investment"]
    settings = SimpleNamespace(
        environment="test",
        research_experiments_enabled=True,
        research_bundle=Path("private_reference/f064.json"),
    )
    for name in i.a.CASES:
        case = json.loads((folder / ("CloudMeter" + name + ".json")).read_text())
        data = case["snapshot"]["synthetic_inputs"]["data"]
        assert data["proposals"]["A-12"] == stage["answer"]
        m = finance_adapter.calculate(settings, case["snapshot"])["metrics"]
        assert m == case["metrics"]
        assert m["NPV"]["value"] < 0 and m["NEED"]["value"] - m["GAP"]["value"] == pytest.approx(
            150000000
        )


@pytest.mark.parametrize("jurisdiction", [None, "OTHER"])
def test_platform_jurisdiction_recovers_only_the_legacy_gap(jurisdiction):
    # The provider completed normally. The scenario batch recorded no jobs.
    snap = dict(method=i.a.ECONOMIC_VERSION, iftp2=dict(pins={}))
    row = dict(id=1, snap=snap)
    answer = dict(regime="УСН доходы минус расходы", rationale="Статус не подтверждён",
                  source="Описание продукта без страны налогообложения")
    if jurisdiction:
        answer["jurisdiction"] = jurisdiction
    batch = dict(technical_error="INSUFFICIENT_DATA", missing=["A-11.jurisdiction"], scenarios=[])
    slots = {
        "A-11":dict(state="SUCCEEDED", result=dict(answer=answer)),
        "scenarios":dict(state="SUCCEEDED", result=batch),
    }
    assert not i.pending(DB(), row, slots)
    assert i.needs_russian_recovery(row, slots)
    assert answer.get("jurisdiction") == jurisdiction
    batch["missing"].append("A-12.discount")
    assert not i.needs_russian_recovery(row, slots)


@pytest.mark.parametrize("segment", ["B2B", "B2C", "B2G"])
@pytest.mark.parametrize("regime", ["ОСН", "УСН доходы", "УСН доходы минус расходы"])
def test_project_without_country_uses_platform_tax_context(segment, regime):
    from kontur import iftp_provider, analysis_brief
    description = f"Платформа учёта оборудования для {segment}."
    snap = dict(method=i.a.ECONOMIC_VERSION, horizon="2027-01-01",
                iftp2=dict(accept_hypotheses=True, pins={}))
    req = dict(context=dict(description=description, inputs={}), schema=i.a.Tax.model_json_schema())
    iftp_provider.financial_request(req, snap, "A-11")
    assert "jurisdiction" not in req["schema"]["properties"]
    assert "regime" in req["schema"]["required"]
    assert all("юрисдикция модели — РФ" in analysis_brief.system(k) for k in analysis_brief.TASK)
    raw = dict(source=description, rationale="Предварительная оценка по структуре затрат")
    with pytest.raises(author_recovery.Correction):
        author_recovery.validate("A-11", raw, {})
    raw["regime"] = regime
    for proposal in (raw, dict(raw, jurisdiction="OTHER")):
        result, _, _ = author_recovery.validate("A-11", proposal, {})
        assert result == dict(raw, jurisdiction="RU")
    assert "jurisdiction" not in raw
    assert not i.spec("A-11", "jurisdiction", {})


def test_legacy_tax_question_only_asks_for_missing_regime():
    form = pending(("A-11", dict(fields={}, questions=[dict(id="context", question="Какая страна?")],
                                  missing=["regime"])))["A-11"]
    question, = form["fields"]
    assert question["id"] == "regime" and question["required"]
    assert "страна" not in question["question"]
    assert question["allowed"] == ["ОСН", "УСН доходы", "УСН доходы минус расходы"]
    with pytest.raises(i.InputProblem):
        i.validate("A-11", form, {"regime": "ОСН", "jurisdiction": "OTHER"})
