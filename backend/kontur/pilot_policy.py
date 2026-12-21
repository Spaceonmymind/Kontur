"""One deployment setting for new pilot policies. Existing revisions remain pinned."""
import os
from decimal import Decimal

MODEL = os.getenv("KONTUR_PILOT_MODEL", "anthropic/claude-opus-5.5")
HOLD = Decimal("3.80")  # Accounting reservation only, no downstream price guarantee.


CLAUDE = "anthropic/claude-opus-5.5"
SOL = "openai/gpt-6.1-sol"
PROFILES = {CLAUDE: (1000000,128000), SOL: (1050000,128000)}


# Character budgets for the whole serialized envelope, independent of output tokens.
EXPERT_CHARS = 16384
EXPERTS = frozenset(f"A-{n}" for n in range(13, 23))


def message_limit(role):
    return EXPERT_CHARS if role in EXPERTS else 8000


def policy(tokens,role=None):
    key = role.replace("-","_") if role else ""
    model = os.getenv("KONTUR_MODEL_"+key,MODEL) if key else MODEL
    if model!=MODEL and model not in PROFILES:
        raise ValueError("Unsupported role model")
    if model in PROFILES and tokens>PROFILES[model][1]:
        raise ValueError("Unsupported generation limit")
    return dict(model=model, provider="pilot", output_tokens=tokens, context_chars=message_limit(role))


def accounting_only(settings, owner, workflow="project_analysis"):
    """Fail closed outside the explicitly configured local demo and its owner."""
    from urllib.parse import urlparse

    if getattr(settings, "budget_enforcement", "enabled") != "disabled":
        return False
    db = urlparse(settings.database_url.get_secret_value())
    return (
        settings.environment == "test" and settings.budget_demo_port == 13423
        and settings.budget_compose_project == "kontur_demo_f18_f3c80556966d"
        and settings.research_enabled and settings.prototype_finance_enabled
        and settings.live_ai_pilot_budget_rub is not None
        and db.hostname == "postgres" and db.port in (None, 5432)
        and db.path == "/kontur_test_f064" and not db.query
        and settings.redis_url.get_secret_value() == "redis://redis:6379/14"
        and bool(settings.research_owner) and str(owner) == settings.research_owner
        and workflow in {"project_analysis", "project_dialogue", "pilot_project_intake"}
    )
