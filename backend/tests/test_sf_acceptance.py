"""SF-1.0 acceptance cases, no network or persistent project writes."""

import json
from unittest.mock import Mock
import pytest
from kontur.markets import Choice, PROFILES, build, freeze
from kontur.sector_finance import metrics


def test_two_actual_roots():
    # 01.01.2030, 01.01.2031, 01.01.2032. Both intervals have 365 days.
    f = [0] * 61
    f[36], f[48], f[60] = -100, 230, -132
    for rate in (0.1, 0.2):
        assert abs(-100 + 230 / (1 + rate) - 132 / (1 + rate) ** 2) < 1e-10
    result = metrics(f, 0.1)
    assert result["xirr"] is None and result["reason"] == "Возможны несколько корней"


def test_reversal():
    # First crossing is not sustainable. Recovery at month 4.
    v = metrics([-100, 120, -80, 30, 40] + [0] * 56, 0)
    assert (v["pp"], v["need"], v["npv"]) == (4, 100, 10)
    assert v["roi"] == 0.1 and v["pi"] == 1.1


@pytest.mark.parametrize("key", PROFILES)
def test_budget_snapshots(key):
    # Capture the actual bound JSON before persistence, isolating the demo projects.
    db = Mock()

    def save(version, **changes):
        freeze(db, "demo", version, build(Choice(key=key, finance=changes)))
        params = db.execute.call_args.args[1]
        assert params["v"] == version
        return params["m"]

    original = save("one")
    changed = save("two", payroll=356789, lag=0, equity=1000000)
    assert db.execute.call_args_list[0].args[1]["m"] == original

    def cases(s):
        return [c for p in json.loads(s)["forecast"]["plans"] for c in p["cases"]]

    for a, b in zip(cases(original), cases(changed), strict=True):
        assert a["investment"]["npv"] != b["investment"]["npv"]
        for r, t in zip(a["months"], b["months"], strict=True):
            assert r["revenue"] == t["revenue"] == t["cash"]["receipts"]
            assert t["cash"]["wc"] == 0 and t["cash"]["payroll"] > r["cash"]["payroll"]
        assert b["investment"]["gap"] == max(0, b["investment"]["need"] - 1000000)
