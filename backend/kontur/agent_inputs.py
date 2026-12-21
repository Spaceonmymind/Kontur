"""Versioned author response contracts and deterministic mapping. No LLM financial totals."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from pydantic import model_validator, Field, StrictInt, StrictFloat, StrictBool, ValidationError
from financial_engine.monetization import Kind, Source, commercial_plan, Terms, SEMANTIC_VERSION, VERSION, CALENDAR_VERSION
from financial_engine.operational import column
from financial_engine.time_model import add_months
from .auth import StrictModel
from . import clean_inputs as c

from financial_engine import profile22
from financial_engine.monetization import churn_units
ECONOMIC_VERSION=profile22.VERSION
SEMANTIC_PROFILES = (SEMANTIC_VERSION, CALENDAR_VERSION, ECONOMIC_VERSION)
CASE = "iftp2_agent_research"
Text = Annotated[str, Field(min_length=1, max_length=500, pattern=r"\S")]
Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Count = Annotated[StrictInt, Field(ge=0, le=10**8)]
Month = Annotated[StrictInt, Field(ge=1, le=60)]
Rate = Annotated[StrictFloat, Field(ge=0, le=10)]
Money = Annotated[StrictInt, Field(ge=0, le=10**10)]


class Author(StrictModel):
    rationale: Text
    source: Text


class Business(Author):
    audience: Text
    offers: dict[Key, Kind] = Field(min_length=1, max_length=256)


class Market(Author):
    competitors: list[Text]
    limitations: Text


class Stage(StrictModel):
    name: Text
    months: Month


class Plan(Author):
    first: date
    stages: list[Stage] = Field(max_length=60)
    launch: Month


class Asset(StrictModel):
    name: Text
    quantity: Count
    rub_per_unit: Money
    life_months: Annotated[StrictInt, Field(ge=1, le=600)]
    purchase: Literal[1]


class Capital(Author):
    assets: dict[Key, Asset] = Field(max_length=8)


Schedule = dict[Annotated[str, Field(pattern=r"^(?:[1-9]|[1-5][0-9]|60)$")], Money]

class Position(StrictModel):
    salaries: Schedule = Field(default_factory=dict,exclude_if=lambda v:not v)
    title: Text
    net_rub_month: Money
    people: dict[Annotated[int, Field(ge=1, le=60)], Count] = Field(min_length=1, max_length=60)


class Team(Author):
    positions: dict[Key, Position] = Field(max_length=22)


class Expenses(Author):
    infrastructure_month: Money
    utilities_month: Money
    telecom_month: Money
    licenses_year: Money
    insurance_year: Money
    support_month: Money
    administration_month: Money
    other_quarter: Money
    other_year: Money
    marketing_month: Money
    variable_basis: Literal["direct_including_api_ai"]
    unit: Literal["RUB"]


class Demand(StrictModel):
    pessimistic: Count
    base: Count
    optimistic: Count


# One named payment per billable unit, on the quoted tariff before any VAT conversion.
# Keys also form a single (dot-free) path segment for versioned parameter edits.
PaymentName = Annotated[str, Field(pattern=r"^[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё0-9 _()-]{0,59}$")]
Share = Annotated[StrictFloat, Field(ge=0, le=1, allow_inf_nan=False)]


def payment_kopecks(price, rate):
    """Round each beneficiary's payment once, to a kopeck, half up."""
    scaled = Decimal(str(rate)) * 1_000_000
    if scaled != int(scaled) or not 0 <= scaled <= 1_000_000:
        raise ValueError("shares: expected a fraction with at most six decimal places")
    return (price * int(scaled) + 500_000) // 1_000_000


def direct_kopecks(price, fixed, shares):
    return fixed * 100 + sum(payment_kopecks(price, rate) for rate in shares.values())


def below_cost(price, changes, fixed, shares):
    return any(direct_kopecks(p * 100, fixed, shares) > p * 100
               for p in (price, *changes.values()))


class Offer(StrictModel):
    kind: Kind
    name: Text
    description: Text
    obligation: Key
    segment: Text
    unit: Text
    price_unit: Text
    cost_unit: Text
    start: Month
    price: Money
    # No field in a historical snapshot means its original gross convention.
    price_basis: Literal["gross", "net"] | None = Field(default=None, exclude_if=lambda v:v is None)
    # Optional changes to the price of new sales, never back-price earlier cohorts.
    price_changes: dict[Annotated[str, Field(pattern=r"^(?:[1-9]|[1-5][0-9]|60)$")], Money] = Field(
        default_factory=dict, exclude_if=lambda changes: not changes
    )
    monthly_churn: dict[
        Literal["pessimistic", "base", "optimistic"], Annotated[StrictFloat, Field(ge=0, le=1)]
    ] = Field(default_factory=dict, exclude_if=lambda rates: not rates)

    @model_validator(mode="after")
    def check_churn(self):
        if self.monthly_churn:
            if self.kind != Kind.SUBSCRIPTION or self.interval != 1 or self.recognition != 1:
                raise ValueError("monthly_churn only applies to monthly subscriptions")
            for rate in self.monthly_churn.values():
                churn_units(rate)
        return self

    direct: Money
    shares: dict[PaymentName, Share] = Field(
        default_factory=dict, max_length=16, exclude_if=lambda items: not items
    )

    @model_validator(mode="after")
    def check_payments(self):
        if self.shares:
            if len({k.strip().casefold() for k in self.shares}) != len(self.shares):
                raise ValueError("Duplicate payment")
            if self.price_basis is None:
                raise ValueError("Revenue shares require an explicit VAT basis")
            for rate in self.shares.values():
                payment_kopecks(0, rate)
        return self

    volumes: dict[Annotated[int, Field(ge=1, le=60)], Demand] = Field(min_length=1, max_length=60)
    interval: Month
    recognition: Annotated[StrictInt, Field(ge=0, le=59)]
    cash_lag: Annotated[StrictInt, Field(ge=-59, le=59)]
    package: Key | None
    included: Count
    rationale: Text


class Sales(Author):
    offers: dict[Key, Offer] = Field(min_length=1, max_length=256)


class Tax(Author):
    jurisdiction: Literal["RU","OTHER"] | None = Field(default=None,exclude_if=lambda v:v is None)
    previous_income: Money = Field(default=0,exclude_if=lambda v:v==0)
    it_tariff: Literal[0,1] = Field(default=0,exclude_if=lambda v:v==0)
    injury_rate: Annotated[StrictFloat,Field(ge=.002,le=.085)] = Field(default=.002,exclude_if=lambda v:v==.002)
    regime: Literal["ОСН", "УСН доходы", "УСН доходы минус расходы"]


class CapitalTerms(Author):
    investor_discount: Rate | None = Field(default=None,exclude_if=lambda v:v is None)
    residual: Money = Field(default=0,exclude_if=lambda v:v==0)
    pay_every: Month = Field(default=1,exclude_if=lambda v:v==1)
    capitalize: Literal[0,1] = Field(default=0,exclude_if=lambda v:v==0)
    investment: Schedule = Field(default_factory=dict,exclude_if=lambda v:not v)
    draw: Schedule = Field(default_factory=dict,exclude_if=lambda v:not v)
    repayment: Schedule = Field(default_factory=dict,exclude_if=lambda v:not v)
    distribution: Schedule = Field(default_factory=dict,exclude_if=lambda v:not v)
    interest: Rate
    discount: Rate
    equity_rub: Money
    equity_month: Month
    other_flows: Literal["none"]


ROLES = {
    "A-03": Business,
    "A-05": Market,
    "A-06": Plan,
    "A-07": Capital,
    "A-08": Team,
    "A-09": Expenses,
    "A-10": Sales,
    "A-11": Tax,
    "A-12": CapitalTerms,
}
CASES = ("pessimistic", "base", "optimistic")


class RequestData(StrictModel):
    market: Key
    declared: dict[Key, Kind] = Field(min_length=1, max_length=256)
    accept_hypotheses: StrictBool
    pins: dict[Text, StrictInt | StrictFloat | str]
    responses: dict[str, dict]


class ProviderRequest(RequestData):
    declared: dict[Key, Kind] = Field(default_factory=dict, max_length=256)

class Mapped(StrictModel):
    data: dict


def expand(changes, first):
    if min(changes) != first:
        raise ValueError("calendar.start")
    return tuple(
        changes[max(k for k in changes if k <= m)] if m >= first else 0 for m in range(1, 61)
    )


def parse(responses):
    parsed = {}
    missing = []
    for role, model in ROLES.items():
        try:
            parsed[role] = model.model_validate(responses.get(role))
        except ValidationError as e:
            missing.extend(".".join([role, *map(str, i["loc"])]) for i in e.errors())
    if missing:
        raise c.Incomplete(missing)
    return parsed


def optional_pin(data,path, *, materialize=False):
    parts=path.split(".")
    if (len(parts)==5 and parts[:2]==["A-10","offers"]
        and parts[3]=="monthly_churn" and parts[4] in CASES):
        offer = data["A-10"]["offers"][parts[2]]
        if materialize:
            offer.setdefault("monthly_churn", {}).setdefault(parts[4], None)
        return True
    if len(parts)==4 and parts[:2]==["A-10","offers"] and parts[-1]=="price_basis":
        data["A-10"]["offers"][parts[2]].setdefault("price_basis","gross")
        return True
    if len(parts)==2 and parts[0] in ("A-11","A-12") and parts[1] in {
        "A-11":{"previous_income","it_tariff","injury_rate"},
        "A-12":{"investor_discount","residual","pay_every","capitalize"}}[parts[0]]:
        field=ROLES[parts[0]].model_fields[parts[1]]
        data[parts[0]].setdefault(parts[1],field.default)
        return True
    if (len(parts)==3 and parts[0]=="A-12" and parts[1] in profile22.SCHEDULES) or (
        len(parts)==5 and parts[:2]==["A-08","positions"] and parts[-2]=="salaries"):
        parent=data[parts[0]] if parts[0]=="A-12" else data["A-08"]["positions"][parts[2]]
        parent.setdefault(parts[-2],{}).setdefault(parts[-1],0)
        return True
    return False

def resolve(responses, declared, pins, accepted):
    parsed = parse(responses)
    data, conflicts = pinned(parsed, pins)
    parsed = parse(data)
    business = parsed["A-03"].offers
    offers = {k: v.kind for k, v in parsed["A-10"].offers.items()}
    mismatch = [
        f"offers.{k}"
        for k in set(declared) | set(business) | set(offers)
        if business.get(k) != offers.get(k) or (k in declared and declared[k] != offers.get(k))
    ]
    if mismatch:
        raise c.Incomplete(mismatch)
    if not accepted:
        raise c.Incomplete(["accept_hypotheses"])
    return parsed, conflicts


def terms_for(sources, sales=None, case=None):
    # Explicit provisional profile: interval is invoicing; service duration is independent.
    result={}
    for s in sources:
        active=s.kind in (Kind.LICENSE,Kind.SUBSCRIPTION)
        duration=max(1,s.recognition[0][0])
        rate = sales.offers[s.id].monthly_churn.get(case) if sales else None
        result[s.id]=Terms("active" if active else "units",duration if active else 1,duration,
            "excess" if s.package else "all",
            "Proposed: renew expiring contracts first; included usage covered by package; incremental delivery costs"
            if rate is None else "Monthly churn on expiring subscriptions; preserve active customers",
            monthly_churn=rate)
    return result


def build(data, parsed, case, pins, conflicts, *,live=False,horizon=None,method=SEMANTIC_VERSION):
    plan, assets, team, costs, sales, tax, funding = [parsed["A-%02d" % i] for i in range(6, 13)]
    if (
        not 2000 <= plan.first.year <= 2099
        or plan.first.day != 1
        or sum(s.months for s in plan.stages) >= plan.launch
    ):
        raise ValueError("A-06.launch")
    if horizon and "A-06.first" not in pins:
        plan=plan.model_copy(update={"first":date.fromisoformat(horizon)})
        parsed={**parsed,"A-06":plan}
    policy={}
    if method==ECONOMIC_VERSION:
        if tax.jurisdiction!="RU":
            raise c.Incomplete(["A-11.jurisdiction"])
        profile22.validate(funding.model_dump(mode="json"))
        policy={"policy":profile22.register(plan.first)}
    if method != ECONOMIC_VERSION and any(o.shares for o in sales.offers.values()):
        raise ValueError("Revenue shares require the 2.2 tariff contract")
    sources,terms = commercial_inputs(plan,sales,case,pins,live,horizon)
    values = {}
    lineage = {}

    def put(key, v, role, path, unit, period="project"):
        full = role + "." + path
        values[key] = v
        lineage[key] = [full, unit, period]

    put(c.PLAN + "D9", (plan.first - date(1899, 12, 30)).days, "A-06", "first", "Excel1900")
    put(c.PLAN + "H4", 60, "contract", "horizon", "month")
    for i in range(8):
        keys = sorted(assets.assets)
        asset = assets.assets[keys[i]] if i < len(keys) else None
        for col, attr, unit, unused in [
            ("C", "quantity", "item", 0),
            ("D", "rub_per_unit", "RUB/item", 0),
            ("E", "life_months", "month", 1),
        ]:
            put(
                c.CAPEX + col + str(i + 7),
                getattr(asset, attr) if asset else unused,
                "A-07",
                "assets." + keys[i] + "." + attr if asset else "assets.unused",
                unit,
                1,
            )
    _, required = c.layout(data)
    positions = sorted(team.positions)
    rows = sorted(int(k.split("!D")[1]) for k in required if k.startswith(c.STAFF + "D"))
    calendar = {}
    for i, row in enumerate(rows):
        position = team.positions[positions[i]] if i < len(positions) else None
        path = "positions." + positions[i] if position else "positions.unused"
        counts = expand(position.people, 1) if position else (0,) * 60
        put(c.STAFF + "D" + str(row), counts[-1], "A-08", path + ".people", "people", 60)
        put(
            c.STAFF + "E" + str(row),
            position.net_rub_month if position else 0,
            "A-08",
            path + ".net_rub_month",
            "RUB/person/month",
        )
        for j, q in enumerate(counts):
            cell = c.STAFF + column(j + 8) + str(row - 1)
            calendar[cell] = q
            if cell in required:
                put(cell, int(q > 0), "A-08", path + ".people", "people", j + 1)
            else:
                lineage[cell] = ["A-08." + path + ".people", "people", j + 1]
    for i, k in zip(
        (9, 10, 11, 12, 15, 16, 17, 18, 19),
        (
            "infrastructure_month",
            "utilities_month",
            "telecom_month",
            "licenses_year",
            "insurance_year",
            "support_month",
            "administration_month",
            "other_quarter",
            "other_year",
        ),
        strict=True,
    ):
        put(c.SALES + "D" + str(i), getattr(costs, k), "A-09", k, "RUB", k.split("_")[-1])
    put(c.FUND + "D27", tax.regime, "A-11", "regime", "regime")
    put(c.FUND + "D15", funding.interest, "A-12", "interest", "fraction/year")
    put(c.REPORT + "D51", funding.discount, "A-12", "discount", "fraction/year")
    for i in range(60):
        for row in (31, 37, 38, 41, 42):
            equity = row == 37 and funding.equity_month == i + 1
            put(
                c.REPORT + column(4 + i) + str(row),
                funding.equity_rub if equity else 0,
                "A-12",
                "equity_rub" if equity else "other_flows",
                "RUB",
                i + 1,
            )
    lineage["marketing"] = ["A-09.marketing_month", "kopeck/month", "1-60"]
    lineage[c.PLAN + "H5"] = ["A-10.offers.start", "month", "minimum"]
    for s in sources:
        o = sales.offers[s.id]
        path = "A-10.offers." + s.id + "."
        for field, attr, unit in (
            ("price", "price", "kopeck/" + o.unit),
            ("cost", "direct", "kopeck/" + o.unit),
            ("interval", "interval", "month"),
            ("start", "start", "month"),
            ("recognition", "recognition", "month"),
            ("collections", "cash_lag", "month"),
            ("included_per_subscription", "included", o.unit + "/subscription"),
        ):
            lineage["source." + s.id + "." + field] = [path + attr, unit, "1-60"]
        if o.shares:
            # The resulting vector depends on several inputs. Never attribute it to a
            # pin on the fixed component, or to a user who only gave a description.
            lineage[f"source.{s.id}.cost"][0] = path + "calculated_cost"
            lineage[f"source.{s.id}.direct"] = [path + "direct", "RUB/" + o.unit, "1-60"]
            for name in o.shares:
                lineage[f"source.{s.id}.shares.{name}"] = [path + "shares." + name, "fraction/tariff", "1-60"]
        if case in o.monthly_churn:
            lineage[f"source.{s.id}.monthly_churn"] = [path + "monthly_churn." + case, "fraction/month", "1-60"]
        for month in range(1, 61):
            if o.price_changes:
                points = [int(i) for i in o.price_changes if int(i) <= month]
                operand = f"price_changes.{max(points)}" if points else "price"
                lineage[f"source.{s.id}.price.{month}"] = [path + operand, "kopeck/" + o.unit, month]
            changes = [i for i in o.volumes if i <= month]
            driver = f"volumes.{max(changes)}.{case}" if changes else "start"
            lineage[f"source.{s.id}.volume.{month}"] = [path + driver, o.unit, month]
    for cell, (path, unit, period) in lineage.items():
        if path.startswith("A-08.") and path.endswith(".people") and ".unused" not in path:
            schedule = team.positions[path.split(".")[2]].people
            lineage[cell][0] += f".{max(t for t in schedule if t <= period)}"
    from dataclasses import asdict

    return dict(
        **(dict(method=method,horizon=horizon,terms={k:v.snapshot() for k,v in terms.items()}) if horizon else {}),
        **policy,case=case,
        inputs=c.Inputs(
            contract=c.VERSION, origin="ai_hypothesis" if live else "synthetic", status="proposed", source=CASE, operands=values
        ).model_dump(),
        sources=[asdict(s) | dict(start=s.start.isoformat()) for s in sources],
        calendar=calendar,
        marketing=[100 * costs.marketing_month] * 60,
        lineage=lineage,
        conflicts=conflicts,
        pins=pins,
        proposals={k: v.model_dump(mode="json") for k, v in parsed.items()},
    )


def provenance(raw, key, verified=None):
    """Expand a compact lineage link. Only server-attested typed evidence may qualify."""
    path, unit, period = raw["lineage"][key]
    role = path.split(".")[0]
    author = raw["proposals"].get(role, {})
    locked = path in raw["pins"]
    if key.startswith("source."):
        _, sid, field, *index = key.split(".")
        source = next(s for s in raw["sources"] if s["id"] == sid)
        offer = author["offers"][sid]
        if field == "shares":
            value = offer["shares"][index[0]]
        elif field == "direct":
            value = offer["direct"]
        else:
            value = raw["terms"][sid][field] if field == "monthly_churn" else source[field]
            if index:
                value = value[int(index[0]) - 1]
        rationale = offer["rationale"]
    elif key == "marketing":
        value = raw["marketing"]
        rationale = author["rationale"]
    elif key == c.PLAN + "H5":
        first = date.fromisoformat(raw["proposals"]["A-06"]["first"])
        launch = min(date.fromisoformat(s["start"]) for s in raw["sources"])
        value = (launch.year - first.year) * 12 + launch.month - first.month + 1
        rationale = author["rationale"]
    else:
        value = raw["calendar"].get(key, raw["inputs"]["operands"].get(key))
        rationale = author.get("rationale", "IFTP 60 months")
    derived = (
        role == "contract"
        or path.endswith(".calculated_cost")
        or ".unused" in path
        or path.endswith("other_flows")
        or key == c.PLAN + "H5"
    )
    external = (verified or {}).get(path, {})
    confirmed = (
        external.get("status") == "VERIFIED"
        and external.get("value") == value
        and external.get("period") == period
        and external.get("unit") == unit
        and external.get("quote")
        and external.get("quote") != external.get("title")
        and external.get("id")
    )
    origin = (
        "user"
        if locked
        else "calculated"
        if derived
        else "verified_market"
        if confirmed
        else "ai_hypothesis"
    )
    return dict(
        value=value,
        unit=unit,
        period=period,
        agent=role,
        path=path,
        rationale=rationale,
        source="owner"
        if locked
        else external["id"]
        if origin == "verified_market"
        else "Расчёт модели" if derived
        else "Предложение AI" if raw["inputs"].get("origin") == "ai_hypothesis"
        else author.get("source", "IFTP"),
        origin=origin,
        confirmation="confirmed" if origin in ("user", "verified_market") else "proposed",
        locked=locked,
        zero=value == 0,
        method="validated_input" if locked else "mapped:" + path,
    )


def execute(settings, snapshot):
    return _run(settings,snapshot)


def _run(settings, snapshot, *, sensitivity=None):
    """Only diagnostics may vary validated source operands, in integer kopecks."""
    from .monetization import calculate
    method=snapshot["synthetic_inputs"]["data"].get("method",VERSION)
    from .finance_adapter import bundle, encode, ENGINE_VERSION
    import json

    data, sha = bundle(settings.research_bundle)
    if (
        not (settings.environment == "production" or
             (settings.environment == "test" and settings.research_experiments_enabled))
        or method not in (VERSION,*SEMANTIC_PROFILES) or snapshot["contract"] != method
        or snapshot["bundle"] != sha
        or snapshot["engine"] != ENGINE_VERSION
    ):
        raise ValueError("profile unavailable")
    raw = snapshot["synthetic_inputs"]["data"]
    parsed = parse(raw["proposals"])
    if json.loads(encode(build(data, parsed, raw["case"], raw["pins"], raw["conflicts"],horizon=raw.get("horizon"),method=method,live=snapshot["workflow_provenance"].get("test_fixture") is False))) != raw:
        raise ValueError("proposal mismatch")
    sources = []
    for item in raw["sources"]:
        args = item.copy()
        args.update(start=date.fromisoformat(item["start"]), kind=Kind(item["kind"]))
        for key in ("volume", "price", "cost"):
            args[key] = tuple(args[key])
        for key in ("recognition", "collections"):
            args[key] = tuple(map(tuple, args[key]))
        if sensitivity:
            if sensitivity not in ("price","cost"):
                raise ValueError("unsupported experiment")
            args[sensitivity]=tuple((n*11+5)//10 for n in args[sensitivity])
            offer = parsed["A-10"].offers[item["id"]]
            if sensitivity == "price" and offer.shares:
                args["cost"] = tuple(direct_kopecks(p, offer.direct, offer.shares) for p in args["price"])
        sources.append(Source(**args))
    result = calculate(
        settings.research_bundle,
        project=snapshot["project_id"],
        revision=snapshot["version_id"],
        scenario=snapshot["scenario_id"],
        market=snapshot["workflow_provenance"]["market"],
        sources=sources,
        inputs=c.Inputs.model_validate(raw["inputs"]),
        marketing=raw["marketing"],
        calendar=raw["calendar"],terms=terms_for(sources, parsed["A-10"], raw["case"]) if method in SEMANTIC_PROFILES else None,
        calendar_version=CALENDAR_VERSION if method in (CALENDAR_VERSION,ECONOMIC_VERSION) else None,
        profile=raw if method==ECONOMIC_VERSION else None,
    )
    metrics = result["metrics"]
    series = [
        dict(
            period=i + 1,
            date_serial=m["statement"][4],
            profit=m["statement"][16],
            cash=m["statement"][46],
        )
        for i, m in enumerate(result["months"])
    ]
    trace = [
        dict(
            address="ОФР + ОДДС!D" + str(i),
            value=v["value"],
            rule=method + "/" + k,
            dependencies=["workflow_provenance", "synthetic_inputs"],
            total=2,
        )
        for i, (k, v) in enumerate(metrics.items(), 53)
    ]
    errors = [
        dict(address=t["address"], code=v["error"])
        for t, v in zip(trace, metrics.values(), strict=True)
        if v["error"]
    ]
    trace.append(
        dict(
            address=method, months=result["months"], sources=result["sources"], need=result["need"]
        )
    )
    return dict(metrics=metrics, series=series, trace=trace, errors=errors)


def commercial_inputs(plan,sales,case,pins,live,horizon):
    sources = []
    for key, o in sorted(sales.offers.items()):
        path = "A-10.offers." + key + "."
        if o.price_unit != o.cost_unit or o.price_unit != "RUB/" + o.unit or o.start < plan.launch:
            raise ValueError(path + "units_or_start")
        if any(int(i) <= o.start for i in o.price_changes):
            raise ValueError(path + "price_changes")
        prices = {1: o.price * 100, **{int(i): v * 100 for i, v in o.price_changes.items()}}
        volumes = expand({i: getattr(q, case) for i, q in o.volumes.items()}, o.start)
        tariffs = expand(prices, 1)
        if o.shares and not horizon:
            raise ValueError("Linked costs require a commercial schedule")
        sources.append(
            Source(
                key,
                o.obligation,
                o.name,
                o.kind,
                o.description,
                o.unit,
                o.segment,
                add_months(plan.first, o.start - 1),
                volumes,
                tariffs,
                tuple(direct_kopecks(p, o.direct, o.shares) for p in tariffs),
                o.interval,
                ((o.recognition, 10000),),
                ((o.cash_lag, 10000),),
                "proposal:A-10" if live else "synthetic:A-10",
                "proposed",
                any(k.startswith(path) for k in pins),
                o.package,
                o.included,
            )
        )
    if not horizon and any(o.monthly_churn for o in sales.offers.values()):
        raise ValueError("monthly_churn requires a cohort profile")
    terms=terms_for(sources, sales, case) if horizon else None
    commercial_plan(plan.first, sources, terms=terms)
    return sources,terms



def pinned(parsed, pins):
    """Same pin rules for a complete model and validated individual blocks."""
    conflicts = []
    data = {role: v.model_dump(mode="json") for role, v in parsed.items()}
    if data.get("A-11",{}).get("it_tariff") and pins.get("A-11.it_tariff")!=1:
        data["A-11"].pop("it_tariff")
    for path, value in pins.items():
        optional_pin(data,path,materialize=True)
        fields = path.split(".")
        item = data
        for field in fields[:-1]:
            if isinstance(item, list) and field.isascii() and field.isdecimal() and str(int(field)) == field and int(field) < len(item):
                item = item[int(field)]
                continue
            if not isinstance(item, dict) or field not in item:
                raise c.Incomplete([path])
            item = item[field]
        k = fields[-1]
        if (
            not isinstance(item, dict)
            or k not in item
            or isinstance(item[k], (list, dict))
            or (k in ("source", "rationale") and fields[-2:-1] != ["shares"])
        ):
            raise c.Incomplete([path])
        if item[k] != value:
            conflicts.append(dict(path=path, proposed=item[k], locked=value))
        item[k] = value
    for key,offer in data.get("A-10", {}).get("offers", {}).items():
        if f"A-10.offers.{key}.start" in pins:
            original=min(offer["volumes"],key=int)
            start=offer["start"]
            if int(original)!=start:
                if type(start) is not int or any(int(i)<=start for i in offer["volumes"] if i!=original):
                    raise c.Incomplete([f"A-10.offers.{key}.start"])
                offer["volumes"][str(start)]=offer["volumes"].pop(original)
    return data, conflicts
