"""Owner-scoped calculations. Ordinary launches stay closed under the draft contract."""

from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4, uuid5
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import Field, StrictFloat, StrictInt
from sqlalchemy import text
from .auth import StrictModel, audit, current
from . import clean_inputs
from .calculation_service import enabled, start, reference_lab, require_clean
from .financial_inputs import Mapping, submit
from .finance_adapter import LIMITS, bundle, compare
from .prototype_inputs import CASE as PROTOTYPE, PROFILE, validate_draft, apply as apply_prototype, fields as prototype_fields, scenario_parameters
from .projects import project, writable, fixture_versions
from .research_inputs import Assumptions, CASE, VERSION as INPUT_VERSION, public_fields
from financial_engine.operational import column

router = APIRouter(prefix="/api/v1/projects/{project_id}/calculations", tags=["calculations"])


class Launch(StrictModel):
    version_id: UUID
    scenario_id: UUID | None = None


class SavedExperimentLaunch(Launch):
    draft_revision: int = Field(default=0, strict=True, ge=0)


class Research(Launch):
    case: Literal["baseline", "start_october", "horizon_6"]


class Mark(StrictModel):
    research: Literal[True] = True
    methodology: Literal["DRAFT_UNCONFIRMED"] = "DRAFT_UNCONFIRMED"
    production_approved: Literal[False] = False


class Ticket(Mark):
    id: UUID


class Status(Ticket):
    state: Literal["WAITING", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED"]
    version_id: UUID
    scenario_id: UUID | None
    created_at: datetime
    failure: str | None
    attempt: int


class History(Mark):
    items: list[Status]
    next_cursor: UUID | None


class Metric(StrictModel):
    value: float | None
    error: str | None


class Metrics(Mark):
    metrics: dict[str, Metric]


class Error(StrictModel):
    address: str
    code: str


class Result(Metrics):
    job: Status
    model: str
    contract: str
    engine: str
    digest: str
    errors: list[Error]
    error_count: int
    limitations: list[str]


class Point(StrictModel):
    period: int
    date_serial: float | str | None
    profit: float | str | None
    cash: float | str | None


class Trace(StrictModel):
    address: str
    rule: str
    dependencies: list[str]
    total: int


class Page(Mark):
    items: list[Point] | list[Error] | list[Trace]
    next_cursor: int | None


class Pair(StrictModel):
    base: UUID
    alternatives: list[UUID] = Field(min_length=1, max_length=2)


class Difference(StrictModel):
    delta: float | None
    relative: float | None
    zero_base: bool
    base_error: str | None
    alternative_error: str | None


class Comparison(Mark):
    alternative: UUID
    parameter: str
    base_value: float
    alternative_value: float
    changes: dict[str, Difference]


def access(project_id: UUID, request: Request, actor=Depends(current)):
    settings = request.app.state.settings
    if not enabled(settings) or str(actor["id"]) != settings.research_owner:
        raise HTTPException(403)
    with request.app.state.engine.begin() as conn:
        project(conn, project_id, actor["id"])
        yield conn


@router.post("", status_code=202)
def ordinary(project_id: UUID, data: SavedExperimentLaunch, request: Request,
             idempotency_key: UUID | None = Header(default=None), conn=Depends(access)):
    settings = request.app.state.settings
    if not settings.prototype_finance_enabled:
        raise HTTPException(403)
    if idempotency_key is None:
        raise HTTPException(422, "Idempotency key required")
    return Ticket(id=start(conn, settings, UUID(settings.research_owner), project_id, data.version_id,
                           data.scenario_id, idempotency_key, PROTOTYPE, draft_revision=data.draft_revision))


@router.post("/research", status_code=202)
def launch(
    project_id: UUID,
    data: Research,
    request: Request,
    idempotency_key: UUID = Header(),
    conn=Depends(access),
) -> Ticket:
    s = request.app.state.settings
    return Ticket(
        id=start(
            conn,
            s,
            UUID(s.research_owner),
            project_id,
            data.version_id,
            data.scenario_id,
            idempotency_key,
            data.case,
        )
    )


class CleanExperiment(Launch):
    scenario_id: UUID
    assumptions: clean_inputs.Inputs


class Experiment(Launch):
    assumptions: Assumptions


class ExperimentPair(StrictModel):
    base: UUID
    alternative: UUID


def allow_experiment(request):
    if not request.app.state.settings.research_experiments_enabled:
        raise HTTPException(403)



class ExperimentDraft(Launch):
    revision: int = Field(ge=0)
    assumptions: dict[str, StrictInt | StrictFloat | str]
    locked: set[str] | None = Field(default=None, max_length=100)


def finance_scope(conn, project_id, version_id, scenario_id, *, prototype):
    from .project_inputs import scope_params

    params = scope_params(conn, project_id, version_id, "finance", scenario_id)
    if prototype:
        params["scope"] = "prototype:" + params["scope"]
    return params


def draft_scope(conn, request, project_id, version_id, scenario_id):
    return finance_scope(conn, project_id, version_id, scenario_id,
                         prototype=request.app.state.settings.prototype_finance_enabled)


@router.get("/experiment-draft")
def experiment_draft(project_id: UUID, version_id: UUID, request: Request,
                     scenario_id: UUID | None = None, conn=Depends(access)):
    from .project_inputs import read

    allow_experiment(request)
    scope = draft_scope(conn, request, project_id, version_id, scenario_id)
    draft = read(conn, scope)
    if request.app.state.settings.prototype_finance_enabled:
        draft["test_fixture"] = version_id in fixture_versions(conn, project_id)
        draft["fixture_editable"] = bool(request.app.state.settings.environment == "test" and
                                          request.app.state.settings.browser_mock_ai and draft["test_fixture"])
        draft["origins"] = read(conn, {**scope, "scope": scope["scope"].replace("prototype:", "prototype-origin:", 1)})["data"]
    return draft


@router.put("/experiment-draft")
def save_experiment_draft(project_id: UUID, data: ExperimentDraft, request: Request,
                          conn=Depends(access)):
    from .project_inputs import read, save

    allow_experiment(request)
    settings = request.app.state.settings
    if settings.prototype_finance_enabled:
        workbook = bundle(settings.research_bundle)[0]
        if data.locked is not None and not data.locked <= data.assumptions.keys():
            raise HTTPException(422, "Locked input must have a saved value")
        try:
            validate_draft(workbook, data.assumptions)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
    else:
        fields = {field["key"]: field for field in public_fields()}
        if any(key not in fields or type(value) is not int or
               not fields[key]["minimum"] <= value <= fields[key]["maximum"]
               for key, value in data.assumptions.items()):
            raise HTTPException(422, "Invalid research input")
    params = draft_scope(conn, request, project_id, data.version_id, data.scenario_id)
    owner = UUID(settings.research_owner)
    writable(project(conn, project_id, owner, lock=True))
    if settings.prototype_finance_enabled and not settings.browser_mock_ai and data.version_id in fixture_versions(conn, project_id):
        raise HTTPException(409, "Test version is read-only")
    previous = read(conn, params)
    result = save(conn, params, owner, data.revision, data.assumptions)
    if settings.prototype_finance_enabled:
        origin_scope = {**params, "scope": params["scope"].replace("prototype:", "prototype-origin:", 1)}
        origins = read(conn, origin_scope)
        metadata = {k: dict(v) for k, v in origins["data"].items()
                    if k in data.assumptions and previous["data"].get(k) == data.assumptions[k]}
        for key, value in data.assumptions.items():
            if value != previous["data"].get(key):
                metadata[key] = {"source": "manual"}
            locked = key in data.locked if data.locked is not None else origins["data"].get(key, {}).get("locked", False)
            if locked:
                metadata.setdefault(key, {"source": "manual"})["locked"] = True
            elif metadata.get(key, {}).get("locked"):
                metadata[key] = {k: v for k, v in metadata[key].items() if k != "locked"}
        if metadata != origins["data"]:
            save(conn, origin_scope, owner, origins["revision"], metadata)
    return result


@router.get("/experiments")
def experiment_fields(project_id: UUID, request: Request, actor=Depends(current)):
    with request.app.state.engine.connect() as conn:
        project(conn, project_id, actor["id"])
    s = request.app.state.settings
    available = enabled(s) and str(actor["id"]) == s.research_owner and s.research_experiments_enabled
    if available and s.prototype_finance_enabled:
        fields = prototype_fields(bundle(s.research_bundle)[0])
        return {"available": True, "contract": PROFILE, "fields": [dict(f, default=None) for f in fields]}
    return {"available": available, "contract": INPUT_VERSION, "fields": public_fields() if available else []}


@router.post("/experiments", status_code=202)
def launch_experiment(project_id: UUID, data: Experiment | Mapping | CleanExperiment, request: Request,
                      idempotency_key: UUID = Header(), conn=Depends(access)) -> Ticket:
    allow_experiment(request)
    s = request.app.state.settings
    if isinstance(data, CleanExperiment):
        return Ticket(id=start(conn, s, UUID(s.research_owner), project_id, data.version_id,
                               data.scenario_id, idempotency_key, clean_inputs.CASE, data.assumptions))
    if isinstance(data, Mapping):
        if data.project_id != project_id:
            raise HTTPException(404)
        try:
            return Ticket(id=submit(conn, s, UUID(s.research_owner), idempotency_key, data))
        except ValueError:
            raise HTTPException(422, "Invalid synthetic IFTP mapping") from None
    return Ticket(id=start(conn, s, UUID(s.research_owner), project_id, data.version_id,
                           data.scenario_id, idempotency_key, CASE, data.assumptions))


@router.post("/experiments/from-draft", status_code=202)
def launch_saved_experiment(project_id: UUID, data: SavedExperimentLaunch, request: Request,
                            idempotency_key: UUID = Header(), conn=Depends(access)) -> Ticket:
    allow_experiment(request)
    settings = request.app.state.settings
    return Ticket(id=start(conn, settings, UUID(settings.research_owner), project_id, data.version_id,
                           data.scenario_id, idempotency_key, PROTOTYPE if settings.prototype_finance_enabled else CASE,
                           draft_revision=data.draft_revision))


@router.post("/experiments/compare")
def compare_experiments(project_id: UUID, pair: ExperimentPair, request: Request,
                        conn=Depends(access)) -> dict[str, Difference]:
    allow_experiment(request)
    base, alternate = (fetch(conn, project_id, job, True) for job in (pair.base, pair.alternative))
    a, b = base["snapshot"], alternate["snapshot"]
    if (base["scenario_id"] or not alternate["scenario_id"] or
        a["case"] != b["case"] or a["case"] not in {CASE, PROTOTYPE} or
        any(a.get(k) != b.get(k) for k in ("version_id", "bundle", "input_contract", "engine", "contract"))):
        raise HTTPException(409)
    return {key: Difference(**value) for key, value in compare(base["metrics"], alternate["metrics"]).items()}


SCENARIO_NAMES = ("Пессимистичный", "Базовый", "Оптимистичный")


class PrototypeScenarios(StrictModel):
    version_id: UUID
    draft_revision: int = Field(strict=True, ge=0)
    parameter: str = Field(max_length=32)
    sales: tuple[StrictInt, StrictInt, StrictInt]


class AutomaticPrototypeScenarios(StrictModel):
    answer_revision: int | None = Field(default=None, strict=True, ge=1)
    scenario_id: UUID | None = None
    version_id: UUID
    draft_revision: int = Field(strict=True, ge=0)
    accepted: Literal[True]


@router.post("/experiments/three-scenarios", status_code=202)
def calculate_three(project_id: UUID, data: PrototypeScenarios, request: Request,
                    idempotency_key: UUID = Header(), conn=Depends(access)):
    return scenario_batch(project_id, data, request.app.state.settings, idempotency_key, conn)


@router.post("/experiments/automatic-scenarios", status_code=202)
def calculate_automatic(project_id: UUID, data: AutomaticPrototypeScenarios, request: Request,
                         idempotency_key: UUID = Header(), conn=Depends(access)):
    return scenario_batch(project_id, data, request.app.state.settings, idempotency_key, conn)


def scenario_batch(project_id, data, settings, idempotency_key, conn, *, proposals=(), analysis_run=None, plan_description="", sales=None):
    from .project_inputs import read, save
    from .prototype_inputs import apply_agent_proposals

    if not settings.prototype_finance_enabled:
        raise HTTPException(403)
    owner = UUID(settings.research_owner)
    writable(project(conn, project_id, owner, lock=True))
    keys = [uuid5(idempotency_key, name) for name in SCENARIO_NAMES]
    signature = data.model_dump(mode="json")
    if signature.get("answer_revision") is None:
        signature.pop("answer_revision",None)
    if signature.get("scenario_id") is None:
        signature.pop("scenario_id", None)
    if analysis_run:
        signature["analysis_run"] = str(analysis_run)
    replay = conn.execute(text("""
        SELECT j.id,j.version_id,j.request_key,i.snapshot
        FROM calculation_jobs j JOIN calculation_inputs i ON i.job_id=j.id
        WHERE j.project_id=:p AND j.request_key=ANY(:keys)
    """), dict(p=project_id, keys=keys)).mappings().all()
    if replay:
        if len(replay) != 3 or any(
            (row["snapshot"].get("workflow_provenance") or {}).get("scenario_request") != signature
            for row in replay
        ):
            raise HTTPException(409)
        found = {row["request_key"]: row["id"] for row in replay}
        return {"version_id": replay[0]["version_id"], "jobs": [found[key] for key in keys]}

    if not reference_lab(settings):
        require_clean()
    source_id = getattr(data, "scenario_id", None)
    original = finance_scope(conn, project_id, data.version_id, source_id, prototype=True)
    draft = read(conn, original)
    if draft["revision"] != data.draft_revision:
        raise HTTPException(409, "Saved inputs changed")
    workbook = bundle(settings.research_bundle)[0]
    fixture = settings.environment == "test" and settings.browser_mock_ai
    if data.version_id in fixture_versions(conn, project_id) and not fixture:
        raise HTTPException(409, "Test version is read-only")
    previous_origins = read(conn, {**original, "scope": "prototype-origin:" + str(source_id or "")})["data"]
    saved, input_origins = apply_agent_proposals(workbook, draft["data"], previous_origins, proposals)
    clarified = None
    if getattr(data,"answer_revision",None):
        from .clarifications import summarize
        from .project_inputs import scope_params
        answers=read(conn,scope_params(conn,project_id,data.version_id,"assistant"))
        description=conn.execute(text("""SELECT v.description FROM project_versions v JOIN projects p ON p.id=v.project_id
            WHERE v.id=:v AND p.id=:p AND v.description=p.description"""),dict(v=data.version_id,p=project_id)).scalar()
        if description is None or answers["revision"]!=data.answer_revision:
            raise HTTPException(409,"Description or answers changed")
        mapping=summarize(description,answers["data"])
        if mapping["errors"] or not mapping["changes"]:
            raise HTTPException(422,"No compatible inputs")
        saved=dict(saved)
        input_origins=dict(input_origins)
        defaults={i["key"]:i["default"] for i in prototype_fields(workbook)}
        clarified=dict(version=str(data.version_id),revision=data.answer_revision,answers=answers["data"],previous={})
        for key,value in mapping["changes"].items():
            if input_origins.get(key,{}).get("locked"):
                raise HTTPException(409,"Locked input")
            clarified["previous"][key]=saved.get(key,defaults[key])
            saved[key]=value
            input_origins[key]=dict(source="manual",confirmed=True,clarified=True,revision=data.answer_revision,
                                    rationale="Подтверждённое уточнение пользователя")
    if analysis_run:
        for key, meta in input_origins.items():
            if meta.get("source") == "ai_estimate" and previous_origins.get(key, {}).get("source") != "ai_estimate":
                meta["analysis_run"] = str(analysis_run)
    if analysis_run and plan_description:
        from .prototype_inputs import complete_plan
        saved, input_origins = complete_plan(workbook, saved, input_origins, plan_description)
    try:
        cases = (
            scenario_parameters(workbook, saved, input_origins, business_plan=bool(analysis_run or clarified))
            if isinstance(data, AutomaticPrototypeScenarios)
            else manual_scenario_parameters(workbook, draft["data"], previous_origins, data)
        )
        from .markets import lookup, apply_cost, save_inputs
        industry=lookup(conn,project_id,data.version_id)
        if industry:
            industry["mapping"].update(applied=False,conflict=False)
            apply_cost(industry,cases)
        if sales and analysis_run:
            from .license_sales import personalize, price_hypotheses
            cases = price_hypotheses(settings, personalize(workbook, cases, sales, analysis_run), sales)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    if fixture:
        for _, metadata in cases:
            for origin in metadata.values():
                origin["test_fixture"] = True
    scenario_ids = []
    for name in SCENARIO_NAMES:
        sid = conn.execute(text("""SELECT id FROM project_scenarios
            WHERE project_id=:p AND name=:name"""), dict(p=project_id, name=name)).scalar()
        if sid is None:
            sid = uuid4()
            conn.execute(text("""INSERT INTO project_scenarios(id,project_id,name,description)
                VALUES(:id,:p,:name,'Сценарий прототипа ИФТП')"""),
                dict(id=sid, p=project_id, name=name))
            audit(conn, "scenario.created", owner, "scenario", sid)
        scenario_ids.append(sid)
    version = uuid4()
    conn.execute(text("SELECT create_project_version(:p,:owner,:version)"),
                 dict(p=project_id, owner=owner, version=version))
    audit(conn, "version.created", owner, "version", version)
    from .project_inputs import scope_params
    answers = read(conn, scope_params(conn, project_id, data.version_id, "assistant"))
    if answers["data"]:
        save(conn, scope_params(conn, project_id, version, "assistant"), owner, 0, answers["data"])
    if industry:
        industry["mapping"]["version_id"]=str(version)
        save_inputs(conn,project_id,version,industry)
    save(conn, finance_scope(conn, project_id, version, None, prototype=True), owner, 0, cases[1][0])
    draft = finance_scope(conn, project_id, version, None, prototype=True)
    save(conn, {**draft, "scope": "prototype-origin:"}, owner, 0, cases[1][1])
    ids = []
    for name, sid, key, (inputs, scenario_origins) in zip(SCENARIO_NAMES, scenario_ids, keys, cases, strict=True):
        draft = finance_scope(conn, project_id, version, sid, prototype=True)
        save(conn, draft, owner, 0, inputs)
        save(conn, {**draft, "scope": f"prototype-origin:{sid}"}, owner, 0, scenario_origins)
        ids.append(start(conn, settings, owner, project_id, version, sid, key, PROTOTYPE,
                         inputs, provenance={**({"clarifications":clarified} if clarified else {}), **({"sales": sales} if sales else {}), "scenario_request": signature, "scenario_name": name,
                                             "source": "AI_PROTOTYPE" if analysis_run else "USER_CONFIRMED_SENSITIVITY",
                                             "input_origins": scenario_origins}))
    return {"version_id": version, "jobs": ids}


def manual_scenario_parameters(workbook, saved, origins, data):
    field = next((f for f in prototype_fields(workbook)
                  if f["key"] == data.parameter and f["unit"] == "шт./мес."), None)
    low, middle, high = data.sales
    if not field or not low < middle < high:
        raise ValueError("Choose three increasing monthly sales volumes")
    if origins.get(data.parameter, {}).get("locked"):
        raise HTTPException(409, "Unlock this sales input before varying it")
    output = []
    for volume in data.sales:
        values = {**saved, data.parameter: volume}
        apply_prototype(workbook, values)
        output.append((values, {**origins, data.parameter: {"source": "scenario"}}))
    return output


@router.get("/experiments/three-scenarios")
def three_scenario_results(project_id: UUID, version_id: UUID, request: Request, conn=Depends(access)):
    if not request.app.state.settings.prototype_finance_enabled:
        raise HTTPException(403)
    draft_scope(conn, request, project_id, version_id, None)
    return scenario_rows(conn, project_id, version_id, request.app.state.settings.research_bundle)


def scenario_rows(conn, project_id, version_id, path, ids=None):
    """Use a single transaction batch, or the exact job ids pinned by a workflow."""
    from .scenario_explanation import assess, explain

    records = conn.execute(text("""
        SELECT DISTINCT ON (s.name) s.name,j.id,j.state,r.metrics,j.created_at,j.scenario_id,
               i.snapshot->'workflow_provenance' AS origin,
               (SELECT json_agg(cell) FROM json_array_elements(r.trace) AS cell
                WHERE cell->>'address' ~ '^ОФР [+] ОДДС![A-Z]+(9|10|11|46)$'
                OR cell->>'address' ~ '^Расходы и Выручка![A-Z]+43$'
                OR cell->>'address' IN ('Расходы и Выручка!D38','Расходы и Выручка!D40')) AS points,
               i.snapshot->'prototype_inputs' AS inputs,
               i.snapshot->'workflow_provenance'->'clarifications'->>'revision' AS clarification_revision,
               (SELECT json_object_agg(c->>'address', c->'value') FROM json_array_elements(r.trace) AS c
                WHERE c->>'address' IN ('Расходы и Выручка!D38','Расходы и Выручка!D40')) AS pricing,
               coalesce(d.data,'{}'::jsonb) IS DISTINCT FROM (i.snapshot->'prototype_inputs')::jsonb AS stale
        FROM calculation_jobs j
        JOIN version_scenarios s ON s.version_id=j.version_id AND s.scenario_id=j.scenario_id
        JOIN calculation_inputs i ON i.job_id=j.id
        LEFT JOIN calculation_results r ON r.job_id=j.id
        LEFT JOIN project_input_drafts d ON d.project_id=j.project_id AND d.version_id=j.version_id
          AND d.section='finance' AND d.scope='prototype:'||j.scenario_id::text
        WHERE j.project_id=:p AND j.version_id=:v AND s.name=ANY(:names)
          AND (CAST(:ids AS uuid[]) IS NULL OR j.id=ANY(CAST(:ids AS uuid[])))
          AND i.snapshot->>'case'=:profile
        ORDER BY s.name,j.created_at DESC,j.id DESC
    """), dict(p=project_id, v=version_id, names=list(SCENARIO_NAMES), ids=ids, profile=PROTOTYPE)).mappings()
    by_name = {row["name"]: dict(row) for row in records}
    rows=[by_name[name] for name in SCENARIO_NAMES if name in by_name]
    newest = max((r["created_at"] for r in rows), default=None)
    for index,name in enumerate(SCENARIO_NAMES):
        if name in by_name:
            row = by_name[name]
            assess(row, index)
            if ids is None and row["created_at"] != newest:
                rows.remove(row)
    explain(path, rows)
    return rows


STATEMENT_ROWS = {"revenue": 9, "cost": 10, "marketing": 11, "profit": 16,
                  "payroll_paid": 24, "investment_paid": 32, "cash": 46}

PROTOTYPE_STATEMENTS = {
    "interest": 12, "pre_tax": 13, "tax": 14, "operating_receipts": 21, "operating_payments": 22,
    "investment_receipts": 31, "funding_receipts": 35, "debt_raised": 36, "equity_raised": 37,
    "funding_payments": 39, "principal_paid": 40, "net_cash": 44, "cumulative_cash": 45,
}


@router.get("/experiments/{job_id}/saved")
def saved_experiment(project_id: UUID, job_id: UUID, request: Request, conn=Depends(access)):
    allow_experiment(request)
    record = fetch(conn, project_id, job_id)
    row = conn.execute(text("""SELECT i.snapshot,i.digest,r.metrics,r.trace,r.errors
        FROM calculation_inputs i LEFT JOIN calculation_results r ON r.job_id=i.job_id
        WHERE i.job_id=:id"""), {"id": job_id}).mappings().one()
    snap = row["snapshot"]
    if snap["case"] not in {CASE, PROTOTYPE, clean_inputs.CASE}:
        raise HTTPException(404)
    trace = {item["address"]: item["value"] for item in row["trace"] or []}
    return dict(job=status(record), contract=snap["input_contract"], digest=row["digest"],
                funding=trace.get("Финансирование и Налоги!D14"),
                draft_revision=snap.get("draft_revision"), assumptions=snap.get("prototype_inputs", snap.get("synthetic_inputs")), metrics=row["metrics"], errors=row["errors"],
                provenance=snap.get("workflow_provenance"),
                periods=[dict(period=i-3, **{
                    key: trace.get(f"ОФР + ОДДС!{column(i)}{row}")
                    for key, row in (STATEMENT_ROWS | (PROTOTYPE_STATEMENTS if snap["case"] in {PROTOTYPE, clean_inputs.CASE} else {})).items()
                }) for i in range(4, 4+int(snap["horizon"]))] if trace else [])

def status(row):
    return Status(
        **{
            k: row[k]
            for k in (
                "id",
                "state",
                "version_id",
                "scenario_id",
                "created_at",
                "failure",
                "attempt",
            )
        }
    )


def fetch(conn, pid, jid, output=False):
    sql = "SELECT * FROM calculation_jobs WHERE project_id=:p AND id=:j"
    row = conn.execute(text(sql), dict(p=pid, j=jid)).mappings().first()
    if not row:
        raise HTTPException(404)
    if not output:
        return row
    if row["state"] not in ("PARTIAL", "SUCCEEDED"):
        raise HTTPException(409)
    return (
        conn.execute(
            text("""SELECT j.*,i.digest,i.snapshot,r.metrics,json_array_length(r.errors) AS error_count
        FROM calculation_jobs j JOIN calculation_inputs i ON i.job_id=j.id JOIN calculation_results r ON r.job_id=j.id
        WHERE j.project_id=:p AND j.id=:j"""),
            dict(p=pid, j=jid),
        )
        .mappings()
        .one()
    )


@router.get("")
def history(
    project_id: UUID,
    cursor: UUID | None = None,
    limit: int = Query(20, ge=1, le=50),
    conn=Depends(access),
) -> History:
    params = dict(p=project_id, n=limit + 1)
    clause = ""
    if cursor:
        anchor = fetch(conn, project_id, cursor)
        params.update(t=anchor["created_at"], j=cursor)
        clause = " AND (created_at,id)<(:t,:j)"
    rows = (
        conn.execute(
            text(
                "SELECT * FROM calculation_jobs WHERE project_id=:p"
                + clause
                + " ORDER BY created_at DESC,id DESC LIMIT :n"
            ),
            params,
        )
        .mappings()
        .all()
    )
    return History(
        items=[status(r) for r in rows[:limit]],
        next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
    )


@router.post("/compare")
@router.post("/sensitivity")
def comparison(project_id: UUID, data: Pair, conn=Depends(access)) -> list[Comparison]:
    base = fetch(conn, project_id, data.base, True)
    if base["scenario_id"] or len(set(data.alternatives)) != len(data.alternatives):
        raise HTTPException(422)
    items = []
    for jid in data.alternatives:
        other = fetch(conn, project_id, jid, True)
        a, b = base["snapshot"], other["snapshot"]
        if not other["scenario_id"] or any(
            a[k] != b[k] for k in ("version_id", "bundle", "engine", "contract")
        ):
            raise HTTPException(409)
        if [k for k in a["parameters"] if a["parameters"][k] != b["parameters"][k]] != [
            b["parameter"]
        ]:
            raise HTTPException(409)
        items.append(
            Comparison(
                alternative=jid,
                parameter=b["parameter"],
                base_value=a["parameters"][b["parameter"]],
                alternative_value=b["parameters"][b["parameter"]],
                changes=compare(base["metrics"], other["metrics"]),
            )
        )
    return items


@router.get("/{job_id}")
def get_status(project_id: UUID, job_id: UUID, conn=Depends(access)) -> Status:
    return status(fetch(conn, project_id, job_id))


@router.get("/{job_id}/metrics")
def metrics(project_id: UUID, job_id: UUID, conn=Depends(access)) -> Metrics:
    return Metrics(metrics=fetch(conn, project_id, job_id, True)["metrics"])


def subset(conn, jid, kind, cursor, limit):
    # The column is selected exclusively from this closed internal mapping.
    column = {"errors": "errors", "series": "series", "trace": "trace"}[kind]
    clause = (
        " AND elem->>'address' IN ('ОФР + ОДДС!D53','ОФР + ОДДС!D54','ОФР + ОДДС!D55','ОФР + ОДДС!D56','ОФР + ОДДС!D57','ОФР + ОДДС!D58')"
        if kind == "trace"
        else ""
    )
    rows = (
        conn.execute(
            text(f"""SELECT elem FROM calculation_results CROSS JOIN LATERAL
        json_array_elements({column}) WITH ORDINALITY AS parts(elem,seq)
        WHERE job_id=:j {clause} ORDER BY seq LIMIT :n OFFSET :c"""),
            dict(j=jid, n=limit + 1, c=cursor),
        )
        .scalars()
        .all()
    )
    if kind == "trace":
        for item in rows:
            item.pop("value")
    return Page(items=rows[:limit], next_cursor=cursor + limit if len(rows) > limit else None)


@router.get("/{job_id}/result")
def result(project_id: UUID, job_id: UUID, conn=Depends(access)) -> Result:
    row = fetch(conn, project_id, job_id, True)
    return Result(
        job=status(row),
        metrics=row["metrics"],
        digest=row["digest"],
        limitations=LIMITS,
        errors=subset(conn, job_id, "errors", 0, 20).items,
        error_count=row["error_count"],
        **{k: row["snapshot"][k] for k in ("model", "contract", "engine")},
    )


@router.get("/{job_id}/{kind}")
def detail(
    project_id: UUID,
    job_id: UUID,
    kind: Literal["series", "trace", "errors"],
    cursor: int = Query(0, ge=0, le=6674),
    limit: int = Query(20, ge=1, le=60),
    conn=Depends(access),
) -> Page:
    fetch(conn, project_id, job_id, True)
    return subset(conn, job_id, kind, cursor, limit)
