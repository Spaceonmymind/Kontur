"""A release is specific to one already-consented workflow. Default is deny."""

from contextlib import contextmanager
from datetime import datetime, timezone
import time

from sqlalchemy import text

from .ai_execution import Execution, selected
from .ai_gateway import Polza
from .workflow_preflight import assess
from .workflow_definition import AI

CONNECT_SECONDS = 20
WRITE_SECONDS = 10
POOL_SECONDS = 5
ANALYSIS_READ_SECONDS = 360
CHAT_READ_SECONDS = 150
# Two connection setups: pool, TCP, CONNECT write/read and TLS. Only one
# generation POST (headers + body). Read is an idle timeout, RQ a hard bound.
SETUP_SECONDS = POOL_SECONDS + 3 * CONNECT_SECONDS + WRITE_SECONDS
JOB_OVERHEAD = 2 * SETUP_SECONDS + 2 * WRITE_SECONDS + 30
ANALYSIS_JOB_SECONDS = ANALYSIS_READ_SECONDS + JOB_OVERHEAD
CHAT_JOB_SECONDS = CHAT_READ_SECONDS + JOB_OVERHEAD
LEASE_MARGIN = 30


def consent(conn, run):
    return conn.execute(text("""SELECT data FROM workflow_events
        WHERE workflow_id=:run AND event='LIVE_COST_ACCEPTED'
        ORDER BY id LIMIT 1"""), {"run": run}).scalar_one_or_none()


def binding(row, quote):
    return {
        "project": str(row["project_id"]), "version": str(row["input_version"]),
        "scenario": str(row["scenario_id"]) if row["scenario_id"] else None,
        "workflow": str(row["id"]), "configuration": quote["configuration"],
        "upper_rub": quote["upper_rub"],
    }


def has_live_roles(conn, definition):
    for step in definition.steps:
        cfg = step.executor
        if not isinstance(cfg, AI):
            continue
        try:
            policy = selected(conn, "role", cfg.role, cfg.policy_revision)[1]
        except ValueError:
            continue
        if policy.get("provider") not in {None, "mock"}:
            return True
    return False


def authorize(conn, settings, row, definition, *, starting=False):
    if getattr(settings, "environment", None) == "production":
        if row["name"] not in {"project_analysis", "project_dialogue"}:
            raise ValueError("LIVE_ROUTE_REQUIRED")
        approved = consent(conn, row["id"])
        if not approved or approved.get("test_fixture") is not False or (
            row["name"] == "project_analysis" and not approved.get("iftp_provider")
        ):
            raise ValueError("PROJECT_ANALYSIS_CONSENT_REQUIRED")
    if settings.live_ai_pilot_budget_rub is not None:
        if row["name"] in {"project_analysis","project_dialogue"} and not consent(conn, row["id"]):
            raise ValueError("PROJECT_ANALYSIS_CONSENT_REQUIRED")
        limit = 8
        if row["name"]=="project_analysis" and consent(conn,row["id"]).get("iftp_provider"):
            ticket=consent(conn,row["id"])
            repairs=ticket.get("correction_calls",0)
            scheduled = {step.name for step in definition.steps if step.name.startswith("A-")}
            if (not ticket["bindings"].keys() <= scheduled
                    or not set(ticket.get("remaining_roles", ())) <= ticket["bindings"].keys()):
                raise ValueError("LIVE_CONFIGURATION_CHANGED")
            if (repairs not in (0,2) or (repairs and (not ticket.get("universal") or definition.max_ai_calls!=21))
                or ticket["max_calls"]!=definition.max_ai_calls or len(ticket["bindings"])+repairs!=definition.max_ai_calls):
                raise ValueError("LIVE_CONFIGURATION_CHANGED")
            limit=19+repairs
        if row["name"] == "project_analysis" and any(
            step.executor.kind == "investment_input" and step.executor.prototype_batch for step in definition.steps
        ):
            if consent(conn, row["id"]).get("max_calls") != definition.max_ai_calls:
                raise ValueError("LIVE_CONFIGURATION_CHANGED")
            limit = 13
        if not 1 <= definition.max_ai_calls <= limit or definition.retries != 0:
            raise ValueError("PILOT_REQUIRES_BOUNDED_WORKFLOW_WITHOUT_RETRIES")
        return
    if settings.live_ai_release_run != row["id"]:
        raise ValueError("LIVE_RELEASE_REQUIRED")
    accepted = consent(conn, row["id"])
    quote = assess(conn, definition, show_binding=True)
    if not quote["configuration"] or accepted != binding(row, quote):
        raise ValueError("LIVE_CONFIGURATION_CHANGED")
    if starting and not quote["hard_limits_fit"]:
        raise ValueError("LIVE_BUDGET_NOT_AVAILABLE")


@contextmanager
def execution(conn, env, policy, synthetic, **options):
    if policy.provider == "mock":
        if getattr(env.settings, "environment", None) == "production":
            raise ValueError("LIVE_ROUTE_REQUIRED")
        if consent(conn, env.row["id"]):
            raise ValueError("LIVE_ROUTE_REQUIRED")
        yield Execution(env.engine, synthetic, **options)
        return
    authorize(conn, env.settings, env.row, env.definition)
    key = env.settings.live_ai_polza_key
    if not key:
        raise ValueError("LIVE_PROVIDER_KEY_REQUIRED")
    if env.row["name"] in {"project_analysis","project_dialogue"}:
        accepted = consent(conn, env.row["id"])
        fixture = bool(accepted.get("test_fixture"))
        worker_fixture = env.settings.environment == "test" and env.settings.browser_mock_ai
        if fixture != worker_fixture or (fixture and key.get_secret_value() != "local-mock-transport"):
            raise ValueError("PROJECT_ANALYSIS_FIXTURE_MISMATCH")
    if getattr(env.settings, "environment", None) == "production":
        options["pilot_settings"] = env.settings
    provider = Polza(key.get_secret_value(), proxy=env.settings.live_ai_polza_proxy)
    if (env.row["name"] in {"project_analysis", "project_dialogue"}
            and env.settings.live_ai_pilot_budget_rub is not None and hasattr(provider, "client")):
        import httpx
        read = ANALYSIS_READ_SECONDS if env.row["name"] == "project_analysis" else CHAT_READ_SECONDS
        provider.client.timeout = httpx.Timeout(
            read, connect=CONNECT_SECONDS, write=WRITE_SECONDS, pool=POOL_SECONDS,
        )
        deadline = env.row.get("deadline")
        if deadline is not None:
            left = (deadline - datetime.now(timezone.utc)).total_seconds()
            provider.retry_before = time.monotonic() + left - (read + JOB_OVERHEAD - SETUP_SECONDS)
    try:
        yield Execution(env.engine, provider, retry_local=False,
                        pilot_budget=env.settings.live_ai_pilot_budget_rub, **options)
    finally:
        provider.client.close()
