"""Install Synthetic role policy and a non-owner admin in the dedicated F-14 browser database."""
import json
from uuid import uuid4

from sqlalchemy import create_engine, text

from kontur.auth import hash_password
from kontur.config import load_settings
from kontur import financial_agents, independent_review


settings = load_settings()
url = settings.database_url.get_secret_value()
database = url.rsplit("/", 1)[-1]
if settings.environment != "test" or not database.startswith("kontur_test_f11_f14_browser"):
    raise RuntimeError("F-14 browser fixture requires its isolated test database")
engine = create_engine(url, hide_parameters=True)
catalog = uuid4().hex
assignments = {}
admin = dict(email=f"{uuid4().hex}@example.test", password=uuid4().hex + uuid4().hex)
with engine.begin() as conn:
    if conn.execute(text("SELECT current_database()")).scalar_one() != database:
        raise RuntimeError("unexpected fixture database")
    conn.execute(
        text("INSERT INTO users(id,email,password_hash,role) VALUES(:id,:e,:p,'ADMIN')"),
        dict(id=uuid4(), e=admin["email"], p=hash_password(admin["password"])),
    )

    def save(kind, name, revision, body):
        conn.execute(
            text("""INSERT INTO ai_configuration(kind,name,version,body)
            VALUES(:kind,:name,:revision,CAST(:body AS jsonb))"""),
            dict(kind=kind, name=name, revision=revision, body=json.dumps(body)),
        )

    save("catalog", catalog, 1, [dict(
        id="mock/f14", endpoints=["/api/v1/chat/completions"], providers=[dict(
            name="mock", context_length=1000,
            pricing=dict(currency="RUB", prompt_per_million="10", completion_per_million="20"),
            supported_parameters=[], capabilities={"json_schema_strict": {"status": "supported"}},
        )],
    )])
    for role in ("A-06", *independent_review.PROMPTS):
        module = financial_agents if role == "A-06" else independent_review
        prompt = uuid4().hex
        revision = conn.execute(
            text("SELECT coalesce(max(version),0)+1 FROM ai_configuration WHERE kind='role' AND name=:role"),
            {"role": role},
        ).scalar_one()
        save("role", role, revision, dict(model="mock/f14", provider="mock", catalog_version=catalog))
        save("prompt", prompt, 1, dict(id=prompt, role=role, version="1", purpose="F-14 browser fixture",
                                    system=module.system_prompt(role), inputs={}, response=module.response_schema()))
        assignments[role] = dict(prompt=prompt, policy_revision=revision, prompt_revision=1)
print(json.dumps(dict(assignments=assignments, admin=admin)))
