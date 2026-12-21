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
