import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import URL, create_engine, text

from kontur.ai_gateway import Gateway, Polza
from kontur.ai_manual import MODEL, PROMPT, run


@pytest.mark.integration
def test_manual_consent_and_concurrent_reservations():
    if os.getenv("KONTUR_VERIFY_MANUAL_AI") != "1":
        pytest.skip("requires the isolated manual verification database")
    password = (Path.home() / ".local/state/kontur-manual-ai-local/app-password").read_text().strip()
    engine = create_engine(URL.create("postgresql+psycopg", username="kontur_app",
                                      password=password, host="127.0.0.1", port=15487,
                                      database="kontur_manual_verify"))
    requests = []

    def handle(request):
        if request.method == "GET":
            providers = [{"name": name, "context_length": 128000, "pricing": {
                "currency": "RUB", "prompt_per_million": "18.797235", "completion_per_million": "75.18894"},
                "capabilities": {"json_schema_strict": {"status": "supported"}}}
                for name in ("openai", "azure")]

            return httpx.Response(200, json={"data": [{"id": MODEL, "providers": providers,
                                                      "endpoints": ["/api/v1/chat/completions"]}]})
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return httpx.Response(200, json={
                "id": "test-gen", "model": MODEL, "usage": {"cost_rub": 0, "prompt_tokens": 10},
                "choices": [{"finish_reason": "stop", "message": {
                    "content": '{"launch_month_status":"missing"}'}}],
            })
        return httpx.Response(503, json={"error": {"code": "SERVICE_UNAVAILABLE"}, "trace_id": "test"})

    def attempt(confirm):
        provider = Polza("mock-transport", transport=httpx.MockTransport(handle))
        try:
            return run(engine, provider, "direct_auto", lambda _: confirm)
        except ValueError as exc:
            return str(exc)
        finally:
            provider.client.close()

    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM ai_calls")).scalar_one() == 0
    assert attempt("нет") is None
    assert attempt("ЗАПУСК") is None
    assert requests == []
    success = attempt("ЗАПУСК С РИСКОМ")
    assert success["status"] == "SUCCEEDED"
    assert success["result"] == {"launch_month_status": "missing"}
    with engine.begin() as conn:
        stored = conn.execute(text("SELECT opinion FROM review_call_results WHERE call_id=:id"),
                              {"id": success["call_id"]}).scalar_one()
        assert stored == success["result"]
        conn.execute(text("""INSERT INTO ai_calls(id,fingerprint,model,route,tariff,reserved,charged,
            status, project_key,user_key,workflow) VALUES
            (:id,'test','test','test','test',5,88,'SUCCEEDED','other','other','other')"""),
                     {"id": str(uuid4())})
    assert attempt("нет") is None
    assert attempt("ЗАПУСК") is None
    assert len(requests) == 1
    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = list(pool.map(attempt, ["ЗАПУСК С РИСКОМ", "ЗАПУСК С РИСКОМ"]))
    assert len(requests) == 2
    assert requests[0] == requests[1]
    assert "Manual trial budget exhausted" in calls
    assert set(requests[0]) == {"model", "messages", "max_tokens", "stream", "response_format"}
    assert requests[0]["max_tokens"] == 32
    assert requests[0]["stream"] is False
    assert requests[0]["response_format"]["json_schema"]["strict"] is True
    assert requests[0]["response_format"]["json_schema"]["schema"] == PROMPT.response
    with engine.connect() as conn:
        status, details = conn.execute(text(
            "SELECT status,details FROM ai_calls WHERE project_key='manual-b2b-a06' AND status='UNKNOWN'"
        )).one()
        assert status == "UNKNOWN" and details["trace_id"] == "test"
        assert details["configuration"]["mode"] == "direct_auto"
    engine.dispose()


def test_auto_refuses_unpriced_catalog_before_post():
    posts = []

    def handle(request):
        if request.method == "POST":
            posts.append(request)
        return httpx.Response(200, json={"data": [{
            "id": MODEL, "endpoints": ["/api/v1/chat/completions"],
            "providers": [{"name": "unknown", "pricing": {}}],
        }]})

    provider = Polza("mock-transport", transport=httpx.MockTransport(handle))
    try:
        with pytest.raises(ValueError, match="No compatible route under budget"):
            run(None, provider, "auto", lambda _: pytest.fail("unpriced route requested consent"))
        assert not posts
    finally:
        provider.client.close()

def test_background_gateway_rejects_direct_auto_before_accessing_ledger():
    from types import SimpleNamespace

    with pytest.raises(ValueError, match="manual structured A-06"):
        Gateway(None, None).invoke(None, SimpleNamespace(provider="direct_auto"))
