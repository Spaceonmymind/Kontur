from collections import Counter
from decimal import Decimal
import pytest
from scripts.financial.f063_numeric import audit


@pytest.fixture(scope="module")
def checked(pytestconfig):
    return audit(portable_xirr=pytestconfig.getoption("--portable-xirr"))


def test_all_xirr_residuals(checked):
    cases = [x for x in checked if "root" in x]
    assert len(cases) == 10
    for case in cases:
        assert case["sign_changes"] == 1 and len(case["dates"]) == 60
        assert (
            abs(Decimal(case["residual_newton"]))
            < abs(Decimal(case["residual_python"]))
            < abs(Decimal(case["residual_excel"]))
        )


def test_all_npv_ulps(checked):
    cases = [x for x in checked if "ulp" in x]
    assert len(cases) == 17
    assert set(Counter(x["ulp"] for x in cases)) == {1, 2, 3}


def test_strict_mismatches_preserved(checked):
    assert len(checked) == 27
    assert all(
        x["status"] == "MISMATCH"
        and x["absolute_difference"] > 0
        and x["relative_difference"] > 0
        for x in checked
    )
