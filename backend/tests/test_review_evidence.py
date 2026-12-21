"""Non-billable recovery and independent ledger controls."""

from datetime import datetime, timezone
from types import SimpleNamespace
import httpx
import pytest

from kontur import provider_history, review_evidence
from kontur.assumption_review import Finding, extract
from kontur.analysis_interaction import expert_forms


@pytest.mark.parametrize(
    "remote,matches,expected",
    [
        ("gen_1", 1, "exact"),
        ("gen_2", 1, "unresolved"),
        (None, 1, "possible"),
        (None, 2, "unresolved"),
    ],
)
def test_history_never_generates_or_infers_cost(remote, matches, expected):
    start = datetime.now(timezone.utc)
    req = SimpleNamespace(created_at=start, model="sol", details=dict(provider_response_id=remote))

    def history(request):
        assert request.method == "GET" and request.url.path == "/api/v1/history/generations"
        return httpx.Response(
            200,
            json=dict(
                items=[
                    dict(
                        id=f"gen_{i + 1}",
                        model="sol",
                        status="completed",
                        cost="1.25",
                        createdAt=start.isoformat(),
                    )
                    for i in range(matches)
                ]
            ),
        )

    with httpx.Client(
        base_url="https://polza.ai/api/v1", transport=httpx.MockTransport(history)
    ) as c:
        result = provider_history.lookup(c, req)
    assert result["match"] == expected
    assert ("cost" in result) == (expected == "exact")


@pytest.mark.parametrize(
    "fcf,expected",
    [
        ([-10, 11, -4, 1], (1, None, 2)),
        ([-10, 10, -1, 1], (1, 3, 2)),
        ([-10, -1, 8, 3], (3, 3, None)),
        ([0, 1, 1, 1], (None, None, None)),
    ],
)
def test_recovery_is_a_projection(fcf, expected):
    periods = [dict(ledger=dict(fcf=x)) for x in fcf]
    result = review_evidence.recovery(
        periods, dict(horizon="2027-01-01", proposals={"A-12": dict(discount=0)})
    )
    for value in result.values():
        assert (value["first"], value["stable"], value["lost"]) == expected
    assert result["PP"]["end"] == sum(fcf)


def test_long_question_and_partial_without_question():
    finding = Finding(
        parameter="Оплата",
        issue="Расхождение",
        basis="Источник " * 120,
        severity="Среднее",
        effect="Денежный поток",
        question="Какие сроки?",
    )
    slots = {
        "A-13": dict(
            state="SUCCEEDED",
            result=dict(finding=finding.model_dump(), opinion=dict(verdict="CLARIFY")),
        ),
        "A-15": dict(
            state="SUCCEEDED",
            result=dict(cut=True, opinion=dict(verdict="CLARIFY"), profile=dict(omitted_checks=6)),
        ),
    }
    forms = expert_forms(dict(state="SUCCEEDED", snap={}), slots)
    assert set(forms) == {"A-13"} and forms["A-13"]["fields"][0]["question"] == "Какие сроки?"
    assert "6" in review_evidence.coverage(slots)["A-15"]


def test_research_claim_is_not_a_volume():
    note = extract("A-10", dict(demand=dict(base=dict(churn="Предусмотрен отток"))))
    sales = {
        "one": dict(name="Настройка", kind="IMPLEMENTATION", rationale="Полная предоплата"),
        "two": dict(name="Права", kind="LICENSE"),
    }
    props = {"A-03": dict(rationale="Внедрение после приёмки."), "A-10": dict(offers=sales)}
    quantities = dict(one=dict(total=32), two=dict(new=26, lost=0, expired=44, renewed=44))
    assert len(review_evidence.compare(props, quantities, note["demand"]["base"])) == 3
    assert quantities["two"]["new"] == 26
    quantities["one"]["total"] = 26
    quantities["two"].update(lost=2, renewed=42)
    props["A-03"]["rationale"] = "Предоплата"
    assert not review_evidence.compare(props, quantities, note["demand"]["base"])
