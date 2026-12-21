import json
import os
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import URL, create_engine, text

from kontur import workflow_live
from kontur.ai_gateway import Polza
from kontur.pilot_project import PROMPT, template
from kontur.workflow_jobs import execute


@pytest.mark.integration
def test_pilot_intake_through_workflow_and_gateway(monkeypatch, tmp_path):
    if os.getenv("KONTUR_VERIFY_PILOT") != "1":
        pytest.skip("isolated pilot verification database required")
    password = (Path.home() / ".local/state/kontur-manual-ai-local/app-password").read_text().strip()
    url = URL.create("postgresql+psycopg", username="kontur_app", password=password,
                     host="127.0.0.1", port=15487, database="kontur_pilot_verify")
    monkeypatch.setenv("KONTUR_DATABASE_URL", url.render_as_string(hide_password=False))
    monkeypatch.setenv("KONTUR_REDIS_URL", "redis://localhost/0")
    monkeypatch.setenv("KONTUR_STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("KONTUR_LIVE_AI_PILOT_BUDGET_RUB", "100")
    monkeypatch.setenv("KONTUR_LIVE_AI_POLZA_KEY", "local-test-only")
    requests = []
    result = {"missing": ["launch_month"], "known": []}

    def handle(request):
        payload = json.loads(request.content)
        requests.append(payload)
        return httpx.Response(200, json={
            "model": payload["model"], "id": "pilot-fixture",
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(result)}}],
            "usage": {"prompt_tokens": 70, "completion_tokens": 22, "cost_rub": 0.003},
        })

    class LocalPolza(Polza):
        def __init__(self, key, *, proxy):
            super().__init__(key, transport=httpx.MockTransport(handle))

    monkeypatch.setattr(workflow_live, "Polza", LocalPolza)
    engine = create_engine(url)
    ids = {key: uuid4() for key in ("owner", "project", "vid", "run", "request", "token")}
    with engine.begin() as conn:
        for query in (
            "INSERT INTO users(id,email,password_hash,role) VALUES(:owner,:email,'fixture','USER')",
            """INSERT INTO projects(id,owner_id,name,description)
               VALUES(:project,:owner,'B2B fixture','Продажи подписки. Месяц запуска не указан.')""",
            "SELECT create_project_version(:project,:owner,:vid)",
            """INSERT INTO workflow_definitions VALUES(:project,'pilot',1,CAST(:definition AS jsonb))""",
            """INSERT INTO workflows(id,project_id,owner_id,input_version,name,version,request_key,state,deadline)
               VALUES(:run,:project,:owner,:vid,'pilot',1,:request,'QUEUED',now()+interval '2 minutes')""",
            "INSERT INTO workflow_steps(workflow_id,name,token,state) VALUES(:run,'project_intake',:token,'QUEUED')",
        ):
            conn.execute(text(query), {**ids, "email": f"{ids['owner']}@example.test",
                                       "definition": template(1, 1).model_dump_json()})
        for kind, name, body in (
            ("role", "A-06", '{"model":"openai/gpt-4o-mini","provider":"openai","output_tokens":64}'),
            ("prompt", PROMPT.id, PROMPT.model_dump_json()),
        ):
            conn.execute(text("""INSERT INTO ai_configuration(kind,name,version,body)
                VALUES(:kind,:name,1,CAST(:body AS jsonb)) ON CONFLICT DO NOTHING"""),
                dict(kind=kind, name=name, body=body))
    from kontur.workflow_jobs import EXECUTORS
    original = EXECUTORS["ai"]

    def checked(env, cfg):
        try:
            return original(env, cfg)
        except Exception as error:
            pytest.fail(f"{type(error).__name__}: {error}")

    monkeypatch.setitem(EXECUTORS, "ai", checked)
    execute(ids["run"], "project_intake", 0)
    execute(ids["run"], "project_intake", 0)
    assert len(requests) == 1
    assert "provider" not in requests[0]
    assert "Месяц запуска не указан" in requests[0]["messages"][1]["content"]
    assert requests[0]["response_format"]["json_schema"]["schema"] == PROMPT.response
    with engine.connect() as conn:
        state, stored = conn.execute(text("SELECT state,result FROM workflow_steps WHERE workflow_id=:run"), ids).one()
        charged = conn.execute(text("SELECT charged FROM ai_calls WHERE id=:key"),
                               {"key": str(ids["token"])}).scalar_one()
    assert state == "SUCCEEDED" and stored["result"] == result
    assert stored["parameter_preparation"][0]["value"] is None
    assert stored["parameter_preparation"][0]["question"]
    assert str(charged) == "0.003"
    engine.dispose()


@pytest.mark.parametrize(("quote", "value", "confirmed", "accepted"), [
    ("Цена одной продажи 250 ₽", "250 ₽", [], True),
    ("Компания тратит 250 ₽", "250 ₽", [], False),
    ("Цена одной продажи 250 ₽", "350 ₽", [], False),
    ("Цена одной продажи 250 ₽", "250 ₽", ["unit_price"], False),
])
def test_intake_observation_requires_source_and_unconfirmed_field(quote, value, confirmed, accepted):
    from kontur.pilot_project import observations

    result = {"known": [{"key": "unit_price", "quote": quote, "value": value}]}
    found = observations(result, "B2B. Цена одной продажи 250 ₽.", confirmed)
    assert bool(found) is accepted
    if accepted:
        assert found[0]["source"] == "PROJECT_DESCRIPTION"
        assert found[0]["quote"] == quote
