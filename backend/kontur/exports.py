"""Owner-authorized export API. Inputs are resolved server-side from durable versions."""

from datetime import datetime
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import text

from .auth import StrictModel, audit, current
from .calculation_service import enabled
from .export_jobs import verified
from .export_templates import CONTRACT, MIME, TEMPLATES
from .finance_adapter import LIMITS, digest, encode
from .investment_analysis import hydrate_analysis, registered_metrics
from .projects import project, writable

router = APIRouter(prefix="/api/v1/projects/{project_id}/exports", tags=["exports"])

Format = Literal["xlsx", "docx", "pptx"]


class Start(StrictModel):
    version_id: UUID
    calculation_id: UUID
    analysis_id: UUID | None = None
    format: Format


class Template(StrictModel):
    format: Format
    version: str
    available: bool


class Options(StrictModel):
    contract: str
    templates: list[Template]
    excel_original_available: Literal[False] = False


class SavedCalculation(StrictModel):
    id: UUID
    scenario_id: UUID | None
    case: str
    state: str


class SavedAnalysis(StrictModel):
    id: UUID
    calculation_id: UUID


class Inputs(StrictModel):
    calculations: list[SavedCalculation]
    analyses: list[SavedAnalysis]


class Ticket(StrictModel):
    id: UUID
    version_id: UUID
    format: Format
    template: str
    state: Literal["WAITING", "RUNNING", "READY", "FAILED"]
    created_at: datetime
    finished_at: datetime | None
    sha256: str | None
    size_bytes: int | None
    error: str | None
    digest: str
    calculation_id: UUID
    analysis_id: UUID | None
    scenario_id: UUID | None
    source_status: str
    warnings: list[str]


PUBLIC = """id,version_id,format,template,state,created_at,finished_at,sha256,size_bytes,error,digest,
    snapshot->'calculation'->>'id' AS calculation_id, snapshot->>'analysis_id' AS analysis_id,
    snapshot->>'scenario_id' AS scenario_id, snapshot->'calculation'->>'state' AS source_status,
    snapshot->'warnings' AS warnings"""


def allowed(settings, actor):
    return enabled(settings) and (settings.environment == "production" or str(actor["id"]) == settings.research_owner)


def context(project_id: UUID, request: Request, actor=Depends(current)):
    with request.app.state.engine.begin() as conn:
        project(conn, project_id, actor["id"])
        yield conn, actor


def require_access(request, actor):
    if not allowed(request.app.state.settings, actor):
        raise HTTPException(403)


@router.get("/templates")
def templates(project_id: UUID, request: Request, access=Depends(context, scope="function")) -> Options:
    available = allowed(request.app.state.settings, access[1])
    return Options(contract=CONTRACT, templates=[
        Template(format=kind, version=version, available=available) for kind, version in TEMPLATES.items()
    ])


@router.get("/excel-template")
def excel_template(project_id: UUID, request: Request, _access=Depends(context, scope="function")):
    path = request.app.state.settings.excel_template
    if path is None:
        raise HTTPException(503)
    try:
        data = path.read_bytes()
    except OSError:
        raise HTTPException(503) from None
    if sha256(data).hexdigest() != "1ccb9c29149196ed5bb4df5c67b29fc66f98ea50842765ae9894aefa7ea46993":
        raise HTTPException(503)
    return Response(data, media_type=MIME["xlsx"], headers={
        "Content-Disposition": 'attachment; filename="IFTP-template.xlsx"',
        "Cache-Control": "private, no-store",
    })


@router.get("/excel-model")
def personalized_model(project_id: UUID, calculation_id: UUID, request: Request,
                       access=Depends(context, scope="function")):
    from .finance_adapter import bundle
    from .prototype_inputs import CASE as PROTOTYPE
    from .prototype_workbook import render

    conn, actor = access
    require_access(request, actor)
    settings = request.app.state.settings
    if not settings.prototype_finance_enabled or settings.excel_template is None:
        raise HTTPException(403)
    row = conn.execute(text("""SELECT i.snapshot,i.digest,r.trace,j.state,r.metrics,j.created_at,j.version_id,j.scenario_id,v.name,v.version_number,s.name AS scenario
        FROM calculation_inputs i
        JOIN calculation_jobs j ON j.id=i.job_id JOIN calculation_results r ON r.job_id=j.id
        JOIN project_versions v ON v.id=j.version_id AND v.project_id=j.project_id
        LEFT JOIN version_scenarios s ON s.version_id=j.version_id AND s.scenario_id=j.scenario_id
        WHERE j.project_id=:project AND j.id=:id AND j.state IN ('PARTIAL','SUCCEEDED')"""),
        dict(project=project_id, id=calculation_id)).mappings().one_or_none()
    if not row or row["snapshot"]["case"] != PROTOTYPE or digest(row["snapshot"]) != row["digest"]:
        raise HTTPException(404)
    from urllib.parse import quote
    from .calculations import finance_scope
    from .project_inputs import read
    from .prototype_inputs import apply

    draft = read(conn, finance_scope(conn, project_id, row["version_id"], row["scenario_id"], prototype=True))
    workbook = bundle(settings.research_bundle)[0]
    if apply(workbook, draft["data"]) != row["snapshot"]["parameters"]:
        raise HTTPException(409, "Saved inputs changed")
    from .calculations import SCENARIO_NAMES
    from .scenario_explanation import assess
    origin = row["snapshot"].get("workflow_provenance") or {}
    label = "Полный расчёт" if row["state"] == "SUCCEEDED" else "Частичный расчёт"
    if row["scenario"] in SCENARIO_NAMES:
        check = dict(points=row["trace"], origin=origin, inputs=row["snapshot"]["prototype_inputs"],
                     state=row["state"], metrics=row["metrics"])
        assess(check, SCENARIO_NAMES.index(row["scenario"]))
        quality = check.get("assessment", {})
        peers = conn.execute(text("""
            SELECT s.name, r.metrics->'NPV'->>'value' AS npv
            FROM calculation_jobs j JOIN calculation_results r ON r.job_id=j.id
            JOIN version_scenarios s ON s.version_id=j.version_id AND s.scenario_id=j.scenario_id
            WHERE j.project_id=:p AND j.version_id=:v AND j.created_at=:t
              AND j.state IN ('PARTIAL','SUCCEEDED')"""),
            dict(p=project_id, v=row["version_id"], t=row["created_at"])).all()
        scores = {name: float(value) for name, value in peers if value is not None}
        if all(name in scores for name in SCENARIO_NAMES):
            low, middle, high = (scores[name] for name in SCENARIO_NAMES)
            if not low <= middle <= high:
                quality.setdefault("warnings", []).append("NPV расходится с порядком сценариев.")
        if quality.get("warnings"):
            label += " · Требует пересмотра. " + " ".join(quality["warnings"])
        commercial = quality.get("commercial")
        if commercial:
            def display(n, factor=1):
                return "—" if n is None else f"{n * factor:,.2f}".replace(",", " ").replace(".", ",")
            label += (f" · Гипотеза {display(commercial['target'])} ₽, цена модели {display(quality['price'])} ₽"
                      f", себестоимость {display(commercial['cost'])} ₽, наценка {display(commercial['markup'],100)}%"
                      f", объём за 60 мес. {display(commercial['units'])} шт."
                      f", валовая маржа ОФР {display(commercial['gross_margin'],100)}%"
                      f", операционные затраты {display(commercial['operating_cost'])} ₽")
        if quality.get("switches", 0) > 1:
            label += " · XIRR не подтверждён из-за нескольких смен знака потока"
    source_id = (origin.get("scenario_request") or {}).get("version_id")
    if source_id:
        number = conn.execute(text("SELECT version_number FROM project_versions WHERE id=:v AND project_id=:p"),
                              dict(v=UUID(str(source_id)), p=project_id)).scalar()
        if number:
            label += f" · исходная версия {number}"
    filename = f"{row['name'][:65]} — {row['scenario'] or 'Исходные параметры'} — {row['version_number']}.xlsx"
    filename = "".join(c if c.isalnum() or c in " ._—-" else "_" for c in filename)
    try:
        data = render(settings.excel_template.read_bytes(), bundle(settings.research_bundle)[0],
                      row["snapshot"]["prototype_inputs"], row["trace"],
                      heading=f"{row['scenario'] or 'Исходные параметры'} · версия {row['version_number']} · {row['name'][:55]} · КОНТУР · предварительный расчёт · {label}")
    except (OSError, ValueError):
        raise HTTPException(503) from None
    audit(conn, "export.prototype_downloaded", actor["id"], "calculation", calculation_id)
    return Response(data, media_type=MIME["xlsx"], headers={
        "Content-Disposition": "attachment; filename=Kontur.xlsx; filename*=UTF-8''" + quote(filename),
        "Cache-Control": "private, no-store",
    })


@router.get("/inputs")
def inputs(project_id: UUID, version_id: UUID, request: Request,
           access=Depends(context, scope="function")) -> Inputs:
    conn, actor = access
    require_access(request, actor)
    params = dict(p=project_id, v=version_id, u=actor["id"])
    if not conn.execute(text("SELECT 1 FROM project_versions WHERE project_id=:p AND id=:v"), params).first():
        raise HTTPException(404)
    calculations = conn.execute(text("""
        SELECT j.id,j.scenario_id,i.snapshot->>'case' AS case,j.state
        FROM calculation_jobs j JOIN calculation_inputs i ON i.job_id=j.id
        WHERE j.project_id=:p AND j.version_id=:v AND i.snapshot->>'contract' NOT IN ('IFTP-2.0-research','IFTP-2.1-research','IFTP-2.1.1-research','IFTP-2.2-research') AND j.state IN ('PARTIAL','SUCCEEDED','FAILED')
        ORDER BY j.created_at DESC,j.id LIMIT 50"""), params).mappings()
    analyses = conn.execute(text("""
        SELECT DISTINCT w.id, (s.result->'baseline'->>'id')::uuid AS calculation_id
        FROM workflows w JOIN workflow_steps s ON s.workflow_id=w.id
        WHERE w.project_id=:p AND w.input_version=:v AND w.owner_id=:u
          AND w.state IN ('SUCCEEDED','PARTIAL') AND s.result->>'kind'='investment_input'
          AND EXISTS (SELECT 1 FROM workflow_steps r WHERE r.workflow_id=w.id AND r.state='SUCCEEDED'
              AND r.result->>'kind'='investment_analysis' AND r.result->>'snapshot_id'=s.result->>'id')
        ORDER BY w.id LIMIT 50"""), params).mappings()
    return Inputs(calculations=[SavedCalculation(**row) for row in calculations],
                  analyses=[SavedAnalysis(**row) for row in analyses])


def analysis_snapshot(conn, params, jid):
    rows = conn.execute(text("""
        SELECT s.result FROM workflows w JOIN workflow_steps s ON s.workflow_id=w.id
        WHERE w.id=:analysis AND w.project_id=:p AND w.input_version=:v AND w.owner_id=:u
          AND w.state IN ('SUCCEEDED','PARTIAL') AND s.state='SUCCEEDED'
          AND s.result->>'kind' IN ('investment_input','investment_analysis')
        ORDER BY s.name"""), params).scalars().all()
    if not rows:
        raise HTTPException(404)
    saved_inputs = {row["id"]: row for row in rows if row["kind"] == "investment_input"}
    matches = [(saved_inputs[row["snapshot_id"]], row) for row in rows
               if row["kind"] == "investment_analysis" and row["snapshot_id"] in saved_inputs
               and saved_inputs[row["snapshot_id"]]["baseline"]["id"] == str(jid)]
    if len(matches) != 1:
        raise HTTPException(409)
    return hydrate_analysis(*matches[0]).model_dump(mode="json")


def capture(conn, pid, owner, data):
    params = dict(p=pid, u=owner, v=data.version_id, j=data.calculation_id, analysis=data.analysis_id)
    row = conn.execute(text("""
        SELECT v.name,v.description,v.version_number,j.scenario_id,j.state,j.failure,
               vs.name AS scenario_name,i.snapshot,i.digest,r.metrics,r.series,r.errors,r.trace
        FROM project_versions v JOIN calculation_jobs j ON j.project_id=v.project_id AND j.version_id=v.id
        JOIN calculation_inputs i ON i.job_id=j.id
        LEFT JOIN calculation_results r ON r.job_id=j.id
        LEFT JOIN version_scenarios vs ON vs.version_id=v.id AND vs.scenario_id=j.scenario_id
        WHERE v.project_id=:p AND v.id=:v AND j.id=:j
    """), params).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    snap = row["snapshot"]
    if snap.get("contract") in ("IFTP-2.0-research","IFTP-2.1-research"):
        raise HTTPException(409,"Use the versioned IFTP-2.0 report")
    if row["state"] not in {"PARTIAL", "SUCCEEDED", "FAILED"} or (
        snap["confirmation"] != "ALL_UNCONFIRMED" or digest(snap) != row["digest"]
    ):
        raise HTTPException(409)
    analysis = analysis_snapshot(conn, params, data.calculation_id) if data.analysis_id else None
    metrics = registered_metrics(row["metrics"])
    synthetic_warning = ["Учебные значения из формы. Пользовательские входы не утверждены."] if (
        snap["origin"] == "SYNTHETIC_USER_RESEARCH"
    ) else []
    if analysis and (analysis["financial_metrics"] != metrics or
                     analysis["project_summary"]["input_snapshot_hash"] != row["digest"]):
        raise HTTPException(409)
    series = row["series"] or []
    report_assumptions = []
    comparisons = []
    if data.format == "xlsx":
        from financial_engine.operational import column

        from .calculations import STATEMENT_ROWS
        from .finance_xlsx import METRICS
        from .research_inputs import public_fields

        trace = {item["address"]: item["value"] for item in row["trace"] or []}
        series = [{**period, **{
            key: trace.get(f"ОФР + ОДДС!{column(period['period'] + 3)}{number}")
            for key, number in STATEMENT_ROWS.items() if key not in period
        }} for period in series]
        report_assumptions = [
            (f"{field['label']} ({field['unit']})", snap["synthetic_inputs"][field["key"]], "Учебный ввод")
            for field in public_fields() if field["key"] in snap.get("synthetic_inputs", {})
        ]
        if snap.get("prototype_inputs") is not None:
            # Resolve names from the pinned registry rather than rendering address keys.
            from .financial_agents import contract

            report_assumptions = [
                (entry["display_name"] or entry["parameter_id"], snap["prototype_inputs"][entry["parameter_id"]],
                 "Ввод пользователя · прототип ИФТП")
                for entry in contract()["PARAMETER_REGISTRY.json"]["parameters"]
                if entry["parameter_id"] in snap["prototype_inputs"]
            ]
        related = conn.execute(text("""
            SELECT DISTINCT ON (j.scenario_id) j.scenario_id,vs.name,r.metrics
            FROM calculation_jobs j JOIN calculation_inputs i ON i.job_id=j.id
            JOIN calculation_results r ON r.job_id=j.id
            LEFT JOIN version_scenarios vs ON vs.version_id=j.version_id AND vs.scenario_id=j.scenario_id
            WHERE j.project_id=:p AND j.version_id=:v AND j.state IN ('SUCCEEDED','PARTIAL')
              AND j.scenario_id IS DISTINCT FROM :current
              AND i.snapshot->>'bundle'=:bundle AND i.snapshot->>'case'=:case
              AND i.snapshot->>'engine'=:engine AND i.snapshot->>'contract'=:contract
            ORDER BY j.scenario_id,j.created_at DESC LIMIT 10
        """), {**params, "current": row["scenario_id"], **{key: snap[key] for key in
             ("bundle", "case", "engine", "contract")}}).mappings()
        for alternate in related:
            for metric, label in METRICS.items():
                current_value = (row["metrics"] or {}).get(metric, {}).get("value")
                other_value = (alternate["metrics"] or {}).get(metric, {}).get("value")
                if current_value is not None and other_value is not None:
                    comparisons.append((alternate["name"] or "Базовый", label, current_value, other_value))
    return {
        "contract": CONTRACT, "template": TEMPLATES[data.format], "owner_id": str(owner),
        "project": dict(id=str(pid), version=str(data.version_id), name=row["name"],
                        description=row["description"], number=row["version_number"]),
        "scenario_id": str(row["scenario_id"]) if row["scenario_id"] else None,
        "scenario": row["scenario_name"], "analysis_id": str(data.analysis_id) if data.analysis_id else None,
        "analysis": analysis, "warnings": [*synthetic_warning, *LIMITS, *(analysis or {}).get("methodology_limitations", []),
                                          *([row["failure"]] if row["failure"] else []),
                                          *([] if analysis else ["Сохранённая аналитика F-13 не выбрана."])],
        "calculation": dict(id=str(data.calculation_id), digest=row["digest"], confirmation=snap["confirmation"],
                            engine=snap["engine"], contract=snap["contract"], state=row["state"],
                            case=snap["case"], bundle=snap["bundle"], parameters=snap["parameters"],
                            metrics=metrics, series=series, errors=row["errors"] or [],
                            report_assumptions=report_assumptions, comparisons=comparisons),
    }


def lookup(conn, pid, owner, eid):
    row = conn.execute(text(f"""SELECT {PUBLIC} FROM export_jobs
        WHERE id=:e AND project_id=:p AND owner_id=:u"""), dict(e=eid, p=pid, u=owner)).mappings().one_or_none()
    if row is None:
        raise HTTPException(404)
    return Ticket(**row)


@router.post("", status_code=202)
def create(project_id: UUID, data: Start, request: Request,
           access=Depends(context, scope="function")) -> Ticket:
    conn, actor = access
    require_access(request, actor)
    owner = actor["id"]
    writable(project(conn, project_id, owner, lock=True))
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,16))"), {"key": str(owner)})
    snapshot = capture(conn, project_id, owner, data)
    payload = encode(snapshot)
    if len(payload.encode()) > 256 * 1024:
        raise HTTPException(413)
    key = digest(snapshot)
    existing = conn.execute(text("SELECT id FROM export_jobs WHERE project_id=:p AND digest=:d"),
                            dict(p=project_id, d=key)).scalar_one_or_none()
    if existing:
        return lookup(conn, project_id, owner, existing)
    count = conn.execute(text("""SELECT count(*) FROM export_jobs WHERE owner_id=:u AND
        (state IN ('WAITING','RUNNING') OR created_at>clock_timestamp()-interval '1 hour')"""),
        dict(u=owner)).scalar_one()
    if count >= 12:
        raise HTTPException(429)
    eid = uuid4()
    conn.execute(text("""INSERT INTO export_jobs(id,project_id,version_id,owner_id,format,template,snapshot,digest)
        VALUES(:e,:p,:v,:u,:f,:t,CAST(:s AS json),:d)"""),
        dict(e=eid, p=project_id, v=data.version_id, u=owner, f=data.format,
             t=TEMPLATES[data.format], s=payload, d=key))
    audit(conn, "export.created", owner, "export", eid)
    return lookup(conn, project_id, owner, eid)


@router.get("")
def history(project_id: UUID, request: Request, limit: int = Query(25, ge=1, le=50),
            offset: int = Query(0, ge=0), access=Depends(context, scope="function")) -> list[Ticket]:
    conn, actor = access
    require_access(request, actor)
    return [Ticket(**row) for row in conn.execute(text(f"""SELECT {PUBLIC} FROM export_jobs
        WHERE project_id=:p AND owner_id=:u ORDER BY created_at DESC,id DESC LIMIT :n OFFSET :o"""),
        dict(p=project_id, u=actor["id"], n=limit, o=offset)).mappings()]


@router.get("/{export_id}")
def status(project_id: UUID, export_id: UUID, request: Request,
           access=Depends(context, scope="function")) -> Ticket:
    conn, actor = access
    require_access(request, actor)
    return lookup(conn, project_id, actor["id"], export_id)


@router.get("/{export_id}/file", response_class=Response)
def download(project_id: UUID, export_id: UUID, request: Request,
             access=Depends(context, scope="function")) -> Response:
    conn, actor = access
    require_access(request, actor)
    record = lookup(conn, project_id, actor["id"], export_id)
    if record.state != "READY":
        raise HTTPException(409)
    try:
        data = verified(request.app.state.settings.storage_root, record.id, record.size_bytes, record.sha256)
    except OSError:
        raise HTTPException(503) from None
    audit(conn, "export.downloaded", actor["id"], "export", export_id)
    return Response(data, media_type=MIME[record.format], headers={
        "Content-Disposition": f'attachment; filename="kontur-{record.id}.{record.format}"',
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })
