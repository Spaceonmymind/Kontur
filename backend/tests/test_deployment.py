import os
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from kontur.config import Settings
from kontur.workflow_executors import Blocked, workflow_capacity
from kontur.iftp_provider import available


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    for name in list(os.environ):
        if name.startswith("KONTUR_"):
            monkeypatch.delenv(name)


def deployment(**changes):
    return Settings(
        **(
            dict(
                environment="production",
                storage_root="/data",
                live_ai_pilot_budget_rub=10000,
                database_url="postgresql+psycopg://user:example@postgres/independent",
                redis_url="redis://redis:6379/3",
            )
            | changes
        )
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"browser_mock_ai": True},
        {"financial_agent_fixture": True},
        {"replay_catalog": "/tmp"},
        {"prototype_finance_enabled": True},
        {"research_enabled": True},
        {"research_owner": "someone"},
        {"live_ai_pilot_budget_rub": None},
        {"live_ai_pilot_budget_rub": 0},
        {"budget_enforcement": "disabled"},
        {"cookie_secure": True},
        {"live_ai_release_run": "c8239235-99f6-4766-8699-fb1c81917b0b"},
    ],
)
def test_no_lab_or_bypass(changes):
    with pytest.raises(ValidationError):
        deployment(**changes)


def test_all_owners_and_budget_controls():
    settings = deployment()
    assert settings.live_ai_pilot_budget_rub == 10000
    assert available(settings, "one") and available(settings, "two")
    env = SimpleNamespace(
        row={"owner_id": "owner", "name": "project_analysis"},
        settings=settings,
        definition=SimpleNamespace(budget_rub=Decimal("100"), max_ai_calls=13),
    )
    count, total = 12, Decimal("90")
    conn = SimpleNamespace(execute=lambda *_: SimpleNamespace(one=lambda: (total, count)))
    workflow_capacity(conn, env, "run", Decimal("3.8"))
    count = 13
    with pytest.raises(Blocked):
        workflow_capacity(conn, env, "run", Decimal("3.8"))
    count, total = 1, Decimal("98")
    with pytest.raises(Blocked):
        workflow_capacity(conn, env, "run", Decimal("3.8"))


def test_period_limit_cannot_override_instance(monkeypatch):
    from fastapi import HTTPException
    from kontur import ai_admin

    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=deployment())))
    monkeypatch.setattr(ai_admin, "append", lambda *args: 1)
    policy = ai_admin.Period(scope="system", target="all", seconds=3600, rub=10000)
    assert ai_admin.configure_budget(policy, req, {}) == {"version": 1}
    with pytest.raises(HTTPException) as exc:
        ai_admin.configure_budget(policy.model_copy(update={"rub": Decimal("10000.01")}), req, {})
    assert exc.value.status_code == 422
