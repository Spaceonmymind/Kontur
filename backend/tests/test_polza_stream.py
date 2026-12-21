"""No inference. Exercise the pilot HTTP transport at real SSE frame boundaries."""

import asyncio
import json
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from kontur import ai_gateway as gw, analysis_brief, dialogue, pilot_policy as policy


def frame(**data):
    return ("data: " + json.dumps(data, ensure_ascii=False) + "\r\n\r\n").encode()


def chunk(text, **extra):
    return frame(
        id="gen_test", model=policy.SOL, choices=[dict(index=0, delta=dict(content=text), **extra)]
    )


DONE = b"data: [DONE]\n\n"


def stream(body):
    class Bytes(httpx.SyncByteStream):
        def __iter__(self):
            for value in body:
                yield bytes([value])

    return httpx.Response(
        200,
        headers={
            "content-type": "text/event-stream; charset=utf-8",
            "x-trace-id": "controlled-trace",
        },
        stream=Bytes(),
    )


@pytest.mark.parametrize("role", [*analysis_brief.TASK, "ASSISTANT"])
def test_stream_pilot_roles(role):
    sent = []
    schema = dialogue.PROMPT.response if role == "ASSISTANT" else None

    def handle(request):
        payload = json.loads(request.content)
        sent.append(payload["model"])
        assert payload["stream"] is True and payload["stream_options"] == {"include_usage": True}
        assert "provider" not in payload
        if schema:
            assert payload["response_format"]["json_schema"] == dict(
                name="result", strict=True, schema=schema
            )
        return stream(
            b": keepalive\r\n\r\n"
            + frame(choices=[dict(delta=dict(reasoning="internal"))])
            + chunk('{"answer":"Ё')
            + chunk('ж"}', finish_reason="stop")
            + frame(
                choices=[],
                usage=dict(
                    prompt_tokens=2431,
                    completion_tokens=12288,
                    completion_tokens_details=dict(reasoning_tokens=7768),
                    cost_rub=14.94951087,
                ),
            )
            + DONE
        )

    p = gw.Polza("local-mock-transport", transport=httpx.MockTransport(handle))
    with p.client:
        result = p.complete(
            gw.Call(
                key="test",
                model=policy.SOL,
                role="A-06" if schema else role,
                system="test",
                message="test",
                response_schema=schema,
            ),
            gw.pilot_route(policy.SOL),
        )
    assert sent == [policy.SOL]
    assert result["choices"][0]["message"]["content"] == '{"answer":"Ёж"}'
    assert result["usage"]["cost_rub"] == Decimal("14.94951087")
    assert result["usage"]["completion_tokens_details"]["reasoning_tokens"] == 7768
    assert result["_polza_diagnostics"]["trace_id"] == "controlled-trace"
    assert result["_polza_diagnostics"]["provider_response_id"] == "gen_test"
    assert "internal" not in str(result)


@pytest.mark.parametrize(
    "tail",
    [
        b"",
        DONE,
        b"data: invalid\n\n",
        frame(error={"code": "disconnect"}) + DONE,
        frame(id="another", choices=[]) + DONE,
        chunk("end", finish_reason="stop"),
        chunk("a" * 262145) + DONE,
    ],
)
def test_abort_never_yields_partial_finance(tail):
    sent = []

    def handle(request):
        sent.append(1)
        return stream(chunk("secret-fragment") + tail)

    p = gw.Polza("local", transport=httpx.MockTransport(handle))
    with p.client, pytest.raises(ValueError) as fault:
        p.complete(
            gw.Call(key="test", model=policy.SOL, role="A-10", system="", message=""),
            gw.pilot_route(policy.SOL),
        )
    assert fault.value.received["provider_response_id"] == "gen_test"
    assert fault.value.received["phase"] == "body"
    assert "secret-fragment" not in str(fault.value.received)
    assert sent == [1]


def test_transport_break_before_headers():
    def handle(request):
        raise httpx.RemoteProtocolError("Server disconnected without sending a response.")

    p = gw.Polza("local", transport=httpx.MockTransport(handle))
    with p.client, pytest.raises(httpx.RemoteProtocolError) as fault:
        p.complete(
            gw.Call(key="test", model=policy.SOL, role="A-10", system="", message=""),
            gw.pilot_route(policy.SOL),
        )
    assert fault.value.received == dict(phase="before_headers", streaming=True, peer_eof=True)


def test_finish_length_is_not_stop():
    p = gw.Polza(
        "local",
        transport=httpx.MockTransport(
            lambda _: stream(chunk("partial", finish_reason="length") + DONE)
        ),
    )
    with p.client:
        r = p.complete(
            gw.Call(key="test", model=policy.SOL, role="A-10", system="", message=""),
            gw.pilot_route(policy.SOL),
        )
    assert r["choices"][0]["finish_reason"] == "length"


def test_relay_counts_activity_in_either_direction(monkeypatch):
    from scripts.demo import polza_egress as relay

    monkeypatch.setattr(relay, "IDLE_SECONDS", 0.15)

    async def run():
        from time import monotonic

        activity = {"last": monotonic()}
        idle = asyncio.StreamReader()
        active = asyncio.StreamReader()
        sink = SimpleNamespace(write=lambda _: None, drain=lambda: asyncio.sleep(0))
        tasks = [asyncio.create_task(relay.copy(r, sink, activity)) for r in (idle, active)]
        for _ in range(6):
            await asyncio.sleep(0.04)
            active.feed_data(b": ping")
        assert not tasks[0].done()
        assert await asyncio.gather(*tasks) == ["idle", "idle"]

    asyncio.run(run())
