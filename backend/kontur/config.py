from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from uuid import UUID

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict, SettingsError


class DocumentLimits(BaseModel):
    files: int = Field(4,ge=1,le=10)
    bytes: int = Field(921600,ge=1024,le=10485760)
    unpacked: int = Field(16777216,ge=1024,le=67108864)
    entries: int = Field(500,ge=1,le=2000)
    ratio: int = Field(150,ge=1,le=500)
    seconds: int = Field(12,ge=1,le=40)
    memory_mb: int = Field(512,ge=128,le=768)
    output: int = Field(1048576,ge=1024,le=4194304)
    pages: int = Field(100,ge=1,le=300)
    slides: int = Field(100,ge=1,le=300)
    sheets: int = Field(20,ge=1,le=50)
    cells: int = Field(20000,ge=1,le=50000)
    blocks: int = Field(5000,ge=1,le=20000)
    fragment: int = Field(1600,ge=64,le=4000)
    context: int = Field(12000,ge=64,le=64000)
    jobs: int = Field(20,ge=1,le=100)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KONTUR_", extra="ignore")
    environment: Literal["development", "test", "production"] = "development"
    database_url: SecretStr
    redis_url: SecretStr
    storage_root: Path
    allowed_hosts: list[str] = ["localhost", "127.0.0.1", "testserver", "backend"]
    cors_origins: list[str] = ["http://127.0.0.1:13000"]
    excel_template: Path | None = None
    document_processing: bool = False
    research_document_processing: bool = False
    document_scan_required: bool = False
    document_scan_socket: Path | None = None
    document_scan_timeout_seconds: float | None = Field(None, gt=0, le=20)
    document_limits: DocumentLimits = DocumentLimits()
    financial_agent_fixture: bool = False
    review_synthetic_two_cycles: bool = False
    browser_mock_ai: bool = False
    budget_enforcement: Literal["enabled"] = "enabled"
    live_ai_pilot_budget_rub: Decimal | None = Field(None, gt=0, allow_inf_nan=False)
    live_ai_release_run: UUID | None = None
    live_ai_polza_key: SecretStr | None = None
    live_ai_polza_proxy: str | None = None
    workflow_enabled: bool = True
    workflow_provider_slots: int = Field(2, ge=1, le=16)
    replay_delay_ms: int = Field(0, ge=0, le=3000)
    iftp_new_projects_from: int = Field(0,ge=0)
    iftp_provider_enabled: bool = False
    replay_catalog: Path | None = None
    replay_interrupt_sales: bool = False
    web_research_enabled: bool = False
    prototype_web_research: bool = False
    web_research_search_url: str = ""
    web_research_index: dict[str, str] = {}
    web_research_hosts: list[str] = []
    reference_fixtures_enabled: bool = False
    research_enabled: bool = False
    prototype_finance_enabled: bool = False
    research_experiments_enabled: bool = False
    research_owner: str = ""
    research_bundle: Path = Path("/research/inputs.json")
    allow_registration: bool = True
    cookie_secure: bool = False
    session_seconds: int = Field(default=28800, ge=300, le=86400)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    dependency_timeout_seconds: float = Field(default=2, gt=0, le=5)
    job_timeout_seconds: int = Field(default=15, ge=1, le=60)
    job_max_retries: int = Field(default=1, ge=0, le=2)
    max_request_bytes: int = Field(default=1048576, ge=1024, le=10485760)

    @model_validator(mode="after")
    def deployment(self):
        if self.environment != "production":
            return self
        if any((self.browser_mock_ai, self.replay_catalog, self.financial_agent_fixture,
                self.reference_fixtures_enabled, self.review_synthetic_two_cycles, self.research_enabled,
                self.research_experiments_enabled, self.prototype_finance_enabled, self.research_owner,
                self.live_ai_release_run, self.replay_delay_ms, self.replay_interrupt_sales,
                self.iftp_provider_enabled, self.prototype_web_research, self.research_document_processing)):
            raise ValueError("test settings forbidden")
        if not self.workflow_enabled or self.live_ai_pilot_budget_rub is None:
            raise ValueError("workflow and budget required")
        if self.live_ai_polza_key and (
            self.live_ai_polza_key.get_secret_value().strip() != self.live_ai_polza_key.get_secret_value()
            or not self.live_ai_polza_key.get_secret_value().isascii()
            or not self.live_ai_polza_key.get_secret_value().isprintable()
        ):
            raise ValueError("invalid worker credential")
        for entry in self.cors_origins:
            origin = urlparse(entry)
            if (not origin.hostname or origin.hostname not in self.allowed_hosts or origin.username
                    or origin.password or origin.path or origin.query or origin.fragment
                    or origin.scheme not in ("http", "https")
                    or self.cookie_secure != (origin.scheme == "https")):
                raise ValueError("inconsistent Origin, host or cookie policy")
            _ = origin.port
        return self

    def web_research_available(self):
        return self.web_research_enabled and (
            not self.research_enabled or (
                self.environment == "test" and self.prototype_finance_enabled
                and self.prototype_web_research and bool(self.research_owner)
                and self.database_url.get_secret_value().endswith("/kontur_test_f064")
                and self.redis_url.get_secret_value().endswith("/14")
            )
        )

    def web_research_allowed(self, owner):
        return self.web_research_available() and (
            not self.research_enabled or str(owner) == self.research_owner
        )

    @field_validator("live_ai_pilot_budget_rub", "live_ai_polza_key", mode="before")
    @classmethod
    def optional_live_settings(cls, value):
        return None if value == "" else value

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        parsed = urlparse(value.get_secret_value().replace("postgresql+psycopg://", "postgresql://"))
        if parsed.scheme != "postgresql" or not parsed.hostname or not parsed.username or not parsed.password:
            raise ValueError("database URL requires PostgreSQL host and credentials")
        return value

    @field_validator("redis_url")
    @classmethod
    def validate_redis_url(cls, value: SecretStr) -> SecretStr:
        parsed = urlparse(value.get_secret_value())
        if parsed.scheme not in {"redis", "rediss"} or not parsed.hostname:
            raise ValueError("Redis URL requires host")
        return value

    @field_validator("storage_root")
    @classmethod
    def safe_storage_root(cls, value: Path) -> Path:
        if not value.is_absolute() or value == Path("/"):
            raise ValueError("storage root must be a dedicated absolute path")
        return value

    @field_validator("allowed_hosts", "cors_origins")
    @classmethod
    def no_wildcards(cls, value: list[str]) -> list[str]:
        if not value or any("*" in entry for entry in value):
            raise ValueError("explicit hosts and origins required")
        return value


def load_settings() -> Settings:
    # Pydantic error representations may contain unmasked invalid input URLs.
    from pydantic import ValidationError

    try:
        return Settings()
    except (ValidationError, ValueError, SettingsError) as exc:
        fields = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]}) if isinstance(exc, ValidationError) else []
        reason = ", ".join(fields) or "check budget, worker credential, test-only options, allowed hosts, origin and secure cookies"
        raise RuntimeError(f"Invalid application configuration: {reason}") from None
