"""Execute the seven financial templates with real SQL and RQ."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from rq import SimpleWorker
from rq.serializers import JSONSerializer
from sqlalchemy import text

from kontur.ai_gateway import Call, Gateway, Route
from kontur import workflow_executors
from rq import Queue
from kontur.auth import hash_password
from kontur.config import load_settings
from kontur.financial_agents import ROLES, response_schema, system_prompt
from kontur.financial_workflows import template
from kontur.main import create_app
from kontur import independent_review
from kontur.review_workflows import template as review_template
from kontur.workflow_executors import ReviewSyntheticProvider
from kontur.workflow_jobs import QUEUE, dispatch
from kontur.document_jobs import QUEUE as DOCS, dispatch as dispatch_docs


@pytest.mark.integration
@pytest.mark.parametrize(
    ("kind", "insufficient"),
    [
        ("description", False),
        ("documents", False),
        ("parameters", False),
        ("research", False),
        ("collect", False),
        ("conflicts", False),
        ("approval", False),
        ("documents", True),
        ("parameters", True),
        ("research", True),
        ("review", False),
        ("review_revision", False),
        ("review_invalid", False),
        ("review_cycles_limit10", False),
        ("review_cycles_limit12", False),
        ("review_interrupt_before", False),
        ("review_interrupt_after", False),
    ],
)
def test_financial_templates(kind, insufficient, monkeypatch, tmp_path):
    review_case = kind.startswith("review")
    interruption = kind.removeprefix("review_interrupt_") if kind.startswith("review_interrupt_") else None
    base = os.getenv("F11_TEST_BASE")
    if not base:
        pytest.skip("isolated financial agent databases required")
    database = kind + ("_empty" if insufficient else "") + os.getenv("F11_TEST_SUFFIX", "")
    for key, value in dict(
        KONTUR_DATABASE_URL=base + "/kontur_test_f11_" + database,
        KONTUR_ENVIRONMENT="test",
        KONTUR_REDIS_URL="redis://redis:6379/9",
        KONTUR_STORAGE_ROOT=str(tmp_path),
        KONTUR_DOCUMENT_PROCESSING="true",
        KONTUR_WEB_RESEARCH_ENABLED="false",
        KONTUR_RESEARCH_ENABLED="false",
        KONTUR_WORKFLOW_ENABLED="true",
        KONTUR_FINANCIAL_AGENT_FIXTURE="true",
        KONTUR_REVIEW_SYNTHETIC_TWO_CYCLES=str(kind == "review_cycles_limit12").lower(),
    ).items():
        monkeypatch.setenv(key, value)
    quote = "Срок не указан." if insufficient else "Тестовый горизонт — 12 месяцев."
    if review_case:
        original_document = workflow_executors.document

        def confirmed_document(env, cfg):
            result = original_document(env, cfg)
            for fragment in result["fragments"]:
                fragment["confirmed_applicability"] = dict(
                    region="RU", published_on="2025-12-01", starts_on="2026-01-01",
                    ends_on="2026-12-31", unit="месяц", currency=None,
                    version=result["version"], basis="synthetic-document-manifest",
                )
            return result

        monkeypatch.setitem(workflow_executors.EXECUTORS, "document", confirmed_document)
    app = create_app(load_settings())
    with TestClient(app, client=(f"f11-{uuid4().hex}", 50000)) as client:
        authenticated = app.state.engine
        credentials = dict(email=f"{uuid4().hex}@example.test", password=uuid4().hex)
        owner = uuid4()
        catalog = uuid4().hex
        assignments = {}

        def add(conn, kind, name, version, body):
            conn.execute(
                text("""INSERT INTO ai_configuration(kind,name,version,body)
                VALUES(:kind,:name,:v,CAST(:body AS jsonb))"""),
                dict(kind=kind, name=name, v=version, body=json.dumps(body)),
            )

        with authenticated.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users(id,email,password_hash,role) VALUES(:id,:email,:hash,'USER')"
                ),
                dict(
                    id=owner,
                    email=credentials["email"],
                    hash=hash_password(credentials["password"]),
                ),
            )
            provider = dict(
                name="mock",
                context_length=1000,
                pricing=dict(currency="RUB", prompt_per_million="10", completion_per_million="20"),
                supported_parameters=[],
                capabilities={"json_schema_strict": {"status": "supported"}},
            )
            add(
                conn,
                "catalog",
                catalog,
                1,
                [
                    dict(
                        id="mock/financial",
                        endpoints=["/api/v1/chat/completions"],
                        providers=[provider],
                    )
                ],
            )
            roles = (*ROLES, *independent_review.PROMPTS) if review_case else ROLES
            for role in roles:
                prompt = uuid4().hex
                revision = conn.execute(
                    text("""SELECT coalesce(max(version),0)+1 FROM ai_configuration
                    WHERE kind='role' AND name=:role"""),
                    dict(role=role),
                ).scalar_one()
                add(
                    conn,
                    "role",
                    role,
                    revision,
                    dict(model="mock/financial", provider="mock", catalog_version=catalog),
                )
                add(
                    conn,
                    "prompt",
                    prompt,
                    1,
                    dict(
                        id=prompt,
                        version="1",
                        role=role,
                        purpose="fixture",
                        system=(independent_review.system_prompt(role) if role not in ROLES
                                else system_prompt(role)),
                        inputs={},
                        response=(independent_review.response_schema() if role not in ROLES
                                  else response_schema()),
                    ),
                )
                assignments[role] = dict(prompt=prompt, policy_revision=revision, prompt_revision=1)
        headers = {"Origin": "http://127.0.0.1:13000"}
        assert (
            client.post("/api/v1/auth/login", json=credentials, headers=headers).status_code == 200
        )
        headers["X-CSRF-Token"] = client.cookies["kontur_csrf"]
        client.headers.update(headers)

        def post(path, body):
            return client.post(path, json=body, headers={"Idempotency-Key": str(uuid4())})

        pid = post("/api/v1/projects", {"name": "F11 fixture"}).json()["id"]
        root = f"/api/v1/projects/{pid}"
        version = post(root + "/versions", {"revision": 1}).json()["id"]
        upload = client.post(
            root + "/documents",
            files={
                "files": (
                    "fixture.txt",
                    (
                        quote
                        + ("\nТестовый горизонт — 13 месяцев." if kind == "conflicts" else "")
                    ).encode(),
                    "text/plain",
                )
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert upload.status_code == 202, upload.text
        doc = upload.json()[0]["id"]

        def worker(*queues):
            SimpleWorker(list(queues), connection=app.state.redis, serializer=JSONSerializer).work(
                burst=True, max_jobs=1 if interruption and QUEUE in queues else None
            )

        for _ in range(10):
            dispatch_docs(authenticated, app.state.redis)
            worker(DOCS)
            if client.get(root + "/documents/" + doc + "/status").json()["state"] == "PROCESSED":
                break
            time.sleep(0.1)
        else:
            pytest.fail("document processing did not finish")
        source = dict(name="source", executor=dict(kind="document", document=doc, version=1))
        expected_source = doc
        if kind == "research":
            research = uuid4()
            expected_source = "https://fixture.example/approved"
            with authenticated.begin() as conn:
                conn.execute(
                    text("""INSERT INTO web_research_jobs(id,project_id,request_key,spec,state)
                    VALUES(:id,:project,:key,'{}','COMPLETE')"""),
                    dict(id=research, project=pid, key=uuid4()),
                )
                conn.execute(
                    text("""INSERT INTO web_research_sources(id,job_id,url,digest,data)
                    VALUES(:id,:job,:url,:hash,CAST(:body AS jsonb))"""),
                    dict(
                        id=uuid4(),
                        job=research,
                        url=expected_source,
                        hash="a" * 64,
                        body=json.dumps(
                            dict(
                                extractor_version="1",
                                evidence=[
                                    dict(
                                        quote=quote,
                                        locator={"line": 1},
                                        status="UNVERIFIED",
                                    )
                                ],
                            )
                        ),
                    ),
                )
            source = dict(name="source", executor=dict(kind="research", job=str(research)))
        if kind == "review_invalid":
            original_complete = ReviewSyntheticProvider.complete

            def invalid_response(provider, call, route):
                output = original_complete(provider, call, route)
                if call.role == "A-14":
                    output["choices"][0]["message"]["content"] = "{"
                return output

            monkeypatch.setattr(ReviewSyntheticProvider, "complete", invalid_response)
        if kind.startswith("review_cycles"):
            original_complete = ReviewSyntheticProvider.complete

            def request_revision(provider, call, route):
                output = original_complete(provider, call, route)
                proposals = json.loads(call.message).get("proposals", [])
                if call.role == "A-14" and any(p["value"] == "12" for p in proposals):
                    output["choices"][0]["message"]["content"] = json.dumps(dict(
                        verdict="CLARIFY", field="value", reason="Уточните длительность.",
                    ))
                return output

            monkeypatch.setattr(ReviewSyntheticProvider, "complete", request_revision)
        definition = (
            review_template(
                [source],
                dict(name="author", executor={
                    **assignments["A-06"], "kind": "financial_agent", "role": "A-06",
                }),
                assignments, budget=Decimal("0.011" if kind == "review_revision" else "1"),
            )
            if review_case
            else template(kind, [source], assignments, budget=Decimal("1"))
        )
        flow = root + "/workflows"
        assert (
            post(flow + "/definitions/" + kind, definition.model_dump(mode="json")).status_code
            == 201
        )
        created = post(flow, dict(name=kind, version=1, input_version=version))
        assert created.status_code == 201, created.text
        run = flow + "/" + created.json()["id"]
        assert post(run + "/start", {}).status_code == 200
        # The app dispatcher can hold the workflow lock while manual dispatch skips it.
        # Wait for a committed delivery before simulating an interrupted worker.
        deadline = time.monotonic() + 5
        lease = None
        while lease is None and time.monotonic() < deadline:
            dispatch(authenticated, app.state.redis)
            with authenticated.begin() as conn:
                lease = conn.execute(
                    text("""UPDATE workflow_steps SET state='RUNNING',attempt=1,due=clock_timestamp()
                    WHERE workflow_id=:id AND name='source' AND state='QUEUED' AND delivery > 0
                    RETURNING delivery"""),
                    {"id": created.json()["id"]},
                ).scalar_one_or_none()
            if lease is None:
                time.sleep(0.02)
        assert lease is not None and lease > 0
        interrupted = False
        for _ in range(20):
            dispatch(authenticated, app.state.redis)
            target = "A-13" if interruption == "before" else "A-17"
            with authenticated.connect() as conn:
                queued = conn.execute(
                    text("""SELECT delivery FROM workflow_steps WHERE workflow_id=:id
                    AND name=:step AND state='QUEUED' AND delivery > 0"""),
                    dict(id=created.json()["id"], step=target),
                ).scalar_one_or_none() if interruption and not interrupted else None
            if queued is not None:
                marker = tmp_path / "interrupted"
                command = [sys.executable, str(Path(__file__).with_name("review_worker_interrupt.py"))]
                subprocess.run([*command, interruption, str(marker)], check=True, timeout=30)
                assert marker.read_text() == interruption
                with authenticated.begin() as conn:
                    row = conn.execute(text("""SELECT state,result,token FROM workflow_steps
                    WHERE workflow_id=:id AND name=:step"""),
                    dict(id=created.json()["id"], step=target)).one()
                    snapshot_before = conn.execute(text("""SELECT result FROM workflow_steps
                        WHERE workflow_id=:id AND name='snapshot'"""),
                        {"id": created.json()["id"]}).scalar_one()
                    if interruption == "before":
                        assert row.state == "RUNNING" and row.result is None
                        conn.execute(text("""UPDATE workflow_steps SET due=clock_timestamp()
                            WHERE workflow_id=:id AND name=:step"""),
                            dict(id=created.json()["id"], step=target))
                    else:
                        assert row.state == "SUCCEEDED" and row.result
                        from kontur.workflow_jobs import execute

                        Queue(QUEUE, connection=app.state.redis, serializer=JSONSerializer).enqueue(
                            execute, created.json()["id"], target, queued
                        )
                    assert conn.execute(text("SELECT count(*) FROM review_call_results WHERE call_id=:id"),
                                        {"id": str(row.token)}).scalar_one() == 1
                dispatch(authenticated, app.state.redis)
                subprocess.run([*command, "restart", str(marker)], check=True, timeout=30)
                interrupted = True
            else:
                worker(QUEUE)
            state = client.get(run).json()["state"]
            if state in ("SUCCEEDED", "PARTIAL", "FAILED", "BLOCKED", "WAITING_FOR_APPROVAL"):
                break
            time.sleep(0.1)
        if interruption:
            assert interrupted and state == "WAITING_FOR_APPROVAL"
            results = client.get(run + "/review").json()
            assert results["snapshots"] == [snapshot_before]
            assert len(results["conclusions"]) == 4 and len(results["arbitrations"]) == 1
            assert results["arbitrations"][0]["status"] == "APPROVED_FOR_USER_REVIEW"
            audit = client.get(run + "/audit", params={"limit": 50}).json()
            assert sum(item["step"] == target and item["event"] == "SUCCEEDED" for item in audit) == 1
            with authenticated.connect() as conn:
                assert conn.execute(text("SELECT count(*) FROM ai_calls")).scalar_one() == 6
            return
        if kind.startswith("review_cycles"):
            assert state == "SUCCEEDED", client.get(run + "/steps").json()
            original = client.get(run + "/review").json()
            assert len(original["conclusions"]) == 4
            assert original["arbitrations"][0]["status"] == "REQUIRES_CLARIFICATION"
            assert original["arbitrations"][0]["feedback"][0]["problem"] == "CLARIFY"
            assert not original["decisions"]
            revised = client.post(
                root + "/documents",
                files={"files": ("revision.txt", "Тестовый горизонт — 13 месяцев.".encode(), "text/plain")},
                headers={"Idempotency-Key": str(uuid4())},
            )
            assert revised.status_code == 202
            revised_id = revised.json()[0]["id"]
            for _ in range(10):
                dispatch_docs(authenticated, app.state.redis)
                worker(DOCS)
                if client.get(root + "/documents/" + revised_id + "/status").json()["state"] == "PROCESSED":
                    break
                time.sleep(0.1)
            corrected = review_template(
                [dict(name="source", executor={**source["executor"], "document": revised_id})],
                next(step.model_dump(mode="json") for step in definition.steps if step.name == "author"),
                assignments, previous_run=created.json()["id"], budget=Decimal("1"),
            )
            assert post(flow + "/definitions/corrected", corrected.model_dump(mode="json")).status_code == 201
            next_run = post(flow, dict(name="corrected", version=1, input_version=version))
            assert next_run.status_code == 201
            next_path = flow + "/" + next_run.json()["id"]
            assert post(next_path + "/start", {}).status_code == 200
            for _ in range(20):
                dispatch(authenticated, app.state.redis)
                worker(QUEUE)
                final_state = client.get(next_path).json()["state"]
                if final_state in {"WAITING_FOR_APPROVAL", "PARTIAL"}:
                    break
                time.sleep(0.1)
            expanded = kind.endswith("12")
            final = client.get(next_path + "/review").json()
            assert final["snapshots"][0]["version"] == 2
            assert final["snapshots"][0]["author"]["proposals"][0]["value"] == "13"
            returned = next(
                row["result"] for row in client.get(next_path + "/results").json()
                if row["name"] == "feedback"
            )
            assert returned["issues"][0]["problem"] == "CLARIFY"
            assert final_state == ("WAITING_FOR_APPROVAL" if expanded else "PARTIAL")
            if expanded:
                assert len(final["conclusions"]) == 4
                assert all(item["technical_error"] is None for item in final["conclusions"])
                assert post(next_path + "/decisions/decision", {"decision": "approved"}).status_code == 200
                assert client.get(next_path + "/review").json()["decisions"][0]["approved_input"] is False
            else:
                assert final["arbitrations"][0]["status"] == "TECHNICAL_ERROR"
                assert not final["decisions"]
            assert client.get(run + "/review").json() == original
            route = Route("mock/limit-probe", "mock", 100, Decimal(1), Decimal(1), None, False, "0"*64)
            with pytest.raises(ValueError, match="budget exhausted"):
                Gateway(authenticated, ReviewSyntheticProvider(), synthetic_two_cycles=expanded).invoke(
                    Call(key="budget-probe", model=route.model, system="", message=""), route
                )
            with authenticated.connect() as conn:
                assert conn.execute(text("SELECT count(*) FROM ai_calls")).scalar_one() == (12 if expanded else 10)
            return
        if kind in {"review_revision", "review_invalid"}:
            assert state == "PARTIAL", client.get(run + "/steps").json()
            review = client.get(run + "/review").json()
            assert review["arbitrations"][0]["status"] == "TECHNICAL_ERROR"
            assert client.get(run + "/approvals").json() == []
            if kind == "review_invalid":
                invalid = next(item for item in review["conclusions"] if item["role"] == "A-14")
                assert invalid["technical_error"] == "AI_INVALID"
                return
            assert {item["technical_error"] for item in review["conclusions"]} == {"WORKFLOW_BUDGET"}
            revised = client.post(
                root + "/documents",
                files={"files": ("revision.txt", "Тестовый горизонт — 13 месяцев.".encode(), "text/plain")},
                headers={"Idempotency-Key": str(uuid4())},
            )
            assert revised.status_code == 202
            revised_id = revised.json()[0]["id"]
            for _ in range(10):
                dispatch_docs(authenticated, app.state.redis)
                worker(DOCS)
                if client.get(root + "/documents/" + revised_id + "/status").json()["state"] == "PROCESSED":
                    break
                time.sleep(0.1)
            corrected = review_template(
                [dict(name="source", executor={**source["executor"], "document": revised_id})],
                next(step.model_dump(mode="json") for step in definition.steps if step.name == "author"),
                assignments, previous_run=created.json()["id"], budget=Decimal("1"),
            )
            assert post(flow + "/definitions/corrected", corrected.model_dump(mode="json")).status_code == 201
            next_run = post(flow, dict(name="corrected", version=1, input_version=version))
            assert next_run.status_code == 201
            next_path = flow + "/" + next_run.json()["id"]
            assert post(next_path + "/start", {}).status_code == 200
            for _ in range(20):
                dispatch(authenticated, app.state.redis)
                worker(QUEUE)
                if client.get(next_path).json()["state"] == "WAITING_FOR_APPROVAL":
                    break
                time.sleep(0.1)
            newer = client.get(next_path + "/review").json()
            assert newer["arbitrations"][0]["status"] == "APPROVED_FOR_USER_REVIEW"
            assert newer["snapshots"][0]["version"] == 2
            assert newer["snapshots"][0]["author"]["proposals"][0]["value"] == "13"
            assert newer["snapshots"][0]["previous_run"] == created.json()["id"]
            feedback = next(
                row["result"] for row in client.get(next_path + "/results").json()
                if row["name"] == "feedback"
            )
            assert feedback["status"] == "TECHNICAL_ERROR"
            assert {issue["problem"] for issue in feedback["issues"]} == {"WORKFLOW_BUDGET"}
            assert feedback["previous_run"] == created.json()["id"]
            assert client.get(run + "/review").json() == review
            return
        if kind == "review":
            assert state == "WAITING_FOR_APPROVAL", client.get(run + "/steps").json()
            results = client.get(run + "/review").json()
            assert len(results["snapshots"]) == len(results["arbitrations"]) == 1
            assert len(results["conclusions"]) == 4
            snap = results["snapshots"][0]
            assert snap["author"]["proposals"][0]["approved_input"] is False
            arbitration = results["arbitrations"][0]
            assert arbitration["status"] == "APPROVED_FOR_USER_REVIEW"
            assert arbitration["real_model_independence_verified"] is False
            assert all(item["snapshot_id"] == snap["id"] for item in results["conclusions"])
            for role in ("USER", "ADMIN"):
                outsider = dict(email=f"{uuid4().hex}@example.test", password=uuid4().hex)
                with authenticated.begin() as conn:
                    conn.execute(
                        text("INSERT INTO users(id,email,password_hash,role) VALUES(:id,:e,:p,:r)"),
                        dict(id=uuid4(), e=outsider["email"], p=hash_password(outsider["password"]), r=role),
                    )
                with closing(TestClient(app, client=(f"f11-{uuid4().hex}", 50000))) as other:
                    login = other.post("/api/v1/auth/login", json=outsider, headers={"Origin": headers["Origin"]})
                    assert login.status_code == 200
                    assert other.get(run + "/review").status_code == 404
            with ThreadPoolExecutor(2) as pool:
                codes = list(pool.map(
                    lambda _: post(run + "/decisions/decision", {"decision": "clarification"}).status_code,
                    range(2),
                ))
            assert sorted(codes) == [200, 409]
            final = client.get(run + "/review").json()
            assert final["snapshots"] == results["snapshots"]
            assert final["conclusions"] == results["conclusions"]
            assert final["decisions"][0]["action"] == "clarification"
            assert final["decisions"][0]["approved_input"] is False
            with authenticated.connect() as conn:
                workflow = created.json()["id"]
                assert conn.execute(
                    text("""SELECT count(*) FROM review_call_results r JOIN ai_calls c ON r.call_id=c.id
                    WHERE c.workflow=:run"""), {"run": workflow}
                ).scalar_one() == 5
                assert conn.execute(
                    text("SELECT count(*) FROM calculation_jobs WHERE project_id=:p"),
                    {"p": pid},
                ).scalar_one() == 0
            return
        expected = "WAITING_FOR_APPROVAL" if kind == "approval" else "SUCCEEDED"
        rows = client.get(run + "/results").json()
        assert state == expected, rows
        assert next(row for row in rows if row["name"] == "source")["attempt"] == 2
        results = [row["result"] for row in rows if row["name"].startswith("A-")]
        assert len(results) == sum(
            step.executor.kind == "financial_agent" for step in definition.steps
        )
        for item in results:
            if insufficient:
                assert item["status"] == "INSUFFICIENT_DATA"
                assert not item["observations"] and not item["proposals"]
            else:
                assert item["status"] == (
                    "CONFLICTING_EVIDENCE"
                    if kind == "conflicts" and item["role"] == "A-06"
                    else "PROPOSED"
                )
                assert item["observations"][0]["sources"][0]["source"] == expected_source
            assert item["provider"] == "mock"
            assert (
                item["configuration"]["policy_revision"]
                == assignments[item["role"]]["policy_revision"]
            )
            assert item["configuration"]["prompt"] == assignments[item["role"]]["prompt"]
            assert item["configuration"]["prompt_revision"] == 1
            assert item["configuration"]["catalog"] == catalog
            assert all(not proposal["approved_input"] for proposal in item["proposals"])
        with authenticated.connect() as conn:
            assert conn.execute(
                text("SELECT model,route,status,count(*) FROM ai_calls WHERE workflow=:run "
                     "GROUP BY model,route,status"),
                {"run": created.json()["id"]},
            ).all() == [("mock/financial", "mock", "SUCCEEDED", len(results))]
        dispatch(authenticated, app.state.redis)
        worker(QUEUE)
        assert client.get(run + "/results").json() == rows
        constrained = {}
        with authenticated.begin() as conn:
            for role, assignment in assignments.items():
                revision = assignment["policy_revision"] + 1
                add(
                    conn,
                    "role",
                    role,
                    revision,
                    dict(
                        model="mock/financial",
                        provider="mock",
                        catalog_version=catalog,
                        context_chars=1,
                    ),
                )
                constrained[role] = {**assignment, "policy_revision": revision}
        limited = template(kind, [source], constrained, budget=Decimal("1"))
        assert post(
            flow + "/definitions/limited", limited.model_dump(mode="json")
        ).status_code == 201
        rejected = post(flow, dict(name="limited", version=1, input_version=version))
        assert rejected.status_code == 201, rejected.text
        limited_run = flow + "/" + rejected.json()["id"]
        assert post(limited_run + "/start", {}).status_code == 200
        for _ in range(20):
            dispatch(authenticated, app.state.redis)
            worker(QUEUE)
            limited_state = client.get(limited_run).json()["state"]
            if limited_state == "PARTIAL":
                break
            time.sleep(0.1)
        assert limited_state == "PARTIAL"
        limited_steps = client.get(limited_run + "/steps").json()
        assert {step["state"] for step in limited_steps if step["name"].startswith("A-")} == {
            "FAILED"
        }
        assert [row["name"] for row in client.get(limited_run + "/results").json()] == ["source"]
        with authenticated.connect() as conn:
            assert conn.execute(
                text("SELECT count(*) FROM ai_calls WHERE workflow=:run"),
                {"run": rejected.json()["id"]},
            ).scalar_one() == 0
        if kind == "approval":
            proposal = client.get(run + "/approvals").json()[0]["agent_results"][0]["proposals"][0]
            assert (
                proposal["review"] == "MAPPED_UNCONFIRMED" and proposal["parameter_id"] == "P-1-H4"
            )
            outsider = dict(email=f"{uuid4().hex}@example.test", password=uuid4().hex)
            with authenticated.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO users(id,email,password_hash,role) VALUES(:id,:email,:hash,'ADMIN')"
                    ),
                    dict(
                        id=uuid4(),
                        email=outsider["email"],
                        hash=hash_password(outsider["password"]),
                    ),
                )
            with closing(TestClient(app, client=(f"f11-{uuid4().hex}", 50000))) as other:
                assert (
                    other.post(
                        "/api/v1/auth/login", json=outsider, headers={"Origin": headers["Origin"]}
                    ).status_code
                    == 200
                )
                assert (
                    other.post(
                        run + "/decisions/decision",
                        json={"decision": "approved"},
                        headers={
                            "Origin": headers["Origin"],
                            "X-CSRF-Token": other.cookies["kontur_csrf"],
                        },
                    ).status_code
                    == 404
                )
            with ThreadPoolExecutor(2) as pool:
                codes = list(
                    pool.map(
                        lambda _: post(
                            run + "/decisions/decision", {"decision": "approved"}
                        ).status_code,
                        range(2),
                    )
                )
            assert sorted(codes) == [200, 409]
            for decision in (
                {"decision": "rejected"},
                {"decision": "corrected", "corrected": "13"},
            ):
                child = (
                    flow
                    + "/"
                    + post(flow, dict(name=kind, version=1, input_version=version)).json()["id"]
                )
                assert post(child + "/start", {}).status_code == 200
                for _ in range(20):
                    dispatch(authenticated, app.state.redis)
                    worker(QUEUE)
                    if client.get(child).json()["state"] == "WAITING_FOR_APPROVAL":
                        break
                    time.sleep(0.1)
                assert post(child + "/decisions/decision", decision).status_code == 200
                saved = next(
                    row["result"]
                    for row in client.get(child + "/results").json()
                    if row["name"] == "decision"
                )
                assert saved["action"] == decision["decision"] and saved[
                    "corrected"
                ] == decision.get("corrected")

            assert post(run + "/decisions/decision", {"decision": "rejected"}).status_code == 409
            assert client.get(run).json()["state"] == "SUCCEEDED"
            assert any(
                row["event"] == "HUMAN_DECISION" for row in client.get(run + "/audit").json()
            )
            with authenticated.connect() as conn:
                assert (
                    conn.execute(
                        text("SELECT count(*) FROM calculation_jobs WHERE project_id=:p"),
                        dict(p=pid),
                    ).scalar_one()
                    == 0
                )
