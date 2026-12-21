import os
import pytest
import time
import sys
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import text
from test_f064 import lab, post  # noqa: F401
from test_recovery023 import fixture
from kontur.workflow_progress import issue, outcome
from kontur.research_jobs import planned_query


@pytest.fixture(scope="module", autouse=True)
def benchmark_settings():
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("KONTUR_REPLAY_DELAY_MS", "1050")
        patch.setenv("KONTUR_WORKFLOW_PROVIDER_SLOTS", "2")
        yield


def test_reasons():
    for code, reason in [(429, "RATE_LIMIT"), (503, "SERVICE_UNAVAILABLE")]:
        assert issue("UNKNOWN", dict(http_status=code)) == reason
    assert issue("UNKNOWN", dict(error="ReadTimeout")) == "TIMEOUT"
    assert issue("UNKNOWN", dict(error="ConnectError")) == "NETWORK"
    assert issue("INVALID", {}) == "INVALID_RESPONSE"
    assert planned_query("ИИ управление договорами", []).startswith("CLM ")

    def check(error):
        return outcome(dict(id="1", state="PARTIAL", metrics={"PP": dict(error=error)}))[
            "technical"
        ]

    assert check("NO_SOLUTION") == "COMPLETED"
    assert check("DIV_ZERO") == "PARTIAL"


def test_recovery(lab):  # noqa: F811
    x = lab
    f = fixture("ContractMind")
    pid = post(
        x.a, "projects", dict(name="ContractMind", description="B2B управление договорами")
    ).json()["id"]
    root = "projects/" + pid
    vid = post(x.a, root + "/versions", dict(revision=1)).json()["id"]
    path = root + "/workflows/"

    def wait(ticket):
        assert ticket.status_code == 201, ticket.text
        run = ticket.json()["id"]
        url = path + run + "/progress"
        assert x.b.get(url).status_code == 404
        for _ in range(620):
            r = x.a.get(url)
            assert r.status_code == 200, r.text
            p = r.json()
            if p["state"] in ("PARTIAL", "SUCCEEDED", "FAILED", "BLOCKED"):
                print("BENCH", json.dumps(p))
                assert p["call_count"] == 0
                return run, p
            time.sleep(0.25)
        raise AssertionError("timeout")

    def width(p):
        spans = sorted(
            (s[k], sign)
            for s in p["steps"]
            if s["name"].startswith("A-") and not s["reused"]
            for k, sign in (("started", 1), ("finished", -1))
        )
        n = peak = 0
        for _, sign in spans:
            n += sign
            peak = max(peak, n)
        return peak

    launch = path + "iftp2-replay/" + vid
    _, one = wait(post(x.a, launch, f))
    assert width(one) == 1 and len(one["engine"]) == 3
    assert len(one["scenarios"]) == 3 and one["inputs"] == "VALIDATED"
    assert all(v["technical"] == "COMPLETED" for v in one["scenarios"])
    pool = []
    try:
        for _ in range(2):
            pool.append(
                subprocess.Popen(
                    [sys.executable, "-m", "kontur.worker"],
                    env={k: v for k, v in os.environ.items() if k != "F064_HASHES"},
                )
            )
        time.sleep(2)
        _, many = wait(post(x.a, launch, f))
        assert width(many) == 2
        assert [s["npv"] for s in one["scenarios"]] == [s["npv"] for s in many["scenarios"]]
        assert len(many["engine"]) == 3
        roles = {s["name"]: s for s in many["steps"]}
        assert roles["A-05"]["finished"] <= roles["A-03"]["started"]
        assert all(
            roles["A-03"]["finished"] <= roles["A-%02d" % i]["started"] for i in range(6, 13)
        )
        assert all(roles[f"A-{i}"]["state"] == "SUCCEEDED" for i in range(13, 23))
        assert all(roles[f"A-{i}"]["finished"] <= roles["A-17"]["started"] for i in range(13, 17))
        assert all(roles["A-17"]["finished"] <= roles[f"A-{i}"]["started"] for i in range(18, 23))
        assert roles["scenarios"]["finished"] <= roles["A-13"]["started"]
        answer = f["responses"].pop("A-10")
        parent, failed = wait(post(x.a, launch, f))
        assert failed["can_resume_saved"] and not failed["scenarios"]
        x.worker.terminate()
        x.worker.wait(timeout=20)
        url = path + "iftp2-replay/" + parent + "/resume"
        body = dict(accept_hypotheses=True, responses={"A-10": answer})
        assert post(x.b, url, body).status_code == 404
        with x.engine.connect() as conn:
            deadline = time.monotonic() + 70
            while (
                conn.execute(
                    text(
                        "select count(*) from calculation_jobs j join projects p on j.project_id=p.id where p.owner_id=:o and j.created_at>clock_timestamp()-interval '1 minute'"
                    ),
                    dict(o=x.s.research_owner),
                ).scalar()
                > 7
            ):
                assert time.monotonic() < deadline
                time.sleep(1)
        with ThreadPoolExecutor(2) as threads:
            results = list(threads.map(lambda _: post(x.a, url, body), range(2)))
        assert results[0].json()["id"] == results[1].json()["id"]
        _, p = wait(results[0])
        assert p["reused"] == 9 and len(p["engine"]) == 3
        assert [s["npv"] for s in p["scenarios"]] == [s["npv"] for s in one["scenarios"]]
        with x.engine.connect() as conn:
            assert (
                conn.execute(
                    text("select count(*) from calculation_jobs where project_id=:p"), dict(p=pid)
                ).scalar()
                == 9
            )
    finally:
        for worker in pool:
            worker.terminate()
            worker.wait(timeout=25)


def test_research_categories():
    from kontur.research_jobs import research_relation
    from kontur.project_analysis import market_item

    description = "Проверка договоров на базе ИИ"
    url = "https://directum.ru/"
    assert research_relation(description, url, "Согласование договоров") == "direct_candidate"
    assert research_relation(description, url, "ЭДО") == "indirect_candidate"
    assert research_relation(description, url, "Реестр вручную") == "alternative"
    assert (
        research_relation(description, "https://yandex.cloud/", "Согласование договоров")
        == "supplier"
    )
    assert market_item(url, "Тарифы", description)["tariff"] is None


def test_interrupted_delivery(lab, tmp_path):  # noqa: F811
    from pathlib import Path
    from test_f064 import wait_investment_boundary

    x = lab
    x.worker.terminate()
    x.worker.wait(timeout=20)
    f = fixture("TaskBot")
    del f["responses"]["A-10"]
    pid = post(x.a, "projects", dict(name="TaskBot", description="B2B tasks")).json()["id"]
    root = "projects/" + pid
    vid = post(x.a, root + "/versions", dict(revision=1)).json()["id"]
    run = post(x.a, root + "/workflows/iftp2-replay/" + vid, f).json()["id"]
    marker = tmp_path / "before"
    proc = subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).with_name("review_worker_interrupt.py")),
            "before",
            str(marker),
            "A-06",
            run,
        ]
    )
    try:
        wait_investment_boundary(proc, marker, "before")
    finally:
        proc.terminate()
        proc.wait(timeout=20)
    with x.engine.begin() as conn:
        assert (
            conn.execute(
                text("""UPDATE workflow_steps SET due=clock_timestamp()
            WHERE workflow_id=:id AND name='A-06' AND state='RUNNING' AND result is null"""),
                dict(id=run),
            ).rowcount
            == 1
        )
    worker = subprocess.Popen([sys.executable, "-m", "kontur.worker"])
    try:
        for _ in range(160):
            p = x.a.get(root + "/workflows/" + run + "/progress").json()
            if p["state"] == "PARTIAL":
                break
            time.sleep(0.25)
        assert p["state"] == "PARTIAL" and not p["scenarios"] and p["missing"] == ["A-10"]
        by_name = {s["name"]: s for s in p["steps"]}
        assert by_name["A-06"]["attempts"] == 2
        assert by_name["A-03"]["attempts"] == by_name["A-05"]["attempts"] == 1
        assert p["call_count"] == 0
    finally:
        worker.terminate()
        worker.wait(timeout=20)


def test_transport_ledger(lab):  # noqa: F811
    import httpx
    from uuid import uuid4
    from dataclasses import replace
    from test_f08 import route, MockProvider
    from kontur.ai_gateway import Call, Gateway, Polza, SCHEMA, CircuitOpen

    model = "synthetic/" + uuid4().hex
    target = replace(route(), model=model)
    sent = []

    def responder(request):
        sent.append(request)
        n = len(sent)
        if n == 1:
            return httpx.Response(429, json={"error": {}}, headers={"Retry-After": "7"})
        if n == 3:
            raise httpx.ReadTimeout("mock")
        if n == 4:
            return httpx.Response(503, json={"error": {"code": "SERVICE_UNAVAILABLE"}})
        body = MockProvider().complete(None, target)
        if n == 2:
            body["choices"][0]["message"]["content"] = "{"
        return httpx.Response(200, json=body)

    gateway = Gateway(lab.engine, Polza("unused", httpx.MockTransport(responder)))
    for i, expected in enumerate(["ERROR", "INVALID", "UNKNOWN", "UNKNOWN"], 1):
        call = Call(
            key=str(uuid4()), model=model, system="JSON", message="test", response_schema=SCHEMA
        )
        result = gateway.invoke(call, target)
        assert result["status"] == expected
        if i == 1:
            assert result["retry_after"] == "7"
        assert gateway.invoke(call, target)["status"] == expected
        assert len(sent) == i
    with pytest.raises(CircuitOpen):
        gateway.invoke(call.model_copy(update={"key": str(uuid4())}), target)
    assert len(sent) == 4
