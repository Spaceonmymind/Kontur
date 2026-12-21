"""Real PostgreSQL with an explicit clock for exact sliding-window boundaries."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, text

from kontur.ai_gateway import Call, Gateway, Route


class Provider:
    def complete(self, call, route):
        if call.message == "unknown":
            raise httpx.ReadTimeout("unknown")
        return {
            "model": route.model,
            "usage": {"cost_rub": "1"},
            "choices": [{"finish_reason": "stop", "message": {"content": "OK"}}],
        }


class Clocked(Gateway):
    at = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def reservation_time(self, conn):
        return self.at


@pytest.fixture
def ledger():
    url = os.getenv("F08_BUDGET_TEST_URL", "")
    if not url.rsplit("/", 1)[-1].startswith("kontur_test_f08_budget"):
        pytest.skip("isolated PostgreSQL required")
    base = create_engine(url)
    schema = "budget_" + uuid4().hex
    with base.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        for table in ("ai_calls", "ai_configuration"):
            conn.execute(text(f"CREATE TABLE {schema}.{table} (LIKE public.{table} INCLUDING ALL)"))
    engine = create_engine(
        url, connect_args={"options": f"-c search_path={schema} -c timezone=Asia/Yekaterinburg"}
    )
    try:
        yield engine, Clocked(engine, Provider())
    finally:
        engine.dispose()
        with base.begin() as conn:
            conn.execute(text(f"DROP TABLE {schema}.ai_calls, {schema}.ai_configuration"))
            conn.execute(text(f"DROP SCHEMA {schema}"))
        base.dispose()


def policy(engine, scope, value, version=1):
    target = "all" if scope in ("call", "system") else "selected"
    body = dict(scope=scope, target=target, seconds=60, rub=str(value))
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(803111)"))
        conn.execute(
            text("""INSERT INTO ai_configuration(kind,name,version,body)
            VALUES('budget',:name,:version,CAST(:body AS jsonb))"""),
            dict(name=scope + "/" + target, version=version, body=json.dumps(body)),
        )


def invoke(gateway, key=None, **kw):
    call = Call(
        key=key or uuid4().hex, model="test", system="", message=kw.pop("message", "ok"), **kw
    )
    return gateway.invoke(
        call, Route("test", "mock", 100000, Decimal(10), Decimal(0), None, False, "0" * 64)
    )


@pytest.mark.integration
@pytest.mark.parametrize("scope", ["call", "project", "user", "workflow", "system"])
def test_scopes_and_boundary(ledger, scope):
    engine, gateway = ledger
    policy(engine, scope, "0.99")
    identity = {scope: "selected"} if scope in ("project", "user", "workflow") else {}
    with pytest.raises(ValueError, match="budget"):
        invoke(gateway, **identity)
    if identity:
        assert invoke(gateway, **{scope: "unrelated"})["status"] == "SUCCEEDED"
    policy(engine, scope, "1", 2)
    assert invoke(gateway, key="first", **identity)["status"] == "SUCCEEDED"
    if scope == "call":
        assert invoke(gateway, **identity)["status"] == "SUCCEEDED"
        return
    original = gateway.at
    gateway.at = original + timedelta(seconds=60, microseconds=-1)
    with ThreadPoolExecutor(4) as pool:

        def before(_):
            with pytest.raises(ValueError, match="budget"):
                invoke(gateway, **identity)

        list(pool.map(before, range(4)))
    gateway.at = (original + timedelta(seconds=60)).astimezone(timezone(timedelta(hours=5)))

    def after(_):
        try:
            return invoke(gateway, **identity)["status"]
        except ValueError:
            return "blocked"

    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(after, range(4))) == ["SUCCEEDED", "blocked", "blocked", "blocked"]
    assert invoke(gateway, key="first", **identity)["status"] == "SUCCEEDED"


@pytest.mark.integration
def test_overlapping_version_and_unknown(ledger):
    engine, gateway = ledger
    policy(engine, "project", "2")
    policy(engine, "user", "1")
    assert (
        invoke(gateway, project="selected", user="selected", message="unknown", key="unknown")[
            "status"
        ]
        == "UNKNOWN"
    )
    gateway.at += timedelta(days=1)
    with pytest.raises(ValueError, match="budget"):
        invoke(gateway, project="selected", user="selected")
    assert invoke(gateway, project="selected", user="other")["status"] == "SUCCEEDED"
    # Same-key observers can see a committed reservation before the first
    # caller has settled it. Track actual sends separately from observers.
    sent = []
    original = gateway.provider.complete

    def counted(call, route):
        sent.append(call.key)
        return original(call, route)

    gateway.provider.complete = counted
    with ThreadPoolExecutor(5) as pool:
        changed = pool.submit(policy, engine, "user", "2", 2)

        def request(_):
            try:
                return invoke(gateway, project="other", user="selected", key="concurrent")["status"]
            except ValueError:
                return "blocked"

        results = list(pool.map(request, range(4)))
        changed.result()
    if "RUNNING" in results:
        assert "SUCCEEDED" in results
        assert sent == ["concurrent"]
        with engine.connect() as conn:
            settled = conn.execute(text(
                "SELECT status FROM ai_calls WHERE id='concurrent'"
            )).scalar_one()
        assert settled == "SUCCEEDED"
    assert set(results) <= {"SUCCEEDED", "RUNNING", "blocked"}
    assert (
        invoke(gateway, project="other", user="selected", key="concurrent")["status"] == "SUCCEEDED"
    )
    assert sent == ["concurrent"]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM ai_calls")).scalar_one() == 3
        assert conn.execute(
            text("SELECT status,charged,reserved FROM ai_calls WHERE id='unknown'")
        ).one() == ("UNKNOWN", None, 1)


def test_pool_timeout_does_not_send_second_request():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Event, Thread

    arrived, release = Event(), Event()
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(self.path)
            arrived.set()
            release.wait(5)
            self.send_response(200)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            with httpx.Client(
                limits=httpx.Limits(max_connections=1),
                timeout=httpx.Timeout(6, pool=0.05),
                trust_env=False,
            ) as client:
                with ThreadPoolExecutor(1) as pool:
                    first = pool.submit(client.post, url + "/first")
                    try:
                        assert arrived.wait(2)
                        with pytest.raises(httpx.PoolTimeout):
                            client.post(url + "/second")
                        assert requests == ["/first"]
                    finally:
                        release.set()
                    assert first.result().status_code == 200
        finally:
            release.set()
            server.shutdown()
            thread.join()


@pytest.mark.integration
def test_instance_ceiling_preserves_unknown_across_owners(ledger):
    from types import SimpleNamespace
    from kontur.ai_gateway import Polza, pilot_route
    from kontur.pilot_policy import SOL

    engine, _ = ledger
    sent = []

    class Local(Polza):
        def complete(self, call, route, **options):
            sent.append(call.user)
            raise httpx.ReadTimeout("unknown")

    gateway = Clocked(engine, Local("offline", transport=httpx.MockTransport(lambda _: None)),
                      pilot_settings=SimpleNamespace(environment="production"), pilot_budget=Decimal("10000"))
    with engine.begin() as conn:
        conn.execute(text("""INSERT INTO ai_calls(id,fingerprint,model,route,tariff,reserved,
          project_key,user_key,workflow,status,details,created_at) SELECT 'prior'||i,:hash,:model,'pilot','t',
          case when i=2631 then 2.2 else 3.8 end,'first','alice','past','UNKNOWN','{}',now()-interval '2 days' from generate_series(1,2631) as i"""), dict(hash="1"*64,model=SOL))
    call = Call(key="same",model=SOL,user="bob",system="",message="ok")
    route = pilot_route(SOL)
    assert gateway.invoke(call,route)["status"] == "UNKNOWN"
    assert gateway.invoke(call,route)["status"] == "UNKNOWN"
    with pytest.raises(ValueError,match="budget"):
        gateway.invoke(call.model_copy(update={"user":"alice","key":"next"}),route)
    assert sent == ["bob"]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT sum(reserved) FROM ai_calls WHERE status='UNKNOWN'")).scalar_one() == 10000
