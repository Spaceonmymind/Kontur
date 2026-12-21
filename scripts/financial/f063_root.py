"""Independent Newton check at 50 decimal digits, only for the baseline."""

from decimal import Decimal as D, localcontext
from datetime import date, timedelta
from financial_engine.operational import column
from financial_engine.finance_reference import research_result
from financial_engine.extract_xlsx import extract
from scripts.financial.f062_verify import ROOT, BOOK, REFERENCE_SHA256, write_private


def evidence():
    results = research_result(ROOT, BOOK, REFERENCE_SHA256).addresses
    sheet = "ОФР + ОДДС!"
    addr = sheet + "D54"
    rate = results[addr].value
    excel = extract(BOOK, [addr], "EXCEL_RECALCULATED", "16.93")["values"][addr][
        "value"
    ]
    flows = [results[sheet + column(i) + "46"].value for i in range(4, 64)]
    dates = [
        date(1899, 12, 30) + timedelta(days=results[sheet + column(i) + "4"].value)
        for i in range(4, 64)
    ]
    with localcontext() as ctx:
        ctx.prec = 50
        terms = [
            (D.from_float(v), D((d - dates[0]).days) / 365)
            for v, d in zip(flows, dates, strict=True)
        ]

        def pv(r):
            return sum(v / (1 + r) ** t for v, t in terms)

        root = D("0.1")
        for step in range(100):
            derivative = sum(-v * t / (1 + root) ** (t + 1) for v, t in terms)
            delta = pv(root) / derivative
            root -= delta
            if abs(delta) < D("1e-42"):
                break
        else:
            raise ArithmeticError("Newton did not converge")
        return dict(
            formula=results[addr].expression,
            dates=[d.isoformat() for d in dates],
            flows=flows,
            excel=excel,
            python=rate,
            newton=str(root),
            iterations=step + 1,
            residual_excel=str(pv(D.from_float(excel))),
            residual_python=str(pv(D.from_float(rate))),
            residual_newton=str(pv(root)),
        )


if __name__ == "__main__":
    write_private(ROOT / "private_reference/f063_xirr.json", evidence())
