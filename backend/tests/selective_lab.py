"""Integration runner for a disposable F064 database with network disabled."""

import os
import subprocess
import sys
import time
from uuid import uuid4

from fastapi.testclient import TestClient
from test_f064 import create_app, hash_password, load_settings, post, text

API = "/api/v1/projects"
OK = dict(accepted=True, approve_provider=True)


def wait(client, path):
    for _ in range(500):
        time.sleep(0.25)
        state = client.get(path + "/view").raise_for_status().json()
        p = state["progress"]
        if p["state"] in ("SUCCEEDED", "FAILED", "PARTIAL", "BLOCKED"):
            print(
                p["state"],
                p["completed"],
                p["call_count"],
                [(i["name"], i["reason"]) for i in p["steps"] if i["state"] != "SUCCEEDED"],
                flush=True,
            )
            return state
    raise AssertionError("workflow timeout")


def account(app):
    credentials = dict(email=str(uuid4()) + "@example.test", password=str(uuid4()))
    with app.state.engine.begin() as conn:
        conn.execute(
            text("insert into users(id,email,password_hash,role) values(:u,:e,:p,'USER')"),
            dict(
                u=app.state.settings.research_owner,
                e=credentials["email"],
                p=hash_password(credentials["password"]),
            ),
        )
    return credentials


def run(client, route, restart):
    intent = (
        dict(mode=route)
        if route in ("express", "planning", "investment")
        else dict(mode="selective", blocks=route.removeprefix("only-").split("+"))
    )
    print(route, flush=True)
    spec = dict(
        name="DataPulse · " + route,
        description="Приложение для обогащения данных.",
        analysis=intent,
    )
    if route == "legacy":
        spec.pop("analysis")
        intent = dict(mode="investment")
    project = post(client, API, spec).raise_for_status().json()["id"]
    root = API + "/" + project
    v = client.get(root + "/versions").json()[0]["id"]
    base = root + "/workflows/model/"
    p = post(client, API + "/analysis-preview", intent).raise_for_status().json()
    assert post(client, base + v + "/prepare", dict(accepted=True)).status_code == 403
    ticket = (
        post(
            client,
            base + v + "/prepare",
            dict(**OK, correction_calls=2 if route == "investment" else 0),
        )
        .raise_for_status()
        .json()
    )
    path = base + ticket["version"]
    assert post(client, path + "/prepare", OK).json()["id"] == ticket["id"]
    state = wait(client, path)
    progress = state["progress"]
    assert {s["name"] for s in progress["steps"]} == set(p["nodes"])
    if os.getenv("SELECT_TEST") == "fail-A-08":
        assert "A-08" in progress["retry_roles"]
        assert [c["role"] for c in progress["calls"]].count("A-08") == 1
        restart("full")
        post(client, path + "/prepare", dict(**OK, resume=state["id"])).raise_for_status()
        result = wait(client, path)
        assert result["progress"]["state"] == "SUCCEEDED"
        assert sorted(c["role"] for c in result["progress"]["calls"]) == ["A-07", "A-08", "A-09"]
        return
    if os.getenv("SELECT_TEST") == "questions":
        assert list(progress["questions"]) == ["A-09"]
        req = dict(**OK, resume=state["id"], reply=dict(role="A-09", values={"marketing_month": 0}))
        post(client, path + "/prepare", req).raise_for_status()
        result = wait(client, path)
        assert result["progress"]["call_count"] == 0 and result["progress"]["state"] == "SUCCEEDED"
        assert result["proposals"]["A-09"]["marketing_month"] == 0
        return
    if os.getenv("SELECT_TEST") == "unknown16":
        assert progress["unknown"] == 1 and progress["completed"] == 20
        assert sorted(c["role"] for c in progress["calls"]) == sorted(p["roles"])
        alt = progress["new_attempts"]["A-16"]
        assert alt["uncertain"] and len(state["models"]) == 3
        restart("full")
        body = dict(**OK, resume=state["id"])
        def submit(**extra):
            return post(client, path + "/prepare", {**body, **extra})
        attempt = dict(call_id=alt["call_id"], role="A-16", acknowledge_possible_charge=True)
        assert submit().status_code == 409
        assert submit(new_attempt=dict(attempt, role="A-15")).status_code == 409
        assert submit(new_attempt=dict(attempt, acknowledge_possible_charge=False)).status_code == 422
        submit(new_attempt=attempt).raise_for_status()
        assert submit(new_attempt=attempt).status_code == 409
        restored = wait(client, path)
        assert [c["role"] for c in restored["progress"]["calls"]] == ["A-16"]
        assert restored["progress"]["completed"] == 21 and restored["progress"]["reused"] == 20
        assert restored["models"] == state["models"]
        assert "до повторного запроса" in restored["progress"]["coverage"]["A-17"]
        print("OK isolated A-16 recovery")
        return
    if os.getenv("SELECT_TEST") == "transport_pair":
        assert progress["unknown"] >= 1 and len(state["models"]) == 3
        assert (
            post(
                client, path + "/extend", dict(parent=state["id"], intent=dict(mode="investment"))
            ).status_code
            == 409
        )
        assert sum(c["role"] == "A-13" for c in progress["calls"]) == 1
        return
    assert progress["completed"] == len(p["nodes"])
    assert sorted(c["role"] for c in progress["calls"]) == sorted(p["roles"])
    assert len(state["models"]) == (3 if "scenarios" in p["nodes"] else 0)
    if not state["models"]:
        assert "sections" in state and not state.get("section_error")
        if "team" in p["included"]:
            assert (
                len(next(x for x in state["sections"] if x["title"] == "Команда и выплаты")["rows"])
                == 60
            )
        if "sales" in p["included"]:
            assert sum(len(x["rows"]) for x in state["sections"] if "прогноз" in x["title"]) == 180
    if route == "review":
        change = dict(
            parent=ticket["id"], intent=dict(mode="selective", blocks=["review", "investment"])
        )
        q = post(client, path + "/extend", change).raise_for_status().json()
        assert q["new"] == ["A-18", "A-20"]
        updated = (
            post(
                client,
                path + "/extend",
                dict(change, signature=q["signature"], approve_provider=True),
            )
            .raise_for_status()
            .json()
        )
        improved = wait(client, base + updated["version"])
        assert [x["job"] for x in improved["models"]] == [x["job"] for x in state["models"]]
        assert sorted(c["role"] for c in improved["progress"]["calls"]) == q["new"]
    if route in ("team", "planning"):
        body = dict(
            parent=ticket["id"],
            intent=dict(mode="selective", blocks=["capex", "opex"])
            if route == "team"
            else dict(mode="investment"),
        )
        preview = post(client, path + "/extend", body).raise_for_status().json()
        assert len(preview["new"]) == (2 if route == "team" else 10)
        assert (
            post(
                client, path + "/extend", dict(body, approve_provider=True, signature="0" * 64)
            ).status_code
            == 409
        )
        payload = dict(body, approve_provider=True, signature=preview["signature"])
        child = post(client, path + "/extend", payload).raise_for_status().json()
        assert post(client, path + "/extend", payload).json()["id"] == child["id"]
        result = wait(client, base + child["version"])
        assert result["progress"]["state"] == "SUCCEEDED"
        assert sorted(c["role"] for c in result["progress"]["calls"]) == sorted(preview["new"])
        if route == "planning":
            assert [m["job"] for m in result["models"]] == [m["job"] for m in state["models"]]
    if route == "opex":
        edit = dict(run=state["id"], accepted=True, changes={"A-09.marketing_month": 43210})
        new = post(client, path + "/edit", edit).raise_for_status().json()
        revised = wait(client, base + new["version"])
        assert (
            revised["progress"]["call_count"] == 0
            and revised["proposals"]["A-09"]["marketing_month"] == 43210
        )
        assert client.get(path + "/view").json()["proposals"] == state["proposals"]
        revised_path = base + new["version"]
        change = dict(parent=revised["id"], intent=dict(mode="planning"))
        before = len(client.get(root + "/versions").json())
        quote = post(client, revised_path + "/extend", change).raise_for_status().json()
        assert len(quote["new"]) == 6 and "A-09" not in quote["new"]
        next_run = (
            post(
                client,
                revised_path + "/extend",
                dict(change, signature=quote["signature"], approve_provider=True),
            )
            .raise_for_status()
            .json()
        )
        final = wait(client, base + next_run["version"])
        assert len(client.get(root + "/versions").json()) == before + 1
        assert final["progress"]["state"] == "SUCCEEDED" and len(final["models"]) == 3
        assert final["proposals"]["A-09"]["marketing_month"] == 43210
        assert sorted(c["role"] for c in final["progress"]["calls"]) == sorted(quote["new"])
    if route == "express":
        for kind in ("xlsx", "docx", "pdf"):
            r = client.get(path + "/document/" + state["id"] + "/1/" + kind).raise_for_status()
            if kind == "xlsx":
                from io import BytesIO
                from openpyxl import load_workbook

                assert "неполный" in load_workbook(BytesIO(r.content)).active["A2"].value
            else:
                assert "неполный" in r.json()["title"] and not r.json()["bars"]
        chat = root + "/workflows/dialogue"
        post(
            client,
            chat,
            dict(accepted=True, question="Какие условия оплаты?", version_id=ticket["version"]),
        ).raise_for_status()
        for _ in range(50):
            time.sleep(0.2)
            log = client.get(chat + "?version_id=" + ticket["version"]).raise_for_status().json()
            if log and not log[-1]["pending"]:
                break
        assert log[-1]["status"] == "complete", log[-1]["status"]
    return state, path, root


if __name__ == "__main__":
    s = load_settings()
    assert (
        s.environment == "test"
        and s.browser_mock_ai
        and s.live_ai_polza_key.get_secret_value() == "local-mock-transport"
    )
    assert s.database_url.get_secret_value().endswith(
        "/kontur_test_f064"
    ) and s.redis_url.get_secret_value().endswith("/14")
    with TestClient(
        create_app(s),
        base_url="http://127.0.0.1:13000",
        headers={"origin": "http://127.0.0.1:13000"},
    ) as client:
        client.post("/api/v1/auth/login", json=account(client.app)).raise_for_status()
        w = None

        def restart(mode):
            global w
            if w:
                w.terminate()
                w.wait(timeout=30)
            w = subprocess.Popen(
                [sys.executable, "tests/controlled_worker.py", "worker", mode],
                env={k: v for k, v in os.environ.items() if k != "F064_HASHES"},
            )

        restart(os.getenv("SELECT_TEST", "full"))
        try:
            for route in sys.argv[1:]:
                run(client, route, restart)
        finally:
            w.terminate()
            w.wait(timeout=30)
