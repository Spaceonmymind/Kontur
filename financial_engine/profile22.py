"""IFTP 2.2. Postings from the commercial and operational registers.
The same monthly rules run on numbers and on symbolic Excel references.
"""

from datetime import date
from math import fsum, isfinite
from .investment import xirr
from .errors import CalculationError
from .operational import column
from .time_model import add_months

VERSION = "IFTP-2.2-research"
CATALOG = "RU-2026.12-r1"
SCHEDULES = ("investment", "draw", "repayment", "distribution")
NAMES = (
    "NPV",
    "XIRR",
    "PP",
    "ROI",
    "PI",
    "FCF",
    "DPP",
    "INV_NPV",
    "INV_XIRR",
    "NEED",
    "GAP",
)
MONTHS = 60


def rates(year):
    if year < 2026:
        raise ValueError("Tax series starts in 2026")
    factor = 1.09 if year == 2026 else 1.153
    return dict(
        year=year,
        forecast=year > 2027,
        exempt=20_000_000
        if year <= 2029
        else 15_000_000
        if year == 2030
        else 10_000_000,
        five_limit=round(250_000_000 * factor),
        limit=round(450_000_000 * factor),
        assets=round(200_000_000 * factor),
        staff=130,
        vat=0.22,
        low=0.05,
        high=0.07,
        profit=0.25,
        income=0.06,
        margin=0.15,
        minimum=0.01,
        ceiling=2_979_000 if year == 2026 else 3_311_000,
        normal=0.30,
        extra=0.151,
        it=0.15,
        it_extra=0.076,
    )


def register(first):
    return {
        "version": CATALOG,
        "years": [rates(y) for y in range(first.year, add_months(first, 59).year + 1)],
    }


def validate(f):
    debt = 0
    for m in range(1, 61):
        debt += f.get("draw", {}).get(str(m), 0) - f.get("repayment", {}).get(str(m), 0)
        if debt < 0:
            raise ValueError("A-12.repayment exceeds principal")


def gross(net):
    # Inverse of the progressive annual liability for ordinary labour income.
    return (
        net / 0.87
        + positive(net - 2088000) * (1 / 0.85 - 1 / 0.87)
        + positive(net - 4298000) * (1 / 0.82 - 1 / 0.85)
        + positive(net - 16598000) * (1 / 0.80 - 1 / 0.82)
        + positive(net - 40598000) * (1 / 0.78 - 1 / 0.80)
    )


def positive(n):
    return n.pos() if hasattr(n, "pos") else max(0, n)


def least(a, b):
    return a - positive(a - b)


def choose(condition, yes, no):
    return (
        condition.select(yes, no)
        if hasattr(condition, "select")
        else yes
        if condition
        else no
    )


def debt_month(opening, draw, repay, rate, unpaid, due, compound):
    close = opening + draw - repay
    if isinstance(close, (int, float)) and close < 0:
        raise ValueError("negative debt")
    acc = (opening + unpaid * compound) * rate / 12
    paid = choose(due, unpaid + acc, 0)
    return close, acc, paid, unpaid + acc - paid


def payroll(counts, net, cap, normal, extra, injury, save):
    # Newest employees leave first. A rehire has a new tax base in this proxy.
    # counts and net cover the calendar year through this month, per position.
    totals = [0] * 5
    future = None
    cumulative = 0
    for j in reversed(range(len(counts))):
        future = counts[j] if future is None else least(counts[j], future)
        if hasattr(future, "pos"):
            future = save(j, 0, future)
        retained = positive(future - (counts[j - 1] if j else 0))
        cumulative += net[j]
        if isinstance(retained, (float, int)) and not retained:
            continue
        if hasattr(retained, "pos"):
            retained = save(j, 1, retained)
        after = save(j, 2, gross(cumulative))
        before = save(j, 3, gross(cumulative - net[-1]))
        salary = after - before
        contribution = salary * extra + (least(cap, after) - least(cap, before)) * (
            normal - extra
        )
        for k, value in enumerate(
            [salary, contribution, salary * injury, after, positive(after - cap)]
        ):
            totals[k] += save(j, 4 + k, value * retained)
    pay, social, accident, ytd, above = totals
    hand = net[-1] * counts[-1]
    return dict(
        net=hand,
        gross_pay=pay,
        pit=pay - hand,
        social=social,
        injury=accident,
        payroll=pay + social + accident,
        annual_gross=ytd,
        above_limit=above,
    )


def metric(v, error="NO_SOLUTION"):
    if isinstance(v, CalculationError):
        return dict(value=None, error=v.code.value)
    if v is not None and not isfinite(v):
        raise ValueError("nonfinite metric")
    return dict(value=v, error=error if v is None else None)


def investment(flows, dates, discount):
    monthly = (1 + discount) ** (1 / 12) - 1
    pv = [
        v / (1 + monthly) ** (12 * (d - dates[0]).days / 365)
        for v, d in zip(flows, dates, strict=True)
    ]
    out = -fsum(x for x in pv if x < 0)

    def payback(seq):
        spent = False
        amount = 0
        for i, v in enumerate(seq):
            amount += v
            if spent and amount >= 0:
                return i
            spent |= amount < 0
        return None

    return dict(
        NPV=metric(fsum(pv)),
        XIRR=metric(xirr(flows, dates)),
        PP=metric(payback(flows)),
        DPP=metric(payback(pv)),
        PI=metric(
            fsum(x for x in pv if x > 0) / out if out else None, "NOT_APPLICABLE"
        ),
        FCF=metric(fsum(flows)),
    )


def performance(rows, dates, f):
    out = investment([m["fcf"] for m in rows], dates, f["discount"])
    contributed = fsum(m["own"] + m["investment"] for m in rows)
    inv = [m["investor"] for m in rows]
    rate = f.get("investor_discount")
    out.update(
        ROI=metric(fsum(inv) / contributed if contributed else None, "NOT_APPLICABLE"),
        INV_NPV=metric(
            investment(inv, dates, rate)["NPV"]["value"]
            if contributed and rate is not None
            else None,
            "NOT_APPLICABLE",
        ),
        INV_XIRR=metric(xirr(inv, dates) if contributed else None, "NOT_APPLICABLE"),
        NEED=metric(max(0, -min(m["cum_project"] for m in rows))),
        GAP=metric(max(0, -min(m["balance"] for m in rows))),
    )
    return {k: out[k] for k in NAMES}


def outstanding(opening, vat, applied, closing, rate, net=False):
    # Earlier receipts/claims are settled first. Within one cohort blend old VAT.
    remaining = positive(opening - applied)
    retained = choose(opening > 0, vat * remaining / choose(opening > 0, opening, 1), 0)
    return retained + positive(closing - remaining) * rate / (1 if net else 1 + rate)


def settle(entries, prior, rate, net_keys=()):
    result = {}
    for key, (sale, cash, bal) in entries.items():
        advance, ar = prior.get(key, (0, 0))
        result[key] = (
            outstanding(
                positive(-bal),
                advance,
                sale,
                positive(cash - sale - bal),
                rate,
                bool(net_keys) and key[0] in net_keys,
            ),
            outstanding(
                positive(bal),
                ar,
                cash,
                positive(bal + sale - cash),
                rate,
                bool(net_keys) and key[0] in net_keys,
            ),
        )
    return result


def monthly(x, prev, month, tax, put, settle_tax):
    """Ordered register. put stores a number or emits a reference to a formula."""
    jan = month == 1

    def old(k):
        return prev.get(k, 0)

    def ytd(k):
        return 0 if jan else old(k)

    def post(k, v):
        return put(k, v)

    def accumulate(k, v):
        return post(k, ytd(k) + v)

    sales = x["revenue"]
    receipts = x["cash"]

    opening = old("debt")
    close, accrued, paid, unpaid = debt_month(
        opening,
        x["draw"],
        x["repayment"],
        x["interest"],
        old("unpaid"),
        x["due"],
        x["compound"],
    )
    post("debt", close)
    accrued = post("accrued", accrued)
    paid = post("paid", paid)
    post("unpaid", unpaid)
    post("annual_staff", ytd("annual_staff") + x["people"])
    staff_avg = post("avg", x["annual_staff"] / month)
    book = post("book", positive(old("book") + x["capex"] - x["depreciation"]))
    prior = post(
        "prior",
        old("tax_income")
        if jan and prev
        else old("prior")
        if prev
        else x["prior_input"],
    )
    # Determine the collection threshold net of VAT, before switching to OSN.
    threshold = post("threshold", prior + positive(ytd("tax_income") - prior))
    special = post(
        "special",
        choose(
            threshold > tax["five_limit"],
            tax["high"],
            choose(threshold > tax["exempt"], tax["low"], 0),
        ),
    )
    net_cash = x.get("net_tariff_cash", 0)
    exit_usn = (
        ytd("tax_income") + (receipts - net_cash) / (1 + special) + net_cash
        > tax["limit"]
    )
    general = post(
        "general",
        choose(
            old("general")
            + x["osn"]
            + exit_usn
            + (staff_avg > tax["staff"])
            + (book > tax["assets"])
            + (prior > tax["limit"])
            > 0,
            1,
            0,
        ),
    )
    vat_rate = post("vat_rate", choose(general > 0, tax["vat"], special))
    advance_tax, debtor_tax, *extra = settle_tax(vat_rate)
    if extra:
        # A net quote fixes the supplier's net consideration. Preserve the VAT
        # vintage of each open balance. Settle a prepaid rate difference at delivery.
        adv = post("extra_advance", extra[0])
        ar = post("extra_ar", extra[1])
        surcharge = x["net_tariff_sales"] * vat_rate
        sales = post("buyer_sales", sales + surcharge)
        receipts = post(
            "buyer_cash",
            receipts
            + surcharge
            + (adv - old("extra_advance"))
            - (ar - old("extra_ar")),
        )
        x.update(
            revenue=sales,
            cash=receipts,
            advance=post("buyer_advance", x["advance"] + adv),
            receivable=post("buyer_ar", x["receivable"] + ar),
        )
    net = post("net_sales", sales / (1 + vat_rate))
    # VAT on advances outstanding; reverse the previous liability on settlement.
    vat_credit = post("advance_vat", advance_tax)
    vat = post("vat", sales - net + vat_credit - old("advance_vat"))
    post("ar_vat", debtor_tax)
    collected = post("tax_receipts", receipts - vat + debtor_tax - old("ar_vat"))
    income = accumulate("tax_income", collected)
    post(
        "vat_q",
        vat
        + (old("vat_q") - positive(old("vat_q")) if month % 3 == 1 else old("vat_q")),
    )
    tranche = post(
        "vat_due", positive(old("vat_q")) / 3 if month % 3 == 1 else old("vat_due")
    )
    post("vat_balance", old("vat_balance") + vat - tranche)
    post("gross_profit", net - x["direct"])
    ebitda = post(
        "ebitda", x["gross_profit"] - x["opex"] - x["payroll"] - x["marketing"]
    )
    ebit = post("ebit", ebitda - x["depreciation"])
    pre = post("pre", ebit - accrued)
    # Social contributions paid in the next month. PIT is inside gross salary.
    post("levies", x["social"] + x["injury"])
    pay_cash = post("pay_cash", x["gross_pay"] + old("levies"))
    charges = accumulate("charges", old("levies"))

    share = post(
        "cap_share",
        (old("cap_share") if not jan else 0) + x["capex"] / (4 - (month - 1) // 3),
    )
    deductible = post(
        "deductible",
        x["direct"]
        + pay_cash
        + x["opex"]
        + x["marketing"]
        + (share if month % 3 == 0 else 0),
    )
    # Separate project and company tax registers, including the transition period.
    for prefix in ("project_", ""):
        base = post(
            prefix + "base",
            choose(
                general > 0,
                ebit if prefix else pre,
                collected - deductible - (0 if prefix else paid),
            ),
        )
        prev_due = ytd(prefix + "tax_ytd")
        switched = post(
            prefix + "change", general - old("general") if prev and not jan else 0
        )
        transition = (
            old("receivable") - old("ar_vat") - old("advance") + old("advance_vat")
        )
        basis = post(
            prefix + "basis",
            base + choose(switched > 0, transition, ytd(prefix + "basis")),
        )
        simplified = choose(
            x["on_income"] > 0,
            income * tax["income"] - least(charges, income * tax["income"] * 0.5),
            positive(basis) * tax["margin"],
        )
        if month == 12:
            floor = income * tax["minimum"]
            simplified = choose(
                x["on_income"] > 0, simplified, floor + positive(simplified - floor)
            )
        frozen = post(
            prefix + "carry", choose(switched > 0, prev_due, ytd(prefix + "carry"))
        )
        target = post(
            prefix + "tax_ytd",
            choose(general > 0, frozen + positive(basis) * tax["profit"], simplified),
        )
        post(prefix + "tax", target - prev_due)
        # Actual-profit monthly advances on OSN, quarterly USN. Credit carries forward.
        assessed = post(
            prefix + "assessed",
            choose(
                general > 0,
                target,
                target if month % 3 == 0 else ytd(prefix + "assessed"),
            ),
        )
        post(prefix + "tax_due", assessed - ytd(prefix + "assessed"))
        march = post(
            prefix + "march", old(prefix + "tax_due") if jan else old(prefix + "march")
        )
        claim = (0 if jan else old(prefix + "tax_due")) + (march if month == 3 else 0)
        payment = post(prefix + "paid_tax", positive(claim - old(prefix + "credit")))
        post(prefix + "credit", old(prefix + "credit") + payment - claim)
        post(
            prefix + "liability",
            old(prefix + "liability") + x[prefix + "tax"] - payment,
        )
    post("profit", pre - x["tax"])
    costs = post(
        "operating", x["direct"] + pay_cash + x["opex"] + x["marketing"] + tranche
    )
    project = post("fcf", receipts - costs - x["project_paid_tax"] - x["capex"])
    post("cum_project", old("cum_project") + project)
    after = post(
        "after_debt",
        receipts - costs - x["paid_tax"] - x["capex"] - paid - x["repayment"],
    )
    change = post(
        "change_cash",
        after + x["draw"] + x["own"] + x["investment"] - x["distribution"],
    )
    post("balance", old("balance") + change)
    post("investor", x["distribution"] + x["residual"] - x["investment"] - x["own"])


def statements(x, serial):
    return {
        4: serial,
        9: x["net_sales"],
        10: -x["direct"] - x["opex"] - x["payroll"] - x["depreciation"],
        11: -x["marketing"],
        12: -x["accrued"],
        13: x["pre"],
        14: -x["tax"],
        16: x["profit"],
        21: x["cash"],
        22: -x["operating"] - x["paid_tax"] - x["paid"],
        23: -x["direct"] - x["marketing"],
        24: -x["pay_cash"],
        25: -x["paid"],
        26: -x["paid_tax"],
        27: -x["vat_due"],
        28: -x["opex"],
        31: 0,
        32: -x["capex"],
        35: x["draw"] + x["own"] + x["investment"],
        36: x["draw"],
        37: x["own"],
        38: x["investment"],
        39: -x["repayment"] - x["distribution"],
        40: -x["repayment"],
        41: -x["distribution"],
        42: 0,
        44: x["change_cash"],
        45: x["balance"],
        46: x["fcf"],
        47: x["cum_project"],
    }


def calculate(first, months, plan, values, profile, settlements):
    balances = {}
    proposals = profile["proposals"]
    offers = proposals["A-10"]["offers"]
    net_keys = {k for k, o in offers.items() if o.get("price_basis") == "net"}
    tax = proposals["A-11"]
    f = proposals["A-12"]
    validate(f)
    dates = [add_months(first, i) for i in range(60)]
    people = proposals["A-08"]["positions"]
    staff_rows = sorted(
        int(k.split("!D")[1])
        for k in values
        if k.startswith("ФОТ!D") and k.split("!D")[1].isdigit()
    )
    rows = []
    for i, (m, dt) in enumerate(zip(months, dates, strict=True)):
        rule = profile["policy"]["years"][dt.year - first.year]
        if rule["year"] != dt.year:
            raise ValueError("wrong tax year")
        staff = {}
        x = {k: m[k] for k in ("cash", "revenue", "advance", "direct", "receivable")}
        idx = column(i + 5)

        def cost(j):
            return values["Расходы и Выручка!" + idx + str(j)] or 0

        x.update(
            capex=sum(
                values["Капитальные затраты!F" + str(j)]
                for j in range(7, 15)
                if i % values["Капитальные затраты!E" + str(j)] == 0
            ),
            depreciation=cost(14),
            opex=sum(cost(j) for j in (9, 10, 11, 12, 15, 16, 17, 18, 19)),
            marketing=cost(22),
            people=0,
        )
        for k in ("gross_pay", "payroll", "pit", "net", "injury", "social"):
            x[k] = 0
        for j, key in enumerate(sorted(people)):
            pos = people[key]
            start = max(0, i + 1 - dt.month)
            counts = [
                values["ФОТ!" + column(h + 8) + str(staff_rows[j] - 1)]
                for h in range(start, i + 1)
            ]
            salaries = [
                pos.get("salaries", {}).get(str(h + 1), pos["net_rub_month"])
                for h in range(start, i + 1)
            ]
            it = tax.get("it_tariff", 0)
            item = payroll(
                counts,
                salaries,
                rule["ceiling"],
                rule["it" if it else "normal"],
                rule["it_extra" if it else "extra"],
                tax.get("injury_rate", 0.002),
                lambda j, k, v: v,
            )
            x["people"] += counts[-1]
            for k in ("gross_pay", "payroll", "pit", "net", "injury", "social"):
                x[k] += item[k]
            staff[key] = item
        freq = f.get("pay_every", 1)
        x.update({k: f.get(k, {}).get(str(i + 1), 0) for k in SCHEDULES})
        x.update(
            own=f["equity_rub"] if i + 1 == f["equity_month"] else 0,
            interest=f["interest"],
            residual=f.get("residual", 0) if i == 59 else 0,
            due=(i + 1) % freq == 0 or i == 59,
            compound=f.get("capitalize", 0),
            prior_input=tax.get("previous_income", 0),
            osn=int(tax["regime"] == "ОСН"),
            on_income=int(tax["regime"] == "УСН доходы"),
        )

        def put(k, v):
            x[k] = v
            return v

        if net_keys:
            x.update(
                net_tariff_sales=fsum(
                    plan[k]["months"][i]["revenue"] / 100 for k in net_keys
                ),
                net_tariff_cash=fsum(
                    plan[k]["months"][i]["cash"] / 100 for k in net_keys
                ),
            )

        def settle_tax(rate):
            nonlocal balances
            balances = settle(settlements[i], balances, rate, net_keys)
            taxes = tuple(fsum(v[k] for v in balances.values()) for k in (0, 1))
            if not net_keys:
                return taxes
            return (
                *taxes,
                *(
                    fsum(v[j] for key, v in balances.items() if key[0] in net_keys)
                    for j in (0, 1)
                ),
            )

        monthly(x, rows[-1] if rows else {}, dt.month, rule, put, settle_tax)
        if net_keys:
            for field in ("revenue", "cash", "advance", "receivable"):
                m[field] = x[field]
            for key in net_keys:
                part = plan[key]["months"][i]
                prev = plan[key]["months"][i - 1] if i else {}
                adv, ar = (
                    100 * fsum(v[j] for k, v in balances.items() if k[0] == key)
                    for j in (0, 1)
                )
                add = part["revenue"] * x["vat_rate"]
                part.update(
                    extra_advance=adv,
                    extra_ar=ar,
                    buyer_sales=part["revenue"] + add,
                    buyer_cash=part["cash"]
                    + add
                    + adv
                    - prev.get("extra_advance", 0)
                    - ar
                    + prev.get("extra_ar", 0),
                )
        rows.append(x)
        m.update(
            ledger=x,
            staff=staff,
            statement=statements(x, (dt - date(1899, 12, 30)).days),
            funding={
                9: x["capex"],
                10: x["operating"],
                11: m["revenue"],
                12: x["fcf"],
                34: x["vat"],
                35: x["tax"],
                37: "ОСН" if x["general"] else tax["regime"],
                38: x["vat_rate"],
            },
        )
    metrics = performance(rows, dates, f)
    return dict(
        methodology=VERSION,
        sources=plan,
        months=months,
        metrics=metrics,
        need=metrics["NEED"]["value"],
    )
