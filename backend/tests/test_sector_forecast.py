from copy import deepcopy
import pytest

from kontur.markets import build, Choice, PROFILES
from kontur.sector_forecast import project


def base(**overrides):
    return project(build(Choice(key="ai_agents", overrides=overrides)))["plans"][0]["cases"][1]


def test_customer_task_price_and_cost():
    s = base()
    t = s["months"][0]
    assert t["units"] == pytest.approx(2.8)
    assert t["counts"]["Все задачи"] == pytest.approx(11200)
    assert t["counts"]["Платные задачи"] == pytest.approx(10080)
    assert t["income"]["Внедрения"] == pytest.approx(420000)
    assert t["cost"] == pytest.approx(3920)
    assert s["years"][0]["income"]["Внедрения"] == pytest.approx(33.6 * 150000)
    assert base(PAM_UNITS_INPUT=50000)["years"][0]["units"] == pytest.approx(16.8)
    more = base(AI_TASKS_AGENT_MONTH=4000)["months"][0]
    assert more["cost"] == pytest.approx(2 * t["cost"])
    assert more["income"]["Внедрения"] == t["income"]["Внедрения"]
    price = base(AI_PRICE_PAID_TASK=2)["months"][0]
    assert price["income"]["Задачи"] == pytest.approx(2 * t["income"]["Задачи"])
    assert price["cost"] == t["cost"]
    loss = base(AI_VAR_COST_ALL_TASK=10, AI_IMPLEMENTATION_FEE=0)
    assert all(r["profit"] < 0 for r in loss["years"])
    free = base(AI_PAID_TASK_SHARE=0)["months"][0]
    assert free["cost"] == t["cost"] and free["income"]["Задачи"] == 0


@pytest.mark.parametrize("key", PROFILES)
def test_forecast(key):
    source = deepcopy(build(Choice(key=key)))
    frozen = deepcopy(source)
    model = project(source)
    assert source == frozen
    for plan in model["plans"]:
        assert len(plan["cases"]) == 3
        assert plan["cases"][0]["months"][0]["units"] == 0
        for c in plan["cases"]:
            assert len(c["months"]) == 60 and len(c["years"]) == 5
            for i, y in enumerate(c["years"]):
                months = c["months"][12 * i : 12 * i + 12]
                for k in ("revenue", "cost", "profit"):
                    assert y[k] == pytest.approx(sum(t[k] for t in months))
                assert y["profit"] == pytest.approx(y["revenue"] - y["cost"])
                assert "NPV" not in y
                if key in ("edtech", "govtech_finance"):
                    assert y["units"] == pytest.approx(sum(t["units"] for t in months))
                else:
                    assert y["units"] == pytest.approx(months[-1]["units"])
    if key == "data_api":
        assert len(model["plans"]) == 2
        assert all(len(p["cases"][1]["years"][0]["income"]) == 1 for p in model["plans"])
    if key == "govtech_finance":
        y = model["plans"][0]["cases"][1]["years"][0]
        assert y["revenue"] < y["counts"]["Контрактование, ₽ (оценка)"]
    source["fields"]["SALES_CAPACITY"]["unit"] = "₽"
    with pytest.raises(ValueError):
        project(source)
