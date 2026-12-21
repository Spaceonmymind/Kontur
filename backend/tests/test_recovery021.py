"""Fresh operands for the reference model, not an Excel-derived baseline."""

import os
import time
from uuid import uuid4
from test_f064 import lab as clean_lab, post  # noqa: F401
from sqlalchemy import text
from pathlib import Path
from types import SimpleNamespace
import pytest
from kontur import clean_inputs as c
from kontur.finance_adapter import bundle, snapshot, calculate
from kontur.calculation_service import reference_lab

PATH = Path(__file__).resolve().parents[2] / "private_reference/f064.json"
if not PATH.exists():
    PATH = Path("/inputs.json")
settings = SimpleNamespace(
    environment="test", research_experiments_enabled=True, research_bundle=PATH
)
cases = ("one", "three", "loss", "delay", "free", "no_sales", "usn_sales", "usn_profit")


def sample(name):
    assert name in cases
    data, _ = bundle(PATH)
    _, required = c.layout(data)
    values = {}
    for k in required:
        sheet, cell = k.split("!")
        if sheet == "ФОТ":
            if cell.startswith(("D", "E")):
                # One architect and one director, all other roles explicitly unused.
                values[k] = {"D18": 1, "E18": 157000, "D9": 1, "E9": 115000}.get(cell, 0)
            else:
                values[k] = 1 if cell[1:] == "17" or cell[2:] == "17" else 0
        if sheet == "ОФР + ОДДС":
            values[k] = 0  # no extra cash flows
    values[c.REPORT + "D51"] = 0.18
    values.update(
        {c.PLAN + "D9": 47118, c.PLAN + "H4": 60, c.PLAN + "H5": 20 if name == "delay" else 5}
    )
    for i in range(7, 15):
        values[c.CAPEX + "C" + str(i)] = 2 if i == 7 else 0
        values[c.CAPEX + "D" + str(i)] = 210000 if i == 7 else 0
        values[c.CAPEX + "E" + str(i)] = 48
    for i in (9, 10, 11, 12, 15, 16, 17, 18, 19, 22, 23, 24, 25, 26, 27, 28):
        values[c.SALES + "D" + str(i)] = {9: 23000, 11: 6000, 12: 42000, 22: 12, 23: 7}.get(i, 0)
    for cell, v in dict(
        D36=0 if name == "no_sales" else 600,
        E36=90 if name == "three" else 0,
        F36=20 if name == "three" else 0,
        E40=2400 if name == "three" else 0,
        F40=8200 if name == "three" else 0,
        D39={"loss": -0.65, "free": -1}.get(name, 0.8),
        D41=0,
    ).items():
        values[c.SALES + cell] = v
    values[c.FUND + "D15"] = 0.13
    values[c.FUND + "D27"] = {
        "usn_sales": "УСН доходы",
        "usn_profit": "УСН доходы минус расходы",
    }.get(name, "ОСН")
    return c.Inputs(
        contract=c.VERSION, origin="synthetic", status="proposed", source=name, operands=values
    )


def run(name):
    a = sample(name)
    snap = snapshot(settings, "p", "v", "s", c.CASE, 1, 1, a)
    result = calculate(settings, snap)
    return snap, result


@pytest.mark.parametrize("name", cases)
def test_independent_inputs(name):
    from financial_engine.operational import column

    snap, result = run(name)
    data, _ = bundle(PATH)
    fixed, required = c.layout(data)
    assert set(snap["parameters"]) == fixed.keys() | required
    # Mutating every reference operand cannot affect even one resulting input.
    poison = {"cases": {"baseline": {"parameters": dict.fromkeys(snap["parameters"], "POISON")}}}
    assert c.apply(poison, sample(name)) == snap["parameters"]
    formulas = {r["address"]: r["value"] for r in result["trace"]}
    trace = snap["parameters"] | formulas
    assert len(formulas) == 6674 and trace[c.CAPEX + "F15"] == 420000
    assert len(result["series"]) == 60
    if name == "no_sales":
        assert result["metrics"]["NPV"]["error"] == "DIVISION_BY_ZERO"
        assert any(e["address"] == c.SALES + "D37" for e in result["errors"])
        assert result["metrics"]["PP"]["error"] == "NO_SOLUTION"
        return
    assert trace[c.FUND + "D14"] < 0
    for j in range(60):
        col = column(4 + j)

        def value(row):
            return trace[c.REPORT + col + str(row)]

        assert value(9) >= 0 and value(10) < 0 and value(24) < 0
        assert value(16) == value(13) + value(14)
        if col == "N":
            assert trace[c.FUND + "N35"] is None and value(14) == 0
        else:
            assert value(14) == -trace[c.FUND + col + "35"]
        assert value(35) == sum(value(i) for i in (36, 37, 38))
        assert value(46) == value(21) + value(22) + value(31) + value(32)
        assert value(44) == value(21) + value(22) + value(31) + value(32) + value(35) + value(39)
        assert trace[c.FUND + col + "37"] == snap["parameters"][c.FUND + "D27"]
        assert (value(21) > 0) == (name != "free" and j + 1 >= snap["parameters"][c.PLAN + "H5"])
    for row, k in enumerate(("NPV", "XIRR", "PP", "ROI", "PI", "FCF"), 53):
        m = result["metrics"][k]
        assert m["value"] == trace[c.REPORT + "D" + str(row)]
        if k not in {"PP", "XIRR"}:
            assert m["error"] is None
    assert (result["metrics"]["NPV"]["value"] > 0) == (name not in {"free", "loss", "delay"})
    assert result["metrics"]["PP"]["value"] == dict(
        one=17, three=10, usn_sales=11, usn_profit=11
    ).get(name)
    assert result["metrics"]["XIRR"]["error"] == (
        None
        if name == "three"
        else "NO_SOLUTION"
        if name in {"free", "loss"}
        else "UNCONFIRMED_METHODOLOGY"
    )


@pytest.mark.parametrize(
    "address",
    [
        c.SALES + "D36",
        c.CAPEX + "C10",
        c.STAFF + "E18",
        c.STAFF + "H17",
        c.SALES + "D22",
        c.FUND + "D15",
        c.REPORT + "D37",
    ],
)
def test_missing_is_not_zero(address):
    a = sample("one")
    del a.operands[address]
    with pytest.raises(c.Incomplete) as err:
        snapshot(settings, "p", "v", "s", c.CASE, 1, 1, a)
    assert err.value.missing == [address]


def test_gate():
    s = SimpleNamespace(
        environment="test",
        reference_fixtures_enabled=False,
        prototype_finance_enabled=False,
        live_ai_polza_key=None,
    )
    assert not reference_lab(s)
    s.reference_fixtures_enabled = True
    assert reference_lab(s)
    s.prototype_finance_enabled = True
    assert not reference_lab(s)
    s.prototype_finance_enabled = False
    s.environment = "development"
    assert not reference_lab(s)


def test_wrong_origin_or_formula():
    with pytest.raises(ValueError):
        c.Inputs.model_validate(dict(sample("one").model_dump(), origin="template"))
    bad = sample("one")
    bad.operands[c.SALES + "D40"] = 123
    with pytest.raises(ValueError):
        c.apply(bundle(PATH)[0], bad)


@pytest.mark.integration
@pytest.mark.skipif(
    not os.getenv("F064_HASHES"), reason="requires migrated isolated F064 DB and RQ"
)
def test_clean_launch(clean_lab, monkeypatch):  # noqa: F811
    x = clean_lab
    # The fixture has already run the attested controls. New project, reference off.
    monkeypatch.setattr(x.app.state.settings, "reference_fixtures_enabled", False)
    pid = post(x.a, "projects", dict(name="Synthetic IFTP clean")).json()["id"]
    root = f"projects/{pid}"
    sid = post(x.a, root + "/scenarios", dict(name="clean")).json()["id"]
    vid = post(x.a, root + "/versions", dict(revision=2)).json()["id"]
    path = root + "/calculations"
    assert post(x.a, path + "/research", dict(case="baseline", version_id=vid)).status_code == 422
    body = dict(version_id=vid, scenario_id=sid, assumptions=sample("three").model_dump())
    original = body["assumptions"]["operands"].pop(c.SALES + "E40")
    bad = post(x.a, path + "/experiments", body)
    assert bad.status_code == 422 and bad.json()["state"] == "INSUFFICIENT_DATA"
    with x.engine.connect() as conn:
        assert (
            conn.execute(
                text("SELECT count(*) FROM calculation_jobs WHERE project_id=:p"), {"p": pid}
            ).scalar()
            == 0
        )
    body["assumptions"]["operands"][c.SALES + "E40"] = original
    key = str(uuid4())
    response = post(x.a, path + "/experiments", body, key)
    assert response.status_code == 202, response.text
    jid = response.json()["id"]
    assert post(x.a, path + "/experiments", body, key).json()["id"] == jid
    for _ in range(160):
        state = x.a.get(path + "/" + jid).json()["state"]
        if state not in {"WAITING", "RUNNING"}:
            break
        time.sleep(0.2)
    assert state == "SUCCEEDED"
    r = x.a.get(path + "/experiments/" + jid + "/saved").json()
    assert r["assumptions"] == body["assumptions"]
    assert r["metrics"] == run("three")[1]["metrics"]
    assert len(r["periods"]) == 60
    print("CLEAN_PROOF", pid, jid, state, r["digest"])


def test_excel_array_probes():
    from financial_engine.errors import CalculationError, ErrorCode
    from financial_engine.statements import payback_match
    from financial_engine.financing import funding_prefix_before_positive

    def error(code, literal):
        return CalculationError(code, literal)

    for failure in [
        error(ErrorCode.DIVISION_BY_ZERO, "#DIV/0!"),
        error(ErrorCode.INVALID_VALUE, "#VALUE!"),
        error(ErrorCode.CALCULATION_ERROR, "#REF!"),
        error(ErrorCode.CALCULATION_ERROR, "#NUM!"),
        error(ErrorCode.NO_SOLUTION, "#N/A"),
    ]:
        assert funding_prefix_before_positive([-2, failure, 4]) == failure
        assert payback_match([-2, failure, 4], "D55") == 3
        assert funding_prefix_before_positive([2, failure]) == 0
        assert payback_match([2, failure], "D55") == 1
        assert payback_match([-2, failure, 0], "D55").message == "#N/A"
    for v in ["text", "", "-5", False, True]:
        assert funding_prefix_before_positive([-2, v, -3, 4]) == -2
        assert payback_match([-2, v, -3, 4], "D55") == 2
    assert funding_prefix_before_positive([-2, None, -3, 4]) == -5
    assert payback_match([-2, None, -3, 4], "D55") == 4
    assert payback_match([-1, 1, 1.00001], "D55") == 3
    assert payback_match([-1, 0, 1], "D55").message == "#N/A"
    assert payback_match([-1] * 59 + [3], "D55") == 60
    assert (
        payback_match([error(ErrorCode.MISSING_INPUT, "missing"), 3], "D55").code
        == ErrorCode.UNCONFIRMED_METHODOLOGY
    )
