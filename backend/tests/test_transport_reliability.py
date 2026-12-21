"""Loopback TLS through the real CONNECT relay. No provider credentials or inference."""

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import logging
import socketserver
import ssl
import subprocess
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import text

from kontur import ai_gateway as gw, workflow_live as live
from kontur.logging import JsonFormatter
from kontur.pilot_policy import SOL
from test_f08_budget import ledger  # noqa: F401


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    root = tmp_path_factory.mktemp("tls")
    cert, key = root / "localhost.crt", root / "localhost.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-nodes",
            "-newkey",
            "rsa:2048",
            "-days",
            "1",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
    )
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert, key)
    return server, ssl.create_default_context(cafile=str(cert))


def run_route(monkeypatch, certificate, engine, case):
    from scripts.demo import polza_egress as relay

    server, trust = certificate
    posts, tunnels, connections = [], [], []
    payload = dict(
        id="gen_test",
        trace_id="trace_test",
        model=SOL,
        choices=[dict(delta=dict(content="private-body"), finish_reason="stop")],
        usage=dict(
            prompt_tokens=21,
            completion_tokens=8,
            total_tokens=29,
            cost_rub=0.1,
            completion_tokens_details=dict(reasoning_tokens=3),
            unsafe="private-usage",
        ),
    )
    event = b"data: " + json.dumps(payload).encode() + b"\n\n"
    done = b"data: [DONE]\n\n"

    class Endpoint(socketserver.BaseRequestHandler):
        def handle(self):
            tunnels.append(1)
            if case == "slow":
                time.sleep(5.3)
            if case == "retry" and len(tunnels) == 1:
                time.sleep(20.5)
                return
            if case in ("always", "deadline"):
                time.sleep(0.65)
                return
            if case == "untrusted":
                with pytest.raises(ssl.SSLError):
                    server.wrap_socket(self.request, server_side=True)
                return
            with server.wrap_socket(self.request, server_side=True) as tls:
                with tls.makefile("rb") as stream:
                    line = stream.readline()
                    headers = {}
                    while h := stream.readline().strip():
                        k, v = h.split(b":", 1)
                        headers[k.lower()] = v.strip()
                    posts.append((line, json.loads(stream.read(int(headers[b"content-length"])))))
                    if case == "before_headers":
                        return
                    if case == "connect_stall":
                        time.sleep(0.5)  # POST read must retain the long timeout
                    if case == "http":
                        tls.sendall(b"HTTP/1.1 503 Busy\r\nContent-Length: 2\r\n\r\n{}")
                        return
                    body = {
                        "empty": b": heartbeat\n\n",
                        "cut": event,
                        "bad": b"data: malformed\n\n",
                        "no_done": event,
                    }.get(case, event + done)
                    size = len(body) + (100 if case in ("empty", "cut") else 0)
                    tls.sendall(
                        b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                        + f"Content-Length: {size}\r\n\r\n".encode()
                        + body
                    )

    def invoke(proxy):
        env = SimpleNamespace(
            settings=SimpleNamespace(
                environment="test",
                browser_mock_ai=True,
                live_ai_pilot_budget_rub=100,
                live_ai_polza_proxy=proxy,
                live_ai_polza_key=SimpleNamespace(get_secret_value=lambda: "local-mock-transport"),
            ),
            engine=engine,
            row=dict(
                name="project_analysis",
                id=uuid4(),
                deadline=datetime.now(timezone.utc)
                + timedelta(seconds=30 if case == "deadline" else 3000),
            ),
            definition=SimpleNamespace(steps=[], retries=0, max_ai_calls=1),
        )
        interrupted = case in ("cut", "no_done", "empty", "bad", "before_headers")
        with live.execution(
            None, env, SimpleNamespace(provider="pilot"), None, preserve_review=interrupted
        ) as execution:
            gateway = execution.gateway
            client = gateway.provider.client
            assert client.timeout.as_dict() == dict(connect=20, read=360, write=10, pool=5)
            if case in ("always", "deadline", "connect_stall"):
                client.timeout.connect = 0.3
            call = gw.Call(
                key=str(uuid4()),
                workflow=str(env.row["id"]),
                model=SOL,
                system="private-system",
                message="private-message",
                role="A-13",
                configuration={"prompt": "iftp2_provider"},
            )
            route = gw.pilot_route(SOL)
            result = gateway.invoke(call, route)
            assert gateway.invoke(call, route)["status"] == result["status"]
            return result

    async def handshake(reader, writer):
        connections.append(1)
        if case in ("connect_stall", "proxy_502") and len(connections) == 1:
            assert (await reader.readuntil(b"\r\n\r\n")).startswith(b"CONNECT ")
            if case == "connect_stall":
                await asyncio.sleep(0.6)
            else:
                writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
            writer.close()
            return
        await relay.handle(reader, writer)

    async def serve():
        async with await asyncio.start_server(handshake, "127.0.0.1", 0) as proxy:
            return await asyncio.to_thread(
                invoke, f"http://127.0.0.1:{proxy.sockets[0].getsockname()[1]}"
            )

    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Endpoint) as endpoint:
        target = "127.0.0.1:443"
        connect = asyncio.open_connection

        async def loopback(host, port):
            assert (host, port) == ("127.0.0.1", 443)
            return await connect(*endpoint.server_address)

        monkeypatch.setattr(relay.asyncio, "open_connection", loopback)
        monkeypatch.setattr(gw, "URL", "https://" + target + "/api/v1")
        monkeypatch.setattr(relay, "ALLOWED", {target.encode()})
        if case != "untrusted":
            monkeypatch.setattr(ssl, "create_default_context", lambda **kw: trust)
        monkeypatch.setattr(live, "consent", lambda *args: {"test_fixture": True})
        thread = threading.Thread(target=endpoint.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            result = asyncio.run(serve())
        finally:
            endpoint.shutdown()
            thread.join()
    assert len(connections) == (
        2 if case in ("retry", "always", "connect_stall", "proxy_502") else 1
    )
    assert len(posts) == (0 if case in ("always", "deadline", "untrusted") else 1)
    assert len(tunnels) == (2 if case in ("retry", "always") else 1)
    assert all(
        line.startswith(b"POST /api/v1/chat/completions ") and data["stream"]
        for line, data in posts
    )
    return result


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "slow",
        "retry",
        "always",
        "deadline",
        "untrusted",
        "connect_stall",
        "proxy_502",
        "before_headers",
        "empty",
        "cut",
        "no_done",
        "http",
        "bad",
    ],
)
def test_real_transport(monkeypatch, certificate, ledger, case, caplog):  # noqa: F811
    engine, _ = ledger
    caplog.set_level(logging.INFO, logger="kontur.ai_gateway")
    result = run_route(monkeypatch, certificate, engine, case)
    with engine.connect() as conn:
        status, charged, d = conn.execute(text("select status,charged,details from ai_calls")).one()
    assert result["status"] == status
    events = [
        JsonFormatter().format(r)
        for r in caplog.records
        if getattr(r, "event", None) == "gateway_transport"
    ]
    assert len(events) == 1 and json.loads(events[0])["outcome"] == status
    assert "private-" not in events[0] and "local-mock-transport" not in events[0]
    if case in ("slow", "retry", "connect_stall", "proxy_502"):
        assert status == "SUCCEEDED" and charged == Decimal("0.1")
        if case == "slow":
            assert d["duration_ms"] > 5000
        elif case == "connect_stall":
            assert d["setup_failures"] == [dict(phase="proxy_connect", error="ReadTimeout")]
        elif case == "proxy_502":
            assert d["setup_failures"] == [
                dict(phase="proxy_rejected", error="ProxyError", proxy_status=502)
            ]
        else:
            assert d["duration_ms"] >= 20000
            assert d["setup_failures"] == [dict(phase="tls", error="ConnectTimeout")]
    elif case in ("always", "deadline", "untrusted"):
        assert status == "ERROR" and charged == 0 and d["failure_kind"] == "NOT_SENT"
        assert len(d["setup_failures"]) == (2 if case == "always" else 1)
    else:
        assert status == "UNKNOWN" and charged is None and result["result"] is None
        assert "private-" not in str(d)
        if case == "http":
            assert d["failure_kind"] == "PROVIDER_HTTP" and d["http_status"] == 503
        elif case == "before_headers":
            assert d["phase"] == "before_headers" and d["failure_kind"] == "DELIVERY_UNKNOWN"
        else:
            assert d["http_status"] == 200 and d["done"] is False
            assert d["history_check"] is True
            if case == "empty":
                assert d["received_bytes"] == 13 and d["events"] == d["content_bytes"] == 0
            elif case == "bad":
                assert d["failure_kind"] == "RESPONSE_PROCESSING"
            else:
                assert d["failure_kind"] == "DELIVERY_UNKNOWN"
                assert d["provider_response_id"] == "gen_test" and d["trace_id"] == "trace_test"
                assert (
                    d["finish_reason"] == "stop" and d["events"] == 1 and d["content_bytes"] == 12
                )
                assert d["partial_usage"]["total_tokens"] == 29
                assert d["partial_usage"]["completion_tokens_details"]["reasoning_tokens"] == 3
