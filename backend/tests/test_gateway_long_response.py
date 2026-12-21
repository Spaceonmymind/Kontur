"""Loopback-only test of the non-streaming pilot read timeout and relay."""

import asyncio
import json
import os
import time
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from kontur import workflow_jobs, workflow_live
from kontur.ai_gateway import Call, Polza, pilot_route
from kontur.pilot_policy import SOL


def test_analysis_timeout_order():
    step = SimpleNamespace(executor=SimpleNamespace(prompt="iftp2_provider"))
    graph = SimpleNamespace(steps=[step], max_ai_calls=19)
    single = workflow_jobs.job_seconds("project_analysis", graph)
    assert 255 < workflow_live.ANALYSIS_READ_SECONDS < single
    graph.max_ai_calls = 21
    assert workflow_jobs.job_seconds("project_analysis", graph) == 2 * single
    assert workflow_jobs.job_seconds("project_dialogue", graph) == 350
    assert single == 560
    assert workflow_live.SETUP_SECONDS == 75


@pytest.mark.skipif(os.getenv("KONTUR_SLOW_GATEWAY") != "1", reason="245s real loopback delay")
def test_long_silent_response(monkeypatch):
    check_relay(monkeypatch, False)


def test_docucore_disconnect(monkeypatch):
    check_relay(monkeypatch, True)


def check_relay(monkeypatch, disconnect):
    from scripts.demo import polza_egress

    assert workflow_live.ANALYSIS_READ_SECONDS < polza_egress.IDLE_SECONDS
    seen = []
    scale = 1 if os.getenv("KONTUR_SLOW_GATEWAY") == "1" else 0.01

    async def upstream(reader, writer):
        try:
            headers = await reader.readuntil(b"\r\n\r\n")
            size = int(headers.lower().split(b"content-length: ")[1].split(b"\r")[0])
            request = json.loads(await reader.readexactly(size))
            seen.append(request["stream"])
            if disconnect:
                # Model the observed EOF without assuming which intermediary closed it.
                if not request["stream"]:
                    await asyncio.sleep(193.019 * scale)
                    return
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n"
                )
                for _ in range(3):
                    writer.write(b": keepalive\n\n")
                    await writer.drain()
                    await asyncio.sleep(87.11 * scale)
                writer.write(
                    b'data: {"model":"openai/gpt-6.1-sol","choices":[{"delta":{"content":"long"},"finish_reason":"stop"}]}\n\n'
                    b'data: {"choices":[],"usage":{"prompt_tokens":12,"completion_tokens":8,"cost_rub":0}}\n\n'
                    b"data: [DONE]\n\n"
                )
                await writer.drain()
                return
            await asyncio.sleep(245)
            body = b'{"choices":[{"finish_reason":"stop","message":{"content":"long"}}]}'
            writer.write(
                b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: "
                + str(len(body)).encode()
                + b"\r\n\r\n"
                + body
            )
            await writer.drain()
        finally:
            writer.close()

    async def serve():
        async with await asyncio.start_server(upstream, "127.0.0.1", 0) as target:

            async def relay(reader, writer):
                incoming, remote = await asyncio.open_connection(
                    "127.0.0.1", target.sockets[0].getsockname()[1]
                )
                tasks = [
                    asyncio.create_task(polza_egress.copy(reader, remote)),
                    asyncio.create_task(polza_egress.copy(incoming, writer)),
                ]
                try:
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in tasks:
                        task.cancel()
                    remote.close()
                    writer.close()
                    await asyncio.gather(*tasks, return_exceptions=True)

            async with await asyncio.start_server(relay, "127.0.0.1", 0) as server:
                adapter = Polza("local-mock-transport")
                adapter.client.base_url = httpx.URL(
                    f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/"
                )
                monkeypatch.setattr(workflow_live, "Polza", lambda *a, **k: adapter)
                monkeypatch.setattr(workflow_live, "consent", lambda *a: {"test_fixture": True})
                settings = SimpleNamespace(
                    environment="test",
                    browser_mock_ai=True,
                    live_ai_pilot_budget_rub=100,
                    live_ai_polza_proxy=None,
                    live_ai_polza_key=SimpleNamespace(
                        get_secret_value=lambda: "local-mock-transport"
                    ),
                )
                env = SimpleNamespace(
                    settings=settings,
                    engine=None,
                    row=dict(name="project_analysis", id=uuid4()),
                    definition=SimpleNamespace(steps=[], retries=0, max_ai_calls=1),
                )
                with workflow_live.execution(
                    None, env, SimpleNamespace(provider="live"), None
                ) as execution:
                    call = Call(key="slow", model=SOL, role="A-10", system="IT", message="test")

                    async def silent():
                        with pytest.raises(httpx.RemoteProtocolError) as error:
                            await asyncio.to_thread(
                                adapter.client.post, "chat/completions", json={"stream": False}
                            )
                        assert "disconnected without sending a response" in str(error.value)

                    if disconnect:
                        _, result = await asyncio.gather(
                            silent(),
                            asyncio.to_thread(
                                execution.gateway.provider.complete, call, pilot_route(SOL)
                            ),
                        )
                        assert result["usage"]["completion_tokens"] == 8
                    else:
                        result = await asyncio.to_thread(
                            execution.gateway.provider.complete, call, pilot_route(SOL)
                        )
                    assert result["choices"][0]["message"]["content"] == "long"

    start = time.monotonic()
    asyncio.run(serve())
    if disconnect:
        assert sorted(seen) == [False, True] and time.monotonic() - start >= 261 * scale
    else:
        assert seen == [True] and time.monotonic() - start >= 245
