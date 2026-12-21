"""Populate a dedicated F-06.4 demo using the real calculation and workflow APIs."""

import json
import os
import time
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

import httpx
from sqlalchemy import create_engine, text

from kontur.auth import hash_password
from kontur.calculation_service import enabled
from kontur.config import load_settings
from kontur.investment_analysis import Opinion, PROMPTS, system_prompt
from kontur.investment_workflows import template

NAME = "ДЕМО · Мастерская «Северный контур»"
DESCRIPTION = (
    "Вымышленный проект по ремонту и повторному использованию оборудования. "
    "Расчёты выполнены на утверждённых контрольных наборах F-06.4. "
    "Они иллюстрируют механику и не оценивают экономику этой бизнес-идеи."
)


def key(label):
    return str(uuid5(NAMESPACE_URL, "kontur/f18/demo/" + label))


def populate(client, engine, user, admin, password, admin_password):
    with engine.begin() as conn:
        for actor, email, secret, role in (
            (user, "research-demo@example.test", password, "USER"),
            (admin, "admin-demo@example.test", admin_password, "ADMIN"),
        ):
            existing = conn.execute(text("SELECT email,role FROM users WHERE id=:id"), {"id": actor}).one_or_none()
            if existing is None:
                conn.execute(text("""INSERT INTO users(id,email,password_hash,role)
                    VALUES(:id,:mail,:hash,:role)"""),
                    dict(id=actor, mail=email, hash=hash_password(secret), role=role))
            elif tuple(existing) != (email, role):
                raise RuntimeError("unexpected demo account")
    def submit(path, data, identity):
        response = client.post(path, json=data, headers={
            "X-CSRF-Token": client.cookies["kontur_csrf"], "Idempotency-Key": key(identity),
        })
        response.raise_for_status()
        return response.json()

    def get(path):
        result = client.get(path)
        result.raise_for_status()
        return result.json()

    def wait(path, good):
        until = time.monotonic() + 100
        while time.monotonic() < until:
            response = client.get(path)
            if response.status_code == 404:
                time.sleep(.5)
                continue
            response.raise_for_status()
            record = response.json()
            if record["state"] in good:
                return record
            if record["state"] in {"FAILED", "CANCELLED", "BLOCKED"}:
                raise RuntimeError(f"demo job {record['state']}")
            time.sleep(.5)
        raise TimeoutError("demo job deadline")

    client.post("auth/login", json={"email": "research-demo@example.test", "password": password}).raise_for_status()
    found = [p for p in get("projects")["items"] if p["name"] == NAME]
    project = found[0] if found else submit("projects", {"name": NAME, "description": DESCRIPTION}, "project")
    pid = project["id"]
    root = f"projects/{pid}"
    scenarios = {s["name"]: s["id"] for s in get(root + "/scenarios")}
    for case, name in (("start_october", "Контроль · старт в октябре"), ("horizon_6", "Контроль · горизонт 6")):
        if name not in scenarios:
            scenarios[name] = submit(root + "/scenarios", {"name": name}, case)["id"]
    versions = get(root + "/versions")
    version = next((v for v in versions if v["name"] == NAME), None)
    if version is None:
        version = submit(root + "/versions", {"revision": get(root)["revision"]}, "v1")
    vid = version["id"]
    calculations = root + "/calculations"
    jobs = {}
    for case, sid in (("baseline", None), ("start_october", scenarios["Контроль · старт в октябре"]),
                      ("horizon_6", scenarios["Контроль · горизонт 6"])):
        job = submit(calculations + "/research", {"version_id": vid, "scenario_id": sid, "case": case}, case + "/calc")
        jobs[case] = wait(calculations + "/" + job["id"], {"SUCCEEDED", "PARTIAL"})["id"]

    def config(conn, kind, name, body):
        conn.execute(text("""INSERT INTO ai_configuration(kind,name,version,body)
            VALUES(:kind,:name,1,CAST(:body AS jsonb)) ON CONFLICT DO NOTHING"""),
            dict(kind=kind, name=name, body=json.dumps(body)))

    with engine.begin() as conn:
        catalog = "f18-demo-synthetic"
        config(conn, "catalog", catalog, [dict(
            id="mock/investment", endpoints=["/api/v1/chat/completions"], providers=[dict(
                name="mock", context_length=2000,
                pricing=dict(currency="RUB", prompt_per_million="10", completion_per_million="20"),
                supported_parameters=[], capabilities={"json_schema_strict": {"status": "supported"}},
            )],
        )])
        assignments = {}
        for role in PROMPTS:
            prompt = f"f18-demo-{role}"
            config(conn, "role", role, dict(model="mock/investment", provider="mock", catalog_version=catalog))
            config(conn, "prompt", prompt, dict(id=prompt, role=role, version="1", purpose="F-18 synthetic demo",
                   system=system_prompt(role), inputs={}, response=Opinion.model_json_schema()))
            assignments[role] = dict(prompt=prompt, prompt_revision=1, policy_revision=1)
    workflow = root + "/workflows"
    analysis_name = "demo_investment"
    definitions = get(workflow + "/definitions")
    if not any(d["name"] == analysis_name for d in definitions):
        graph = template(jobs["baseline"], [jobs["start_october"], jobs["horizon_6"]],
                         assignments, budget=Decimal("1"))
        submit(workflow + "/definitions/" + analysis_name, graph.model_dump(mode="json"), "definition")
    analysis = submit(workflow, dict(name=analysis_name, version=1, input_version=vid), "analysis")
    run = workflow + "/" + analysis["id"]
    if get(run)["state"] == "CREATED":
        submit(run + "/start", {}, "start/analysis")
    wait(run, {"SUCCEEDED", "PARTIAL"})
    report = get(run + "/investment")
    if not report:
        raise RuntimeError("missing stored analysis")
    approval_name = "demo_approval"
    if not any(d["name"] == approval_name for d in definitions):
        graph = {"steps": [
            {"name": "example", "executor": {"kind": "mock", "value": "ДЕМО · учебный пример"}},
            {"name": "decision", "needs": ["example"], "executor": {
                "kind": "approval", "parameter": "synthetic_example", "original": "10", "proposed": "12",
            }},
        ]}
        submit(workflow + "/definitions/" + approval_name, graph, "definition/approval")
    approval = submit(workflow, dict(name=approval_name, version=1, input_version=vid), "approval")
    approval_run = workflow + "/" + approval["id"]
    if get(approval_run)["state"] == "CREATED":
        submit(approval_run + "/start", {}, "start/approval")
    gate = wait(approval_run, {"WAITING_FOR_APPROVAL", "SUCCEEDED", "PARTIAL"})
    if gate["state"] == "WAITING_FOR_APPROVAL":
        submit(approval_run + "/decisions/decision", {"decision": "rejected"}, "demo/reject")
        wait(approval_run, {"SUCCEEDED", "PARTIAL"})
    exports = {}
    for kind in ("xlsx", "docx", "pptx"):
        export = submit(root + "/exports", dict(version_id=vid, calculation_id=jobs["baseline"],
                        analysis_id=analysis["id"], format=kind), kind)
        exports[kind] = wait(root + "/exports/" + export["id"], {"READY"})["id"]
    print(json.dumps(dict(project=pid, version=vid, calculation=jobs["baseline"],
                         run=analysis["id"], approval=approval["id"], exports=exports)))
    client.post(
        "auth/logout", headers={"X-CSRF-Token": client.cookies["kontur_csrf"]}).raise_for_status()


def main():
    settings = load_settings()
    if not enabled(settings) or os.environ.get("KONTUR_DEMO_SCOPE") != "isolated-f18":
        raise RuntimeError("isolated F-18 demo required")
    engine = create_engine(settings.database_url.get_secret_value(), hide_parameters=True)
    try:
        user, admin = UUID(settings.research_owner), UUID(os.environ["DEMO_ADMIN_ID"])
        with httpx.Client(base_url="http://127.0.0.1:8000/api/v1/",
                          headers={"Origin": f"http://127.0.0.1:{os.environ.get('DEMO_PORT', '13421')}"}, timeout=15, trust_env=False) as client:
            populate(client, engine, user, admin, os.environ["DEMO_PASSWORD"], os.environ["DEMO_ADMIN_PASSWORD"])
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
