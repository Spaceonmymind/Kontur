from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
import os
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine

from kontur.ai_gateway import Call, Gateway, Polza, Route, SCHEMA


def route():
    return Route("synthetic/model", "test", 100000, Decimal(20), Decimal(30), None, True, "0" * 64)


class MockProvider:
    def complete(self, call, selected):
        return {
            "model": selected.model,
            "usage": {"prompt_tokens": 4, "completion_tokens": 4, "cost_rub": "0.001"},
            "choices": [{"finish_reason": "stop", "message": {"content": '{"value":2}'}}],
        }


def test_http_contract():
    def handle(request):
        assert request.url.path == "/api/v1/chat/completions"
        body = json.loads(request.content)
        assert not body["provider"]["allow_fallbacks"]
        assert body["provider"]["only"] == ["test"]
        assert body["response_format"]["json_schema"]["strict"]
        return httpx.Response(200, json=MockProvider().complete(None, route()))

    p = Polza("test-value", httpx.MockTransport(handle))
    assert (
        p.complete(
            Call(
                key="test", model=route().model, system="JSON", message="2", response_schema=SCHEMA
            ),
            route(),
        )["usage"]["prompt_tokens"]
        == 4
    )


def test_unknown_or_excessive_bound():
    call = Call(key="test", model="other", system="", message="")
    with pytest.raises(ValueError):
        route().reserve(call)


@pytest.mark.integration
def test_concurrent_budget():
    url = os.getenv("F08_TEST_URL", "")
    if not url.rsplit("/", 1)[-1].startswith("kontur_test_f08_mock_"):
        pytest.skip("dedicated mock database required")
    engine = create_engine(url)
    gateway = Gateway(engine, MockProvider())

    def invoke(i):
        try:
            return gateway.invoke(
                Call(
                    key=str(uuid4()),
                    model=route().model,
                    system="JSON",
                    message=str(i),
                    response_schema=SCHEMA,
                ),
                route(),
            )["status"]
        except ValueError as exc:
            assert str(exc) == "budget exhausted"
            return "BLOCKED"

    with ThreadPoolExecutor(12) as pool:
        results = list(pool.map(invoke, range(14)))
    assert results.count("SUCCEEDED") == 10
    assert results.count("BLOCKED") == 4
