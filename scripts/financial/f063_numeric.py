"""Read-only numerical audit of strict mismatches. No workbook recalculation."""

import hashlib
import json
import math
import struct
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from decimal import Decimal as D, localcontext
from zipfile import ZipFile

from financial_engine.investment import xirr
from financial_engine.operational import column
from financial_engine.primitives import npv
from scripts.financial.f063_verify import ROOT, PREFIX, books, extract, write_private

STRICT = "21a05793e7b45c6c61788420f0775ff0658ca343d4d62e28b96bab720909f05b"
SHEET = "ОФР + ОДДС!"
FORMULAS = {"D53": "NPV(D51/12,D46:BK46)", "D54": "XIRR(D46:BK46,D4:BK4)"}


def require(condition):
    if not condition:
        raise ValueError("inconsistent reference or failed numerical check")


def binary64_key(value):
    require(type(value) is float and math.isfinite(value))
    bits = struct.unpack(">Q", struct.pack(">d", value))[0]
    sign = 1 << 63
    return sign - (bits & (sign - 1)) if bits & sign else sign + bits


def root_check(flows, dates, excel, python, *, portable_xirr=False):
    require(all(a < b for a, b in zip(dates, dates[1:])))
    signs = [v > 0 for v in flows if v]
    require(sum(a != b for a, b in zip(signs, signs[1:])) == 1)
    actual = xirr(flows, dates, 0.1)
    require(min(excel, python) > -1)
    if portable_xirr:
        require(abs(binary64_key(actual) - binary64_key(python)) <= 1 and actual > -1)
    else:
        require(actual == python)
    years = [D((day - dates[0]).days) / 365 for day in dates]
    cash = list(map(D.from_float, flows))

    def terms(rate):
        return [v / (1 + rate) ** t for v, t in zip(cash, years, strict=True)]

    r = D(".1")
    for i in range(100):
        values = terms(r)
        derivative = -sum(t * v for t, v in zip(years, values)) / (1 + r)
        step = sum(values) / derivative
        r -= step
        require(r > -1)
        if abs(step) < D("1e-52"):
            break
    else:
        raise ArithmeticError("Newton did not converge")
    e, p = map(D.from_float, (excel, python))
    re, rp, rn = [sum(terms(v)) for v in (e, p, r)]
    require(abs(rn) < abs(rp) < abs(re) and abs(p - r) < abs(e - r))
    if portable_xirr:
        candidate = D.from_float(actual)
        residual = sum(terms(candidate))
        # One cash-flow sign change after zeros are removed, with ordered dates,
        # gives at most one positive root in daily discount-factor coordinates.
        require(abs(residual) < abs(re) and abs(candidate - r) < abs(e - r))
    return dict(
        root=str(r),
        iterations=i + 1,
        guess=0.1,
        sign_changes=1,
        dates=[d.isoformat() for d in dates],
        residual_excel=str(re),
        residual_python=str(rp),
        residual_newton=str(rn),
        python_root_error=str(abs(p - r)),
        excel_root_error=str(abs(e - r)),
    )


def npv_check(flows, annual, excel, python):
    rate = annual / 12
    require(npv(rate, flows) == python and excel * python > 0)
    factor = 1 + D.from_float(annual) / 12
    cash = list(map(D.from_float, flows))
    direct = sum(v / factor**i for i, v in enumerate(cash, 1))
    reverse = D(0)
    for v in reversed(cash):
        reverse = (reverse + v) / factor
    require(abs(direct - reverse) < D("1e-54"))
    terms = [v / (1 + rate) ** i for i, v in enumerate(flows, 1)]
    forward = backward = 0.0
    for v in terms:
        forward += v
    for v in reversed(terms):
        backward += v
    require(forward == python)

    def bits(x):
        return struct.unpack(">Q", struct.pack(">d", x))[0]

    return dict(
        annual=annual,
        decimal=str(direct),
        reverse_decimal=str(reverse),
        ulp=abs(bits(excel) - bits(python)),
        reverse_sum=backward,
        fsum=math.fsum(terms),
        excel_error=str(D.from_float(excel) - direct),
        python_error=str(D.from_float(python) - direct),
    )


def audit(*, portable_xirr=False):
    if portable_xirr:
        from financial_engine.operational_reference import load_registry

        load_registry(ROOT)
    path = PREFIX.parent / "F-06.3_PARITY_RESULTS.json"
    require(hashlib.sha256(path.read_bytes()).hexdigest() == STRICT)
    rows = json.loads(path.read_text())["entries"]
    cases = {(r["scenario"], r["address"]) for r in rows if r["status"] == "MISMATCH"}
    index = {
        (r["scenario"], r["address"]): r for r in rows if r["address"].startswith(SHEET)
    }
    sources = {name: (p, h, v) for name, p, h, v in books()}
    results = []
    for name, key in sorted(cases):
        cell = key.split("!")[1]
        p, h, v = sources[name]
        with ZipFile(p) as z:
            xml = ET.fromstring(z.read("xl/worksheets/sheet6.xml"))
        require(xml.find(f".//{{*}}c[@r='{cell}']/{{*}}f").text == FORMULAS[cell])
        keys = [SHEET + column(i) + row for row in ("46", "4") for i in range(4, 64)]
        raw = extract(p, keys + [key, SHEET + "D51"], "EXCEL_RECALCULATED", v)
        require(raw["source_sha256"] == h)
        values = raw["values"]
        for k in keys:
            entry = index[name, k]
            require(
                entry["status"] == "EXACT_MATCH"
                and entry["actual"] == values[k]["value"] == entry["expected"]
            )
        row = index[name, key]
        e, a = row["expected"], row["actual"]
        require(
            h == row["reference_sha256"]
            and e == values[key]["value"]
            and row["absolute_difference"] == abs(e - a)
            and row["relative_difference"] == abs(e - a) / abs(e)
        )
        flows = [values[k]["value"] for k in keys[:60]]
        dates = [
            date(1899, 12, 30) + timedelta(days=values[k]["value"]) for k in keys[60:]
        ]
        with localcontext() as ctx:
            ctx.prec = 70
            details = (
                root_check(flows, dates, e, a, portable_xirr=portable_xirr)
                if cell == "D54"
                else npv_check(flows, values[SHEET + "D51"]["value"], e, a)
            )
        results.append(dict(row, flows=flows, formula=FORMULAS[cell], **details))
    return results


def main():
    results = audit()
    write_private(ROOT / "private_reference/f063_numeric.json", results)
    mapping = {(r["scenario"], r["address"]): r for r in results}

    def read(label):
        path = PREFIX.parent / f"F-06.3_{label}.json"
        return path, json.loads(path.read_text())

    path, issues = read("DISCREPANCY_REGISTRY")
    require(len(issues) == len(results) == 27)
    for item in issues:
        r = mapping[item["scenario"], item["address"]]
        item.update(
            finding="CONFIRMED_NUMERICAL_DIFFERENCE",
            financial_approval=False,
            evidence="private_reference/f063_numeric.json",
            excel_internal_algorithm="UNCONFIRMED",
        )
        if "ulp" in r:
            item["ulp"] = r["ulp"]
        else:
            item["unique_root"] = True
    path.write_text(json.dumps(issues, ensure_ascii=False, indent=2) + "\n")
    path, cov = read("FORMULA_COVERAGE")
    for k, reason in {
        "Финансирование и Налоги!D14": "ARRAY_COERCION_AND_ERROR_SEMANTICS",
        SHEET + "D53": "FLOAT_ORDER_DIFFERENCE",
        SHEET + "D54": "ITERATION_DIFFERENCE_AND_LIMITED_ROOT_DOMAIN",
        SHEET + "D55": "MIXED_ERROR_AND_MATCH_SEMANTICS",
    }.items():
        require(cov[k]["status"] == "PARTIALLY_IMPLEMENTED")
        cov[k]["limitation"] = reason
    path.write_text(json.dumps(cov, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
