from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from kontur.config import Settings
from kontur.pilot_policy import accounting_only
from kontur.workflow_executors import Blocked, workflow_capacity


def demo(**changes):
    values = dict(environment="test", budget_enforcement="disabled", budget_demo_port=13423,
                  budget_compose_project="kontur_demo_f18_f3c80556966d",
                  research_enabled=True, prototype_finance_enabled=True, research_owner="owner",
                  database_url=SecretStr("postgresql+psycopg://postgres:5432/kontur_test_f064"),
                  redis_url=SecretStr("redis://redis:6379/14"), live_ai_pilot_budget_rub=100)
    return SimpleNamespace(**(values | changes))


@pytest.mark.parametrize("changes", [
    {"environment": "production"}, {"environment": "development"}, {"budget_demo_port":13421},
    {"budget_compose_project":"other"}, {"research_enabled":False}, {"prototype_finance_enabled":False},
    {"live_ai_pilot_budget_rub":None}, {"budget_enforcement":"enabled"},
    {"database_url":SecretStr("postgresql://postgres/other")}, {"redis_url":SecretStr("redis://redis:6379/0")},
])
def test_money_controls_remain_default(changes):
    assert Settings.model_fields["budget_enforcement"].default == "enabled"
    assert not accounting_only(demo(**changes), "owner")
    assert not accounting_only(demo(), "other")
    assert not accounting_only(demo(), "owner", "first_live_plan")


def test_call_count_remains_mandatory():
    env = SimpleNamespace(row={"owner_id":"owner", "name":"project_analysis"}, settings=demo(),
                          definition=SimpleNamespace(budget_rub=Decimal("1"), max_ai_calls=13))
    count = 12
    conn = SimpleNamespace(execute=lambda *_: SimpleNamespace(one=lambda: (Decimal("1000"), count)))
    workflow_capacity(conn,env,"run",Decimal("3.8"))
    count = 13
    with pytest.raises(Blocked):
        workflow_capacity(conn,env,"run",Decimal("3.8"))
    count = 1
    env.settings = demo(budget_demo_port=13421)
    with pytest.raises(Blocked):
        workflow_capacity(conn,env,"run",Decimal("3.8"))
