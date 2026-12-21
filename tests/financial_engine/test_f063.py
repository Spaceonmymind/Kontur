import ast
import math
from datetime import date, timedelta
from graphlib import TopologicalSorter
import pytest
from financial_engine.errors import CalculationError, ErrorCode
from financial_engine.finance_reference import research_result
from financial_engine.financing import (
    funding_prefix_before_positive,
    reference_tax_regime_and_rate,
)
from financial_engine.investment import xirr
from financial_engine.operational import column
from scripts.financial.f062_verify import ROOT, BOOK, REFERENCE_SHA256
from scripts.financial.f063_verify import books, outcome, extract


@pytest.mark.parametrize(
    "series,total",
    [
        ([1, -3], 0),
        ([-2, 0, -1, 2], -3),
        ([-2, -1], -3),
        ([None, "", 0], 0),
        ([-1] * 59 + [1], -59),
    ],
)
def test_prefix(series, total):
    assert funding_prefix_before_positive(series) == total


def test_array_error():
    error = CalculationError(ErrorCode.DIVISION_BY_ZERO, "#DIV/0!")
    assert funding_prefix_before_positive([-1, error, 2]) == error


@pytest.mark.parametrize(
    "sales,rate",
    [
        (0, 0),
        (20000000, 0),
        (20000001, 0.05),
        (28825000, 0.05),
        (28825001, 0.07),
        (518849999, 0.07),
        (518850000, 0.07),
        (518850001, 0.22),
    ],
)
def test_threshold(sales, rate):
    for mode in ("УСН доходы", "УСН доходы минус расходы"):
        assert reference_tax_regime_and_rate(sales, mode) == (
            mode if sales < 518850000 else "ОСН",
            rate,
        )
    assert reference_tax_regime_and_rate(sales, "ОСН") == ("ОСН", 0.22)


START = date(2023, 1, 1)


@pytest.mark.parametrize("guess", [-0.99, 0, 0.1, 10])
@pytest.mark.parametrize("days,end", [(365, 110), (731, 121), (365, 1), (365, 1000000)])
def test_analytic_root(guess, days, end):
    rate = xirr([-100, end], [START, START + timedelta(days=days)], guess)
    assert math.isclose(1 + rate, (end / 100) ** (365 / days), rel_tol=1e-12)


@pytest.mark.parametrize("flows", [[0, 0], [1, 2], [-1, -2]])
def test_no_root(flows):
    assert xirr(flows, [START, date(2024, 1, 1)]).code == ErrorCode.NO_SOLUTION


def test_two_roots():
    for guess in (0.09, 0.21):
        assert (
            xirr(
                [-100, 230, -132],
                [START + timedelta(days=i * 365) for i in range(3)],
                guess,
            ).code
            == ErrorCode.UNCONFIRMED_METHODOLOGY
        )


def test_invalid():
    assert (
        xirr([-1, math.inf], [START, date(2024, 1, 1)]).code == ErrorCode.INVALID_VALUE
    )
    assert xirr([-1, 2], [START, START], -1).code == ErrorCode.INVALID_VALUE


def test_graph_and_determinism():
    r = research_result(ROOT, BOOK, REFERENCE_SHA256)
    assert r == research_result(ROOT, BOOK, REFERENCE_SHA256)
    assert (
        r.model_version
        and not r.production_approved
        and r.input_sha256 == REFERENCE_SHA256
    )
    assert len(r.addresses) == 6674
    graph = {
        k: set(v.dependencies) & r.addresses.keys() for k, v in r.addresses.items()
    }
    assert len(tuple(TopologicalSorter(graph).static_order())) == 6674
    assert all(v.rule_id and v.expression for v in r.addresses.values())
    s = "ОФР + ОДДС!"
    flow = [r.addresses[s + column(i) + "46"].value for i in range(4, 64)]
    dates = [r.addresses[s + column(i) + "4"].value for i in range(4, 64)]
    rate = r.addresses[s + "D54"].value
    assert abs(
        math.fsum(v / (1 + rate) ** ((d - dates[0]) / 365) for d, v in zip(dates, flow))
    ) < 1e-11 * sum(map(abs, flow))


@pytest.mark.parametrize(
    "name", ["baseline", "below", "equal", "above", "month2", "month3", "month3_usn"]
)
def test_excel(name):
    _, p, h, version = next(b for b in books() if b[0] == name)
    data = research_result(ROOT, p, h, version).addresses
    keys = [
        k for k in data if k.startswith(("Финансирование и Налоги!", "ОФР + ОДДС!"))
    ]
    assert len(keys) == 2529
    ref = extract(p, keys, "EXCEL_RECALCULATED", version)["values"]
    for k in keys:
        comparison = outcome(data[k].value, ref[k])
        if comparison["status"] == "MISMATCH" and k in (
            "ОФР + ОДДС!D53",
            "ОФР + ОДДС!D54",
        ):
            assert comparison["absolute_difference"] > 0
        else:
            assert comparison["status"] in ("EXACT_MATCH", "ERROR_MATCH"), (
                name,
                k,
                comparison,
            )


def test_no_reference_io():
    for name in ("financing", "statements", "investment"):
        tree = ast.parse((ROOT / f"financial_engine/{name}.py").read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert node.module not in (
                    "extract_xlsx",
                    "finance_reference",
                    "operational_reference",
                )
            if isinstance(node, ast.Name):
                assert node.id not in ("open", "extract", "expected", "scenario_id")


def test_compare_types():
    assert (
        outcome(False, dict(cell_type="n", value=0, cache_present=True))["status"]
        == "MISMATCH"
    )


def test_cache_independence(monkeypatch):
    from financial_engine import finance_reference, operational_reference

    formulas, _ = operational_reference.load_registry(ROOT)
    baseline = research_result(ROOT, BOOK, REFERENCE_SHA256)

    def checked_extract(path, addresses, *args):
        assert not formulas.intersection(addresses)
        raw = extract(path, addresses, *args)
        if "Финансирование и Налоги!D15" in addresses:
            raw["values"]["Финансирование и Налоги!D15"]["value"] += 0.01
        return raw

    for module in (finance_reference, operational_reference):
        monkeypatch.setattr(module, "extract", checked_extract)
    changed = research_result(ROOT, BOOK, REFERENCE_SHA256)
    assert changed.addresses != baseline.addresses
    assert (
        changed.addresses["Финансирование и Налоги!D14"]
        == baseline.addresses["Финансирование и Налоги!D14"]
    )


@pytest.mark.parametrize(
    "name", ["invalid_text", "horizon_6", "zero_values", "rate0", "rate1"]
)
def test_array_edges(name):
    _, p, h, version = next(b for b in books() if b[0] == name)
    result = research_result(ROOT, p, h, version)
    keys = ["Финансирование и Налоги!D14", "ОФР + ОДДС!D55", "ОФР + ОДДС!D54"]
    expected = extract(p, keys, "EXCEL_RECALCULATED", version)["values"]
    for k in keys:
        assert outcome(result.addresses[k].value, expected[k])["status"] in {
            "ERROR_MATCH",
            "EXACT_MATCH",
        }


@pytest.mark.parametrize(
    "amount", [19999999, 20000000, 20000001, 28824999, 28825000, 28825001]
)
def test_excel_calendar(amount):
    _, p, h, version = next(b for b in books() if b[0] == "rate" + str(amount))
    data = research_result(ROOT, p, h, version).addresses
    keys = [
        "Финансирование и Налоги!" + c + str(row)
        for c in ["D", "O", "P"]
        for row in (11, 37, 38)
    ]
    ref = extract(p, keys, "EXCEL_RECALCULATED", version)["values"]
    assert data[keys[0]].value == amount
    assert data[keys[2]].value == data[keys[-1]].value
    for k in keys:
        assert outcome(data[k].value, ref[k])["status"] == "EXACT_MATCH"
