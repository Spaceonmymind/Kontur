"""Profile preflight without a project, database or external provider."""

import json
from copy import deepcopy

import httpx
import pytest
from pydantic import ValidationError

from kontur import ai_gateway, analysis_brief, context_budget, dialogue, pilot_policy
from kontur.ai_registry import RolePolicy
from kontur.finance_adapter import encode


def unpack_series(series):
    wire = json.loads(encode(series))
    return [
        dict(zip(wire["columns"], wire["rows"][str(i)], strict=True))
        for i in range(len(wire["rows"]))
    ]


def test_large_review_retains_financial_operands():
    positions = {
        f"job_{i}": dict(
            title=f"Должность {i}",
            net_rub_month=125000 + i,
            people={"1": 0, "6": i + 1},
            salaries={"40": 220000 + i},
        )
        for i in range(22)
    }
    ctx = dict(
        inputs={"A-08": dict(positions=positions)},
        user_inputs={"context": "Срок оплаты 45 дней."},
        pins={"A-10.price": 123.45, "A-12.equity_rub": 0},
        metrics=[dict(NPV=-1900000 + i, XIRR=None, PP=None) for i in range(3)],
        units={"data": ["ГБ", "net"]},
        offers={"data": dict(unit="ГБ", price_basis="net", price=123.45, cost=3.30, cash_lag=2)},
        evidence=[dict(id=i, quote="Материал " * 120) for i in range(90)],
    )
    before = deepcopy(ctx)
    packed = analysis_brief.wire("A-15", "Сверка", {}, ctx, 8000)
    brief = packed["context"]
    print("review", len(encode(ctx)), len(encode(packed)))
    assert ctx == before and len(encode(ctx)) > 90000 and len(encode(packed)) <= 8000
    assert (
        brief["evidence_incomplete"]
        and brief["evidence"] == ctx["evidence"][: len(brief["evidence"])]
    )
    assert unpack_series(brief["metrics"]) == ctx["metrics"]
    for key in ("pins", "user_inputs", "units"):
        assert brief[key] == ctx[key]
    assert brief["offers"]["data"] == dict(price=123.45, cost=3.30, cash_lag=2)
    roster = brief["inputs"]["A-08"]["positions"]
    assert {
        k: dict(zip(roster["columns"], row, strict=True)) for k, row in roster["rows"].items()
    } == positions


def test_long_dialogue_and_noncompressible_payload():
    volumes = {str(m): {"base": 0 if m < 13 else 25 if m < 58 else 31} for m in range(1, 61)}
    turn = dict(
        question="Сравнить спрос, тарифы, НДС и ФОТ",
        case="base",
        history=[["Вопрос", str(i) + "ответ " * 300] for i in range(50)],
        inputs={"service": dict(volumes=volumes, price=1250, price_basis="gross")},
        financial_inputs={"A-11": {"vat": 0.22}, "A-08": {"pay": 123456}},
        saved_calculations=[dict(name=str(i), metrics={"NPV": i - 1}) for i in range(3)],
    )
    packed = context_budget.dialogue(turn)
    print("chat", len(encode(turn)), len(encode(packed)))
    assert len(encode(turn)) > 90000 and len(encode(packed)) <= 7900
    assert packed["not_in_context"] == ["history"] and packed["history"][-1] == turn["history"][-1]
    assert packed["inputs"]["service"] == dict(
        volumes={"1": 0, "13": 25, "58": 31}, price=1250, price_basis="gross"
    )
    assert packed["financial_inputs"] == turn["financial_inputs"]
    assert unpack_series(packed["saved_calculations"]) == turn["saved_calculations"]
    pins = {f"tariff_{i}": i for i in range(1500)}
    req = analysis_brief.wire("A-15", "Проверка", {}, {"pins": pins}, 8000)
    print("pins", len(encode(req)))
    assert req["context"]["pins"] == pins
    with pytest.raises(ValidationError, match="string_too_long"):
        ai_gateway.Call(key="size", model=pilot_policy.SOL, system="", message=encode(req))
    with pytest.raises(ValidationError):
        RolePolicy(**dict(pilot_policy.policy(3072), context_chars=8001))


@pytest.mark.parametrize("failure", [False, True])
def test_sol_chat_transport(failure):
    sent = []

    def handle(req):
        body = json.loads(req.content)
        sent.append(body["model"])
        assert req.url.path == "/api/v1/chat/completions"
        assert set(body) == {"model", "max_tokens", "messages", "stream", "stream_options", "response_format"}
        assert body["stream"] and body["stream_options"] == {"include_usage": True}
        assert body["max_tokens"] == 3072
        assert body["response_format"]["json_schema"]["strict"]
        if failure:
            raise httpx.ReadTimeout("controlled", request=req)

        class Chunks(httpx.SyncByteStream):
            def __iter__(self):
                raw = json.dumps(
                    dict(model=body["model"], choices=[dict(message=dict(content="Ёж"))]),
                    ensure_ascii=False,
                ).encode()
                for b in raw:
                    yield bytes([b])

        return httpx.Response(200, stream=Chunks())

    adapter = ai_gateway.Polza("local-only", transport=httpx.MockTransport(handle))
    call = ai_gateway.Call(
        key="schema",
        model=pilot_policy.SOL,
        system="test",
        message="test",
        response_schema=dialogue.PROMPT.response,
        max_tokens=3072,
    )
    with adapter.client:
        if failure:
            with pytest.raises(httpx.ReadTimeout):
                adapter.complete(call, ai_gateway.pilot_route(call.model))
        else:
            assert (
                adapter.complete(call, ai_gateway.pilot_route(call.model))["choices"][0]["message"][
                    "content"
                ]
                == "Ёж"
            )
    assert sent == [pilot_policy.SOL]
