import io
import zipfile
from unittest.mock import Mock
import pytest
from fastapi import HTTPException
from kontur import markets
from kontur.sector_product import checked, refresh, catalog
from kontur.sector_forecast import workbook


def test_project_hypotheses_and_user_priority():
    m = markets.build(markets.Choice(key="ai_agents", finance={"capex": 2400000}))
    inputs = catalog(m)
    price = next(k for k, (key, *_) in inputs.items() if key == "AI_PRICE_PAID_TASK")

    def item(k, v):
        return dict(
            key=k,
            value=v,
            unit=inputs[k][2],
            basis="Иллюстративная оценка",
            origin="hypothesis",
            low=0,
            high=v,
        )

    proposed = checked(
        m,
        [
            item("sf_capex", 1740000),
            item("sf_payroll", 380000),
            item("sf_launch", 3),
            item(price, 3),
        ],
    )
    assert not checked(
        m,
        [
            item("sf_launch", 1.5),
            dict(item("sf_capex", 1), unit="шт."),
            item(price, 5),
            item(price, 4),
        ],
    )
    out = refresh(m, proposed, "analysis")
    markets.freeze(Mock(), "p", "v", out)
    assert "capex" not in out["advice"]
    c = out["forecast"]["plans"][0]["cases"][1]
    assert c["investment"]["capex"] == 2400000
    assert c["months"][0]["cash"]["payroll"] == 380000
    assert c["months"][1]["units"] == 0
    assert c["months"][2]["income"]["Задачи"] == pytest.approx(
        c["months"][2]["counts"]["Платные задачи"] * 3
    )
    assert not m["choice"]["overrides"]


@pytest.mark.parametrize("key", markets.PROFILES)
def test_staff_and_formula_file(key):
    pytest.importorskip("xlsxwriter")
    staff = [dict(role="Разработка", count=2, salary=180000, start=2)]
    m = markets.build(markets.Choice(key=key, staff=staff, finance={"clients": 1}))
    markets.freeze(Mock(), "p", "v", m)
    for plan in m["forecast"]["plans"]:
        s = plan["cases"][1]
        assert s["months"][0]["cash"]["payroll"] == 0
        assert s["months"][1]["cash"]["payroll"] == 360000
        assert s["years"][0]["units"] == 1
    book = workbook(m, "=invalid", 2)
    with zipfile.ZipFile(io.BytesIO(book)) as z:
        assert z.read("xl/worksheets/sheet4.xml").count(b"<f>") > 1000
        assert len([n for n in z.namelist() if n.startswith("xl/charts/chart")]) == 3 * len(
            m["forecast"]["plans"]
        )
        assert b"<f>invalid" not in z.read("xl/worksheets/sheet1.xml")
    with pytest.raises(HTTPException):
        markets.build(markets.Choice(key=key, staff=staff, finance={"payroll": 10}))
    with pytest.raises(HTTPException):
        markets.build(markets.Choice(key=key, finance={"clients": 10**11}))
