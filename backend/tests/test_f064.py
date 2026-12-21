"""Isolated real TCP/RQ/Redis/PostgreSQL checks. No financial fixture in image."""

import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from types import SimpleNamespace
from contextlib import contextmanager
from pathlib import Path
import httpx
import pytest
import uvicorn
from redis import Redis
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from kontur.config import load_settings
from kontur.main import create_app
from kontur.calculation_service import dispatch, enabled, execute, start
from kontur.finance_adapter import compare, digest
from kontur.auth import hash_password

pytestmark = pytest.mark.integration


def uid():
    return str(uuid.uuid4())


def post(client, path, body, key=None):
    return client.post(
        path,
        json=body,
        headers={"Idempotency-Key": key or uid(), "x-csrf-token": client.cookies["kontur_csrf"]},
    )


@pytest.fixture(scope="module")
def lab():
    if not os.getenv("F064_HASHES"):
        pytest.skip("requires isolated research runner")
    s = load_settings()
    assert (
        enabled(s)
        and s.database_url.get_secret_value().endswith("/kontur_test_f064")
        and s.redis_url.get_secret_value().endswith("/14")
    )
    app = create_app(s)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, access_log=False)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    worker = None
    clients = []
    try:
        for i in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        engine = app.state.engine
        projects = []
        for owner, role in [(s.research_owner, "USER"), (uid(), "ADMIN")]:
            client = httpx.Client(
                base_url=f"http://127.0.0.1:{port}/api/v1/",
                headers={"origin": "http://127.0.0.1:13000"},
            )
            clients.append(client)
            cred = dict(email=uid() + "@example.test", password=uid())
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO users(id,email,password_hash,role) VALUES(:id,:email,:hash,:role)"
                    ),
                    dict(
                        id=owner,
                        email=cred["email"],
                        hash=hash_password(cred["password"]),
                        role=role,
                    ),
                )
            assert client.post("auth/login", json=cred).status_code == 200
            pid = post(client, "projects", dict(name="test")).json()["id"]
            path = f"projects/{pid}"
            sid = post(client, path + "/scenarios", dict(name="alternative")).json()["id"]
            vid = post(client, path + "/versions", dict(revision=2)).json()["id"]
            projects.append((pid, sid, vid))
        a, b = clients
        pid, sid, vid = projects[0]
        path = f"projects/{pid}/calculations"
        worker = subprocess.Popen(
            [sys.executable, "-m", "kontur.worker"],
            env={k: v for k, v in os.environ.items() if k != "F064_HASHES"},
        )
        jobs = {}
        for case in ("baseline", "start_october", "horizon_6"):
            data = dict(version_id=vid, scenario_id=sid if case != "baseline" else None, case=case)
            key = uid()
            r = post(a, path + "/research", data, key)
            assert r.status_code == 202, r.text
            assert post(a, path + "/research", data, key).json() == r.json()
            jobs[case] = r.json()["id"]
        for _ in range(160):
            states = [a.get(path + "/" + j).json()["state"] for j in jobs.values()]
            if not set(states) & {"RUNNING", "WAITING"}:
                break
            time.sleep(0.2)
        assert states == ["SUCCEEDED", "SUCCEEDED", "PARTIAL"], states
        yield SimpleNamespace(**locals())
    finally:
        if worker:
            worker.terminate()
            worker.wait(timeout=25)
        for c in clients:
            c.close()
        server.should_exit = True
        thread.join(timeout=10)


def test_research_gate(lab):
    x = lab
    assert not enabled(x.s.model_copy(update={"environment": "development"}))
    assert not enabled(x.s.model_copy(update={"research_enabled": False}))
    assert post(x.a, x.path, dict(version_id=x.vid)).status_code == 403
    assert post(x.b, x.path + "/research", x.data).status_code == 403
    assert (
        post(
            x.a, x.path + "/research", dict(x.data, owner_id=uid(), parameters={"D14": 0})
        ).status_code
        == 422
    )
    assert (
        post(x.a, x.path + "/research", dict(x.data, scenario_id=x.projects[1][1])).status_code
        == 404
    )
    assert (
        post(x.a, x.path + "/research", dict(x.data, version_id=x.projects[1][2])).status_code
        == 404
    )
    assert (
        post(x.a, x.path + "/research", dict(x.data, case="start_october"), x.key).status_code
        == 409
    )
    assert post(x.a, x.path, dict(blob="x" * 1050000)).status_code == 413


def test_idor(lab):
    x = lab
    for suffix in ("", "/result", "/metrics", "/errors", "/trace", "/series"):
        path = x.path + "/" + x.jobs["baseline"] + suffix
        assert x.b.get(path).status_code == 403
        assert x.a.get(path.replace(x.pid, x.projects[1][0])).status_code == 404
    assert x.b.get(x.path).status_code == 403


@pytest.mark.parametrize("case", ["baseline", "start_october", "horizon_6"])
def test_precision(lab, case):
    x = lab
    jid = x.jobs[case]
    path = x.path + "/" + jid
    r = x.a.get(path + "/result").json()
    assert r["research"] and not r["production_approved"] and r["contract"] == "0.1.0-draft"
    assert r["metrics"] == x.a.get(path + "/metrics").json()["metrics"]
    assert bool(r["error_count"]) == (case == "horizon_6")
    assert len(x.a.get(path + "/trace").json()["items"]) == 6
    assert x.a.get(path + "/series?limit=5").json()["next_cursor"] == 5
    with x.engine.connect() as conn:
        row = (
            conn.execute(
                text(
                    "SELECT * FROM calculation_results JOIN calculation_inputs USING(job_id) WHERE job_id=:id"
                ),
                dict(id=jid),
            )
            .mappings()
            .one()
        )
    assert digest(row["snapshot"]) == row["digest"] == r["digest"]
    errors = {item["address"]: item["code"] for item in row["errors"]}
    values = {
        item["address"]: [item["rule"], errors.get(item["address"], item["value"])]
        for item in row["trace"]
    }
    assert len(values) == 6674
    actual = hashlib.sha256(
        json.dumps(values, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    assert actual == json.loads(os.environ["F064_HASHES"])[case]
    for i, point in enumerate(row["series"], 4):
        from financial_engine.operational import column

        assert point["date_serial"] == values["ОФР + ОДДС!" + column(i) + "4"][1]


def test_comparison(lab):
    x = lab
    pair = dict(base=x.jobs["baseline"], alternatives=list(x.jobs.values())[1:])
    a = post(x.a, x.path + "/compare", pair).json()
    assert a == post(x.a, x.path + "/sensitivity", pair).json()
    assert len(a) == 2 and a[1]["changes"]["NPV"]["alternative_error"]
    assert (
        post(x.a, x.path + "/sensitivity", dict(pair, alternatives=[uid()] * 3)).status_code == 422
    )
    assert x.a.get(x.path + "?limit=1").json()["next_cursor"]
    zero = {"a": dict(value=0, error=None)}
    assert compare(zero, zero)["a"]["relative"] is None


def test_immutable(lab):
    x = lab
    jid = x.jobs["baseline"]
    execute(jid, 1)
    for sql in [
        "UPDATE calculation_inputs SET snapshot=snapshot WHERE job_id=:id",
        "DELETE FROM calculation_results WHERE job_id=:id",
        "UPDATE calculation_jobs SET state='WAITING' WHERE id=:id",
    ]:
        with pytest.raises(DBAPIError), x.engine.begin() as conn:
            conn.execute(text(sql), dict(id=jid))
    assert x.a.get(x.path + "/" + jid).json()["state"] == "SUCCEEDED"


def test_outage_and_limit(lab):
    x = lab
    # Use a second dedicated owner for a dispatcher without a live pump.
    pid, sid, vid = x.projects[1]
    owner = x.b.get("users/me").json()["id"]
    config = x.s.model_copy(update={"research_owner": owner})
    with x.engine.begin() as conn:
        jid = start(
            conn,
            config,
            uuid.UUID(owner),
            uuid.UUID(pid),
            uuid.UUID(vid),
            None,
            uuid.uuid4(),
            "baseline",
        )
    unavailable = Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.1)
    for _ in range(4):
        dispatch(x.engine, unavailable, config)
        with x.engine.begin() as conn:
            conn.execute(
                text("UPDATE calculation_jobs SET due=now() WHERE id=:id AND state='WAITING'"),
                dict(id=jid),
            )
    with x.engine.connect() as conn:
        assert tuple(
            conn.execute(
                text("SELECT state,attempt FROM calculation_jobs WHERE id=:id"), dict(id=jid)
            ).one()
        ) == ("FAILED", 3)
    with x.engine.begin() as conn:
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as exc:
            for _ in range(11):
                start(
                    conn,
                    config,
                    uuid.UUID(owner),
                    uuid.UUID(pid),
                    uuid.UUID(vid),
                    None,
                    uuid.uuid4(),
                    "baseline",
                )
        assert exc.value.status_code == 429
        conn.rollback()


def test_version_and_scenario_history(lab):
    x = lab
    old = x.path + "/" + x.jobs["start_october"] + "/result"
    before = x.a.get(old).json()
    path = f"projects/{x.pid}"
    changed = x.a.patch(
        path + "/scenarios/" + x.sid,
        json=dict(name="changed", revision=1),
        headers={"x-csrf-token": x.a.cookies["kontur_csrf"]},
    )
    assert changed.status_code == 200
    version = post(x.a, path + "/versions", dict(revision=3)).json()["id"]
    data = dict(version_id=version, scenario_id=x.sid, case="start_october")
    jid = post(x.a, x.path + "/research", data).json()["id"]
    for _ in range(100):
        new = x.a.get(x.path + "/" + jid + "/result")
        if new.status_code == 200:
            break
        time.sleep(0.1)
    assert new.status_code == 200
    assert before == x.a.get(old).json()
    assert new.json()["digest"] != before["digest"]
    assert new.json()["metrics"] == before["metrics"]
    assert (
        post(
            x.a, x.path + "/compare", dict(base=x.jobs["baseline"], alternatives=[jid])
        ).status_code
        == 409
    )


def test_export_research_files_through_real_rq(lab):
    from io import BytesIO
    from zipfile import ZipFile

    from docx import Document
    from openpyxl import load_workbook
    from pptx import Presentation

    x = lab
    root = f"projects/{x.pid}/exports"
    assert x.a.get(root + "/templates").json()["excel_original_available"] is False
    options = x.a.get(root + "/inputs", params={"version_id": x.vid})
    assert options.status_code == 200
    assert {row["id"] for row in options.json()["calculations"]} >= set(x.jobs.values())
    entries = {}
    for kind in ("xlsx", "docx", "pptx"):
        data = dict(format=kind, version_id=x.vid, calculation_id=x.jobs["horizon_6"])
        response = post(x.a, root, data)
        assert response.status_code == 202, response.text
        made = response.json()
        assert made["source_status"] == "PARTIAL" and made["scenario_id"] == x.sid
        assert post(x.a, root, data).json()["id"] == made["id"]
        entries[kind] = made["id"]
    assert post(x.a, root, {**data, "format": "template"}).status_code == 422
    assert post(x.a, root, {**data, "version_id": x.projects[1][2]}).status_code == 404
    assert x.b.get(root + "/templates").status_code == 404
    old_bytes = {}
    for kind, eid in entries.items():
        path = f"{root}/{eid}"
        for _ in range(150):
            result = x.a.get(path).json()
            if result["state"] not in {"WAITING", "RUNNING"}:
                break
            time.sleep(.2)
        assert result["state"] == "READY", result
        file_path = path + "/file"
        assert x.b.get(file_path).status_code == 404
        assert x.a.get(file_path.replace(x.pid, x.projects[1][0])).status_code == 404
        response = x.a.get(file_path)
        assert response.status_code == 200
        assert hashlib.sha256(response.content).hexdigest() == result["sha256"]
        assert response.headers["cache-control"] == "no-store"
        old_bytes[kind] = response.content
        with ZipFile(BytesIO(response.content)) as archive:
            assert archive.testzip() is None
            assert not any("vbaProject" in name or "externalLink" in name for name in archive.namelist())
        if kind == "xlsx":
            book = load_workbook(BytesIO(response.content))
            assert "Денежные потоки" in book.sheetnames and "Источники" in book.sheetnames
            assert any(cell.value == "PARTIAL" for row in book["Проект"].rows for cell in row)
        elif kind == "docx":
            report = Document(BytesIO(response.content))
            assert "Рекомендации" in {p.text for p in report.paragraphs}
            assert "PAGE" in report.sections[0].footer.paragraphs[0]._p.xml
        else:
            deck = Presentation(BytesIO(response.content))
            assert len(deck.slides) >= 8
            assert any(shape.has_table for slide in deck.slides for shape in slide.shapes)
    project_state = x.a.get(f"projects/{x.pid}").json()
    rename = x.a.patch(f"projects/{x.pid}", json={"name": "new research project", "revision": project_state["revision"]},
                       headers={"x-csrf-token": x.a.cookies["kontur_csrf"]})
    assert rename.status_code == 200
    for kind, eid in entries.items():
        assert x.a.get(f"{root}/{eid}/file").content == old_bytes[kind]
    from kontur.export_jobs import path as export_path
    target = export_path(x.s.storage_root, entries["docx"])
    target.write_bytes(b"synthetic corrupt file")
    assert x.a.get(f"{root}/{entries['docx']}/file").status_code == 503


def test_workflow_authorized_finance(lab):
    x = lab
    base = f"projects/{x.pid}/workflows"
    definition = {
        "steps": [{"name": "finance", "executor": {"kind": "calculate", "case": "baseline"}}]
    }
    assert post(x.a, base + "/definitions/authorized", definition).status_code == 201
    created = post(x.a, base, dict(name="authorized", version=1, input_version=x.vid))
    assert created.status_code == 201, created.text
    run = base + "/" + created.json()["id"]
    assert post(x.a, run + "/start", {}).status_code == 200
    for _ in range(120):
        state = x.a.get(run).json()["state"]
        if state in ("SUCCEEDED", "FAILED", "BLOCKED"):
            break
        time.sleep(0.15)
    assert state == "SUCCEEDED", x.a.get(run + "/steps").json()
    result = x.a.get(run + "/results").json()[0]["result"]
    original = x.a.get(x.path + "/" + x.jobs["baseline"] + "/result").json()
    assert result["metrics"] == original["metrics"]
    assert not result["production_approved"]


@contextmanager
def investment_worker(boundary, marker, run):
    proc = subprocess.Popen([
        sys.executable, str(Path(__file__).with_name("review_worker_interrupt.py")),
        boundary, str(marker), "analysis", run,
    ])
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=20)


def wait_investment_boundary(proc, marker, boundary):
    for _ in range(160):
        if marker.exists():
            assert marker.read_text() == boundary
            return
        assert proc.poll() is None
        time.sleep(0.1)
    pytest.fail(f"worker did not reach {boundary} persistence boundary")


@pytest.fixture(scope="module")
def investment_lab(lab, tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("f13_worker")
    from decimal import Decimal
    from kontur.investment_analysis import Opinion, PROMPTS, system_prompt
    from kontur.investment_workflows import template

    x = lab
    catalog = uid()
    assignments = {}
    with x.engine.begin() as conn:
        def save(kind, name, revision, body):
            conn.execute(
                text("""INSERT INTO ai_configuration(kind,name,version,body)
                VALUES(:kind,:name,:revision,CAST(:body AS jsonb))"""),
                dict(kind=kind, name=name, revision=revision, body=json.dumps(body)),
            )

        save("catalog", catalog, 1, [dict(
            id="mock/investment", endpoints=["/api/v1/chat/completions"], providers=[dict(
                name="mock", context_length=1000,
                pricing=dict(currency="RUB", prompt_per_million="10", completion_per_million="20"),
                supported_parameters=[], capabilities={"json_schema_strict": {"status": "supported"}},
            )],
        )])
        for role in PROMPTS:
            prompt = uuid.uuid4().hex
            revision = conn.execute(text("""SELECT coalesce(max(version),0)+1 FROM ai_configuration
                WHERE kind='role' AND name=:role"""), {"role": role}).scalar_one()
            save("role", role, revision, dict(model="mock/investment", provider="mock", catalog_version=catalog))
            save("prompt", prompt, 1, dict(id=prompt, role=role, version="1", purpose="F-13 fixture",
                                        system=system_prompt(role), inputs={}, response=Opinion.model_json_schema()))
            assignments[role] = dict(prompt=prompt, prompt_revision=1, policy_revision=revision)
    workflow = f"projects/{x.pid}/workflows"
    definition = template(
        x.jobs["baseline"], [x.jobs["start_october"], x.jobs["horizon_6"]],
        assignments, budget=Decimal("1"),
    )
    defined = post(x.a, workflow + "/definitions/investment", definition.model_dump(mode="json"))
    assert defined.status_code == 201, defined.text
    request = dict(name="investment", version=1, input_version=x.vid)
    key = uid()
    launched = post(x.a, workflow, request, key)
    assert launched.status_code == 201, launched.text
    assert post(x.a, workflow, request, key).json() == launched.json()
    run = launched.json()["id"]
    path = f"{workflow}/{run}"
    from rq import Queue
    from rq.serializers import JSONSerializer
    from kontur.workflow_jobs import QUEUE, execute as workflow_execute

    x.worker.terminate()
    x.worker.wait(timeout=20)
    before, after = tmp_path / "before", tmp_path / "after"
    with investment_worker("before", before, run) as worker:
        assert post(x.a, path + "/start", {}).status_code == 200
        wait_investment_boundary(worker, before, "before")
    with x.engine.begin() as conn:
        rolled_back = conn.execute(text("""SELECT state,result,delivery FROM workflow_steps
            WHERE workflow_id=:run AND name='analysis'"""), {"run": run}).one()
        assert rolled_back.state == "RUNNING" and rolled_back.result is None
        assert conn.execute(text("SELECT count(*) FROM ai_calls WHERE workflow=:run"), {"run": run}).scalar_one() == 5
        conn.execute(text("""UPDATE workflow_steps SET due=clock_timestamp()
            WHERE workflow_id=:run AND name='analysis' AND state='RUNNING'"""), {"run": run})
    with investment_worker("after", after, run) as worker:
        wait_investment_boundary(worker, after, "after")
    with x.engine.connect() as conn:
        committed = conn.execute(text("""SELECT state,result,delivery FROM workflow_steps
            WHERE workflow_id=:run AND name='analysis'"""), {"run": run}).one()
        assert committed.state == "SUCCEEDED" and committed.result
        assert committed.delivery > rolled_back.delivery
    status = x.a.get(path).json()["state"]
    sentinel = tmp_path / "redelivery"
    # The post-execute marker is written only after the stale delivery returns.
    redis = Redis.from_url(x.s.redis_url.get_secret_value())
    try:
        Queue(QUEUE, connection=redis, serializer=JSONSerializer).enqueue(
            workflow_execute, run, "analysis", committed.delivery
        )
        with investment_worker("after", sentinel, run) as worker:
            wait_investment_boundary(worker, sentinel, "after")
    finally:
        redis.close()
    with x.engine.connect() as conn:
        assert conn.execute(text("""SELECT result FROM workflow_steps
            WHERE workflow_id=:run AND name='analysis'"""), {"run": run}).scalar_one() == committed.result
        assert conn.execute(text("""SELECT count(*) FROM workflow_events
            WHERE workflow_id=:run AND step='analysis' AND event='SUCCEEDED'"""), {"run": run}).scalar_one() == 1
    assert status == "SUCCEEDED", x.a.get(path + "/steps").json()
    response = x.a.get(path + "/investment")
    assert response.status_code == 200, response.text
    result = response.json()[0]
    assert set(result["role_results"]) == PROMPTS.keys()
    assert result["overall_status"] == "PARTIAL" and not result["production_approved"]
    original = x.a.get(x.path + "/" + x.jobs["baseline"] + "/result").json()
    assert result["project_summary"]["input_snapshot_hash"] == original["digest"]
    assert {k: v["value"] for k, v in result["financial_metrics"].items()} == {
        "M-" + k: v["value"] for k, v in original["metrics"].items()
    }
    observations = result["interpretations"]["A-18"]["observations"]
    assert {item["metric_id"] for item in observations} == {"M-" + key for key in original["metrics"]}
    for item in observations:
        metric = original["metrics"][item["metric_id"].removeprefix("M-")]
        assert item["value"] == metric["value"] and item["error"] == metric["error"]
        assert item["calculation_id"] == original["job"]["id"]
        assert item["input_snapshot_hash"] == original["digest"]
        assert item["source"] == "FINANCIAL_ENGINE" and item["interpretation"]
        assert item["unit"] and item["period"]
    assert {risk["category"] for risk in result["risks"]} == {
        "MARKET", "OPERATIONS", "FINANCIAL", "PERSONNEL", "TECHNOLOGY", "REGULATORY",
        "METHODOLOGY", "INPUT_DATA",
    }
    assert {item["kind"] for item in result["recommendations"]} == {
        "HYPOTHESIS", "REQUIRES_RESEARCH", "USER_DECISION",
    }
    assert len(result["sensitivity"]) == 2
    assert {item["unit"] for item in result["sensitivity"]} == {"UNKNOWN", "месяц"}
    assert all(item["range_basis"] for item in result["sensitivity"])
    assert "M-CAPEX" in result["project_summary"]["observations"]
    assert "M-REVENUE" in result["project_summary"]["observations"]
    assert result["recommendations"][0]["effect"] is None
    assert x.a.get(workflow + "/investment-history", params={"limit": 1}).json()["workflow_ids"] == [run]
    assert x.b.get(path + "/investment").status_code == 404
    assert x.a.get(x.path + "/" + x.jobs["baseline"] + "/result").json() == original
    with x.engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM ai_calls WHERE workflow=:run"), {"run": run}).scalar_one() == 5

    blocked = template(x.jobs["baseline"], [], assignments, budget=Decimal("0"))
    assert post(
        x.a, workflow + "/definitions/investment_budget", blocked.model_dump(mode="json")
    ).status_code == 201
    from types import SimpleNamespace
    from kontur.workflow_definition import AnalysisTemplate
    from kontur.workflow_executors import with_analysis

    env = SimpleNamespace(engine=x.engine, settings=x.s, token=uuid.uuid4(), row={
        "project_id": uuid.UUID(x.pid), "owner_id": uuid.UUID(x.s.research_owner),
        "input_version": uuid.UUID(x.vid), "scenario_id": None,
    })
    cfg = SimpleNamespace(analysis=AnalysisTemplate(name="investment_budget", version=1))
    outcome = with_analysis(env, cfg, uuid.UUID(x.jobs["baseline"]))
    assert outcome["analysis"]["mode"] == "SYNTHETIC_TEST"
    denied_id = outcome["analysis"]["id"]
    assert with_analysis(env, cfg, uuid.UUID(x.jobs["baseline"]))["analysis"]["id"] == denied_id
    denied = f"{workflow}/{denied_id}"
    with investment_worker("normal", tmp_path / "normal", denied_id):
        for _ in range(120):
            if x.a.get(denied).json()["state"] == "SUCCEEDED":
                break
            time.sleep(0.15)
    payload = x.a.get(denied + "/investment")
    assert payload.status_code == 200, x.a.get(denied + "/steps").json()
    assert payload.json()[0]["overall_status"] == "PARTIAL"
    assert {item["error"] for item in payload.json()[0]["interpretations"].values()} == {
        "WORKFLOW_BUDGET"
    }
    with x.engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM ai_calls WHERE workflow=:run"), {"run": denied_id}).scalar_one() == 0


    # A fixture for the already completed F-12 boundary, scoped to this test project.
    review_graph = {"steps": [{"name": "review", "executor": {"kind": "mock", "value": "review fixture"}}]}
    assert post(x.a, workflow + "/definitions/f13_review_fixture", review_graph).status_code == 201
    fixture_run = post(x.a, workflow, dict(name="f13_review_fixture", version=1, input_version=x.vid))
    assert fixture_run.status_code == 201
    review_id = fixture_run.json()["id"]
    with x.engine.begin() as conn:
        conn.execute(text("""UPDATE workflow_steps SET state='SUCCEEDED', result=CAST(:data AS jsonb)
            WHERE workflow_id=:run AND name='review' AND state='CREATED'"""), {
            "run": review_id, "data": json.dumps({"kind": "review_arbitration",
                "status": "APPROVED_FOR_USER_REVIEW", "approved_input": False}),
        })
        conn.execute(text("UPDATE workflows SET state='SUCCEEDED' WHERE id=:run AND state='CREATED'"),
                     {"run": review_id})
    reviewed = template(x.jobs["baseline"], [], assignments, budget=Decimal("1"), review_run=review_id)
    assert post(x.a, workflow + "/definitions/investment_reviewed", reviewed.model_dump(mode="json")).status_code == 201
    reviewed_run = post(x.a, workflow, dict(name="investment_reviewed", version=1, input_version=x.vid))
    assert reviewed_run.status_code == 201
    reviewed_id = reviewed_run.json()["id"]
    reviewed_path = f"{workflow}/{reviewed_id}"
    with investment_worker("normal", tmp_path / "reviewed", reviewed_id):
        assert post(x.a, reviewed_path + "/start", {}).status_code == 200
        for _ in range(120):
            if x.a.get(reviewed_path).json()["state"] == "SUCCEEDED":
                break
            time.sleep(0.15)
    reviewed_response = x.a.get(reviewed_path + "/investment")
    assert reviewed_response.status_code == 200, x.a.get(reviewed_path + "/steps").json()
    reviewed_result = reviewed_response.json()[0]
    assert reviewed_result["evidence"]["review_run"] == review_id
    assert not reviewed_result["production_approved"]
    assert x.a.get(reviewed_path + "/approvals").json() == []
    partial = x.a.get(x.path + "/" + x.jobs["horizon_6"] + "/result").json()
    return result, reviewed_result, original, partial


def test_investment_workflow(investment_lab):
    result, reviewed, _, _ = investment_lab
    assert result["overall_status"] == "PARTIAL"
    assert reviewed["overall_status"] in {"RESEARCH_ONLY", "INSUFFICIENT_DATA"}


@pytest.mark.parametrize("metric", ["NPV", "XIRR", "PP", "ROI", "PI", "FCF"])
def test_investment_metric_provenance(investment_lab, metric):
    result, _, original, partial = investment_lab
    key = f"M-{metric}"
    observation = next(row for row in result["interpretations"]["A-18"]["observations"]
                       if row["metric_id"] == key)
    assert observation["value"] == original["metrics"][metric]["value"]
    assert observation["error"] == original["metrics"][metric]["error"]
    assert observation["engine_version"] == original["engine"]
    assert observation["contract_version"] == original["contract"]
    assert observation["calculation_id"] == original["job"]["id"]
    assert observation["input_snapshot_hash"] == original["digest"]
    assert observation["calculation_state"] == original["job"]["state"]
    assert observation["source"] == "FINANCIAL_ENGINE" and observation["interpretation"]

    partial_observation = next(
        item for item in result["interpretations"]["A-18"]["scenario_observations"]
        if item["calculation_id"] == partial["job"]["id"] and item["metric_id"] == key
    )
    assert partial_observation["calculation_state"] == "PARTIAL"
    assert partial_observation["value"] == partial["metrics"][metric]["value"] is None
    assert partial_observation["error"] == partial["metrics"][metric]["error"]
    assert partial_observation["input_snapshot_hash"] == partial["digest"]


@pytest.mark.parametrize("category", [
    "MARKET", "OPERATIONS", "FINANCIAL", "PERSONNEL", "TECHNOLOGY", "REGULATORY",
    "METHODOLOGY", "INPUT_DATA",
])
def test_investment_risk_category(investment_lab, category):
    from kontur.investment_analysis import Risk

    result, _, _, _ = investment_lab
    risk = next(
        row for row in result["risks"] if row["category"] == category
        and (category == "METHODOLOGY" or row["basis"] == "INSUFFICIENT_EVIDENCE")
    )
    validated = Risk.model_validate(risk)
    assert validated.description and validated.mitigation and validated.basis
    if category != "METHODOLOGY":
        assert validated.basis == "INSUFFICIENT_EVIDENCE" and validated.sources == []
        assert validated.review == "REQUIRES_REVIEW"
    assert "probability" not in risk and "loss" not in risk
    if category == "INPUT_DATA":
        observed = next(row for row in result["risks"] if row["basis"] == "ENGINE_ERRORS")
        assert observed["sources"] == [investment_lab[3]["job"]["id"]]


@pytest.mark.parametrize("kind", ["CALCULATED", "HYPOTHESIS", "REQUIRES_RESEARCH", "USER_DECISION"])
def test_investment_recommendation_types(investment_lab, kind):
    from kontur.investment_analysis import Recommendation

    unresolved, reviewed, _, _ = investment_lab
    result = reviewed if kind == "CALCULATED" else unresolved
    matches = [item for item in result["recommendations"] if item["kind"] == kind]
    assert len(matches) == 1
    item = Recommendation.model_validate(matches[0])
    assert item.rationale and item.references and item.risks
    assert item.effect is None and not result["production_approved"]
    if kind == "CALCULATED":
        assert result["evidence"]["independent_review"]["status"] == "APPROVED_FOR_USER_REVIEW"
        assert set(item.references) <= result["financial_metrics"].keys()
    elif kind == "USER_DECISION":
        assert result["evidence"]["independent_review"] is None


def test_restart_and_stale_delivery(lab):
    x = lab
    x.worker.terminate()
    x.worker.wait(timeout=20)
    # Reserve the job as an interrupted first attempt, expire its lease and restart RQ.
    with x.engine.begin() as conn:
        jid = start(
            conn,
            x.s,
            uuid.UUID(x.s.research_owner),
            uuid.UUID(x.pid),
            uuid.UUID(x.vid),
            None,
            uuid.uuid4(),
            "baseline",
        )
        conn.execute(
            text("UPDATE calculation_jobs SET state='RUNNING',attempt=1,due=now() WHERE id=:id"),
            dict(id=jid),
        )
    worker = subprocess.Popen(
        [sys.executable, "-m", "kontur.worker"],
        env={k: v for k, v in os.environ.items() if k != "F064_HASHES"},
    )
    try:
        for _ in range(100):
            row = x.a.get(x.path + "/" + str(jid)).json()
            if row["state"] == "SUCCEEDED":
                break
            time.sleep(0.2)
        assert row["state"] == "SUCCEEDED" and row["attempt"] == 2
        execute(str(jid), 1)
        result = x.a.get(x.path + "/" + str(jid) + "/result").json()
        original = x.a.get(x.path + "/" + x.jobs["baseline"] + "/result").json()
        assert result["digest"] == original["digest"] and result["metrics"] == original["metrics"]
    finally:
        worker.terminate()
        worker.wait(timeout=20)


def test_failed_bundle_and_log_boundary(lab, tmp_path, caplog):
    from kontur.finance_adapter import bundle

    bad = tmp_path / "bad.json"
    bad.write_text('{"private":"not-a-valid-fixture"}')
    with pytest.raises(ValueError, match="unapproved fixture"):
        bundle(bad)
    assert "not-a-valid-fixture" not in caplog.text
    r = post(lab.a, lab.path + "/research", dict(lab.data, invalid="sensitive-marker"))
    assert r.headers["content-type"].startswith("application/problem+json")
    assert "sensitive-marker" not in r.text + caplog.text
