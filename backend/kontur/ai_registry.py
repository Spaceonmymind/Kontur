"""Versioned configuration loaded explicitly by the server, without network I/O."""

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .ai_gateway import Route
from .pilot_policy import EXPERT_CHARS


class RolePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    model: str
    provider: str | None = None
    catalog_version: str | None = None
    temperature: float | None = Field(None, ge=0, le=2)
    context_chars: int = Field(2000, ge=1, le=EXPERT_CHARS)
    output_tokens: int = Field(32, ge=1, le=12288)

    @model_validator(mode="after")
    def check_profile(self):
        if self.context_chars > 8000 and (self.provider != "pilot" or self.context_chars != EXPERT_CHARS):
            raise ValueError("Unsupported context profile")
        return self


class Prompt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    version: str
    role: str
    purpose: str
    system: str
    inputs: dict
    response: dict | None = None
    active: bool = True

    @property
    def checksum(self):
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


class Registry:
    def __init__(
        self,
        agents: Path,
        routes: dict[str, Route],
        policies: dict[str, RolePolicy],
        prompts: list[Prompt],
    ):
        roles = {a["id"] for a in json.loads(agents.read_text())["agents"]}
        if policies.keys() - roles or any(p.role not in roles for p in prompts):
            raise ValueError("unregistered role")
        if any(policy.model not in routes for policy in policies.values()):
            raise ValueError("unregistered route")
        self.roles = frozenset(roles)
        self.routes = dict(routes)
        self.policies = dict(policies)
        self.prompts = {(p.id, p.version): p for p in prompts}
        if len(self.prompts) != len(prompts):
            raise ValueError("duplicate prompt version")

    def route(self, role, message):
        policy = self.policies[role]
        if len(message) > policy.context_chars:
            raise ValueError("context limit")
        return self.routes[policy.model], policy.output_tokens
