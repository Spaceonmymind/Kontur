from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import os
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from kontur.auth import hash_password
from kontur.config import Settings
from kontur.main import create_app
from test_f05_auth import ORIGIN
from test_f05_projects import headers, register

pytestmark = pytest.mark.integration
ROOT = "/api/v1/admin"


@pytest.fixture
def f15_context(tmp_path):
    url = os.getenv("F15_TEST_URL", "")
    if not url.endswith("/kontur_test_f15"):
        pytest.skip("explicit isolated kontur_test_f15 required")
    settings = Settings(environment="test", database_url=url, storage_root=tmp_path, cors_origins=[ORIGIN],
                        redis_url=os.environ["KONTUR_REDIS_URL"].rsplit("/", 1)[0] + "/8")
    app = create_app(settings)
    with TestClient(app, client=(f"f15-{uuid4().hex}", 50000)) as client:
        yield client, app.state.engine


def sign_in(client, engine):
    email = f"f15-{uuid4().hex}@example.test"
    password = "F15 synthetic admin test password"
    with engine.begin() as conn:
        conn.execute(text("""INSERT INTO users(id,email,password_hash,role)
            VALUES (:id,:email,:password,'ADMIN')"""),
            dict(id=uuid4(), email=email, password=hash_password(password)))
    assert client.post("/api/v1/auth/login", json=dict(email=email, password=password),
                       headers={"Origin": ORIGIN}).status_code == 200


def test_platform_accounts_operations_and_audit(f15_context):
    client, engine = f15_context
    user = register(client)
    uid = client.get("/api/v1/users/me").json()["id"]
    session = client.cookies.get("kontur_session")
    private = client.post("/api/v1/projects", json={"name": "private-f15-marker"}, headers=headers(client))
    assert private.status_code == 201
    for path in ("/users", "/audit", "/operations", "/jobs", "/ai/roles", "/ai/calls"):
        assert client.get(ROOT + path).status_code == 403
    assert client.post("/api/v1/auth/register", headers={"Origin": ORIGIN},
                       json={**user, "role": "ADMIN"}).status_code == 422

    sign_in(client, engine)
    own = client.get("/api/v1/users/me").json()["id"]
    pid = private.json()["id"]
    assert client.get(f"/api/v1/projects/{pid}").status_code == 404
    assert client.get(f"/api/v1/projects/{pid}/documents").status_code == 404
    assert client.get(ROOT + "/users", params={"search": user["email"], "offset": 1, "limit_count": 1}).json() == []
    filtered = client.get(ROOT + "/users", params={"search": user["email"], "role": "USER", "active": True})
    assert filtered.status_code == 200 and [row["id"] for row in filtered.json()] == [uid]
    target = ROOT + f"/users/{uid}"
    assert client.patch(target, json={"is_active": False}).status_code == 403
    assert client.patch(target, headers={**headers(client), "origin": "http://example.test"},
                        json={"is_active": False}).status_code == 403
    assert client.patch(ROOT + f"/users/{own}", headers=headers(client), json={"is_active": False}).status_code == 409
    assert client.patch(ROOT + f"/users/{uuid4()}", headers=headers(client), json={"is_active": False}).status_code == 404
    assert client.patch(target, headers=headers(client), json={"is_active": False}).status_code == 200
    assert client.patch(target, headers=headers(client), json={"is_active": True}).status_code == 200
    assert client.get("/api/v1/users/me", headers={"Cookie": f"kontur_session={session}"}).status_code == 401
    assert client.post(target + "/revoke-sessions", headers=headers(client)).status_code == 204
    events = client.get(ROOT + "/audit", params={"category": "accounts", "actor_id": own,
                                                "action": "admin.user_blocked", "outcome": "SUCCESS"})
    assert events.status_code == 200 and [row["object_id"] for row in events.json()] == [uid]
    assert "private-f15-marker" not in client.get(ROOT + "/audit").text
    operations = client.get(ROOT + "/operations")
    assert operations.status_code == 200, operations.text
    services = {row["service"]: row["status"] for row in operations.json()["services"]}
    assert services["PostgreSQL"] == services["Redis"] == "HEALTHY"
    assert services["AI Gateway"] == "UNKNOWN"
    document, run = uuid4(), uuid4()
    with engine.begin() as conn:
        conn.execute(text("""INSERT INTO documents(id,project_id,original_name,kind,mime,size_bytes,
            sha256,scan,upload_key,position) VALUES(:id,:project,'private-file-marker','text','text/plain',
            1,repeat('0',64),'NOT_SCANNED',:key,0)"""), dict(id=document, project=pid, key=uuid4()))
        conn.execute(text("""INSERT INTO document_runs(id,document_id,version,request_key,parser,limits,
            state,attempt,due) VALUES(:id,:document,1,:key,'synthetic','{}','RUNNING',1,
            now()-interval '10 minutes')"""), dict(id=run, document=document, key=uuid4()))
    jobs = client.get(ROOT + "/jobs", params={"kind": "document", "state": "RUNNING"})
    assert jobs.status_code == 200 and "private-file-marker" not in jobs.text
    assert any(row["id"] == str(run) and row["expired"] for row in jobs.json())
    assert client.post(ROOT + "/jobs/retry", headers=headers(client)).status_code == 404


def test_gateway_admin_append_only_and_decimal(f15_context):
    client, engine = f15_context
    sign_in(client, engine)
    auth = headers(client)
    root = ROOT + "/ai"
    assert len(client.get(root + "/roles").json()) == 24
    catalog = f"synthetic-{uuid4().hex}"
    model = "f15/synthetic-test"
    body = dict(name=catalog, models=[dict(id=model, endpoints=["/api/v1/chat/completions"], providers=[
        dict(name="mock", context_length=2000, pricing=dict(currency="RUB", prompt_per_million="1",
                                                            completion_per_million="1"))
    ])])
    assert client.post(root + "/catalogs", headers=auth, json=body).status_code == 201
    assert client.post(root + "/catalogs", headers=auth, json=body).status_code == 409
    role = dict(model=model, provider="mock", catalog_version=catalog, output_tokens=16)
    assert client.post(root + "/roles/A-06", headers=auth, json={**role, "provider": "missing"}).status_code == 422
    assert client.post(root + "/roles/A-06", headers=auth, json=role).status_code == 200
    prompt = dict(id=str(uuid4()), role="A-06", version="1", purpose="synthetic",
                  system="private-prompt-fixture", inputs={})
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(client.post, root + "/prompts", headers=auth, json=prompt) for _ in range(2)]
        responses = [future.result() for future in futures]
    assert sorted(response.json()["version"] for response in responses) == [1, 2]
    assert "private-prompt-fixture" not in client.get(root + "/configuration/prompt").text
    policy = dict(scope="system", target="all", seconds=120, rub="0.123456789012")
    assert client.post(root + "/budget", headers=auth, json=policy).status_code == 200
    assert client.get(ROOT + "/audit", params={"action": "admin.ai_budget"}).json()
    before = client.get(root + "/budget").json()
    ids = [str(uuid4()) for _ in range(3)]
    with engine.begin() as conn:
        conn.execute(text("""INSERT INTO ai_calls(id,fingerprint,model,route,tariff,project_key,user_key,workflow,
            status,reserved,details) VALUES (:id,repeat('0',64),'synthetic','mock',repeat('0',64),
            'synthetic','synthetic','synthetic','UNKNOWN',2.36910657984,
            jsonb_build_object('private','private-context','http_status',503))"""), [{"id": uid} for uid in ids])
    ledger = client.get(root + "/budget").json()
    assert ledger["unknown"] == before["unknown"] + 3
    assert Decimal(ledger["unknown_reserved_rub"]) - Decimal(before["unknown_reserved_rub"]) == Decimal("7.10731973952")
    calls = client.get(root + "/calls", params={"status": "UNKNOWN"})
    assert calls.status_code == 200 and "private-context" not in calls.text
    assert {row["id"] for row in calls.json()} >= set(ids)
    assert all(row["charged"] is None for row in calls.json() if row["id"] in ids)


def test_concurrent_admin_blocks_preserve_an_active_administrator(f15_context):
    client, engine = f15_context
    actors = []
    for _ in range(2):
        sign_in(client, engine)
        actors.append((client.get("/api/v1/users/me").json()["id"],
                       {**headers(client), "Cookie": f"kontur_session={client.cookies.get('kontur_session')}"}))
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = [
            pool.submit(client.patch, ROOT + f"/users/{actors[1-index][0]}",
                        headers=auth, json={"is_active": False})
            for index, (_, auth) in enumerate(actors)
        ]
        codes = sorted(response.result().status_code for response in future)
    assert codes in ([200, 401], [200, 403])
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM users WHERE id=ANY(:ids) AND is_active"),
                            {"ids": [UUID(actor[0]) for actor in actors]}).scalar_one() == 1
