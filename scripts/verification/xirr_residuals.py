from xml.etree import ElementTree as E
from zipfile import ZipFile
from pathlib import Path
from math import fsum
import json
import sys

folder = Path(sys.argv[1])


def vals(p):
    with ZipFile(p) as z:
        return {
            c.get("r"): c.findtext("{*}v")
            for c in E.fromstring(z.read("xl/worksheets/sheet6.xml")).iterfind(
                ".//{*}c"
            )
        }


def col(i):
    return (col((i - 1) // 26) if i > 26 else "") + chr(65 + (i - 1) % 26)


out = {}
for tag in sys.argv[2:]:
    for i in range(3):
        k = tag + str(i)
        a = vals(folder / (k + ".xlsx"))
        b = vals(folder / (k + "-recalc.xlsx"))

        def seq(row):
            return [float(a[col(c) + str(row)]) for c in range(4, 64)]

        dates = seq(4)
        cf = seq(46)
        assert all(
            float(a[col(c) + str(row)]) == float(b[col(c) + str(row)])
            for c in range(4, 64)
            for row in [4, 46]
        )
        assert float(a["D51"]) == float(b["D51"])
        rates = [float(x["D54"]) for x in (a, b)]

        def residual(r):
            return fsum(
                v / (1 + r) ** ((d - dates[0]) / 365) for v, d in zip(cf, dates)
            )

        out[k] = dict(
            dates_equal=True,
            flows_equal=True,
            discount_equal=True,
            sign_changes=sum(x * y < 0 for x, y in zip(cf, cf[1:])),
            engine_residual_rub=residual(rates[0]),
            excel_residual_rub=residual(rates[1]),
        )

(folder / "residuals.json").write_text(json.dumps(out, indent=2))
