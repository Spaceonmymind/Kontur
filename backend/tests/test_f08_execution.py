"""Saved-policy execution and provider outcomes through HTTP and PostgreSQL."""

import json
import os
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from kontur.ai_execution import Execution
from kontur.ai_gateway import SCHEMA


class Synthetic:
    def complete(self, call, route):
        case = call.message
        if case in {"rate", "auth", "unavailable"}:
            request = httpx.Request("POST", "https://example.invalid")
            error = httpx.HTTPStatusError(
                "synthetic",
                request=request,
                response=httpx.Response(
                    {"rate": 429, "auth": 401, "unavailable": 503}[case], request=request
                ),
            )
            error.diagnostic = {"retry_after": "2"} if case == "rate" else {}
            raise error
        if case == "timeout":
            raise httpx.ReadTimeout("synthetic")
        response = {
            "model": call.model,
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": {
                            "json": '{"value":2}',
                            "invalid": "{",
                            "wrong": '{"value":"wrong"}',
                        }.get(case, "OK")
                    },
                }
            ],
        }
        if case != "missing":
            response["usage"] = {"prompt_tokens": 3, "completion_tokens": 2}
            if case != "unknown":
                response["usage"]["cost_rub"] = "0.01"
        return response


@pytest.mark.integration
def test_saved_policy_matrix():
    url = os.getenv("F08_EXEC_TEST_URL", "")
    if not url.rsplit("/", 1)[-1].startswith("kontur_test_f08_exec"):
        pytest.skip("isolated execution database required")
    engine = create_engine(url)
    tag = uuid4().hex
    pricing = dict(currency="RUB", prompt_per_million="10", completion_per_million="20")
    provider = dict(
        name="mock",
        context_length=1000,
        pricing=pricing,
        supported_parameters=["temperature"],
        capabilities={"json_schema_strict": {"status": "supported"}},
    )
    catalog = [dict(id="mock/model", endpoints=["/api/v1/chat/completions"], providers=[provider])]

    def put(kind, name, v, body):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO ai_configuration(kind,name,version,body) VALUES(:k,:n,:v,CAST(:b AS jsonb))"
                ),
                dict(k=kind, n=name, v=v, b=json.dumps(body)),
            )

    put("catalog", tag, 1, catalog)
    policy = dict(model="mock/model", provider="mock", catalog_version=tag, temperature=0.2)
    put("role", "A-01", 1, policy)
    for name in ("text", "structured"):
        put(
            "prompt",
            name,
            1,
            dict(
                id=name,
                version="1",
                role="A-01",
                purpose="test",
                system="synthetic",
                inputs={},
                response=SCHEMA if name == "structured" else None,
            ),
        )
    executor = Execution(engine, Synthetic())
    app = FastAPI()

    @app.post("/{case}")
    def invoke(case: str, key: str, version: int | None = None):
        try:
            return executor.invoke(
                role="A-01",
                prompt_id="structured" if case in {"json", "invalid", "wrong"} else "text",
                message=case,
                key=key,
                project=tag,
                user=tag,
                workflow=tag,
                policy_version=version,
            )
        except ValueError:
            raise HTTPException(409) from None

    with TestClient(app) as client:
        for case, expected in [
            ("text", "SUCCEEDED"),
            ("json", "SUCCEEDED"),
            ("invalid", "INVALID"),
            ("wrong", "INVALID"),
            ("missing", "SUCCEEDED"),
            ("unknown", "SUCCEEDED"),
            ("rate", "ERROR"),
            ("auth", "ERROR"),
            ("unavailable", "UNKNOWN"),
            ("timeout", "UNKNOWN"),
        ]:
            key = uuid4().hex
            result = client.post("/" + case, params={"key": key}).json()
            assert result["status"] == expected
            assert client.post("/" + case, params={"key": key}).json()["status"] == expected
            if case == "text":
                old_key = key
            if case == "rate":
                assert result["retry_after"] == "2"
            if case == "missing":
                assert result["prompt_tokens"] is None
            if case == "unknown":
                assert result["actual_rub"] is None
        assert client.post("/text", params={"key": uuid4().hex}).status_code == 409
        put("role", "A-01", 2, dict(policy, context_chars=1))
        assert client.post("/text", params={"key": uuid4().hex}).status_code == 409
        historic = client.post("/text", params={"key": old_key, "version": 1}).json()
        assert historic["configuration"]["policy_revision"] == 1
