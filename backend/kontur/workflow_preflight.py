"""Read-only assessment of the configurations actually pinned by a workflow."""

from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json

from fastapi import HTTPException
from jsonschema import SchemaError
from sqlalchemy import text

from .ai_execution import selected
from .ai_gateway import Call, circuit_open, route_from_catalog, validate_schema
from .ai_registry import Prompt, RolePolicy
from .workflow_definition import AI


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def assess(conn, definition, *, show_binding=False):
    checks = []
    bindings = []
    for step in definition.steps:
        cfg = step.executor
        if not isinstance(cfg, AI):
            continue
        check = {"step": step.name, "role": cfg.role, "state": "CONFIGURATION_UNAVAILABLE"}
        checks.append(check)
        try:
            policy = RolePolicy.model_validate(selected(conn, "role", cfg.role, cfg.policy_revision)[1])
            prompt = Prompt.model_validate(selected(conn, "prompt", cfg.prompt, cfg.prompt_revision)[1])
            if not prompt.active or prompt.role != cfg.role:
                raise ValueError("inactive or mismatched prompt")
            validate_schema(prompt.response)
            catalog = selected(conn, "catalog", policy.catalog_version, 1)[1]
            model = next(item for item in catalog if item["id"] == policy.model)
            provider = next(item for item in model["providers"] if item["name"] == policy.provider)
            if policy.provider == "mock":
                check["state"] = "SYNTHETIC_ONLY"
                continue
            if prompt.response is None or "/api/v1/chat/completions" not in model.get("endpoints", []):
                raise ValueError("chat or structured output unavailable")
            route = route_from_catalog(model, provider)
            amount = route.reserve(Call(
                key="preflight", model=route.model, system=prompt.system, message="",
                response_schema=prompt.response, max_tokens=policy.output_tokens,
            ))
            if amount > getattr(cfg, "max_reserve_rub", Decimal("5")):
                check["state"] = "STEP_LIMIT_EXCEEDED"
                continue
            bindings.append(digest({"policy": policy.model_dump(), "prompt": prompt.checksum,
                                    "tariff": route.tariff}))
            check.update(state="CIRCUIT_OPEN" if circuit_open(conn, route) else "ESTIMATED",
                         upper_rub=str(amount))
            if show_binding:
                check.update(model=route.model, route=route.provider)
        except (ValueError, KeyError, TypeError, StopIteration, InvalidOperation, SchemaError,
                HTTPException):
            continue
    known = bool(checks) and all("upper_rub" in item for item in checks)
    upper = sum((Decimal(item["upper_rub"]) for item in checks), Decimal(0)) if known else None
    attempts, used = conn.execute(
        text("SELECT count(*), coalesce(sum(coalesce(charged,reserved)),0) FROM ai_calls")
    ).one()
    within = (
        known and attempts + len(checks) <= 10 and used + upper <= 50
        and len(checks) <= definition.max_ai_calls and upper <= definition.budget_rub and all(item["state"] == "ESTIMATED" for item in checks)
    )
    result = {
        "roles": checks, "upper_rub": str(upper) if upper is not None else None,
        "hard_limits_fit": bool(within), "availability_verified": False,
        "consent_available": False, "live_launch_allowed": False,
    }

    if show_binding:
        result.update(
            configuration=digest([definition.model_dump(), bindings]) if known else None,
            task_budget_rub=str(definition.budget_rub),
            consent_available=result["hard_limits_fit"],
        )
    return result
