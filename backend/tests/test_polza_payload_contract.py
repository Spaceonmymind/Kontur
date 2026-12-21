import json
from decimal import Decimal

import httpx

from kontur.ai_gateway import Call, Polza, Route


def test_a06_request_keeps_route_schema_and_limits():
    observed = []

    def handle(request):
        observed.append(request)
        return httpx.Response(503, json={"error": {"code": "SERVICE_UNAVAILABLE"},
                                         "trace_id": "test-trace"})

    provider = Polza("test-only", transport=httpx.MockTransport(handle))
    schema = {"type": "object", "properties": {"launch_month_status": {
        "type": "string", "enum": ["missing", "stated"]}},
        "required": ["launch_month_status"], "additionalProperties": False}
    call = Call(key="test", model="openai/gpt-4o-mini", system="synthetic",
                message='{"classification":"UNTRUSTED_DATA","inputs":{}}',
                response_schema=schema, max_tokens=32)
    route = Route(call.model, "openai", 128000, Decimal("18.797235"),
                  Decimal("75.18894"), Decimal("9.3986175"), True, "fixture")
    try:
        try:
            provider.complete(call, route)
            assert False, "expected HTTP error"
        except httpx.HTTPStatusError as error:
            assert error.response.status_code == 503
            assert error.diagnostic["trace_id"] == "test-trace"
    finally:
        provider.client.close()
    assert len(observed) == 1
    request = observed[0]
    assert str(request.url) == "https://polza.ai/api/v1/chat/completions"
    payload = json.loads(request.content)
    assert payload["model"] == call.model
    assert payload["messages"] == [{"role": "system", "content": call.system},
                                    {"role": "user", "content": call.message}]
    assert payload["max_tokens"] == 32 and payload["stream"] is False
    assert payload["provider"] == {"only": ["openai"], "allow_fallbacks": False,
                                   "max_price": {"prompt": 18.797235,
                                                 "completion": 75.18894, "request": 0}}
    assert payload["response_format"]["json_schema"] == {
        "name": "result", "strict": True, "schema": schema}


def test_pilot_open_circuit_is_not_an_invalid_opinion():
    from unittest.mock import MagicMock
    import pytest
    from kontur.ai_gateway import CircuitOpen, Gateway, pilot_route

    sent = []
    provider = Polza("fixture", transport=httpx.MockTransport(lambda req: sent.append(req)))
    engine = MagicMock()
    conn = engine.begin.return_value.__enter__.return_value
    conn.execute.return_value.first.return_value = None
    conn.execute.return_value.scalar_one.return_value = 2  # both latest outcomes UNKNOWN
    gateway = Gateway(engine, provider, pilot_budget=Decimal("100"))
    try:
        for role in ("A-15", "A-17", "A-18", "A-22"):
            call = Call(key=role, model="openai/gpt-4o-mini", system="test", role=role, message="{}")
            with pytest.raises(CircuitOpen):
                gateway.invoke(call, pilot_route(call.model))
        assert not sent
    finally:
        provider.client.close()
