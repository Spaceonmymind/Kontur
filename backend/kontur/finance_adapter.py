"""Verify the IFTP contract before resolving any financial inputs."""

import hashlib
import json
from functools import lru_cache

from financial_engine import ENGINE_VERSION
from financial_engine.errors import CalculationError
from financial_engine.financing import financing_research, financing_tax_tail
from financial_engine.operational import column
from financial_engine.operational_model import run_operational_research
from financial_engine.statements import statements_research

from . import clean_inputs, agent_inputs
from .prototype_inputs import CASE as PROTOTYPE, PROFILE, apply as apply_prototype
from .research_inputs import Assumptions, CASE, VERSION as INPUT_VERSION, apply

MODEL = "KONTUR-IFTP-REFERENCE"
VERSION = "0.1.0-draft"
CHANGES = {"start_october": "План проекта!D9", "horizon_6": "План проекта!H4"}
LIMITS = [
    "LIM-XLSX-001",
    "LIM-XLSX-002",
    "LIM-XLSX-003",
    "LIM-PARITY-001",
    "D14",
    "D53",
    "D54",
    "D55",
    "FLOAT_DRAFT",
]


def encode(obj):
    return json.dumps(
        obj, sort_keys=True, allow_nan=False, ensure_ascii=False, separators=(",", ":")
    )


def digest(obj):
    return hashlib.sha256(encode(obj).encode()).hexdigest()


RUNTIME_SHA = "9df913307b45d47b39e6a2661584107479028509fda9cb1b18494618ea7428f1"


def check_runtime(settings, *, worker=False):
    if settings.environment != "production":
        return
    if worker and not settings.live_ai_polza_key:
        raise RuntimeError("Missing KONTUR_LIVE_AI_POLZA_KEY on worker")
    try:
        data, digest = bundle(settings.research_bundle)
        if digest != RUNTIME_SHA:
            raise ValueError()
        clean_inputs.layout(data)
    except (OSError, ValueError) as error:
        raise RuntimeError("Missing or invalid IFTP rules. Check the bundled iftp-runtime.json and SHA-256") from error


@lru_cache(maxsize=1)
def bundle(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() == RUNTIME_SHA:
        return json.loads(raw), RUNTIME_SHA
    # The complete test fixture is accepted only in the offline verification suite.
    if (
        hashlib.sha256(raw).hexdigest()
        != "064cf4efb26455895db55b02451c19041d07b6b64df77cdc70242b52b105e33c"
    ):
        raise ValueError("unapproved fixture")
    data = json.loads(raw)
    cases = data["cases"]
    base = cases["baseline"]["parameters"]
    if set(cases) != {"baseline", *CHANGES} or set(base) & data["records"].keys():
        raise ValueError("invalid research inputs")
    for key, param in CHANGES.items():
        inputs = cases[key]["parameters"]
        if inputs.keys() != base.keys() or [k for k in base if base[k] != inputs[k]] != [param]:
            raise ValueError("invalid one-factor fixture")
    return data, hashlib.sha256(raw).hexdigest()


def snapshot(settings, project_id, version, scenario, case, revision, scenario_revision, assumptions=None):
    data, sha = bundle(settings.research_bundle)
    if case == agent_inputs.CASE:
        from financial_engine.monetization import VERSION as methodology
        return dict(project_id=str(project_id), revision=revision, scenario_revision=scenario_revision,
                    version_id=str(version),scenario_id=str(scenario),case=case,model=MODEL,
                    contract=assumptions.data.get("method",methodology),engine=ENGINE_VERSION,bundle=sha,horizon=60,
                    parameter=None,confirmation="ALL_UNCONFIRMED",origin="SYNTHETIC_USER_RESEARCH",
                    synthetic_inputs=assumptions.model_dump(mode="json"))
    if case == clean_inputs.CASE:
        if not settings.research_experiments_enabled or settings.environment != "test":
            raise ValueError("isolated research required")
        entry = dict(parameters=clean_inputs.apply(data, assumptions),
                     synthetic_inputs=assumptions.model_dump(), input_contract=clean_inputs.VERSION)
    elif case == PROTOTYPE:
        if not settings.prototype_finance_enabled or assumptions is None:
            raise ValueError("prototype profile required")
        entry = dict(parameters=apply_prototype(data, assumptions), prototype_inputs=assumptions, input_contract=PROFILE)
    elif case == CASE:
        if not settings.research_experiments_enabled or assumptions is None:
            raise ValueError("synthetic research required")
        entry = {
            "parameters": apply(data, assumptions),
            "synthetic_inputs": assumptions.model_dump(),
            "input_contract": INPUT_VERSION,
        }
    else:
        entry = data["cases"][case]
    return dict(
        project_id=str(project_id),
        revision=revision,
        scenario_revision=scenario_revision,
        version_id=str(version),
        scenario_id=str(scenario) if scenario else None,
        case=case,
        model=MODEL,
        contract=VERSION,
        engine=ENGINE_VERSION,
        bundle=sha,
        horizon=entry["parameters"]["План проекта!H4"],
        parameter=CHANGES.get(case),
        confirmation="ALL_UNCONFIRMED",
        origin="IFTP_PROTOTYPE" if case == PROTOTYPE else "SYNTHETIC_USER_RESEARCH" if case in {CASE, clean_inputs.CASE} else "EXCEL_RESEARCH",
        **entry,
    )


def calculate(settings, snap):
    if snap["case"] == agent_inputs.CASE:
        return agent_inputs.execute(settings,snap)
    data, sha = bundle(settings.research_bundle)
    if snap["case"] == clean_inputs.CASE:
        if (settings.environment != "test" or not settings.research_experiments_enabled
                or snap.get("input_contract") != clean_inputs.VERSION):
            raise ValueError("invalid clean research profile")
        expected = clean_inputs.apply(data, clean_inputs.Inputs.model_validate(snap["synthetic_inputs"]))
    elif snap["case"] == PROTOTYPE:
        if not settings.prototype_finance_enabled or snap.get("input_contract") != PROFILE:
            raise ValueError("prototype disabled")
        expected = apply_prototype(data, snap["prototype_inputs"])
    elif snap["case"] == CASE:
        if not settings.research_experiments_enabled or snap.get("input_contract") != INPUT_VERSION:
            raise ValueError("synthetic research disabled")
        expected = apply(data, Assumptions.model_validate(snap["synthetic_inputs"]))
    else:
        expected = data["cases"][snap["case"]]["parameters"]
    if (sha, snap["contract"], snap["engine"]) != (snap["bundle"], VERSION, ENGINE_VERSION) or (
        snap["parameters"] != expected
    ):
        raise ValueError("snapshot mismatch")
    values = snap["parameters"].copy()
    rules = data["records"]
    results = {}

    def merge(items):
        results.update(items)
        values.update({k: v.value for k, v in items.items()})

    merge(run_operational_research(values, rules).addresses)
    for run in (financing_research, statements_research, financing_tax_tail, statements_research):
        merge(run(values, rules))
    if len(results) != 6674:
        raise ValueError("incomplete calculation")
    errors = []
    trace = []
    for key, item in sorted(results.items()):
        value = item.value
        if isinstance(value, CalculationError):
            errors.append(dict(address=key, code=value.code.value))
            value = None
        trace.append(
            dict(
                address=key,
                rule=item.rule_id,
                value=value,
                dependencies=item.dependencies[:8],
                total=len(item.dependencies),
            )
        )
    sheet = "ОФР + ОДДС!"
    metrics = {
        name: values[sheet + "D" + str(i)]
        for i, name in enumerate(("NPV", "XIRR", "PP", "ROI", "PI", "FCF"), 53)
    }
    metrics = {
        k: dict(value=None, error=v.code.value)
        if isinstance(v, CalculationError)
        else dict(value=v, error=None)
        for k, v in metrics.items()
    }

    def point(c, row):
        v = values[sheet + c + str(row)]
        return None if isinstance(v, CalculationError) else v

    series = [
        dict(
            period=i - 3,
            date_serial=point(column(i), 4),
            profit=point(column(i), 16),
            cash=point(column(i), 46),
        )
        for i in range(4, 64)
    ]
    return dict(metrics=metrics, series=series, errors=errors, trace=trace)


def compare(base, other):
    result = {}
    for key, item in base.items():
        a, b = item["value"], other[key]["value"]
        delta = None if a is None or b is None else b - a
        result[key] = dict(
            delta=delta,
            relative=delta / a if delta is not None and a else None,
            zero_base=a == 0,
            base_error=item["error"],
            alternative_error=other[key]["error"],
        )
    return result
