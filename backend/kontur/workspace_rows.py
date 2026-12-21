"""Read-only presentation of a verified IFTP-2.1 snapshot and its stored trace."""

from datetime import date, timedelta
from math import fsum, isclose
import re

from financial_engine.operational import column
from financial_engine.operational_model import run_operational_research
from . import clean_inputs as c

STOCK = {
    "buyer_price",
    "debt",
    "unpaid",
    "liability",
    "vat_balance",
    "book",
    "gap",
    "45",
    "47",
    "people",
    "active_clients",
    "active_contracts",
    "advance",
    "receivable",
}
MONEY = {"invoice", "revenue", "direct", "cash", "advance", "receivable"}


def aggregate(rows):
    out = {}
    for key in rows[0]:
        if key in {"period", "4"}:
            continue
        vals = [r.get(key) for r in rows]
        if key in STOCK:
            out[key] = vals[-1]
        elif key != "margin":
            out[key] = None if None in vals else fsum(vals)
    if "gross" in out:
        out["margin"] = (
            out["gross"] / out.get("recognized", out["revenue"])
            if out.get("recognized", out["revenue"])
            else None
        )
    return out


def series(rows):
    return dict(
        months=rows,
        years=[
            dict(aggregate(rows[i : i + 12]), period=f"Год {1 + i // 12}")
            for i in range(0, len(rows), 12)
        ],
        total=aggregate(rows),
    )


def project_rows(data, raw, trace):
    # Same fixed structural constants and staff calendar as the clean adapter.
    # Only use the original operational subgraph for detail omitted from the trace.
    p = raw["proposals"]
    plan = p["A-06"]
    fixed, _ = c.layout(data)
    values = fixed | raw["inputs"]["operands"] | raw["calendar"] | {c.PLAN + "H5": plan["launch"]}
    rules = {
        k: r
        for k, r in data["records"].items()
        if k not in raw["calendar"]
        and not (k.startswith(c.SALES) and int(re.search(r"\d+", k)[0]) >= 22)
    }
    from financial_engine.monetization import CALENDAR_VERSION, insurance_tail
    from financial_engine.profile22 import VERSION

    modern = raw.get("method") == VERSION
    if modern or raw.get("method") == CALENDAR_VERSION:
        values, rules = insurance_tail(values, rules)
    cells = run_operational_research(values, rules).addresses
    positions = p["A-08"]["positions"]
    indices = sorted(int(k.split("!D")[1]) for k in values if k.startswith(c.STAFF + "D"))
    staff = []
    for row, key in zip(indices, sorted(positions)):
        counts = [values[c.STAFF + column(i + 8) + str(row - 1)] for i in range(60)]
        costs = [cells[c.STAFF + column(i + 8) + str(row)].value for i in range(60)]
        person = positions[key]
        full = cells[c.STAFF + "F" + str(row)].value
        net = person["net_rub_month"]
        if modern:
            entries = [m["staff"][key] for m in trace["months"]]
            costs = [r["payroll"] for r in entries]
            if sum(counts):
                full = fsum(costs) / sum(counts)
                net = fsum(r["net"] for r in entries) / sum(counts)
            else:
                full = net = 0
        staff.append(
            dict(
                title=person.get("title") or key,
                net=net,
                full=full,
                extra=full - net,
                counts=counts,
                total=fsum(costs),
            )
        )
    assets = []
    for i, key in enumerate(sorted(p["A-07"]["assets"]), 7):
        a = p["A-07"]["assets"][key]
        assets.append(
            dict(
                a,
                total=cells[c.CAPEX + "F" + str(i)].value,
                replacements=list(range(1 + a["life_months"], 61, a["life_months"])),
            )
        )
    rows = []
    for i, m in enumerate(trace["months"]):
        s = m["statement"]
        costs = {}
        for r in range(9, 20):
            k = c.SALES + column(i + 5) + str(r)
            costs["cost" + str(r)] = cells[k].value if k in cells else values[k]
        payroll = -s["24"]
        if modern:
            payroll = m["ledger"]["payroll"]
            costs["cost13"] = fsum(r["payroll"] for r in m["staff"].values())
        if not isclose(costs["cost13"], payroll, abs_tol=1e-6):
            raise ValueError("stored payroll mismatch")
        when = date(1899, 12, 30) + timedelta(days=s["4"])
        rows.append(
            dict(
                s,
                **costs,
                period=when.strftime("%m.%Y"),
                people=sum(x["counts"][i] for x in staff),
                direct=m["direct"],
                revenue=m["revenue"],
                advance=m["advance"],
                receivable=m["receivable"],
                marketing=raw["marketing"][i] / 100,
                capex=-s["32"],
                payroll=payroll,
                expense=-s["10"] - s["11"],
                operating_cash=s["21"] + s["22"],
                investing=s["31"] + s["32"],
                financing=s["35"] + s["39"],
                gap=max(0, -s["45"]),
                service=-s["25"] - s["40"],
            )
        )
        if modern:
            rows[-1].update(
                {
                    k: m["ledger"][k]
                    for k in (
                        "gross_profit",
                        "ebitda",
                        "ebit",
                        "after_debt",
                        "investor",
                        "debt",
                        "accrued",
                        "paid",
                        "unpaid",
                        "project_paid_tax",
                        "paid_tax",
                        "gross_pay",
                        "pit",
                        "social",
                        "net",
                        "injury",
                        "vat",
                        "vat_due",
                        "liability",
                        "vat_balance",
                        "distribution",
                        "book",
                        "residual",
                        "cash",
                        "net_sales",
                        "tax",
                        "profit",
                        "levies",
                    )
                }
            )
    sources = []
    for key, source in trace["sources"].items():
        detail = []
        for i, (row, m) in enumerate(zip(rows, source["months"], strict=True)):
            part = {
                k: m[k] / 100 if k in MONEY else m[k]
                for k in MONEY
                | {
                    "volume",
                    "billable",
                    "active_clients",
                    "active_contracts",
                    "expired", "lost", "contraction_lost",
                    "new_clients",
                    "renewals",
                }
                if k in m
            }
            if "buyer_sales" in m:
                part.update(
                    revenue=m["buyer_sales"] / 100,
                    cash=m["buyer_cash"] / 100,
                    advance=part.get("advance", 0) + m["extra_advance"] / 100,
                    receivable=part.get("receivable", 0) + m["extra_ar"] / 100,
                )
            if modern:
                rate = trace["months"][i]["ledger"]["vat_rate"]
                part["buyer_price"] = (
                    m["price"]
                    / 100
                    * (1 + rate if p["A-10"]["offers"][key].get("price_basis") == "net" else 1)
                )
                part["recognized"] = part["revenue"] / (1 + rate)
            recognized = part.get("recognized", part["revenue"])
            gross = recognized - part["direct"]
            detail.append(
                dict(
                    part,
                    period=row["period"],
                    gross=gross,
                    margin=gross / recognized if recognized else None,
                )
            )
        report = series(detail)
        if raw["terms"][key]["basis"] == "active":
            for period in [*report["years"], report["total"]]:
                period["volume"] = period["active_clients"]
        sources.append(dict(key=key, term=raw["terms"][key]["term"], **report))
    worst = min(rows, key=lambda x: x["45"])
    return dict(
        **series(rows),
        sources=sources,
        staff=staff,
        assets=assets,
        plan=plan["stages"],
        launch=plan["launch"],
        initial=rows[0]["capex"],
        later=fsum(x["capex"] for x in rows[1:]),
        peak=worst["gap"],
        peak_period=worst["period"] if worst["gap"] else None,
    )
