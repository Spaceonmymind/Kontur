"""Real PostgreSQL and FastAPI with a provider isolated in the test process."""

import os
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from kontur.ai_gateway import Call, Gateway, Polza
from kontur.auth import hash_password
from kontur.config import Settings
from kontur.main import create_app
from test_f08 import MockProvider, route


def test_safe_error_fields():
    def reject(request):
        return httpx.Response(
            503,
            headers={"Retry-After": "60"},
            json={
                "trace_id": "trace-test",
                "error": {
                    "code": "UNAVAILABLE",
                    "message": "secret-marker",
                    "metadata": {"body": "secret-marker"},
                },
            },
        )

    provider = Polza("test-value", httpx.MockTransport(reject))
    with pytest.raises(httpx.HTTPStatusError) as error:
        provider.complete(Call(key="test", model=route().model, system="", message=""), route())
    assert error.value.diagnostic == {
        "trace_id": "trace-test",
        "error_code": "UNAVAILABLE",
        "retry_after": "60",
        "metadata_present": True,
    }


@pytest.mark.integration
def test_admin_and_gateway(tmp_path):
    url = os.getenv("F08_ADMIN_TEST_URL", "")
    if not url.rsplit("/", 1)[-1].startswith("kontur_test_f08_admin"):
        pytest.skip("dedicated admin test database required")
    s = Settings(
        environment="test",
        database_url=url,
        redis_url="redis://redis:6379/12",
        storage_root=tmp_path,
    )
    engine = create_engine(url)
    app = create_app(s)

    @app.post("/internal-test/ai")
    def mock_call():
        return Gateway(engine, MockProvider()).invoke(
            Call(key=str(uuid4()), model=route().model, system="", message="synthetic"), route()
        )

    with TestClient(app) as client:
        for role in ("USER", "ADMIN"):
            email = str(uuid4()) + "@example.test"
            password = str(uuid4())
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO users(id,email,password_hash,role) VALUES(:id,:email,:hash,:role)"
                    ),
                    dict(id=uuid4(), email=email, hash=hash_password(password), role=role),
                )
            origin = {"Origin": "http://127.0.0.1:13000"}
            assert (
                client.post(
                    "/api/v1/auth/login", json=dict(email=email, password=password), headers=origin
                ).status_code
                == 200
            )
            assert client.get("/api/v1/admin/ai/budget").status_code == (
                200 if role == "ADMIN" else 403
            )
        headers = {**origin, "X-CSRF-Token": client.cookies["kontur_csrf"]}
        assert client.post("/internal-test/ai").json()["status"] == "SUCCEEDED"
        prompt = dict(
            id=str(uuid4()), version="1", role="A-01", purpose="test", system="synthetic", inputs={}
        )
        for i in (1, 2):
            assert (
                client.post("/api/v1/admin/ai/prompts", headers=headers, json=prompt).json()[
                    "version"
                ]
                == i
            )
        assert (
            sum(
                row["name"] == prompt["id"]
                for row in client.get("/api/v1/admin/ai/configuration/prompt").json()
            )
            == 2
        )

        class Interrupted:
            def complete(self, call, selected):
                raise httpx.ReadTimeout("private-error-marker")

        interrupted = Gateway(engine, Interrupted())
        for _ in range(2):
            interrupted_call = Call(key=str(uuid4()), model=route().model, system="", message="")
            response = interrupted.invoke(interrupted_call, route())
            assert response["status"] == "UNKNOWN" and "private-error-marker" not in str(response)
            assert interrupted.invoke(interrupted_call, route())["status"] == "UNKNOWN"
        with pytest.raises(ValueError, match="circuit open"):
            interrupted.invoke(
                Call(key=str(uuid4()), model=route().model, system="", message=""), route()
            )
        alternate = route().__class__(**{**route().__dict__, "provider": "alternative"})
        policy = dict(scope="system", target="all", seconds=120, rub="0.5")
        assert (
            client.post("/api/v1/admin/ai/budget", headers=headers, json=policy).status_code == 200
        )
        call = Call(key=str(uuid4()), model=route().model, system="", message="")
        with pytest.raises(ValueError, match="period budget"):
            Gateway(engine, MockProvider()).invoke(call, alternate)


@pytest.mark.integration
def test_circuit_order_with_clock_inversion_and_fresh_process():
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta, timezone
    import subprocess
    import sys

    url = os.getenv("F08_CIRCUIT_TEST_URL", "")
    if not url.rsplit("/", 1)[-1].startswith("kontur_test_f08_circuit"):
        pytest.skip("isolated PostgreSQL required")
    engine = create_engine(url)
    from dataclasses import replace

    selected = replace(route(), model="synthetic/order-probe")

    class Clocked(Gateway):
        at = datetime.now(timezone.utc)

        def reservation_time(self, conn):
            return self.at

    class Unknown:
        def complete(self, call, route):
            raise httpx.ReadTimeout("synthetic")

    def call():
        return Call(key=str(uuid4()), model=selected.model, system="", message="probe")

    successful = Clocked(engine, MockProvider())
    assert successful.invoke(call(), selected)["status"] == "SUCCEEDED"
    interrupted = Clocked(engine, Unknown())
    interrupted.at = successful.at - timedelta(seconds=10)
    calls = [call(), call()]
    with ThreadPoolExecutor(2) as pool:
        assert list(
            pool.map(lambda value: interrupted.invoke(value, selected)["status"], calls)
        ) == ["UNKNOWN", "UNKNOWN"]
    assert interrupted.invoke(calls[0], selected)["status"] == "UNKNOWN"
    code = """
import os
from dataclasses import replace
from sqlalchemy import create_engine
from kontur.ai_gateway import Call, Gateway
from test_f08 import MockProvider, route
r=replace(route(),model='synthetic/order-probe')
try:
    Gateway(create_engine(os.environ['F08_CIRCUIT_TEST_URL']),MockProvider()).invoke(
        Call(key='restart-order-probe',model=r.model,system='',message=''),r)
except ValueError as exc:
    assert str(exc)=='circuit open'
else:
    raise AssertionError('expected open circuit after process restart')
"""
    env = dict(
        os.environ, PYTHONPATH=os.pathsep.join([os.getcwd(), os.path.join(os.getcwd(), "tests")])
    )
    subprocess.run([sys.executable, "-c", code], env=env, check=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text("""SELECT status,created_at FROM ai_calls WHERE model=:model
            ORDER BY attempt_order"""),
            dict(model=selected.model),
        ).all()
    assert [r.status for r in rows] == ["SUCCEEDED", "UNKNOWN", "UNKNOWN"]
    assert rows[0].created_at > rows[1].created_at
