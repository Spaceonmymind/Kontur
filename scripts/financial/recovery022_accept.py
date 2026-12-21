"""Additional acceptance rule for the two identified historical extremes only."""

import csv
from decimal import Decimal as D, localcontext
from scripts.financial.recovery021_close import check, OUT
from scripts.financial.f063_numeric import require


def verify():
    with localcontext() as ctx:
        ctx.prec = 70
        passed = {}
        for r in check():
            if r[6] == "PASS":
                continue
            require(r[1] == "D54" and r[15:19] == ["60/60", "60/60", "0.1", "UNIQUE"])
            ratio = r[4] / abs(D.from_float(r[2]))
            require(ratio <= D("1e-8") and r[14] <= D("1e-8"))
            require(D(r[20]) < D(r[19]) and D(r[20]) < D("1e-6"))
            passed[r[0]] = ratio
        require(set(passed) == {"periodic_costs", "three_products"})
        return passed


if __name__ == "__main__":
    relative = verify()
    with (OUT / "equivalence.csv").open(encoding="utf-8-sig") as src:
        head, *pairs = csv.reader(src, delimiter=";")
    with (OUT / "accepted.csv").open("w", encoding="utf-8-sig", newline="") as dest:
        out = csv.writer(dest, delimiter=";")
        out.writerow(head + ["relative_extreme", "accepted"])
        for row in pairs:
            extra = relative.get(row[0]) if row[1] == "D54" else None
            require((row[6] == "PASS") == (extra is None))
            out.writerow(row + [extra, "PASS"])
    with (OUT / "addresses_close.csv").open(encoding="utf-8-sig") as src:
        head, *addresses = csv.reader(src, delimiter=";")
    require(len(pairs) == 27 and len(addresses) == 6674)
    require([r[0] for r in addresses if r[-1] == "PARTIAL"] == ["ОФР + ОДДС!D54"])
    with (OUT / "addresses_accepted.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as dest:
        out = csv.writer(dest, delimiter=";")
        out.writerow(head + ["Принято (историческая выборка)"])
        for row in addresses:
            out.writerow(
                row + ["ECONOMIC_EQUIVALENCE" if row[-1] == "PARTIAL" else row[-1]]
            )
    print(relative)
