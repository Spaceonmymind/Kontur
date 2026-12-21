"""Resolve a saved policy before executing through the single budgeted gateway."""

from hashlib import sha256
import time

from sqlalchemy import text

from .ai_gateway import Call, Gateway, pilot_route, route_from_catalog
from .ai_registry import Prompt, RolePolicy


def selected(conn, kind, name, version):
    row = conn.execute(
        text("""SELECT version,body FROM ai_configuration
        WHERE kind=:kind AND name=:name AND version=coalesce(:version,version)
        ORDER BY version DESC LIMIT 1"""),
        dict(kind=kind, name=name, version=version),
    ).one_or_none()
    if row is None:
        raise ValueError("configuration unavailable")
    return row


class Execution:
    def __init__(self, engine, provider, *, preserve_review=False, synthetic_two_cycles=False, retry_local=True, pilot_budget=None, pilot_settings=None):
        self.engine = engine
        self.pilot_budget = pilot_budget
        self.retry_local = retry_local
        self.gateway = Gateway(
            engine, provider, preserve_review=preserve_review,
            synthetic_two_cycles=synthetic_two_cycles, pilot_budget=pilot_budget, pilot_settings=pilot_settings,
        )

    def configured_route(self, policy):
        with self.engine.connect() as conn:
            if not policy.catalog_version or not policy.provider:
                raise ValueError("route is not pinned")
            _, catalog = selected(conn, "catalog", policy.catalog_version, 1)
        model = next((row for row in catalog if row["id"] == policy.model), None)
        if not model or "/api/v1/chat/completions" not in model.get("endpoints", []):
            raise ValueError("model unavailable")
        provider = next(
            (row for row in model.get("providers", []) if row["name"] == policy.provider), None
        )
        if (
            not provider
            or policy.temperature is not None
            and "temperature" not in provider.get("supported_parameters", [])
        ):
            raise ValueError("unsupported route parameters")
        return route_from_catalog(model, provider)

    def invoke(
        self,
        *,
        role,
        prompt_id,
        message,
        key,
        project,
        user,
        workflow,
        policy_version=None,
        prompt_version=None,
    ):
        with self.engine.connect() as conn:
            revision, body = selected(conn, "role", role, policy_version)
            policy = RolePolicy.model_validate(body)
            prompt_revision, body = selected(conn, "prompt", prompt_id, prompt_version)
            prompt = Prompt.model_validate(body)
            if not prompt.active or prompt.role != role or len(message) > policy.context_chars:
                raise ValueError("request outside policy")
        if self.pilot_budget is not None:
            route = pilot_route(policy.model)
        else:
            route = self.configured_route(policy)
        call = Call(
            key=key,
            model=route.model,
            system=prompt.system,
            message=message,
            response_schema=prompt.response,
            max_tokens=policy.output_tokens,
            temperature=policy.temperature,
            project=project,
            user=user,
            workflow=workflow,
            role=role,
            prompt_version=prompt.version,
            configuration=dict(
                role=role,
                policy_revision=revision,
                prompt=prompt_id,
                prompt_revision=prompt_revision,
                prompt_checksum=prompt.checksum,
                catalog=policy.catalog_version or "unrestricted-pilot",
            ),
        )
        result = self.gateway.invoke(call, route)
        # A pool acquisition timeout is local and precedes transmission.
        if self.retry_local and result.get("error") == "NOT_SENT_POOL_TIMEOUT":
            time.sleep(0.1)
            retry_key = sha256(("f08-retry:" + key).encode()).hexdigest()
            result = self.gateway.invoke(call.model_copy(update={"key": retry_key}), route)
        return result
