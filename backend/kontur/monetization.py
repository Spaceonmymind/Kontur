"""Offline F-06 adapter. No user endpoints, LLM dispatch or historical mutations."""

from dataclasses import asdict
from datetime import date, timedelta
from financial_engine.monetization import calculate_profile
from . import clean_inputs as c
from .finance_adapter import bundle, digest


def calculate(
    path,
    *,
    project,
    revision,
    scenario,
    market,
    sources,
    inputs,
    marketing,
    calendar=None,
    terms=None,
    calendar_version=None,
    profile=None,
):
    data, sha = bundle(path)
    if not all(isinstance(s, str) and s.strip() for s in (project, revision, scenario, market)):
        raise ValueError("missing research scope")
    if not isinstance(inputs, c.Inputs) or not sources:
        raise ValueError("missing assumptions")
    # Retired cells are excluded from the caller's contract. The clean validator
    # requires their structural slots, but they never enter the v2 graph.
    retired = {
        c.SALES + k
        for k in (
            "D36",
            "E36",
            "F36",
            "D39",
            "E40",
            "F40",
            "D41",
            *(f"D{i}" for i in range(22, 29)),
        )
    }
    if retired & inputs.operands.keys():
        raise ValueError("legacy product data not allowed")
    operands = inputs.operands | dict.fromkeys(retired, 0)
    first = date(1899, 12, 30)
    if c.PLAN + "D9" not in operands:
        raise c.Incomplete([c.PLAN + "D9"])
    serial = operands[c.PLAN + "D9"]
    if type(serial) is not int or not 36526 <= serial <= 73415:
        raise ValueError("invalid project date")
    first += timedelta(days=serial)
    if any(
        v != 0
        for k, v in inputs.operands.items()
        if k.startswith(c.REPORT) and k != c.REPORT + "D51" and not (calendar and k.endswith("37"))
    ):
        raise ValueError("unmapped external postings")
    if inputs.operands.get(c.REPORT + "D51", 0) < 0:
        raise ValueError("invalid discount rate")
    if c.PLAN + "H5" in operands:
        raise ValueError("launch derived from sources")
    start = min(s.start for s in sources)
    operands[c.PLAN + "H5"] = (start.year - first.year) * 12 + start.month - first.month + 1
    checked = c.Inputs.model_validate(inputs.model_dump() | {"operands": operands})
    values = c.apply(data, checked)
    for k in retired:
        del values[k]
    rules = data["records"]
    if calendar is not None:
        from financial_engine.operational import column

        rows = [int(k.split("!D")[1]) for k in values if k.startswith(c.STAFF + "D")]
        expected = {c.STAFF + column(i + 8) + str(row - 1) for i in range(60) for row in rows}
        if calendar.keys() != expected or any(
            type(v) is not int or not 0 <= v <= 10**8 for v in calendar.values()
        ):
            raise ValueError("invalid staff schedule")
        rules = {k: v for k, v in rules.items() if k not in calendar}
        values.update(calendar)
    result = calculate_profile(values, rules, sources, marketing, terms=terms, profile=profile, **({"calendar_version": calendar_version} if calendar_version else {}))
    snapshot = dict(
        project=project,
        revision=revision,
        scenario=scenario,
        market=market,
        methodology=result["methodology"],
        reference=sha,
        inputs=inputs.model_dump(),
        marketing=marketing,
        sources=[asdict(s) | {"start": s.start.isoformat()} for s in sources],
    )
    if profile is not None:
        snapshot["policy"]=profile["policy"]
        snapshot["proposals"]=profile["proposals"]
    if terms is not None:
        snapshot["terms"] = {k: v.snapshot() for k, v in terms.items()}
    if calendar is not None:
        snapshot["calendar"] = calendar
    return dict(result, snapshot=snapshot, digest=digest(snapshot))
