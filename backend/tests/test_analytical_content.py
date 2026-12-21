import json

import httpx
import pytest
from jsonschema import Draft202012Validator

from kontur.ai_gateway import Polza, Call, pilot_route
from kontur.analysis_content import analytical_result
from kontur.financial_agents import plan_schema
from kontur.market_sector import SECTORS, sector
from kontur.pilot_policy import MODEL
from kontur.research_jobs import market_query


@pytest.mark.parametrize("name", SECTORS)
def test_sector(name):
    description = f"Сфера рынка: {name}\nСекретное название SaaS"
    assert sector(description) == name and SECTORS[name] in market_query(description)
    assert "Секретное" not in market_query(description)
    assert name in plan_schema(suggest=True)["properties"]["sector"]["enum"]
    assert sector("Не выбрана") is None


item = dict(key="P-1-H5", value=12, unit="месяц", low=10, high=15, confidence="LOW",
            origin="hypothesis", basis="Проверка пилота у первых клиентов")


@pytest.mark.parametrize("body,count", [
    ("Начните с проверки спроса", 0),
    (json.dumps(dict(analysis="Проверка спроса", estimates=[item, {"bad": True}])), 1),
    ('{"analysis":"Проверка спроса","estimates":['+json.dumps(item)+',{"key":"P-1-H5","value":2', 1),
    ('{"analysis":"Проверка спроса","estimates":['+json.dumps(item)[:-1], 0),
    ([dict(type="text", text="Гипотеза без ссылки https://invalid.test")], 0),
])
def test_mock_response(body,count):
    schema = plan_schema(suggest=True)
    provider = Polza("fixture", transport=httpx.MockTransport(lambda req: httpx.Response(200,json={
        "model":MODEL, "choices":[{"finish_reason":"length", "message":{"content":body}}]})))
    try:
        raw = provider.complete(Call(key="test", model=MODEL, system="IT", message="SaaS",
                                     response_schema=schema),pilot_route(MODEL))
    finally:
        provider.client.close()
    value, note, mode = analytical_result(raw["choices"][0]["message"]["content"],schema,"A-03")
    Draft202012Validator(schema).validate(value)
    assert note and "https" not in note and mode.startswith("partial")
    assert len(value["estimates"]) == count


def test_free_text_does_not_authorize_decision():
    from kontur.independent_review import response_schema
    value,note,_ = analytical_result("Проверить спрос", response_schema(),"A-13")
    assert value is None and note == "Проверить спрос"


@pytest.mark.parametrize("body", ["Продажи зависят от интеграции с HR.", "Оценка спроса. " * 3000])
def test_pilot_text_envelope(body):
    calls = []

    def respond(request):
        payload = json.loads(request.content)
        assert "provider" not in payload and payload["max_tokens"] == 4096
        calls.append(request.url)
        return httpx.Response(200, json=dict(model=MODEL, choices=[
            dict(message=dict(content=body), finish_reason="stop")]))

    schema = plan_schema()
    provider = Polza("fixture", transport=httpx.MockTransport(respond))
    try:
        raw = provider.complete(Call(key="test", model=MODEL, system="IT", role="A-03",
                                     max_tokens=4096, message="SaaS", response_schema=schema), pilot_route(MODEL))
    finally:
        provider.client.close()
    assert len(calls) == 1
    text = raw["choices"][0]["message"]["content"]
    assert text == body
    value, note, mode = analytical_result(text, schema, "A-03")
    assert mode == "partial_prose" and note and value["analysis"] and not value["estimates"]


def test_separate_price_contexts():
    from kontur.project_analysis import market_item
    for host in ("career.habr.com", "vds.selectel.ru"):
        assert market_item("https://" + host, "180 833 ₽ /месяц за пользователя")["tariff"] is None
    assert market_item("https://potok.io", "Картинка 180 833 ₽ 160 000 ₽")["tariff"] is None
    assert market_item("https://potok.io", "72000 ₽ в год за рекрутера")["tariff"]["rubles"] == 72000


@pytest.mark.parametrize("finish", ["stop", "length"])
def test_review_replay(finish):
    from kontur.independent_review import recovered_review, response_schema
    reason = "Проверьте предположения о продажах. " * 44
    body = json.dumps(dict(reason=reason, verdict="CONFLICT", field="unit", source_ids=[]),
                      ensure_ascii=False)
    if finish == "length":
        body = body[:525]
    schema = response_schema()
    provider = Polza("fixture", transport=httpx.MockTransport(lambda req: httpx.Response(
        200, json=dict(model=MODEL, choices=[dict(message=dict(content=body), finish_reason=finish)]))))
    try:
        choice = provider.complete(Call(key="test", model=MODEL, system="IT", role="A-16",
                                        max_tokens=3072, message="IT", response_schema=schema),
                                   pilot_route(MODEL))["choices"][0]
    finally:
        provider.client.close()
    raw = choice["message"]["content"]
    assert raw == body
    result, note, mode = analytical_result(raw, schema, "A-16")
    assert note and result == recovered_review(raw, choice["finish_reason"], {})
    if finish == "length":
        assert mode == "truncated" and result is None
    else:
        assert result["reason"] == reason
        assert not recovered_review(raw, "length", {})
        assert not recovered_review(raw.replace("CONFLICT", "OTHER"), "stop", {})
        assert not recovered_review(raw.replace("[]", '["unknown"]'), "stop", {})


def test_partial_economic_elements():
    valid = dict(item, basis="План работы команды. " * 30)
    text = '{"estimates":[' + json.dumps(valid) + ',' + json.dumps(dict(valid, value="12")) + ',{"value":13'
    result, _, mode = analytical_result(text, plan_schema("A-10"), "A-10")
    assert mode == "partial_truncated"
    assert len(result["estimates"]) == 1
    assert result["estimates"][0]["value"] == 12
    assert result["estimates"][0]["basis"].endswith("…")


@pytest.mark.parametrize("failure", ["503", "timeout"])
def test_quality_no_resend(failure):
    calls = []

    def respond(request):
        calls.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("interrupted", request=request)
        return httpx.Response(503, json={"error": {"code": "SERVICE_UNAVAILABLE"}})

    provider = Polza("fixture", transport=httpx.MockTransport(respond))
    try:
        with pytest.raises(httpx.ReadTimeout if failure == "timeout" else httpx.HTTPStatusError):
            provider.complete(Call(key="test", model=MODEL, system="IT", message="SaaS"),
                              pilot_route(MODEL))
        assert len(calls) == 1
    finally:
        provider.client.close()
