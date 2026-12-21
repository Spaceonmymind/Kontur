from types import SimpleNamespace
from uuid import uuid4

import pytest

from kontur import workflow_live


def test_release_is_specific_to_consent_and_model_fingerprint(monkeypatch):
    row = dict(id=uuid4(), project_id=uuid4(), input_version=uuid4(), scenario_id=uuid4())
    quote = dict(configuration="pinned-config", upper_rub="1", hard_limits_fit=True)
    terms = workflow_live.binding(row, quote)
    settings = SimpleNamespace(live_ai_release_run=None, live_ai_pilot_budget_rub=None)
    monkeypatch.setattr(workflow_live, "assess", lambda *args, **kwargs: quote)
    monkeypatch.setattr(workflow_live, "consent", lambda *args: terms)

    with pytest.raises(ValueError, match="LIVE_RELEASE_REQUIRED"):
        workflow_live.authorize(None, settings, row, None, starting=True)
    settings.live_ai_release_run = row["id"]
    workflow_live.authorize(None, settings, row, None, starting=True)
    quote["configuration"] = "different-config"
    with pytest.raises(ValueError, match="LIVE_CONFIGURATION_CHANGED"):
        workflow_live.authorize(None, settings, row, None)
    quote.update(configuration="pinned-config", hard_limits_fit=False)
    with pytest.raises(ValueError, match="LIVE_BUDGET_NOT_AVAILABLE"):
        workflow_live.authorize(None, settings, row, None, starting=True)


def test_live_execution_uses_polza_without_local_retry(monkeypatch):
    entered = []
    provider = SimpleNamespace(client=SimpleNamespace(close=lambda: entered.append("closed")))
    monkeypatch.setattr(workflow_live, "authorize", lambda *args: entered.append("authorized"))
    monkeypatch.setattr(workflow_live, "Polza", lambda key, *, proxy: provider if proxy == "http://polza-egress-internal:8080" else None)
    monkeypatch.setattr(workflow_live, "Execution", lambda engine, p, **kw: (p, kw))
    settings = SimpleNamespace(live_ai_pilot_budget_rub=None, live_ai_polza_proxy="http://polza-egress-internal:8080",
                               live_ai_polza_key=SimpleNamespace(get_secret_value=lambda: "test"))
    env = SimpleNamespace(settings=settings, engine=None, row={"name": "first_live_plan"}, definition=None)
    with workflow_live.execution(None, env, SimpleNamespace(provider="live"), object()) as value:
        assert value == (provider, {"retry_local": False, "pilot_budget": None})
    assert entered == ["authorized", "closed"]


def test_analysis_timeout_after_headers_preserves_diagnostics(monkeypatch):
    import httpx

    from kontur.ai_gateway import Call, Polza, pilot_route
    from kontur.pilot_policy import MODEL

    seen = []

    class Interrupted(httpx.SyncByteStream):
        def __iter__(self):
            yield b'{"choices":'
            raise httpx.ReadTimeout("interrupted")

    def send(request):
        seen.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, stream=Interrupted())

    monkeypatch.setattr(workflow_live, "consent", lambda *args: {"test_fixture": True})
    monkeypatch.setattr(workflow_live, "Polza", lambda key, **kw: Polza(key, transport=httpx.MockTransport(send)))
    settings = SimpleNamespace(environment="test", browser_mock_ai=True, live_ai_pilot_budget_rub=100,
                               live_ai_polza_proxy=None,
                               live_ai_polza_key=SimpleNamespace(get_secret_value=lambda: "local-mock-transport"))
    env = SimpleNamespace(settings=settings, engine=None, row=dict(name="project_analysis", id=uuid4()),
                          definition=SimpleNamespace(steps=[], retries=0, max_ai_calls=1))
    with workflow_live.execution(None, env, SimpleNamespace(provider="live"), None) as execution:
        assert not execution.retry_local
        with pytest.raises(httpx.ReadTimeout) as error:
            execution.gateway.provider.complete(Call(key="test", model=MODEL, system="IT", message="SaaS"),
                                                pilot_route(MODEL))
    assert seen == [360]
    assert error.value.received == dict(http_status=200, received_bytes=11)
