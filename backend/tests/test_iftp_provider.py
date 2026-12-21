"""No LLM transport. Exercise isolation and deterministic input provenance."""

import json
from types import SimpleNamespace
import pytest
from pydantic import SecretStr
from test_recovery023 import PATH, fixture, prepare
from kontur import agent_inputs as a, iftp_provider as live
from kontur.finance_adapter import bundle, calculate, encode, snapshot
from kontur.workflow_api import ControlledStart


def test_pilot_gate():
    s = SimpleNamespace(
        iftp_provider_enabled=True,
        environment="test",
        research_enabled=True,
        research_owner="owner",
        research_experiments_enabled=True,
        replay_catalog=None,
        reference_fixtures_enabled=False,
        live_ai_pilot_budget_rub=100,
        database_url=SecretStr("postgresql://db/kontur_test_f064"),
        redis_url=SecretStr("redis://redis/14"),
    )
    assert live.available(s, "owner")
    assert not live.available(s, "stranger")
    for field, value in (
        ("environment", "development"),
        ("replay_catalog", PATH),
        ("reference_fixtures_enabled", True),
        ("iftp_provider_enabled", False),
        ("live_ai_pilot_budget_rub", None),
    ):
        assert not live.available(SimpleNamespace(**(vars(s) | {field: value})), "owner")
    assert not ControlledStart(accepted=True).approve_provider


@pytest.mark.parametrize("case", a.CASES)
def test_origin_guard(case):
    f = fixture("ContractMind")
    parsed, conflicts = prepare(f)
    data = bundle(PATH)[0]
    settings = SimpleNamespace(
        environment="test", research_experiments_enabled=True, research_bundle=PATH
    )
    raw = a.build(data, parsed, case, {}, conflicts, live=True)
    assert raw["inputs"]["origin"] == "ai_hypothesis"
    snap = snapshot(settings, "p", "v", "s", a.CASE, 1, 1, a.Mapped(data=raw))
    snap["workflow_provenance"] = dict(market=f["market"], test_fixture=True)
    with pytest.raises(ValueError, match="proposal mismatch"):
        calculate(settings, json.loads(encode(snap)))
