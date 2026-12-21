"""Offline acceptance overlay. Never write into the strict reference data."""

import csv
from decimal import Decimal as D, localcontext

from scripts.financial.f063_numeric import ROOT, audit, require

OUT = ROOT / "docs/audit/F-RECOVERY-02.1"


def check():
    with (OUT / "numeric.csv").open(encoding="utf-8-sig") as src:
        old = {(r[0], r[2]): r for r in list(csv.reader(src, delimiter=";"))[1:]}
    rows = []
    for r in audit():
        cell = r["address"].split("!")[-1]
        name = r["scenario"]
        prev = old.pop((name, cell))
        e, p = r["expected"], r["actual"]
        require((e, p) == tuple(map(float, prev[3:5])) and prev[9] == "MISMATCH")
        delta = abs(D.from_float(e) - D.from_float(p))
        row = [name, cell, e, p, delta, "MISMATCH"]
        if cell == "D53":
            ref = D(r["decimal"])
            require(max(abs(D.from_float(v) - ref) for v in (p, e)) <= D("0.01"))
            row.extend(["PASS" if delta <= D("0.01") else "FAIL", ref, r["ulp"]])
        else:
            require(cell == "D54" and len(r["dates"]) == len(r["flows"]) == 60)
            require(r["guess"] == 0.1 and r["sign_changes"] == 1)
            scale = sum(abs(D.from_float(v)) for v in r["flows"])
            a, b = D(r["residual_excel"]), D(r["residual_python"])
            require(scale > 0 and D(r["root"]) > -1)
            ok = delta <= D("1e-6") and abs(b) / scale <= D("1e-8")
            row.extend(
                [
                    "PASS" if ok else "FAIL",
                    r["root"],
                    "",
                    delta * 100,
                    a,
                    b,
                    scale,
                    abs(a) / scale,
                    abs(b) / scale,
                    "60/60",
                    "60/60",
                    "0.1",
                    "UNIQUE",
                    r["excel_root_error"],
                    r["python_root_error"],
                ]
            )
        rows.append(row)
    require(not old and len(rows) == 27 and sum(x[1] == "D53" for x in rows) == 17)
    return rows


if __name__ == "__main__":
    with localcontext() as ctx:
        ctx.prec = 70
        rows = check()
    header = (
        "scenario address Excel F06 abs_delta strict equivalent Decimal_reference "
        "NPV_ULP delta_pp XNPV_Excel XNPV_F06 sum_abs_flows norm_Excel norm_F06 "
        "dates_equal flows_equal guess root Excel_to_root F06_to_root"
    ).split()
    with (OUT / "equivalence.csv").open("w", encoding="utf-8-sig", newline="") as dest:
        writer = csv.writer(dest, delimiter=";")
        writer.writerow(header)
        for row in rows:
            writer.writerow(row + [""] * (len(header) - len(row)))
            print(row[0], row[1], row[6])
    by_address = {}
    for row in rows:
        by_address.setdefault("ОФР + ОДДС!" + row[1], []).append(row[6])
    with (OUT / "addresses.csv").open(encoding="utf-8-sig") as src:
        head, *items = csv.reader(src, delimiter=";")
    require(len(items) == len({r[0] for r in items}) == 6674)
    for item in items:
        verdicts = by_address.get(item[0], [])
        require(len(verdicts) == int(item[5]))
        item.append(
            ("PARTIAL" if "FAIL" in verdicts else "ECONOMIC_EQUIVALENCE")
            if verdicts
            else item[2]
        )
    with (OUT / "addresses_close.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as dest:
        writer = csv.writer(dest, delimiter=";")
        writer.writerow(head + ["CLOSE (исторические сравнения)"])
        writer.writerows(items)
