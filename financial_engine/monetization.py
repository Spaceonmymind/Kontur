"""F-06 versioned commercial inputs. Amounts in kopecks until the workbook boundary."""

import re
from dataclasses import dataclass, asdict
from decimal import Decimal
from datetime import date
from enum import StrEnum

from .time_model import add_months

VERSION = "IFTP-2.0-research"
MONTHS = 60


class Kind(StrEnum):
    SUBSCRIPTION = "SUBSCRIPTION"
    USAGE_BASED = "USAGE_BASED"
    LICENSE = "LICENSE"
    ONE_TIME_SALE = "ONE_TIME_SALE"
    IMPLEMENTATION = "IMPLEMENTATION"
    SERVICE = "SERVICE"
    CUSTOM = "CUSTOM"


@dataclass(frozen=True)
class Source:
    id: str
    obligation: str
    name: str
    kind: Kind
    description: str
    unit: str
    segment: str
    start: date
    volume: tuple[int, ...]
    price: tuple[int, ...]
    cost: tuple[int, ...]
    interval: int
    # (offset in months, share in basis points) relative to sale / billing block.
    recognition: tuple[tuple[int, int], ...]
    collections: tuple[tuple[int, int], ...]
    origin: str
    status: str
    locked: bool
    package: str | None = None
    included_per_subscription: int = 0


def integer(n, low, high):
    if type(n) is not int or not low <= n <= high:
        raise ValueError("invalid integer or amount")


def validate(source, first):
    s = source
    if not all(
        type(v) is str and v.strip() == v and 0 < len(v) <= 500
        for v in (
            s.id,
            s.obligation,
            s.name,
            s.description,
            s.unit,
            s.segment,
            s.origin,
        )
    ):
        raise ValueError("incomplete commercial identity")
    if (
        not isinstance(s.kind, Kind)
        or s.status not in ("proposed", "confirmed")
        or type(s.locked) is not bool
    ):
        raise ValueError("invalid source or confirmation")
    if (
        type(s.start) is not date
        or s.start.day != 1
        or not first <= s.start < add_months(first, 60)
    ):
        raise ValueError("invalid sales calendar")
    for vector in (s.volume, s.price, s.cost):
        if type(vector) is not tuple or len(vector) != MONTHS:
            raise ValueError("expected 60 explicit months")
        for value in vector:
            integer(value, 0, 10**12)
    integer(s.interval, 1, 60)
    integer(s.included_per_subscription, 0, 10**12)
    for schedule, minimum in ((s.recognition, 0), (s.collections, -59)):
        if not isinstance(schedule, tuple) or not 1 <= len(schedule) <= 60:
            raise ValueError("empty or oversized schedule")
        for lag, weight in schedule:
            integer(lag, minimum, 59)
            integer(weight, 1, 10000)
        if sum(w for _, w in schedule) != 10000 or len(dict(schedule)) != len(schedule):
            raise ValueError("invalid allocation")
    if (s.package is not None) != bool(s.included_per_subscription):
        raise ValueError("missing package terms")


def allocate(series, base, total, schedule):
    # Round cumulative shares down in integer kopecks. The last share closes exactly.
    assigned = weight = 0
    for lag, share in schedule:
        weight += share
        target = total * weight // 10000
        if base + lag < 0 and target != assigned:
            raise ValueError("payment before project requires opening balance")
        if target != assigned:
            series[base + lag] += target - assigned
        assigned = target


SEMANTIC_VERSION = "IFTP-2.1-research"


@dataclass(frozen=True)
class Terms:
    """Explicit v2.1 interpretation. Stock denotes one contract per active customer."""

    basis: str  # active, starts, units
    term: int
    service_months: int
    cost_basis: str  # all, excess, payroll
    reason: str
    monthly_churn: float | None = None

    def snapshot(self):
        data = asdict(self)
        if self.monthly_churn is None:
            del data["monthly_churn"]  # Historical input hashes must stay stable.
        else:
            data["churn_version"] = "monthly-active/1"
        return data


CHURN_SCALE = 1_000_000


def churn_units(rate):
    """Fraction, not percentage points. Keep integer arithmetic in sync with Excel."""
    if type(rate) not in (int, float) or not 0 <= rate <= 1:
        raise ValueError("monthly_churn: fraction required")
    scaled = Decimal(str(rate)) * CHURN_SCALE
    if scaled != int(scaled):
        raise ValueError("monthly_churn: at most six decimal places")
    return int(scaled)


def spread(vector, start, duration, amount):
    for k in range(duration):
        vector[start + k] += amount * (k + 1) // duration - amount * k // duration


def cohort_schedule(s, parent, terms, settlements=None):
    """Integer kopecks, one obligation per cohort. Preserve tails outside the forecast."""
    if not isinstance(terms, Terms):
        raise ValueError("missing terms")
    t = terms
    integer(t.term, 1, 60)
    integer(t.service_months, 1, 60)
    contract = t.basis in ("active", "starts")
    if (
        t.basis not in ("active", "starts", "units")
        or not t.reason.strip()
        or t.cost_basis not in ("all", "excess", "payroll")
        or (t.cost_basis == "excess" and not parent)
        or (s.kind in (Kind.LICENSE, Kind.SUBSCRIPTION) and not contract)
        or (parent and t.service_months != 1)
        or (
            t.cost_basis == "payroll"
            and s.kind not in (Kind.IMPLEMENTATION, Kind.SERVICE)
        )
        or (
            contract
            and (
                s.kind not in (Kind.LICENSE, Kind.SUBSCRIPTION)
                or t.term != t.service_months
            )
        )
        or (not contract and t.term != 1)
        or t.term % s.interval
        or min(lag for lag, _ in s.collections) < 0
    ):
        raise ValueError("unresolved commercial terms")
    expiry = [0] * 180
    vectors = {
        key: [0] * 180
        for key in ("revenue", "direct", "invoice", "cash", "receivable", "advance")
    }
    months = []
    active = 0
    units = None
    remainder = 0
    if t.monthly_churn is not None:
        if s.kind != Kind.SUBSCRIPTION or t.basis != "active" or t.term != 1 or s.interval != 1:
            raise ValueError("monthly_churn requires a monthly active subscription")
        units = churn_units(t.monthly_churn)
    for i, volume in enumerate(s.volume):
        retained = active - expiry[i]
        if t.basis == "active" and volume < retained:
            raise ValueError("early cancellation requires explicit settlement")
        signed = volume - retained if t.basis == "active" else volume
        renew = min(expiry[i], signed) if t.basis == "active" else 0
        movement = {}
        if t.basis == "active" and s.kind == Kind.SUBSCRIPTION and t.term == 1:
            if units is not None:
                # Nearest integer, halves up. Only fractional carry crosses month boundaries.
                demand = expiry[i] * units + remainder
                planned = (demand + CHURN_SCALE // 2) // CHURN_SCALE
                remainder = demand - planned * CHURN_SCALE
                renew = min(signed, expiry[i] - planned)
                movement.update(monthly_churn=t.monthly_churn, planned_lost=planned,
                                contraction_lost=expiry[i] - renew - planned,
                                churn_remainder=remainder / CHURN_SCALE)
                movement.update(expired=expiry[i], lost=expiry[i] - renew)
        if contract:
            expiry[i + t.term] += signed
            active = retained + signed
        included = parent.volume[i] * s.included_per_subscription if parent else 0
        billed = max(0, signed - included)
        cost_units = {"all": signed, "excess": billed, "payroll": 0}[t.cost_basis]
        months.append(
            dict(
                **movement,
                volume=volume,
                billable=billed,
                price=s.price[i],
                unit_cost=s.cost[i] if signed else None,
                active_contracts=active if contract else None,
                active_clients=active if t.basis == "active" else None,
                new_clients=signed - renew if t.basis == "active" else None,
                renewals=renew if t.basis == "active" else None,
                new_or_renewed=signed if contract else None,
            )
        )
        spread(vectors["direct"], i, t.service_months, cost_units * s.cost[i])
        if not billed:
            continue
        total = billed * s.price[i]
        accrual = [0] * 180
        cash = [0] * 180
        spread(accrual, i, t.service_months, total)
        bills = t.term // s.interval
        for k in range(bills):
            amount = total * (k + 1) // bills - total * k // bills
            due = i + k * s.interval
            vectors["invoice"][due] += amount
            allocate(cash, due, amount, s.collections)
        balance = 0
        for j in range(i, 180):
            vectors["revenue"][j] += accrual[j]
            vectors["cash"][j] += cash[j]
            if settlements is not None and j<60 and (balance or accrual[j] or cash[j]):
                settlements[j][s.id,i]=(accrual[j]/100,cash[j]/100,balance/100)
            balance += accrual[j] - cash[j]
            vectors["receivable"][j] += max(0, balance)
            vectors["advance"][j] += max(0, -balance)
        if balance:
            raise ValueError("unsettled cohort")
    if any(sum(v) > 2**52 for v in vectors.values()):
        raise ValueError("monetary precision limit")
    for i, m in enumerate(months):
        m.update({k: v[i] for k, v in vectors.items()})
    return dict(months=months, **{"future_" + k: v[60:] for k, v in vectors.items()})


def commercial_plan(first, sources, *, terms=None, settlements=None):
    if terms is not None and set(terms) != {s.id for s in sources}:
        raise ValueError("terms required for every source")
    if type(first) is not date or first.day != 1 or not 1 <= len(sources) <= 256:
        raise ValueError("monthly profile requires 1..256 sources")
    for s in sources:
        validate(s, first)
    index = {s.id: s for s in sources}
    if len(index) != len(sources) or len({s.obligation for s in sources}) != len(
        sources
    ):
        raise ValueError("duplicate billing obligation")
    used = set()
    result = {}
    for s in sources:
        parent = None
        if s.package is not None:
            parent = index.get(s.package)
            if (
                not parent
                or parent.kind != Kind.SUBSCRIPTION
                or s.kind != Kind.USAGE_BASED
                or parent.segment != s.segment
                or parent.id in used
            ):
                raise ValueError("invalid or reused package")
            used.add(parent.id)
        start = (s.start.year - first.year) * 12 + s.start.month - first.month
        if terms is not None:
            if any(s.volume[:start]) or (parent and terms[parent.id].basis != "active"):
                raise ValueError("invalid active package or launch")
            result[s.id] = cohort_schedule(s, parent, terms[s.id], settlements)
            continue
        accrual = [0] * 120
        payments = [0] * 120
        cost = []
        billed = []
        for i, q in enumerate(s.volume):
            if i < start and q:
                raise ValueError("volume before launch")
            included = parent.volume[i] * s.included_per_subscription if parent else 0
            units = max(0, q - included)
            total = units * s.price[i]
            billed.append(units)
            cost.append(q * s.cost[i])
            allocate(accrual, i, total, s.recognition)
            block = start + ((i - start) // s.interval) * s.interval
            allocate(payments, block, total, s.collections)
        if max(sum(cost), sum(accrual), sum(payments)) > 2**52:
            raise ValueError("monetary precision limit")
        balance = 0
        months = []
        for i in range(60):
            balance += accrual[i] - payments[i]
            months.append(
                dict(
                    volume=s.volume[i],
                    billable=billed[i],
                    price=s.price[i],
                    direct=cost[i],
                    revenue=accrual[i],
                    cash=payments[i],
                    receivable=max(balance, 0),
                    advance=max(-balance, 0),
                    unit_cost=s.cost[i] if s.volume[i] else None,
                )
            )
        result[s.id] = dict(
            months=months, future_revenue=accrual[60:], future_cash=payments[60:]
        )
    return result


CALENDAR_VERSION = "IFTP-2.1.1-research"
CALENDAR_DRAFT = "IFTP-2.1.1-calendar-draft"


def insurance_tail(parameters, registry):
    """Opt-in continuation of the E15:BG15 annual rule. Never mutate the workbook registry."""
    sheet = "Расходы и Выручка!"
    template = 'IF(COUNTBLANK({0}4)=0,IF(MOD({0}5,12)=0,$D$15,0),"")'
    if registry[sheet + "BG15"]["expanded_formula"] != template.format("BG"):
        raise ValueError("unexpected insurance schedule")
    values, rules = parameters.copy(), registry.copy()
    for col in ("BH", "BI", "BJ", "BK", "BL"):
        addr = col + "15"
        key = sheet + addr
        if key in rules or values[key] is not None:
            raise ValueError("existing insurance posting")
        del values[key]
        rules[key] = dict(address=addr, sheet_id="4", shared_master=None,
                          expanded_formula=template.format(col))
    return values, rules


def calculate_profile(parameters, registry, sources, marketing, *, terms=None, calendar_version=None, profile=None):
    """Versioned local rule view. Without explicit terms reproduce v2.0."""
    from datetime import timedelta
    from .operational import column
    from .operational_model import run_operational_research
    from .financing import financing_research, financing_tax_tail
    from .statements import statements_research
    from .errors import CalculationError

    from . import profile22
    if profile is not None:
        if profile["method"]!=profile22.VERSION or terms is None or calendar_version!=CALENDAR_VERSION:
            raise ValueError("unexpected economic profile")
    if calendar_version is not None:
        if calendar_version not in (CALENDAR_DRAFT, CALENDAR_VERSION) or terms is None:
            raise ValueError("unsupported calendar")
        parameters, registry = insurance_tail(parameters, registry)
    sales = "Расходы и Выручка!"
    fund = "Финансирование и Налоги!"
    report = "ОФР + ОДДС!"
    first = date(1899, 12, 30) + timedelta(days=parameters["План проекта!D9"])
    settlements = [{} for _ in range(60)] if profile is not None else None
    plan = commercial_plan(first, sources, terms=terms, settlements=settlements)
    if parameters["План проекта!H4"] != 60 or len(marketing) != 60:
        raise ValueError("invalid horizon")
    if parameters["План проекта!H5"] != min(
        (s.start.year - first.year) * 12 + s.start.month - first.month + 1
        for s in sources
    ):
        raise ValueError("launch mismatch")
    rules = {}
    for key, record in registry.items():
        row = int(re.search(r"\d+$", record["address"])[0])
        if key.startswith(sales) and (22 <= row <= 28 or row >= 36):
            continue
        if key.startswith(report) and row == 21:
            continue
        rules[key] = record
    tax = fund + "N35"

    def translated(col):
        return re.sub(
            rf"\b{col}(?=\d+\b)", "N", rules[fund + col + "35"]["expanded_formula"]
        )

    left, right = translated("M"), translated("O")
    if left != right or tax in rules or parameters[tax] is not None:
        raise ValueError("unexpected reference tax layout")
    rules[tax] = dict(
        address="N35", expanded_formula=left, shared_master=None, sheet_id="5"
    )
    values = parameters.copy()
    del values[tax]
    months = []
    for i in range(60):
        integer(marketing[i], 0, 10**12)
        items = [p["months"][i] for p in plan.values()]
        totals = {
            k: sum(item[k] for item in items)
            for k in ("revenue", "direct", "cash", "receivable", "advance")
        }
        if max(totals.values()) > 2**52:
            raise ValueError("monetary precision limit")
        c = sales + column(5 + i)
        # Explicit commercial postings replace all seven volume-linked legacy expenses.
        values[c + "51"] = totals["revenue"] / 100
        values[c + "22"] = marketing[i] / 100
        values[c + "23"] = totals["direct"] / 100
        for row in range(24, 29):
            values[c + str(row)] = 0
        values[report + column(4 + i) + "21"] = totals["cash"] / 100
        months.append({k: v / 100 for k, v in totals.items()})

    def merge(items):
        values.update({k: v.value for k, v in items.items()})

    merge(run_operational_research(values, rules).addresses)
    if terms is not None:
        # D28 uses other cash expenses, as in E28:BK28. Preserve the reference registry.
        rules.pop(report + "D28")
        values[report + "D28"] = -sum(
            values[sales + "E" + str(r)] for r in (16, 17, 18, 19, 25, 26, 27, 28)
        )
        # Assets acquired in month 1 are replaced after N full service months.
        for i in range(1, 60):
            key = fund + column(4 + i) + "9"
            rules.pop(key)
            values[key] = sum(
                values["Капитальные затраты!F" + str(r)]
                for r in range(7, 15)
                if i % values["Капитальные затраты!E" + str(r)] == 0
            )
    if profile is not None:
        return profile22.calculate(first,months,plan,values,profile,settlements)
    merge(financing_research(values, rules, separate_cash=True))
    merge(statements_research(values, rules))
    merge(financing_tax_tail(values, rules))
    merge(statements_research(values, rules))
    for i, month in enumerate(months):
        c = column(4 + i)
        for sheet, rows, key in (
            (
                report,
                (
                    4,
                    9,
                    10,
                    11,
                    12,
                    13,
                    14,
                    16,
                    21,
                    22,
                    23,
                    24,
                    25,
                    26,
                    27,
                    28,
                    31,
                    32,
                    35,
                    36,
                    37,
                    38,
                    39,
                    40,
                    41,
                    42,
                    44,
                    45,
                    46,
                    47,
                ),
                "statement",
            ),
            (fund, (9, 10, 11, 12, 34, 35, 37, 38), "funding"),
        ):
            month[key] = {r: values[sheet + c + str(r)] for r in rows}
            if any(isinstance(v, CalculationError) for v in month[key].values()):
                raise ValueError(f"unresolved {sheet}{c}")
    metrics = {}
    for row, name in enumerate(("NPV", "XIRR", "PP", "ROI", "PI", "FCF"), 53):
        value = values[report + "D" + str(row)]
        metrics[name] = (
            {"value": None, "error": value.code.value}
            if isinstance(value, CalculationError)
            else {"value": value, "error": None}
        )
    return dict(
        methodology=calendar_version or (VERSION if terms is None else SEMANTIC_VERSION),
        sources=plan,
        months=months,
        metrics=metrics,
        need=values[fund + "D14"],
    )
