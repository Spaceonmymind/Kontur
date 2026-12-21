"""Versioned Gateway management and bounded technical accounting."""

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field
from sqlalchemy import text

from .ai_gateway import route_from_catalog
from .ai_registry import Prompt, RolePolicy
from .auth import StrictModel, admin, audit, lock_admin

router = APIRouter(prefix="/api/v1/admin/ai", tags=["ai-admin"])


class Ledger(StrictModel):
    attempts: int
    reserved_or_charged_rub: Decimal
    observed_input: int | None
    observed_output: int | None
    unknown: int
    unknown_reserved_rub: Decimal
    confirmed_rub: Decimal
    running_reserved_rub: Decimal


@router.get("/budget")
def budget(request: Request, actor=Depends(admin)) -> Ledger:
    with request.app.state.engine.connect() as conn:
        row = (
            conn.execute(
                text("""SELECT count(*) AS attempts,
          coalesce(sum(coalesce(charged,reserved)),0) AS reserved_or_charged_rub,
          count(*) FILTER (WHERE status='UNKNOWN') AS unknown,
          coalesce(sum(reserved) FILTER (WHERE status='UNKNOWN' AND charged IS NULL),0) AS unknown_reserved_rub,
          coalesce(sum(charged),0) AS confirmed_rub,
          coalesce(sum(reserved) FILTER (WHERE status='RUNNING'),0) AS running_reserved_rub,
          sum((details->>'prompt_tokens')::bigint) AS observed_input,
          sum((details->>'completion_tokens')::bigint) AS observed_output FROM ai_calls""")
            )
            .mappings()
            .one()
        )
    return Ledger(**row)


Kind = Literal["catalog", "prompt", "role", "budget"]


class Period(StrictModel):
    scope: Literal["system", "project", "user", "workflow", "call"]
    target: str = Field(min_length=1, max_length=100)
    seconds: int = Field(ge=60, le=31536000)
    rub: Decimal = Field(gt=0, allow_inf_nan=False, max_digits=24)


class Configuration(StrictModel):
    name: str
    version: int
    created_at: datetime
    audit_object_id: UUID
    body: dict | list


class Revision(StrictModel):
    version: int


def revision_id(kind, name, version):
    return uuid5(NAMESPACE_URL, f"kontur:ai:{kind}:{name}:{version}")


@router.get("/configuration/{kind}")
def configurations(
    kind: Kind,
    request: Request,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    actor=Depends(admin),
    latest: bool = False,
) -> list[Configuration]:
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(text("""SELECT name,version,body,created_at
          FROM (SELECT *, row_number() OVER (PARTITION BY name ORDER BY version DESC) AS position
                FROM ai_configuration WHERE kind=:kind) AS configurations
          WHERE NOT :latest OR position=1 ORDER BY name,version DESC LIMIT :limit OFFSET :offset"""),
            dict(kind=kind, limit=limit, offset=offset, latest=latest)).mappings()
        return [Configuration(**{**row, "body": configuration_view(kind, row["body"])},
                              audit_object_id=revision_id(kind, row["name"], row["version"])) for row in rows]


def configuration_view(kind, body):
    if kind == "catalog":
        return [{"id": model["id"], "endpoints": model.get("endpoints", []),
                 "providers": [{"name": provider["name"], "context_length": provider.get("context_length"),
                                "pricing": {key: str(value) for key, value in (provider.get("pricing") or {}).items()
                                            if key in {"currency", "prompt_per_million", "completion_per_million",
                                                       "input_cache_read_per_million"}}}
                               for provider in model.get("providers", [])]} for model in body]
    fields = {
        "prompt": ("id", "version", "role", "active"),
        "role": ("model", "provider", "catalog_version", "temperature", "context_chars", "output_tokens"),
        "budget": ("scope", "target", "seconds", "rub"),
    }
    return {key: body[key] for key in fields[kind] if key in body}


def append(request, actor, kind, name, body):
    with request.app.state.engine.begin() as conn:
        lock_admin(conn, actor)
        conn.execute(text("SELECT pg_advisory_xact_lock(803111)"))
        if kind == "catalog" and conn.execute(text(
            "SELECT 1 FROM ai_configuration WHERE kind='catalog' AND name=:name"
        ), {"name": name}).first():
            raise HTTPException(409)
        params = dict(kind=kind, name=name, body=body)
        version = conn.execute(
            text("""INSERT INTO ai_configuration(kind,name,version,body)
          SELECT :kind,CAST(:name AS varchar),coalesce(max(version),0)+1,CAST(:body AS jsonb) FROM ai_configuration
          WHERE kind=:kind AND name=CAST(:name AS varchar) RETURNING version"""),
            params,
        ).scalar_one()
        object_id = revision_id(kind, name, version)
        audit(conn, f"admin.ai_{kind}", actor["id"], "ai_configuration", object_id)
        return version


class Pricing(StrictModel):
    currency: Literal["RUB"]
    prompt_per_million: Decimal = Field(ge=0)
    completion_per_million: Decimal = Field(ge=0)
    input_cache_read_per_million: Decimal | None = Field(None, ge=0)


class Capability(StrictModel):
    status: Literal["supported", "unsupported", "unknown"]


class Capabilities(StrictModel):
    structured_outputs: Capability | None = None
    json_schema_strict: Capability | None = None


class RouteEntry(StrictModel):
    name: str = Field(pattern=r"^[a-zA-Z0-9._/-]{1,100}$")
    context_length: int = Field(gt=0)
    pricing: Pricing
    supported_parameters: list[Literal["temperature"]] = Field(default_factory=list, max_length=1)
    capabilities: Capabilities | None = None


class ModelEntry(StrictModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9._:/-]{1,150}$")
    endpoints: list[Literal["/api/v1/chat/completions"]] = Field(max_length=1)
    providers: list[RouteEntry] = Field(max_length=30)


class Catalog(StrictModel):
    name: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,100}$")
    models: list[ModelEntry] = Field(min_length=1, max_length=500)


@router.post("/catalogs", status_code=201)
def configure_catalog(catalog: Catalog, request: Request, actor=Depends(admin)) -> Revision:
    if len({model.id for model in catalog.models}) != len(catalog.models) or any(
        len({route.name for route in model.providers}) != len(model.providers) for model in catalog.models
    ):
        raise HTTPException(422)
    # Catalog names are immutable because execution pins revision 1 by name.
    body = json.dumps([model.model_dump(mode="json", exclude_none=True) for model in catalog.models])
    return Revision(version=append(request, actor, "catalog", catalog.name, body))


class RolePrompt(StrictModel):
    id: str
    version: int
    declared_version: str
    active: bool


class TechnicalFailure(StrictModel):
    status: str
    created_at: datetime
    http_status: int | None


class LogicalRole(StrictModel):
    id: str
    label: str
    execution: str
    prompts: list[RolePrompt]
    last_failure: TechnicalFailure | None


@router.get("/roles")
def logical_roles(request: Request, actor=Depends(admin)) -> list[LogicalRole]:
    image = Path(__file__).resolve().parents[1] / "agent_registry.json"
    registry = image if image.is_file() else Path(__file__).resolve().parents[2] / "docs/architecture/AGENT_REGISTRY.json"
    with request.app.state.engine.connect() as conn:
        prompts = conn.execute(text("""SELECT DISTINCT ON (name) name,version,body->>'role' AS role,
            body->>'version' AS declared_version, (body->>'active')::boolean AS active
            FROM ai_configuration WHERE kind='prompt' ORDER BY name,version DESC""")).mappings().all()
        failures = {
            row["role"]: TechnicalFailure(status=row["status"], created_at=row["created_at"],
                                          http_status=row["http_status"])
            for row in conn.execute(text("""SELECT DISTINCT ON (details->'configuration'->>'role')
                details->'configuration'->>'role' AS role,status,created_at,
                CASE WHEN jsonb_typeof(details->'http_status')='number'
                     THEN (details->>'http_status')::int END AS http_status
                FROM ai_calls WHERE status IN ('ERROR','UNKNOWN','INVALID')
                ORDER BY details->'configuration'->>'role',attempt_order DESC""")).mappings()
        }
    return [LogicalRole(
        id=row["id"], label=row["role"], execution=row["execution"], last_failure=failures.get(row["id"]),
        prompts=[RolePrompt(id=prompt["name"], version=prompt["version"],
                            declared_version=prompt["declared_version"], active=prompt["active"])
                 for prompt in prompts if prompt["role"] == row["id"]],
    ) for row in json.loads(registry.read_text())["agents"]]


@router.post("/budget")
def configure_budget(policy: Period, request: Request, actor=Depends(admin)):
    settings = request.app.state.settings
    cap = settings.live_ai_pilot_budget_rub if settings.environment == "production" else Decimal(50)
    if policy.rub > cap:
        raise HTTPException(422, "Period limit exceeds instance budget")
    if policy.scope in ("system", "call") and policy.target != "all":
        raise HTTPException(422)
    return {"version": append(request, actor, "budget", f"{policy.scope}/{policy.target}", policy.model_dump_json())}


@router.post("/roles/{role}")
def configure_role(role: str, policy: RolePolicy, request: Request, actor=Depends(admin)):
    validate_role(role)
    if not policy.catalog_version or not policy.provider:
        raise HTTPException(422)
    with request.app.state.engine.connect() as conn:
        catalog = conn.execute(text("""SELECT body FROM ai_configuration
            WHERE kind='catalog' AND name=:name AND version=1"""),
            {"name": policy.catalog_version}).scalar_one_or_none()
    model = next((row for row in catalog or [] if row["id"] == policy.model), None)
    if not model or "/api/v1/chat/completions" not in model.get("endpoints", []):
        raise HTTPException(422)
    route = next((row for row in model.get("providers", []) if row["name"] == policy.provider), None)
    if not route or (policy.temperature is not None
                     and "temperature" not in route.get("supported_parameters", [])):
        raise HTTPException(422)
    try:
        route_from_catalog(model, route)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        raise HTTPException(422) from None
    return {"version": append(request, actor, "role", role, policy.model_dump_json())}


def validate_role(role):
    if role not in {f"A-{n:02}" for n in range(1, 25)}:
        raise HTTPException(422)


@router.post("/prompts")
def configure_prompt(prompt: Prompt, request: Request, actor=Depends(admin)):
    validate_role(prompt.role)
    if len(prompt.id) > 100:
        raise HTTPException(422)
    return {"version": append(request, actor, "prompt", prompt.id, prompt.model_dump_json()), "checksum": prompt.checksum}


class CallRecord(StrictModel):
    id: str
    model: str
    route: str
    status: str
    reserved: Decimal
    charged: Decimal | None
    duration_ms: int | None
    http_status: int | None
    created_at: datetime


@router.get("/calls")
def calls(
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    status: Literal["RUNNING", "UNKNOWN", "ERROR", "INVALID", "SUCCEEDED"] | None = None,
    actor=Depends(admin),
) -> list[CallRecord]:
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(text("""SELECT id,model,route,status,reserved,charged,created_at,
            CASE WHEN jsonb_typeof(details->'duration_ms')='number'
                 THEN (details->>'duration_ms')::int END AS duration_ms,
            CASE WHEN jsonb_typeof(details->'http_status')='number'
                 THEN (details->>'http_status')::int END AS http_status
            FROM ai_calls WHERE (CAST(:status AS text) IS NULL OR status=:status)
            ORDER BY created_at DESC,id LIMIT :limit OFFSET :offset"""),
            dict(limit=limit, offset=offset, status=status)).mappings()
        return [CallRecord(**row) for row in rows]
