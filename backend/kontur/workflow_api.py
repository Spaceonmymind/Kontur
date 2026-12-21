"""Owner-scoped workflow definitions, execution and human decisions."""

from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import Field
from sqlalchemy import text

from . import dialogue, analysis_scope
from .analysis_interaction import Reply
from .agent_inputs import RequestData as ReplayInputs
from .auth import StrictModel, current
from .projects import project, writable, analysis_source, fixture_versions
from .research_api import job as research_job
from .documents import ready
from .investment_analysis import Analysis, hydrate_analysis
from .workflow_definition import Definition, Name
from .workflow_preflight import assess
from .workflow_live import authorize, binding, consent, has_live_roles
from .workflow_state import (
    STEP_FINAL,
    TERMINAL,
    encode,
    event,
    graph,
    lock,
    steps,
    sync,
    transition,
)

router = APIRouter(prefix="/api/v1/projects/{project_id}/workflows", tags=["workflows"])


class Create(StrictModel):
    name: Name
    version: int = Field(ge=1)
    input_version: UUID
    scenario_id: UUID | None = None


class LiveConsent(Create):
    accepted: Literal[True]
    configuration: str = Field(pattern=r"^[a-f0-9]{64}$")
    upper_rub: str = Field(min_length=1, max_length=40)


class Decision(StrictModel):
    decision: Literal["approved", "rejected", "corrected", "clarification"]
    corrected: str | None = Field(default=None, max_length=200)


class ReviewView(StrictModel):
    snapshots: list[dict]
    conclusions: list[dict]
    arbitrations: list[dict]
    decisions: list[dict]


def scope(project_id: UUID, request: Request, actor=Depends(current)):
    with request.app.state.engine.begin() as conn:
        row = project(conn, project_id, actor["id"], lock=request.method == "POST")
        if request.method == "POST":
            if not request.app.state.settings.workflow_enabled:
                raise HTTPException(503)
            writable(row)
        yield conn, actor["id"]


def owned(conn, pid, run, *, mutate=False):
    if mutate:
        row = (
            conn.execute(
                text("SELECT * FROM workflows WHERE id=:id AND project_id=:p FOR UPDATE"),
                dict(id=run, p=pid),
            )
            .mappings()
            .first()
        )
    else:
        row = (
            conn.execute(
                text("SELECT * FROM workflows WHERE id=:id AND project_id=:p"), dict(id=run, p=pid)
            )
            .mappings()
            .first()
        )
    if not row:
        raise HTTPException(404)
    return dict(row)


@router.post("/definitions/{name}", status_code=201)
def define(
    project_id: UUID, name: Name, data: Definition, context=Depends(scope, scope="function")
):
    from .project_analysis import NAME as ANALYSIS_NAME

    if name in {ANALYSIS_NAME, dialogue.NAME} or any(step.executor.kind in {"project_evidence", "prototype_scenario_batch", "controlled_opinion"} for step in data.steps):
        raise HTTPException(422, "Reserved project analysis")
    if data.max_ai_calls > 8 or len(data.steps) > 16 or data.context_bytes > 32000:
        raise HTTPException(422, "Workflow size exceeds the public limit")
    conn, _ = context
    for step in data.steps:
        cfg = step.executor
        if cfg.kind == "document":
            ready(conn, project_id, cfg.document, cfg.version)
        if cfg.kind == "research":
            research_job(conn, project_id, cfg.job)
    version = conn.execute(
        text("""SELECT coalesce(max(version),0)+1 FROM workflow_definitions
        WHERE project_id=:p AND name=:name"""),
        dict(p=project_id, name=name),
    ).scalar_one()
    conn.execute(
        text("""INSERT INTO workflow_definitions VALUES(:p,:name,:v,CAST(:graph AS jsonb))"""),
        dict(p=project_id, name=name, v=version, graph=data.model_dump_json()),
    )
    return {"name": name, "version": version}


class DefinitionSummary(StrictModel):
    name: Name
    version: int


@router.get("/definitions")
def definitions(
    project_id: UUID,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    context=Depends(scope),
) -> list[DefinitionSummary]:
    conn, _ = context
    rows = conn.execute(
        text("""SELECT name, max(version) AS version FROM workflow_definitions
               WHERE project_id=:p GROUP BY name ORDER BY name LIMIT :n OFFSET :off"""),
        dict(p=project_id, n=limit, off=offset),
    ).mappings()
    return [DefinitionSummary.model_validate(row) for row in rows]


@router.get("/definitions/{name}/{version}")
def definition(project_id: UUID, name: Name, version: int, context=Depends(scope)):
    conn, _ = context
    value = conn.execute(
        text(
            """SELECT graph FROM workflow_definitions WHERE project_id=:p AND name=:name AND version=:v"""
        ),
        dict(p=project_id, name=name, v=version),
    ).scalar()
    if value is None:
        raise HTTPException(404)
    return value


@router.post("", status_code=201)
def create(
    project_id: UUID,
    data: Create,
    idempotency_key: UUID = Header(),
    context=Depends(scope, scope="function"),
):
    conn, actor = context
    params = dict(p=project_id, id=uuid4(), owner=actor, key=idempotency_key, **data.model_dump())
    existing = (
        conn.execute(
            text("SELECT * FROM workflows WHERE project_id=:p AND request_key=:key"), params
        )
        .mappings()
        .first()
    )
    if existing:
        if any(existing[k] != v for k, v in data.model_dump().items()):
            raise HTTPException(409)
        return {"id": existing["id"], "state": existing["state"]}
    if (
        conn.execute(
            text("""SELECT count(*) FROM workflows WHERE project_id=:p AND state NOT IN
        ('SUCCEEDED','PARTIAL','CANCELLED','FAILED','BLOCKED')"""),
            params,
        ).scalar_one()
        >= 4
    ):
        raise HTTPException(429)
    if not conn.execute(
        text("SELECT 1 FROM project_versions WHERE id=:input_version AND project_id=:p"), params
    ).scalar():
        raise HTTPException(404)
    if (
        data.scenario_id
        and not conn.execute(
            text(
                "SELECT 1 FROM version_scenarios WHERE version_id=:input_version AND scenario_id=:scenario_id"
            ),
            params,
        ).scalar()
    ):
        raise HTTPException(404)
    config = Definition.model_validate(definition(project_id, data.name, data.version, context))
    conn.execute(
        text("""INSERT INTO workflows(id,project_id,owner_id,input_version,scenario_id,name,version,request_key,state)
        VALUES(:id,:p,:owner,:input_version,:scenario_id,:name,:version,:key,'CREATED')"""),
        params,
    )
    conn.execute(
        text("INSERT INTO workflow_steps(workflow_id,name,token) VALUES(:id,:step,:token)"),
        [dict(id=params["id"], step=s.name, token=uuid4()) for s in config.steps],
    )
    event(conn, params["id"], "CREATED", actor=actor)
    return {"id": params["id"], "state": "CREATED"}


@router.get("")
def history(
    project_id: UUID,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    name: Name | None = None,
    context=Depends(scope),
):
    conn, _ = context
    return (
        conn.execute(
            text("""SELECT id,name,version,state,created_at,
            (SELECT s.result->>'version_id' FROM workflow_steps s
             WHERE s.workflow_id=workflows.id AND s.name='scenarios') AS calculation_version,
            EXISTS(SELECT 1 FROM workflow_events e WHERE e.workflow_id=workflows.id
             AND e.event='PROJECT_ANALYSIS_CONTEXT' AND e.data->>'test_fixture'='true') AS test_fixture
            FROM workflows WHERE project_id=:p
        AND (CAST(:name AS varchar) IS NULL OR name=CAST(:name AS varchar))
        ORDER BY created_at DESC,id LIMIT :n OFFSET :off"""),
            dict(p=project_id, n=limit, off=offset, name=name),
        )
        .mappings()
        .all()
    )


class InvestmentHistory(StrictModel):
    workflow_ids: list[UUID]
    next_offset: int | None


@router.get("/investment-history")
def investment_history(
    project_id: UUID,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    context=Depends(scope),
) -> InvestmentHistory:
    conn, _ = context
    ids = conn.execute(text("""
        SELECT w.id FROM workflows w WHERE w.project_id=:project
        AND EXISTS(SELECT 1 FROM workflow_steps s WHERE s.workflow_id=w.id
                   AND s.state='SUCCEEDED' AND s.result->>'kind'='investment_analysis')
        ORDER BY w.created_at DESC,w.id DESC LIMIT :limit OFFSET :offset
    """), dict(project=project_id, limit=limit + 1, offset=offset)).scalars().all()
    return InvestmentHistory(workflow_ids=ids[:limit], next_offset=offset + limit if len(ids) > limit else None)


@router.post("/iftp2-replay/{version}", status_code=201)
def replay_inputs(project_id: UUID, version: UUID, data: ReplayInputs, request: Request,
                  idempotency_key: UUID = Header(), context=Depends(scope, scope="function")):
    from .agent_replay import launch
    return launch(context, request.app.state.settings, project_id, version, idempotency_key, data)


class ProjectAnalysisStart(StrictModel):
    source_version: UUID | None = None
    source_scenario: UUID | None = None
    accepted: Literal[True]
    research_urls: list[str] = Field(default_factory=list, max_length=3)
    calculate_prototype: bool = False
    lead_only: bool = False


@router.post("/project-analysis", status_code=201)
def start_project_analysis(project_id: UUID, data: ProjectAnalysisStart, request: Request,
                           idempotency_key: UUID = Header(), context=Depends(scope, scope="function")):
    from .finance_adapter import digest
    from .project_analysis import NAME, capture, definition as build

    conn, actor = context
    settings = request.app.state.settings
    if settings.live_ai_pilot_budget_rub is None:
        raise HTTPException(503)
    selected = project(conn, project_id, actor, lock=True)
    fixture = settings.environment == "test" and settings.browser_mock_ai
    if request.headers.get("X-Kontur-Test-Fixture") == "1" and not fixture:
        raise HTTPException(403)
    replay = conn.execute(text("""SELECT id,state FROM workflows WHERE project_id=:p
        AND name=:name AND request_key=:key"""),
        dict(p=project_id, name=NAME, key=idempotency_key)).mappings().one_or_none()
    if replay:
        original_mode = consent(conn, replay["id"])
        if not original_mode or bool(original_mode.get("test_fixture")) != fixture:
            raise HTTPException(409, "Analysis mode changed")
        return dict(replay)
    if not selected["description"].strip():
        raise HTTPException(422, "Save a project description first")
    source = analysis_source(conn, project_id, fixture=fixture)
    version = source["id"] if source else None
    if version is None:
        version = uuid4()
        conn.execute(text("SELECT create_project_version(:p,:owner,:vid)"),
                     dict(p=project_id, owner=actor, vid=version))
    if source and data.source_version and data.source_version != version:
        raise HTTPException(409, "Project version changed")
    if not source and data.source_version:
        raise HTTPException(409, "Refresh project description")
    if data.source_scenario:
        from .project_inputs import scope_params
        scope_params(conn, project_id, version, "finance", data.source_scenario)
    snapshot = capture(conn, selected, actor, version, settings)
    from .research_api import Specification, create_job
    from .research_fetch import FetchError, normalize
    from urllib.parse import urlsplit
    from uuid import uuid5

    try:
        urls = list(dict.fromkeys(normalize(url) for url in data.research_urls))
    except FetchError:
        raise HTTPException(422, "Invalid research URL") from None
    if urls and (not settings.web_research_allowed(actor) or any(
        urlsplit(url).scheme != "https" or urlsplit(url).hostname not in settings.web_research_hosts for url in urls
    )):
        raise HTTPException(422, "Research URL is not allowed")

    if data.calculate_prototype and (
        not settings.prototype_finance_enabled or str(actor) != settings.research_owner
    ):
        raise HTTPException(403)
    if data.lead_only and (not data.calculate_prototype or urls):
        raise HTTPException(422, "Lead requires prototype without URL collection")
    options = ({"research_urls": urls} if urls else {})
    if data.calculate_prototype:
        options["calculate_prototype"] = True
        options["investment_pipeline"] = 8
        if data.lead_only:
            options["lead_only"] = True
        if data.source_scenario:
            options["source_scenario"] = str(data.source_scenario)
    if data.calculate_prototype and settings.web_research_allowed(actor):
        snapshot["research"] = []  # new research is a result, not a mutable input to idempotency
    if data.calculate_prototype and not data.lead_only and settings.web_research_allowed(actor):
        options["planned_search"] = True
    signature = digest({**snapshot, **options})
    previous = conn.execute(text("""SELECT w.id,w.state FROM workflows w JOIN workflow_events e
        ON e.workflow_id=w.id AND e.event='PROJECT_ANALYSIS_CONTEXT'
        WHERE w.project_id=:p AND w.name=:name AND
        (w.state IN ('CREATED','QUEUED','RUNNING','WAITING_FOR_INPUT')
            AND coalesce((e.data->>'test_fixture')::boolean,false)=:fixture
            OR (e.data->>'signature'=:signature AND w.state IN ('SUCCEEDED','PARTIAL','FAILED','BLOCKED')
                AND coalesce((e.data->>'test_fixture')::boolean,false)=:fixture))
        ORDER BY w.created_at DESC LIMIT 1"""), dict(p=project_id, name=NAME, signature=signature, fixture=fixture)
    ).mappings().first()
    if previous:
        return dict(previous)
    conn.execute(text("SELECT pg_advisory_xact_lock(803111)"))
    auto = not data.lead_only and data.calculate_prototype and settings.web_research_allowed(actor)
    if (urls or auto) and not options.get("planned_search"):
        from .research_jobs import market_query
        spec = Specification(query=(snapshot.get("industry",{}).get("query") or market_query(snapshot["description"])) if auto else "Рынок, конкуренты и цены проекта",
                             category="business_plan" if auto else "general", urls=urls, region="Россия", cache=False)
        research = create_job(conn, project_id, uuid5(idempotency_key, "market"), spec.model_dump(mode="json"))
        snapshot["research_job"] = str(research["id"])
    snapshot.update(options)
    dag = build(conn, snapshot)
    revision = conn.execute(text("""INSERT INTO workflow_definitions
        SELECT :p,CAST(:name AS varchar),coalesce(max(version),0)+1,CAST(:graph AS jsonb)
        FROM workflow_definitions WHERE project_id=:p AND name=CAST(:name AS varchar) RETURNING version"""),
        dict(p=project_id, name=NAME, graph=dag.model_dump_json())).scalar_one()
    ticket = create(project_id, Create(name=NAME, version=revision, input_version=version),
                    idempotency_key, context)
    event(conn, ticket["id"], "PROJECT_ANALYSIS_CONTEXT", actor=actor,
          data={"signature": signature, "snapshot": snapshot, "test_fixture": fixture})
    event(conn, ticket["id"], "LIVE_COST_ACCEPTED", actor=actor, data={
        "profile": NAME, "version": str(version), "workflow_revision": revision,
        "max_calls": dag.max_ai_calls, "reservation_rub": str(dag.budget_rub), "test_fixture": fixture})
    queue_run(conn, lock(conn, ticket["id"]), dag)
    event(conn, ticket["id"], "START", actor=actor)
    return {"id": ticket["id"], "state": lock(conn, ticket["id"])["state"]}


@router.post("/project-analysis/prepare")
def prepare_analysis(project_id: UUID, request: Request, context=Depends(scope, scope="function")):
    """Reuse the current clean revision. Only snapshot when no clean current revision exists."""
    conn, owner = context
    settings = request.app.state.settings
    if settings.browser_mock_ai or not settings.prototype_finance_enabled or str(owner) != settings.research_owner:
        raise HTTPException(403)
    selected = project(conn, project_id, owner, lock=True)
    if not selected["description"].strip():
        raise HTTPException(422)
    source = analysis_source(conn, project_id)
    if source:
        return source
    previous = analysis_source(conn, project_id, previous=True)
    version = uuid4()
    conn.execute(text("SELECT create_project_version(:p,:owner,:v)"),
                 dict(p=project_id, owner=owner, v=version))
    if previous:
        conn.execute(text("""INSERT INTO project_input_drafts(project_id,version_id,section,scope,revision,data)
            SELECT project_id,:v,section,scope,revision,data FROM project_input_drafts
            WHERE project_id=:p AND version_id=:prior AND
            (section='assistant' OR (section='finance' AND scope LIKE 'prototype%'
             AND (split_part(scope,':',2)='' OR split_part(scope,':',2) IN
                (SELECT scenario_id::text FROM version_scenarios WHERE version_id=:v))))"""),
            dict(p=project_id, prior=previous["id"], v=version))
    from .auth import audit
    audit(conn, "version.created", owner, "version", version)
    return analysis_source(conn, project_id)


@router.get("/project-analysis/{run}")
def project_analysis_report(project_id: UUID, run: UUID, request: Request, context=Depends(scope),
                            user=Depends(current)):
    result = build_analysis_report(project_id, run, request, context)
    settings = request.app.state.settings
    if user["role"] != "ADMIN" and not (settings.environment == "test" and settings.browser_mock_ai
                                        and result["test_fixture"]):
        result.pop("diagnostics", None)
    return result


def build_analysis_report(project_id, run, request, context):
    from .finance_adapter import digest
    from .project_analysis import NAME, capture, report, stored

    conn, actor = context
    row = owned(conn, project_id, run)
    if row["name"] != NAME:
        raise HTTPException(404)
    frozen = stored(conn, run)
    current_project = project(conn, project_id, actor)
    current = capture(conn, current_project, actor, row["input_version"], request.app.state.settings)
    original = frozen["snapshot"]
    if original.get("planned_search"):
        current["planned_search"] = True
    if original.get("research_job") or original.get("planned_search") or original.get("lead_only") and original["public_search"]:
        current["research"] = original["research"]
    if original.get("research_urls"):
        current["research"] = original["research"]
        current["research_urls"] = original["research_urls"]
    if original.get("calculate_prototype"):
        current["calculate_prototype"] = True
    if original.get("source_scenario"):
        current["source_scenario"] = original["source_scenario"]
    if original.get("lead_only"):
        current["lead_only"] = True
    if original.get("investment_pipeline"):
        current["investment_pipeline"] = original["investment_pipeline"]
    stale = current_project["revision"] != original["project_revision"] or digest(current) != frozen["signature"]
    records = steps(conn, run)
    batch = records.get("scenarios", {}).get("result") or {}
    if batch.get("version_id") and not batch.get("sector"):
        from .calculations import scenario_rows
        pinned = batch.get("scenarios") or []
        if pinned:
            saved = scenario_rows(conn, project_id, UUID(batch["version_id"]),
                                  request.app.state.settings.research_bundle,
                                  [UUID(str(item["id"])) for item in pinned])
            by_id = {str(r["id"]): r for r in saved}
            for item in pinned:
                match = by_id.get(str(item["id"]))
                if not match or match["name"] != item["name"]:
                    item.update(state="FAILED", metrics={})
                    item.pop("license", None)
                    stale = True
                else:
                    item.update({k: match[k] for k in ("state", "assessment", "license", "sensitivity",
                                                       "scenario_id", "created_at") if k in match})
                    item["metrics"] = match["metrics"] or {}
                    stale = stale or match["stale"]
        revised = conn.execute(text("""SELECT EXISTS(
            SELECT 1 FROM project_input_drafts
            WHERE project_id=:p AND version_id=:v AND section='finance'
              AND scope LIKE 'prototype:%' AND revision>1)"""),
            dict(p=project_id, v=UUID(batch["version_id"]))).scalar()
        stale = stale or revised
    diagnostics = []
    restored = []
    preliminary = []
    origins = []
    if row["state"] in TERMINAL:
        calls = {item["id"]: item for item in conn.execute(text("""
            SELECT a.id,a.status,a.details->>'http_status' AS http,
                   a.details->>'finish' AS finish, r.opinion->>'raw' AS raw, r.opinion->>'commentary' AS commentary,
                   a.details->>'content_mode' AS mode, a.details->>'error' AS failure
            FROM ai_calls a LEFT JOIN review_call_results r ON r.call_id=a.id
            WHERE a.workflow=:run AND a.project_key=:project
        """), dict(run=str(run), project=str(project_id))).mappings()}
        for name, step in records.items():
            if not name.startswith("A-"):
                continue
            result = step["result"] or {}
            detail = result.get("referee") or result
            if name in frozen.get("inherited", {}):
                diagnostics.append(frozen["inherited"][name])
                continue
            call = calls.get(str(step["token"]))
            recovered = None
            if (call and call["status"] == "INVALID" and call["mode"] == "json"
                    and name in {"A-13", "A-14", "A-15", "A-16", "A-17"}):
                from .independent_review import recovered_review
                snapshot = records.get("review", {}).get("result") or {}
                recovered = recovered_review(call["raw"], call["finish"], snapshot.get("evidence", {}))
                if recovered:
                    restored.append(dict(role=name, call_id=call["id"], verdict=recovered["verdict"],
                                         reason=recovered["reason"]))
            if not recovered and call and (call["mode"] not in (None, "json") or result.get("validation_errors")
                         or detail.get("technical_error") or result.get("error")):
                shown = {result.get("analysis"), *(o.get("text") for o in result.get("observations", []))}
                from .analysis_content import commentary, unpack
                parsed, prose, _ = unpack(call["raw"])
                note = "\n".join(line for line in commentary(parsed,prose).splitlines() if line not in shown)[:3500]
                if note:
                    preliminary.append(dict(section="market" if name == "A-05" else
                        "business" if name in ("A-03","A-10") else "review" if name <= "A-17" else "investment",
                        text=note))
            diagnostics.append(dict(role=name, sent=bool(call), timed_out=bool(call and call["failure"] == "ReadTimeout"), http=call["http"] if call else None,
                                    outcome=detail.get("technical_error") or result.get("error")
                                    or step["error"] or result.get("status") or step["state"]))
        for scenario in ([] if batch.get("sector") else batch.get("scenarios", [])):
            from collections import Counter

            record = conn.execute(text("""
                SELECT i.snapshot->'prototype_inputs' AS inputs,
                       i.snapshot->'workflow_provenance'->'input_origins' AS origins,
                       (SELECT json_object_agg(cell->>'address',cell->'value')
                        FROM json_array_elements(r.trace) AS cell
                        WHERE cell->>'address' IN ('Капитальные затраты!F15','Финансирование и Налоги!D14',
                            'ОФР + ОДДС!D24','ОФР + ОДДС!AA9','ОФР + ОДДС!BK9')) AS facts
                FROM calculation_inputs i JOIN calculation_jobs j ON j.id=i.job_id
                JOIN calculation_results r ON r.job_id=i.job_id
                WHERE j.project_id=:project AND j.id=:job
            """), dict(project=project_id, job=UUID(scenario["id"]))).mappings().first()
            if record:
                metadata = record["origins"] or {}
                from .prototype_inputs import SENSITIVITY_REASON

                counts = Counter("market" if o["source"] == "ai_estimate" and
                                 any(ref.get("kind") == "research" for ref in o.get("sources", []))
                                 else o["source"] for o in metadata.values())
                origins.append(dict(name=scenario["name"], facts=record["facts"] or {},
                                    reasons={key: SENSITIVITY_REASON[key] for key, origin in metadata.items()
                                             if origin["source"] == "scenario" and key in SENSITIVITY_REASON},
                                    inputs=record["inputs"] or {},
                                    provenance={k: v["source"] for k, v in metadata.items()},
                                    comparisons={k: dict(reference=v["reference"], significant=v["significant"],
                                                         reason=v.get("rationale", ""))
                                                 for k, v in metadata.items() if "significant" in v},
                                    counts=counts))
    continued = conn.execute(text("SELECT 1 FROM workflow_events WHERE workflow_id=:id AND event='CONTINUED_AS'"),
                             dict(id=run)).scalar()
    failures = {s["error"] for s in records.values() if s["error"]}
    reason = ("deadline" if "DEADLINE" in failures else
              "investment_context" if records.get("investment_inputs", {}).get("error") == "CONTEXT_LIMIT"
              else "context" if "CONTEXT_LIMIT" in failures else None)
    calculation_version = conn.execute(text("SELECT version_number FROM project_versions WHERE project_id=:p AND id=:v"),
        dict(p=project_id,v=UUID(str(batch["version_id"])))).scalar() if batch.get("version_id") else None
    return {"calculation_version_number":calculation_version, "stop_reason": reason, "deadline": row["deadline"],
            "continuation": continuation(records, diagnostics) if (
                row["state"] == "PARTIAL" and not continued and not stale and
                bool(frozen.get("test_fixture")) == (request.app.state.settings.environment == "test"
                                                     and request.app.state.settings.browser_mock_ai)
            ) else [],
            "restored": restored, "preliminary": preliminary, "diagnostics":diagnostics, "origins":origins, "description":original["description"],"created_at":row["created_at"], "project_name":current_project["name"], **report(row, records, original, stale), "test_fixture": frozen.get("test_fixture", False)}


@router.get("/project-analysis/{run}/report")
def download_project_analysis(project_id: UUID, run: UUID, request: Request,
                              context=Depends(scope)):
    analysis = build_analysis_report(project_id, run, request, context)
    titles = {"business": "Бизнес-модель и аудитория", "market": "Рынок и конкуренты",
              "commercial": "Монетизация и параметры"}
    states = {"RUNNING": "В работе", "PRELIMINARY": "Предварительно",
              "NEEDS_DATA": "Требуются данные", "UNAVAILABLE": "Недоступно"}
    parts = ["Отчёт по анализу проекта", f"Версия проекта {analysis['version']}",
             "Исследовательский профиль ИФТП. Параметры и выводы требуют проверки."]
    if analysis["test_fixture"]:
        parts.append("Проверочный отчёт с тестовыми ответами.")
    if analysis["stale"]:
        parts.append("После запуска анализа исходные данные изменились.")
    if analysis["summary"]:
        parts.append(analysis["summary"])
    for key, section in analysis["sections"].items():
        parts.append(f"{titles[key]} · {states[section['status']]}")
        for observation in section["observations"]:
            parts.append(observation["text"])
            for source in observation["sources"]:
                parts.append(f"  {source['source']} · {source['locator']} · {source['quote']}")
        for proposal in section["proposals"]:
            parts.append(f"Предложение: {proposal['value']} {proposal['unit'] or ''}. {proposal['rationale']}")
            for source in proposal["sources"]:
                parts.append(f"  {source['source']} · {source['locator']} · {source['quote']}")
    parts.append("Публичные источники")
    for source in analysis["market_sources"]:
        parts.append(f"{source['url']} · {source['retrieved_at']} · {source['locator']}\n  {source['quote']}")
    if not analysis["market_sources"]:
        parts.append("Рыночных доказательств в этом анализе нет.")
    if analysis["scenario_batch"]:
        parts.append("Расчёты Financial Engine · исследовательские сценарии")
        for scenario in analysis["scenario_batch"]["scenarios"]:
            parts.append(scenario["name"])
            for name, metric in scenario["metrics"].items():
                value = metric["value"] if metric["value"] is not None else "Нет значения"
                parts.append(f"{name} · {value}")
    if analysis["investment"]:
        investment = analysis["investment"]
        parts.append("Инвестиционная аналитика · результаты прототипа требуют проверки")
        for item in investment["interpretations"].values():
            parts.append(item["summary"] or "Отдельная оценка недоступна или требует данных.")
        for item in investment["risks"]:
            parts.append(f"{item['description']} {item['mitigation']}")
        parts.extend(item["action"] for item in investment["recommendations"])
    parts.append("Независимая проверка и дальнейшие действия")
    for item in analysis["review"]["conclusions"]:
        parts.append((item.get("opinion") or {}).get("reason") or "Отдельное заключение недоступно.")
    parts.extend(analysis["review"]["next_actions"])
    return Response("\n\n".join(parts) + "\n", media_type="text/plain", headers={
        "Content-Disposition": 'attachment; filename="KONTUR-project-analysis.txt"',
        "Cache-Control": "private, no-store",
    })


class PrototypeProposal(StrictModel):
    section: Literal["commercial"]
    proposal: int = Field(ge=0, le=7)


class PrototypeProposalBatch(StrictModel):
    proposals: set[int] = Field(min_length=1, max_length=8)


def apply_proposals(project_id, run, indices, request, context):
    from .finance_adapter import bundle
    from .project_analysis import NAME, stored
    from .project_inputs import read, save, scope_params
    from .prototype_inputs import PROFILE, validate_draft, fields

    conn, actor = context
    settings = request.app.state.settings
    if not settings.prototype_finance_enabled or str(actor) != settings.research_owner:
        raise HTTPException(403)
    writable(project(conn, project_id, actor, lock=True))
    row = owned(conn, project_id, run)
    if row["name"] != NAME or row["state"] not in {"SUCCEEDED", "PARTIAL"} or stored(conn, run).get("test_fixture"):
        raise HTTPException(409)
    slot = steps(conn, run).get("A-10")
    proposals = (slot["result"] or {}).get("proposals", []) if slot and slot["state"] == "SUCCEEDED" else []
    values, digest = bundle(settings.research_bundle)
    catalog = {item["key"]: item for item in fields(values)}
    params = scope_params(conn, project_id, row["input_version"], "finance")
    params["scope"] = "prototype:"
    current = read(conn, params)
    origins = {**params, "scope": "prototype-origin:"}
    metadata = read(conn, origins)
    updated = current["data"].copy()
    provenance = metadata["data"].copy()
    accepted, skipped = [], []
    for index in sorted(indices):
        if not 0 <= index < len(proposals):
            raise HTTPException(404)
        item = proposals[index]
        key = item["parameter_id"]
        field = catalog.get(key)
        if (not field or item["value_type"] != "numeric" or item["unit"] != field["unit"]
                or item["currency"] not in {None, "RUB"} or not item["sources"]):
            skipped.append(index)
            continue
        numeric = float(item["value"])
        if key in updated or key in provenance:
            skipped.append(index)
            continue
        candidate = {**updated, key: numeric}
        try:
            validate_draft(values, candidate)
        except ValueError:
            skipped.append(index)
            continue
        updated = candidate
        provenance[key] = dict(source="confirmed_ai", sources=item["sources"],
                               rationale=item["rationale"], confidence=item.get("confidence"),
                               profile=PROFILE, bundle=digest, confirmed=True)
        accepted.append(field["label"])
        event(conn, run, "PROTOTYPE_INPUT_ACCEPTED", actor=actor,
              data={"parameter": key, "proposal": index, "version": str(row["input_version"])})
    if accepted:
        save(conn, params, actor, current["revision"], updated)
        save(conn, origins, actor, metadata["revision"], provenance)
    return {"accepted": accepted, "skipped": skipped}


@router.post("/project-analysis/{run}/prototype-input")
def accept_prototype_input(project_id: UUID, run: UUID, data: PrototypeProposal, request: Request,
                           context=Depends(scope, scope="function")):
    result = apply_proposals(project_id, run, {data.proposal}, request, context)
    if not result["accepted"]:
        raise HTTPException(422, "Proposal is unmapped or would overwrite an existing value")
    return {"label": result["accepted"][0]}


@router.post("/project-analysis/{run}/prototype-inputs")
def accept_prototype_inputs(project_id: UUID, run: UUID, data: PrototypeProposalBatch, request: Request,
                            context=Depends(scope, scope="function")):
    return apply_proposals(project_id, run, data.proposals, request, context)


@router.get("/assistant-readiness")
def assistant_readiness(project_id: UUID, request: Request, _context=Depends(scope)):
    """Readiness is policy-only. Never invoke a provider or reserve funds here."""
    from .pilot_policy import HOLD, MODEL
    settings = request.app.state.settings
    budget = settings.live_ai_pilot_budget_rub
    fixture = request.app.state.settings.environment == "test" and request.app.state.settings.browser_mock_ai
    source = analysis_source(_context[0], project_id, fixture=fixture)
    return {
        "source": dict(source) if source else None, "fixture": fixture,
        "model": MODEL, "hold_per_call": float(HOLD),
        "budget_enforcement": "enabled",
        "budget_available": _context[0].execute(text("""
            SELECT coalesce(sum(coalesce(charged,reserved)),0)+:hold<=:budget FROM ai_calls
            WHERE :global_scope OR user_key=:actor
        """),dict(hold=HOLD, actor=str(_context[1]), global_scope=settings.environment == "production",
                  budget=budget if settings.environment == "production" else 50)).scalar_one(),
        "live_launch_allowed": (request.app.state.settings.workflow_enabled
                                and request.app.state.settings.live_ai_pilot_budget_rub is not None),
        "reason": "BILLING_RECONCILIATION_REQUIRED",
        "route_verified": False,
        "price_verified": False,
        "consent_available": False,
        "orchestration_enabled": request.app.state.settings.workflow_enabled,
        "prototype_scenarios_available": (request.app.state.settings.prototype_finance_enabled
                                          and request.app.state.settings.research_owner == str(_context[1])),
        "research_configured": request.app.state.settings.web_research_allowed(_context[1]),
    }


class AssistantStart(StrictModel):
    input_version: UUID | None = None


class AssistantAnswers(StrictModel):
    revision: int = Field(ge=0)
    answers: dict[str, str]


@router.get("/assistant-answers")
def assistant_answers(project_id: UUID, version_id: UUID, context=Depends(scope)):
    from .pilot_project import QUESTIONS
    from .project_inputs import read, scope_params

    conn, _ = context
    draft = read(conn, scope_params(conn, project_id, version_id, "assistant"))
    from .clarifications import summarize
    description=conn.execute(text("SELECT description FROM project_versions WHERE id=:v AND project_id=:p"),
                             dict(v=version_id,p=project_id)).scalar_one()
    history=conn.execute(text("""SELECT data FROM project_input_drafts WHERE project_id=:p AND version_id=:v
        AND section='assistant' AND scope LIKE 'revision:%' ORDER BY scope DESC LIMIT 10"""),
        dict(p=project_id,v=version_id)).scalars().all()
    return {**draft, "history":history, "summary":summarize(description,draft["data"]), "questions": [
        {"parameter": key, "question": QUESTIONS[key][0], "unit": QUESTIONS[key][1]}
        for key in draft["data"]
    ]}


@router.put("/assistant-answers")
def save_assistant_answers(project_id: UUID, version_id: UUID, data: AssistantAnswers,
                           context=Depends(scope, scope="function")):
    from .pilot_project import QUESTIONS
    from .project_inputs import save, scope_params

    if any(key not in QUESTIONS or not value.strip() or len(value) > 160
           for key, value in data.answers.items()):
        raise HTTPException(422)
    conn, actor = context
    params = scope_params(conn, project_id, version_id, "assistant")
    from .project_inputs import read
    before=read(conn,params)
    saved=save(conn, params, actor, data.revision, {k: v.strip() for k, v in data.answers.items()})
    if before["revision"]:
        save(conn,{**params,"scope":f"revision:{before['revision']:010}"},actor,0,before)
    return saved


@router.post("/assistant-start", status_code=201)
def assistant_start(project_id: UUID, request: Request, data: AssistantStart | None = None,
                    idempotency_key: UUID = Header(),
                    context=Depends(scope, scope="function")):
    from .pilot_project import PROMPT
    from .project_inputs import read, scope_params

    conn, actor = context
    if request.app.state.settings.live_ai_pilot_budget_rub is None:
        raise HTTPException(503)
    selected_project = project(conn, project_id, actor, lock=True)
    name = "pilot_project_intake"
    replay = conn.execute(text("""SELECT id,state FROM workflows WHERE project_id=:p
        AND name=:name AND request_key=:key"""),
        dict(p=project_id, name=name, key=idempotency_key)).mappings().one_or_none()
    if replay:
        return dict(replay)
    vid = data.input_version if data else None
    if vid is None:
        source=analysis_source(conn,project_id,fixture=request.app.state.settings.browser_mock_ai)
        vid=source["id"] if source else None
        if vid is None and selected_project["description"].strip():
            vid = uuid4()
            conn.execute(text("SELECT create_project_version(:p,:owner,:vid)"),
                         dict(p=project_id, owner=actor, vid=vid))
    if not request.app.state.settings.browser_mock_ai and vid in fixture_versions(conn,project_id):
        raise HTTPException(409,"Test inputs are excluded from live intake")
    description = conn.execute(text("SELECT description FROM project_versions WHERE id=:v AND project_id=:p"),
                               dict(v=vid, p=project_id)).scalar()
    if not description or not description.strip():
        raise HTTPException(422, "Save a project description first")
    confirmed = sorted(read(conn, scope_params(conn, project_id, vid, "assistant"))["data"])
    existing = conn.execute(text("""SELECT w.id,w.state FROM workflows w
        LEFT JOIN intake_run_context c ON c.workflow_id=w.id
        JOIN workflow_definitions d ON d.project_id=w.project_id AND d.name=w.name AND d.version=w.version
        WHERE w.project_id=:p AND w.name=:name AND w.input_version=:v AND
        (w.state IN ('CREATED','QUEUED','RUNNING','WAITING_FOR_INPUT')
        OR (w.state='SUCCEEDED' AND EXISTS (
            SELECT 1 FROM ai_configuration a WHERE a.kind='prompt' AND a.name=:name
            AND a.version=(d.graph->'steps'->0->'executor'->>'prompt_revision')::integer
            AND a.body->>'version'=:prompt_version
        ) AND coalesce(c.confirmed_keys,'[]'::jsonb)=CAST(:keys AS jsonb)
            AND (:fixture OR NOT EXISTS (
                SELECT 1 FROM workflow_steps s WHERE s.workflow_id=w.id
                AND s.result->>'provider_response_id'='test-browser-intake'
            ))))
        ORDER BY CASE WHEN w.state='SUCCEEDED' THEN 1 ELSE 0 END,w.created_at DESC LIMIT 1"""),
        dict(p=project_id, name=name, v=vid, keys=encode(confirmed), prompt_version=PROMPT.version,
             fixture=request.app.state.settings.environment == "test" and request.app.state.settings.browser_mock_ai)
    ).mappings().first()
    if existing:
        return dict(existing)
    ticket,dag=register_turn(context,project_id,vid,name,idempotency_key,PROMPT)
    conn.execute(text("INSERT INTO intake_run_context VALUES(:id,CAST(:keys AS jsonb))"),
                 dict(id=ticket["id"], keys=encode(confirmed)))
    queue_run(conn, lock(conn, ticket["id"]), dag)
    event(conn, ticket["id"], "START", actor=actor)
    return {"id": ticket["id"], "state": lock(conn, ticket["id"])["state"]}



def register_turn(context,project_id,vid,name,idempotency_key,PROMPT,scenario=None,chat=False):
    from .pilot_project import template
    from .pilot_policy import policy
    conn,_=context
    conn.execute(text("SELECT pg_advisory_xact_lock(803111)"))
    revisions = {}
    for kind, label, body in (
        ("role", PROMPT.role, policy(3072,"ASSISTANT") if chat else policy(768)),
        ("prompt", PROMPT.id, PROMPT.model_dump(mode="json")),
    ):
        revision = conn.execute(text("""SELECT version FROM ai_configuration
            WHERE kind=:kind AND name=:label AND body=CAST(:body AS jsonb) ORDER BY version DESC LIMIT 1"""),
            dict(kind=kind, label=label, body=encode(body))).scalar()
        if revision is None:
            revision = conn.execute(text("""INSERT INTO ai_configuration(kind,name,version,body)
                SELECT CAST(:kind AS varchar),CAST(:label AS varchar),coalesce(max(version),0)+1,CAST(:body AS jsonb)
                FROM ai_configuration WHERE kind=CAST(:kind AS varchar) AND name=CAST(:label AS varchar) RETURNING version"""),
                dict(kind=kind, label=label, body=encode(body))).scalar_one()
        revisions[kind] = revision
    dag = template(revisions["role"], revisions["prompt"], PROMPT)
    revision = conn.execute(text("""INSERT INTO workflow_definitions
        SELECT :p,CAST(:name AS varchar),coalesce(max(version),0)+1,CAST(:graph AS jsonb)
        FROM workflow_definitions WHERE project_id=:p AND name=CAST(:name AS varchar) RETURNING version"""),
        dict(p=project_id, name=name, graph=dag.model_dump_json())).scalar_one()
    ticket = create(project_id, Create(name=name, version=revision, input_version=vid, scenario_id=scenario),
                    idempotency_key, context)
    return ticket,dag


@router.get("/dialogue")
def dialogue_history(project_id:UUID,version_id:UUID,request:Request,scenario_id:UUID|None=None,context=Depends(scope)):
    turns=dialogue.history(context[0],project_id,version_id,scenario_id)
    settings=request.app.state.settings
    for turn in turns:
        turn["current_mode"]=turn["fixture"]==(settings.environment=="test" and settings.browser_mock_ai)
    return turns


@router.post("/dialogue",status_code=201)
def dialogue_start(project_id:UUID,data:dialogue.Turn,request:Request,idempotency_key:UUID=Header(),
                   context=Depends(scope,scope="function")):
    conn,actor=context
    settings=request.app.state.settings
    fixture=settings.environment=="test" and settings.browser_mock_ai
    from .research_workspace import context as research_context
    research=research_context(conn,project_id,data.version_id)
    if (settings.live_ai_pilot_budget_rub is None or (not settings.prototype_finance_enabled and not research)
        or (settings.environment != "production" and settings.research_owner != str(actor)) or not data.question.strip()
        or (request.headers.get("X-Kontur-Test-Fixture")=="1" and not fixture)):
        raise HTTPException(403)
    writable(project(conn,project_id,actor,lock=True))
    prior=conn.execute(text("""SELECT w.id,w.input_version,w.scenario_id,e.data FROM workflows w
        LEFT JOIN workflow_events e ON e.workflow_id=w.id AND e.event='DIALOGUE'
        WHERE w.project_id=:p AND w.request_key=:k"""),dict(p=project_id,k=idempotency_key)).mappings().first()
    if prior:
        if not prior.data or (prior.input_version,prior.scenario_id,prior.data["turn"]["question"])!=(data.version_id,data.scenario_id,data.question):
            raise HTTPException(409)
        return {"id":prior.id}
    if not fixture and data.version_id in fixture_versions(conn, project_id):
        raise HTTPException(409, "Test inputs are excluded from live dialogue")
    if conn.execute(text("""select exists(select 1 from workflows w
        join workflow_events e on e.workflow_id=w.id and e.event='DIALOGUE'
        join ai_calls a on a.workflow=w.id::text and a.project_key=w.project_id::text
        where w.project_id=:p and w.input_version=:v and w.name='project_dialogue'
        and w.scenario_id is not distinct from cast(:s as uuid)
        and btrim(e.data#>>'{turn,question}')=:q and a.status in ('UNKNOWN','RUNNING'))"""),
        dict(p=project_id,v=data.version_id,s=data.scenario_id,q=data.question.strip())).scalar():
        raise HTTPException(409,"Этот вопрос ожидает сверки списания")
    frozen=(dialogue.research_turn(conn,project_id,data,settings,actor,research,fixture)
        if research else dialogue.freeze(conn,project_id,data,settings,fixture))
    ticket,dag=register_turn(context,project_id,data.version_id,dialogue.NAME,idempotency_key,dialogue.PROMPT,data.scenario_id,True)
    run=ticket["id"]
    event(conn,run,"DIALOGUE",actor=actor,data=frozen)
    event(conn,run,"LIVE_COST_ACCEPTED",actor=actor,data={"max_calls":1,"test_fixture":fixture})
    queue_run(conn,lock(conn,run),dag)
    event(conn,run,"START",actor=actor)
    return {"id":run}


@router.get("/assistant-preflight")
def assistant_preflight(
    project_id: UUID, name: Name, version: int, input_version: UUID,
    scenario_id: UUID | None = None, details: bool = False, context=Depends(scope),
):
    conn, _ = context
    if not conn.execute(text("""SELECT 1 FROM project_versions
        WHERE id=:version AND project_id=:project"""),
        dict(version=input_version, project=project_id)).scalar():
        raise HTTPException(404)
    if scenario_id is not None and not conn.execute(text("""SELECT 1 FROM version_scenarios
        WHERE version_id=:version AND scenario_id=:scenario"""),
        dict(version=input_version, scenario=scenario_id)).scalar():
        raise HTTPException(404)
    saved = Definition.model_validate(definition(project_id, name, version, context))
    return assess(conn, saved, show_binding=details)


@router.post("/assistant-consent", status_code=201)
def assistant_consent(
    project_id: UUID, data: LiveConsent, idempotency_key: UUID = Header(),
    context=Depends(scope, scope="function"),
):
    conn, actor = context
    dag = Definition.model_validate(definition(project_id, data.name, data.version, context))
    quote = assess(conn, dag, show_binding=True)
    if (not quote["consent_available"] or quote["configuration"] != data.configuration
        or quote["upper_rub"] != data.upper_rub):
        raise HTTPException(409)
    payload = Create.model_validate(data.model_dump(exclude={"accepted", "configuration", "upper_rub"}))
    ticket = create(project_id, payload, idempotency_key, context)
    row = owned(conn, project_id, ticket["id"], mutate=True)
    expected = binding(row, quote)
    previous = consent(conn, row["id"])
    if previous:
        if previous != expected:
            raise HTTPException(409)
    elif row["state"] == "CREATED":
        event(conn, row["id"], "LIVE_COST_ACCEPTED", actor=actor, data=expected)
    else:
        raise HTTPException(409)
    return ticket


@router.get("/{run}")
def status(project_id: UUID, run: UUID, request: Request, context=Depends(scope)):
    row = owned(context[0], project_id, run)
    row.pop("request_key")
    row["live_launch_released"] = (
        row["state"] == "CREATED" and (
            request.app.state.settings.live_ai_release_run == run
            and consent(context[0], run) is not None
            or request.app.state.settings.live_ai_pilot_budget_rub is not None
            and has_live_roles(context[0], graph(context[0], row))
        )
    )
    return row


@router.get("/{run}/review", response_model=ReviewView)
def independent_review(
    project_id: UUID,
    run: UUID,
    context=Depends(scope),
):
    conn, _ = context
    owned(conn, project_id, run)
    records = [
        slot["result"] for slot in steps(conn, run).values()
        if (slot["result"] or {}).get("kind") in {
            "review_snapshot", "review_opinion", "review_arbitration", "user_decision"
        }
    ]
    snapshots = [item for item in records if item["kind"] == "review_snapshot"]
    if not snapshots:
        raise HTTPException(404)
    return {
        "snapshots": snapshots,
        "conclusions": [item for item in records if item["kind"] == "review_opinion"],
        "arbitrations": [item for item in records if item["kind"] == "review_arbitration"],
        "decisions": [item for item in records if item["kind"] == "user_decision"],
    }


@router.get("/{run}/investment")
def investment_view(project_id: UUID, run: UUID, context=Depends(scope)) -> list[Analysis]:
    conn, _ = context
    owned(conn, project_id, run)
    results = [slot["result"] for slot in steps(conn, run).values() if slot["result"]]
    inputs = {record["id"]: record for record in results if record.get("kind") == "investment_input"}
    completed = [
        hydrate_analysis(inputs[record["snapshot_id"]], record)
        for record in results if record.get("kind") == "investment_analysis"
    ]
    if not completed:
        raise HTTPException(404)
    return completed


@router.get("/{run}/progress")
def progress(project_id: UUID, run: UUID, context=Depends(scope)):
    from .workflow_progress import read
    return read(context[0], owned(context[0], project_id, run))


@router.get("/{run}/{view}")
def detail(
    project_id: UUID,
    run: UUID,
    view: Literal["steps", "results", "approvals", "audit"],
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    context=Depends(scope),
):
    conn, _ = context
    row = owned(conn, project_id, run)
    if view == "audit":
        return (
            conn.execute(
                text("""SELECT id,step,event,actor,data,created_at FROM workflow_events
            WHERE workflow_id=:id ORDER BY id LIMIT :n OFFSET :off"""),
                dict(id=run, n=limit, off=offset),
            )
            .mappings()
            .all()
        )
    result = []
    definitions = {s.name: s for s in graph(conn, row).steps}
    for name, value in steps(conn, run).items():
        if view == "approvals" and value["state"] != "WAITING_FOR_APPROVAL":
            continue
        if view == "results" and value["result"] is None:
            continue
        item = {key: value[key] for key in ("name", "state", "attempt", "error", "result")}
        role = getattr(definitions[name].executor, "role", None)
        if role:
            item["role"] = role
        if view == "approvals":
            step = definitions[name]
            item["proposal"] = step.executor.model_dump()
            item["sources"] = step.needs
            inputs = steps(conn, run)
            item["review"] = next(
                (inputs[parent]["result"] for parent in step.needs
                 if (inputs[parent]["result"] or {}).get("kind") == "review_arbitration"),
                None,
            )
            item["agent_results"] = [
                inputs[name]["result"]
                for name in step.needs
                if (inputs[name]["result"] or {}).get("kind") == "financial_agent_result"
            ]
        result.append(item)
    return result[offset : offset + limit]


def queue_run(conn, row, definition):
    run = row["id"]
    conn.execute(
        text("""UPDATE workflows SET state='QUEUED',deadline=now()+make_interval(secs=>:seconds)
        WHERE id=:id"""),
        dict(id=run, seconds=definition.seconds),
    )
    sync(conn, lock(conn, run), definition)


def continuation(records, diagnostics):
    # Reuse the frozen snapshots. Never replace a calculation or an attempted call.
    if not (records.get("investment_inputs", {}).get("result") and
            records.get("investment_report", {}).get("result")):
        return []
    eligible = {"A-15", "A-16", "A-17", "A-13", "A-14", "A-18", "A-19", "A-20", "A-21", "A-22"}
    if not any(d["sent"] and d["role"] in eligible for d in diagnostics):
        eligible.add("A-05")
    return [d["role"] for d in diagnostics if d["role"] in eligible and not d["sent"]
            and d["outcome"] in {"CIRCUIT_OPEN", "REVIEW_CONFIGURATION_OR_LIMIT",
                                 "INVALID_INVESTMENT_OPINION", "INVESTMENT_CONFIGURATION_OR_LIMIT"}]


class ContinueAnalysis(StrictModel):
    accepted: Literal[True]
    roles: list[str] = Field(min_length=1, max_length=11)


@router.post("/project-analysis/{run}/continue")
def continue_analysis(project_id: UUID, run: UUID, data: ContinueAnalysis, request: Request,
                      context=Depends(scope, scope="function")):
    from .ai_gateway import circuit_open, pilot_route
    from .project_analysis import MODEL, stored

    conn, actor = context
    row = owned(conn, project_id, run, mutate=True)
    settings = request.app.state.settings
    if row["name"] != "project_analysis" or row["state"] != "PARTIAL" or settings.live_ai_pilot_budget_rub is None:
        raise HTTPException(409)
    fixture = settings.environment == "test" and settings.browser_mock_ai
    if (bool(stored(conn, run).get("test_fixture")) != fixture
            or (request.headers.get("X-Kontur-Test-Fixture") == "1" and not fixture)):
        raise HTTPException(403)
    definition = graph(conn, row)
    authorize(conn, settings, row, definition, starting=True)
    if circuit_open(conn, pilot_route(MODEL)):
        raise HTTPException(409, "Provider temporarily unavailable")
    from uuid import uuid5

    previous = build_analysis_report(project_id, run, request, context)
    names = previous["continuation"]
    if previous["stale"] or not names or names != data.roles:
        raise HTTPException(409)
    records = steps(conn, run)
    child = create(project_id, Create(name=row["name"], version=row["version"], input_version=row["input_version"]),
                   uuid5(run, "continue-unattempted"), context)
    child_id = child["id"]
    if child["state"] != "CREATED":
        return child
    inherited = {item["role"]: item for item in previous["diagnostics"] if item["role"] not in names}
    event(conn, child_id, "PROJECT_ANALYSIS_CONTEXT", actor=actor,
          data={**stored(conn, run), "parent": str(run), "inherited": inherited})
    event(conn, child_id, "LIVE_COST_ACCEPTED", actor=actor,
          data={**consent(conn, run), "parent": str(run), "remaining_roles": names})
    event(conn, run, "CONTINUED_AS", actor=actor, data={"child": str(child_id)})
    for name, step in records.items():
        if name not in names and name != "investment_report" and not (name == "review" and "A-05" in names):
            transition(conn, child_id, name, step["state"], result=step["result"], error=step["error"], actor=actor)
    queue_run(conn, lock(conn, child_id), definition)
    return {"id": child_id}


@router.post("/{run}/{action}")
def action(
    project_id: UUID,
    run: UUID,
    action: Literal["start", "resume", "cancel"],
    request: Request,
    context=Depends(scope, scope="function"),
):
    conn, actor = context
    row = owned(conn, project_id, run, mutate=True)
    if row["state"] in TERMINAL:
        raise HTTPException(409)
    definition = graph(conn, row)
    if action == "cancel":
        for name, value in steps(conn, run).items():
            if value["state"] not in STEP_FINAL:
                transition(conn, run, name, "CANCELLED", actor=actor)
        conn.execute(text("UPDATE workflows SET state='CANCELLED' WHERE id=:id"), dict(id=run))
    elif action == "start":
        if row["state"] != "CREATED":
            raise HTTPException(409)
        if consent(conn, run) or has_live_roles(conn, definition):
            try:
                authorize(conn, request.app.state.settings, row, definition, starting=True)
            except ValueError as exc:
                raise HTTPException(403) from exc
        queue_run(conn, row, definition)
    else:
        if row["state"] != "WAITING_FOR_INPUT":
            raise HTTPException(409)
        conn.execute(
            text("""UPDATE workflow_steps SET due=now()
            WHERE workflow_id=:id AND state='WAITING_FOR_INPUT' AND due<=clock_timestamp()"""),
            dict(id=run),
        )
    event(conn, run, action.upper(), actor=actor)
    return {"state": lock(conn, run)["state"]}


@router.post("/{run}/decisions/{name}")
def decide(
    project_id: UUID,
    run: UUID,
    name: Name,
    data: Decision,
    context=Depends(scope, scope="function"),
):
    conn, actor = context
    row = owned(conn, project_id, run, mutate=True)
    if row["state"] in TERMINAL:
        raise HTTPException(409)
    definition = graph(conn, row)
    sync(conn, row, definition)
    current = steps(conn, run)
    if name not in current or current[name]["state"] != "WAITING_FOR_APPROVAL":
        raise HTTPException(409)
    if (data.decision == "corrected") != (data.corrected is not None):
        raise HTTPException(422)
    decision_step = next(s for s in definition.steps if s.name == name)
    agent_results = [
        current[parent]["result"]
        for parent in decision_step.needs
        if (current[parent]["result"] or {}).get("kind") == "financial_agent_result"
    ]
    arbiters = [
        current[parent]["result"] for parent in decision_step.needs
        if (current[parent]["result"] or {}).get("kind") == "review_arbitration"
    ]
    if data.decision == "clarification" and not arbiters:
        raise HTTPException(422)
    if arbiters and any(r["status"] != "APPROVED_FOR_USER_REVIEW" for r in arbiters):
        raise HTTPException(409)
    if data.decision != "rejected" and agent_results:
        proposals = [p for result in agent_results for p in result["proposals"]]
        if not proposals or any(p["review"] != "MAPPED_UNCONFIRMED" for p in proposals):
            raise HTTPException(422)
    proposal = next(s.executor.model_dump() for s in definition.steps if s.name == name)
    result = dict(
        kind="user_decision",
        decision=("approved" if data.decision == "corrected" else
                  "rejected" if data.decision == "clarification" else data.decision),
        action=data.decision,
        corrected=data.corrected,
        proposal=proposal,
        actor=str(actor),
        version=1,
    )
    if arbiters:
        result["snapshot_id"] = arbiters[0]["snapshot_id"]
        result["approved_input"] = False
    used = sum(
        len(encode(s["result"]).encode()) for s in current.values() if s["result"] is not None
    )
    if used + len(encode(result).encode()) > definition.context_bytes:
        raise HTTPException(413)
    transition(conn, run, name, "SUCCEEDED", result=result, actor=actor)
    event(conn, run, "HUMAN_DECISION", name, actor, {"decision": data.decision, "version": 1})
    sync(conn, lock(conn, run), definition)
    return {"state": lock(conn, run)["state"]}


class ResumeSaved(StrictModel):
    responses: dict[str, dict] = Field(default_factory=dict)
    accept_hypotheses: Literal[True]


@router.post("/iftp2-replay/{run}/resume", status_code=201)
def resume_saved(project_id: UUID, run: UUID, data: ResumeSaved, request: Request,
                 context=Depends(scope, scope="function")):
    from uuid import uuid5
    from .agent_replay import allowed, launch
    from .project_analysis import stored
    from .workflow_progress import read

    conn, actor = context
    row = owned(conn, project_id, run, mutate=True)
    settings = request.app.state.settings
    if not allowed(settings, actor) or not read(conn, row)["can_resume_saved"]:
        raise HTTPException(409)
    source = stored(conn, run)["snapshot"]["iftp2"]
    amended = ReplayInputs.model_validate({**source, "accept_hypotheses": True,
                                           "responses": source["responses"] | data.responses})
    return launch(context, settings, project_id, row["input_version"], uuid5(run, "resume"),
                  amended, parent=run)


class ModelChange(StrictModel):
    review_after_edit: bool = False
    run: UUID
    changes: dict[str, int | float | str] = Field(min_length=1, max_length=300)
    accepted: Literal[True]


class ModelQuestion(StrictModel):
    run: UUID
    question: str = Field(min_length=1, max_length=800)
    index: int = Field(ge=0, le=2)


@router.get("/model/{version}/view")
def model_view(project_id: UUID, version: UUID, request: Request, context=Depends(scope)):
    from .research_workspace import view

    return view(context[0], request.app.state.settings, context[1], project_id, version)


class Diagnostic(StrictModel):
    scenario: UUID
    factor: Literal["churn","price","demand","salary","opex","launch","direct","discount"] | None = None
    question: str | None = Field(default=None,min_length=1,max_length=1500)


@router.post("/model/{version}/diagnostic")
def diagnostic(project_id:UUID,version:UUID,data:Diagnostic,request:Request,context=Depends(scope)):
    from .research_workspace import context as current,saved
    from .scenario_checks import sensitivity
    conn,actor=context
    row=current(conn,project_id,version)
    if not row or row["owner_id"]!=actor or row["snap"]["calculation_version"]!=str(version):
        raise HTTPException(409)
    model=next((m for m in saved(conn,project_id,row) if m["scenario"]==str(data.scenario)),None)
    if not model:
        raise HTTPException(409)
    snap=conn.execute(text("select snapshot from calculation_inputs where job_id=:job"),
                      dict(job=model["job"])).scalar_one()
    if bool(data.question)==bool(data.factor):
        raise HTTPException(422)
    if data.question:
        from .scenario_checks import consultation
        try:
            return dict(answer=consultation(request.app.state.settings,snap,data.question))
        except (ValueError,TypeError,KeyError,ArithmeticError):
            return dict(answer="Расчёт недоступен для текущего набора условий. Проверьте сумму, единицы и период.")
    results=sensitivity(request.app.state.settings,snap,model["metrics"]["NPV"]["value"],factor_only=data.factor)
    if len(results)!=1:
        raise HTTPException(422,"Расчёт недоступен для этой версии")
    return results[0]


@router.post("/model/{version}/edit")
def model_change(
    project_id: UUID,
    version: UUID,
    data: ModelChange,
    request: Request,
    context=Depends(scope, scope="function"),
):
    from .research_workspace import edit

    return edit(context[0], request.app.state.settings, context[1], project_id, version, data)


@router.post("/model/{version}/question")
def model_question(
    project_id: UUID,
    version: UUID,
    data: ModelQuestion,
    request: Request,
    idempotency_key: UUID = Header(),
    context=Depends(scope, scope="function"),
):
    from .research_workspace import ask

    return ask(
        context[0],
        request.app.state.settings,
        context[1],
        project_id,
        version,
        data,
        idempotency_key,
    )



class Enlarge(StrictModel):
    intent: analysis_scope.Intent
    parent: UUID
    signature: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    approve_provider: bool = False


@router.post("/model/{version}/extend")
def extend_analysis(project_id:UUID, version:UUID, data:Enlarge, request:Request,
                    context=Depends(scope, scope="function")):
    from uuid import uuid5
    from . import research_workspace as workspace, agent_replay as ar
    from .agent_inputs import ProviderRequest

    conn,actor=context
    s=request.app.state.settings
    writable(project(conn,project_id,actor,lock=True))
    key=uuid5(data.parent, "extend:"+str(data.signature))
    if data.approve_provider and data.signature:
        prior=conn.execute(text("""select w.id, e.data#>>'{snapshot,calculation_version}' as version
            from workflows w join workflow_events e on e.workflow_id=w.id and e.event='PROJECT_ANALYSIS_CONTEXT'
            where w.project_id=:p and w.request_key=:key"""),dict(p=project_id,key=key)).mappings().first()
        if prior:
            return dict(prior)
    row=workspace.context(conn,project_id,version)
    if not row or row["id"]!=data.parent:
        raise HTTPException(409)
    view=workspace.view(conn,s,actor,project_id,version)
    if not view["latest"] or not view["provider_path"]:
        raise HTTPException(409)
    selection=analysis_scope.extension(conn,project_id,version,actor,s,row,data.intent)
    if not data.approve_provider:
        return selection
    if data.signature!=selection["signature"]:
        raise HTTPException(409,"Состав анализа изменился. Обновите план.")
    raw=ProviderRequest.model_validate(row["snap"]["iftp2"])
    target=version
    if "scenarios" not in selection["nodes"]:
        from .auth import audit
        target=uuid4()
        conn.execute(text("select create_project_version(:p,:owner,:v)"),dict(p=project_id,owner=actor,v=target))
        audit(conn,"version.created",actor,"version",target)
    return ar.launch(context,s,project_id,target,key,raw,provider=True,parent=data.parent,selection=selection)


class NewPaidAttempt(StrictModel):
    follow_up: bool = False
    role: str = Field(pattern=r"^A-\d{2}$")
    call_id: UUID
    acknowledge_possible_charge: Literal[True]


class ControlledStart(StrictModel):
    finish_review: str | None = Field(default=None,pattern=r"^A-(1[3-9]|2[0-2])$")
    new_attempt: NewPaidAttempt | None = None
    correction_calls: Literal[0, 2] = 0
    upgrade_method: bool = False
    approve_provider: bool = False
    reply: Reply | None = None
    accepted: Literal[True]
    resume: UUID | None = None


@router.post("/model/{version}/prepare")
def model_start(
    project_id: UUID,
    version: UUID,
    data: ControlledStart,
    request: Request,
    context=Depends(scope, scope="function"),
):
    from .research_workspace import catalog, view
    from .agent_replay import launch
    from uuid import uuid5

    conn, actor = context
    s = request.app.state.settings
    writable(project(conn,project_id,actor,lock=True))
    state = view(conn, s, actor, project_id, version)
    if not state["available"] or not state["latest"]:
        raise HTTPException(409)
    name = conn.execute(
        text("select name from project_versions where id=:v and project_id=:p"),
        dict(p=project_id, v=version),
    ).scalar_one()
    if data.finish_review and (not state.get("provider_path") or not data.resume or not data.approve_provider
            or data.reply or data.new_attempt or data.upgrade_method or data.correction_calls):
        raise HTTPException(403,"Нужно отдельное согласие на дополнение заключения")
    if data.new_attempt and (
        not state.get("provider_path") or not data.resume or not data.approve_provider
        or data.reply or data.upgrade_method or data.correction_calls
    ):
        raise HTTPException(403, "Требуется отдельное согласие на один новый запрос")
    if state.get("provider_path"):
        from .agent_inputs import ProviderRequest
        from .markets import lookup
        if data.upgrade_method:
            from types import SimpleNamespace
            from .research_workspace import edit
            if state.get("method")!="IFTP-2.0-research" or not data.resume or data.resume!=state.get("id") or not state.get("models") or state["progress"]["unknown"]:
                raise HTTPException(409)
            return edit(conn,s,actor,project_id,version,SimpleNamespace(run=data.resume,changes={}))
        if data.resume and data.resume != state.get("id"):
            raise HTTPException(409)
        local_resume = data.resume and not state["models"] and (data.reply or state.get("can_restore_ru"))
        if not data.approve_provider and not local_resume:
            raise HTTPException(403,"Explicit provider approval required")
        if data.resume:
            from .iftp_provider import resume
            from .research_workspace import context as find_run
            row=find_run(conn,project_id,version)
            if row["id"] != data.resume:
                raise HTTPException(409)
            if data.new_attempt:
                return resume(context, project_id, row, approved=True, new_attempt=data.new_attempt)
            if row["snap"].get("manual_revision") and state["progress"]["can_resume_saved"]:
                return launch(context,s,project_id,version,uuid5(data.resume,"review-revision"),
                    ProviderRequest.model_validate(row["snap"]["iftp2"]),parent=data.resume,provider=True,upgrade=True)
            return resume(context,project_id,row,data.reply,data.approve_provider,finish_review=data.finish_review)
        if state.get("id"):
            return {"id":state["id"]}
        market=(lookup(conn,project_id,version) or {}).get("choice",{}).get("key") or "general"
        selection=state["plan"]
        if data.correction_calls and len(selection["roles"])!=19:
            raise HTTPException(422,"У выбранного плана нет дополнительных запросов.")
        return launch(context,s,project_id,version,uuid5(version,"prepare-provider"),
            ProviderRequest(market=market,responses={},pins={},accept_hypotheses=True),provider=True,selection=selection,corrections=data.correction_calls)
    raw = catalog(s, actor)[name]
    if data.resume:
        if state.get("id") != data.resume:
            raise HTTPException(409)
        return resume_saved(
            project_id,
            data.resume,
            ResumeSaved(
                accept_hypotheses=True,
                responses={
                    k: value
                    for k, value in raw["responses"].items()
                    if k in state["progress"]["missing"]
                },
            ),
            request,
            context,
        )
    if state.get("id"):
        return {"id": state["id"]}
    if s.replay_interrupt_sales:
        raw["responses"].pop("A-10", None)
    return launch(
        context, s, project_id, version, uuid5(version, "prepare"), ReplayInputs.model_validate(raw)
    )


@router.get("/model/{version}/document/{run}/{index}/{kind}")
def model_document(
    project_id: UUID,
    version: UUID,
    run: UUID,
    index: int,
    kind: Literal["xlsx", "pdf", "docx"],
    request: Request,
    context=Depends(scope, scope="function"),
):
    from . import research_documents as documents, research_excel
    from .auth import audit
    from .export_templates import MIME

    conn, actor = context
    if index not in range(3):
        raise HTTPException(404)
    s = request.app.state.settings
    from .exports import require_access

    require_access(request, {"id": actor})
    from . import research_workspace as ws
    row=ws.context(conn,project_id,version)
    if row and row["id"]==run and row["snap"].get("analysis_plan") and "scenarios" not in row["snap"]["analysis_plan"]["nodes"]:
        from . import partial_finance
        if row["snap"]["calculation_version"]!=str(version) or row["state"] not in TERMINAL:
            raise HTTPException(409)
        state=ws.view(conn,s,actor,project_id,version)
        if "sections" not in state:
            raise HTTPException(409)
        audit(conn,"export.research_"+kind,actor,"workflow",run)
        book=partial_finance.report(state,row["snap"]["product"],row["created_at"].date().isoformat())
        if kind=="xlsx":
            return Response(partial_finance.spreadsheet(book,state["sections"]),media_type=MIME[kind],
                headers={"Cache-Control":"no-store","Content-Disposition":"attachment; filename=KONTUR-sections.xlsx"})
        return book
    meta, raw, state, snapshot = documents.material(conn, s, actor, project_id, version, run, index)
    audit(
        conn, "export.research_" + kind, actor, "calculation", UUID(state["models"][index]["job"])
    )
    if kind == "xlsx":
        return Response(
            research_excel.build(s.research_bundle, meta, raw, state["models"]),
            media_type=MIME[kind],
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": "attachment; filename=KONTUR-IFTP2.xlsx",
            },
        )
    return documents.book(meta, raw, state, snapshot, index)
