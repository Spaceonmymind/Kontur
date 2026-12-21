"""Explicit synthetic probe. Reads a key and selected catalog record via stdin."""

import json
import sys
import hashlib

from sqlalchemy import create_engine, text

from .ai_gateway import Call, Gateway, Polza, SCHEMA, route_from_catalog
from .config import load_settings


def main():
    data = json.load(sys.stdin)
    model = data["model"]
    provider = Polza(data["key"])
    try:
        catalog = provider.catalog()
        chosen = next(row for row in catalog if row["id"] == model)
        if "/api/v1/chat/completions" not in chosen.get("endpoints", []):
            raise ValueError("chat endpoint unavailable")
        route = route_from_catalog(
            chosen, next(p for p in chosen["providers"] if p["name"] == data["route"])
        )
        calls = [
            Call(
                key="f08-live-text-v1",
                model=model,
                system="Answer concisely.",
                message="Reply with the word OK.",
            ),
            Call(
                key="f08-live-schema-v1",
                model=model,
                system="Return an object with integer value.",
                message="Set value to 2.",
                response_schema=SCHEMA,
            ),
        ]
        calls = [
            call
            for call in calls
            if (call.response_schema is not None) == (data["mode"] == "schema")
        ]
        if data.get("mode") == "diagnostic":
            calls = [calls[0].model_copy(update={"key": "f08-live-diagnostic-v2"})]
        for call in calls:
            route.reserve(call)
        settings = load_settings()
        url = settings.database_url.get_secret_value()
        if not url.endswith("/kontur_test_f08_live"):
            raise ValueError("use the dedicated live ledger")
        engine = create_engine(url, hide_parameters=True)
        recorded = json.dumps(catalog, ensure_ascii=False, sort_keys=True)
        version = hashlib.sha256(recorded.encode()).hexdigest()
        with engine.begin() as conn:
            conn.execute(
                text("""INSERT INTO ai_configuration(kind,name,version,body)
                VALUES('catalog',:id,1,CAST(:body AS jsonb)) ON CONFLICT DO NOTHING"""),
                dict(id=version, body=recorded),
            )
        if data.get("mode") == "catalog":
            print(json.dumps({"models": len(catalog), "version": version}))
            return
        for call in calls:
            result = Gateway(engine, provider).invoke(call, route)
            answer = result.pop("result", None)
            if answer is not None:
                result["synthetic_expected"] = answer == {"value": 2} if call.response_schema else answer.strip() == "OK"
            print(json.dumps(result), flush=True)
            if result["status"] != "SUCCEEDED":
                break
    finally:
        provider.client.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(type(exc).__name__, file=sys.stderr)
        sys.exit(1)
