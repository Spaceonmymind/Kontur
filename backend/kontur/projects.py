"""Owner-scoped projects and immutable metadata snapshots."""
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from . import markets
from .analysis_scope import Intent, plan
from .auth import StrictModel, audit, current

router = APIRouter(prefix='/api/v1/projects', tags=['projects'])


class ProjectInput(StrictModel):
    market: markets.Choice | None = None
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default='', max_length=2000)

    @field_validator('name')
    @classmethod
    def nonempty_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('name is required')
        return value




class CreateProject(ProjectInput):
    analysis: Intent | None = None


@router.post("/analysis-preview")
def preview_analysis(data: Intent, actor=Depends(current)):
    return plan(data)


class UpdateInput(ProjectInput):
    manual_model: bool = False
    revision: int = Field(ge=1)


class Revision(StrictModel):
    revision: int = Field(ge=1)


def project(conn, pid, owner, lock=False):
    query = '''SELECT id,owner_id,name,description,revision,archived_at,created_at,updated_at
        FROM projects WHERE id=:pid AND owner_id=:owner'''
    row = conn.execute(text(query + (' FOR UPDATE' if lock else '')),
                       {'pid': pid, 'owner': owner}).mappings().first()
    if not row:
        raise HTTPException(404)
    return row


def check_revision(row, revision):
    if row['revision'] != revision:
        raise HTTPException(409)


def writable(row):
    if row['archived_at']:
        raise HTTPException(409)


def public_project(row):
    return {k: row[k] for k in ('id', 'name', 'description', 'revision', 'archived_at', 'created_at', 'updated_at')}


def workspace_enabled(request, actor):
    from .agent_replay import allowed
    s=request.app.state.settings
    return s.environment == "production" or s.prototype_finance_enabled or (s.replay_catalog is not None and allowed(s,actor["id"]))


@router.post('', status_code=201)
def create(data: CreateProject, request: Request, actor=Depends(current)):
    pid = uuid.uuid4()
    with request.app.state.engine.begin() as conn:
        conn.execute(text('INSERT INTO projects(id,owner_id,name,description) VALUES (:id,:owner,:name,:description)'),
                     {'id': pid, 'owner': actor['id'], **data.model_dump()})
        audit(conn, 'project.created', actor['id'], 'project', pid)
        if workspace_enabled(request, actor):
            vid = uuid.uuid4()
            conn.execute(text("SELECT create_project_version(:pid,:owner,:vid)"),
                         dict(pid=pid, owner=actor["id"], vid=vid))
            audit(conn, "version.created", actor["id"], "version", vid)
        result = public_project(project(conn, pid, actor['id']))
        if data.analysis:
            if not workspace_enabled(request, actor):
                raise HTTPException(422)
            conn.execute(text("""INSERT INTO analysis_preferences(project_id,version_id,intent)
                VALUES(:p,:v,CAST(:i AS jsonb))"""),dict(p=pid,v=vid,i=data.analysis.model_dump_json()))
        if data.market:
            if not workspace_enabled(request, actor):
                raise HTTPException(422)
            markets.save_inputs(conn,pid,vid,markets.build(data.market),draft=True)
            result["market"]=data.market.model_dump()
    return result


@router.get('')
def list_projects(request: Request, archived: bool = False, search: str = Query('', max_length=200),
                  offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
                  sort: str = Query('newest', pattern='^(newest|oldest|name)$'), actor=Depends(current)):
    order = {'newest': 'created_at DESC, id DESC', 'oldest': 'created_at ASC, id ASC', 'name': 'name ASC, id ASC'}[sort]
    search = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(text('''SELECT id,owner_id,name,description,revision,archived_at,created_at,updated_at
            FROM projects WHERE owner_id=:owner AND (archived_at IS NOT NULL)=:archived
            AND name ILIKE :search ORDER BY ''' + order + ' LIMIT :limit OFFSET :offset'),
            {'owner': actor['id'], 'archived': archived, 'search': f'%{search}%', 'limit': limit, 'offset': offset}).mappings().all()
    return {'items': [public_project(row) for row in rows], 'offset': offset, 'limit': limit}


@router.get('/{project_id}/financial-contract')
def financial_contract(project_id: uuid.UUID, request: Request, actor=Depends(current)):
    from .financial_agents import contract

    with request.app.state.engine.connect() as conn:
        project(conn, project_id, actor['id'])
    registry = contract()
    keys = ('parameter_id', 'subsystem', 'unit', 'data_type', 'has_formula')
    return {
        'manifest': registry['MODEL_MANIFEST.json'],
        'parameters': [
            {key: item[key] for key in keys}
            for item in registry['PARAMETER_REGISTRY.json']['parameters']
        ],
        'research_only': True,
        'user_calculation_allowed': False,
    }


@router.get('/{project_id}')
def get_project(project_id: uuid.UUID, request: Request, actor=Depends(current)):
    with request.app.state.engine.connect() as conn:
        result=public_project(project(conn, project_id, actor['id']))
        if workspace_enabled(request, actor):
            result["market"]=(markets.lookup(conn,project_id) or {}).get("choice")
        return result


@router.get("/{project_id}/versions/{version_id}/market")
def market_version(project_id: uuid.UUID,version_id: uuid.UUID,request:Request,actor=Depends(current)):
    with request.app.state.engine.connect() as conn:
        project(conn,project_id,actor["id"])
        from .project_inputs import scope_params
        scope_params(conn,project_id,version_id,"finance")
        result=markets.lookup(conn,project_id,version_id) or {}
        if result and (result.get("draft") or not result.get("forecast", {}).get("profile")):
            return dict(draft=True,name=result["name"],choice=result["choice"])
        if result:
            result["preview"]=False
            info=conn.execute(text("SELECT name,description,version_number FROM project_versions WHERE project_id=:p AND id=:v"),
                              dict(p=project_id,v=version_id)).mappings().one()
            from .sector_product import insights
            result.update(description=info["description"],insights=insights(conn,project_id,version_id,result))
            result.update(project_name=info["name"],number=info["version_number"])
        return result


@router.get("/{project_id}/versions/{version_id}/sector.xlsx")
def sector_excel(project_id: uuid.UUID,version_id: uuid.UUID,request:Request,actor=Depends(current)):
    from fastapi.responses import Response
    from .sector_forecast import workbook
    result=market_version(project_id,version_id,request,actor)
    if not result or result.get("draft"):
        raise HTTPException(404)
    blob=workbook(result,result["project_name"],result["number"])
    with request.app.state.engine.begin() as conn:
        audit(conn,"export.sector_downloaded",actor["id"],"version",version_id)
    return Response(content=blob,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":"attachment; filename=sector.xlsx","Cache-Control":"no-store"})


@router.patch('/{project_id}')
def update(project_id: uuid.UUID, data: UpdateInput, request: Request, actor=Depends(current)):
    with request.app.state.engine.begin() as conn:
        row = project(conn, project_id, actor['id'], lock=True)
        writable(row)
        check_revision(row, data.revision)
        conn.execute(text('''UPDATE projects SET name=:name,description=:description,revision=revision+1,
            updated_at=now() WHERE id=:id'''), {'id': project_id, 'name': data.name, 'description': data.description})
        if "market" in data.model_fields_set:
            if not workspace_enabled(request, actor):
                raise HTTPException(422)
            if data.manual_model:
                raise HTTPException(409, "Нужны согласованные входы ИФТП. Отраслевые оценки не являются расчётом.")
            prior=markets.lookup(conn,project_id)
            if ({"staff":[],"finance":{},**prior["choice"]} if prior else None) != (data.market.model_dump() if data.market else None) or (data.market and (row["description"]!=data.description or row["name"]!=data.name)):
                vid=uuid.uuid4()
                conn.execute(text("SELECT create_project_version(:p,:owner,:v)"),
                             dict(p=project_id,owner=actor["id"],v=vid))
                new=markets.build(data.market) if data.market else {}
                if prior and new and row["description"]==data.description and prior["choice"]["key"]==data.market.key and prior.get("analysis_run"):
                    from .sector_product import refresh
                    if prior.get("fixture") and not request.app.state.settings.browser_mock_ai:
                        raise HTTPException(409,"Cannot carry fixture assumptions into live project")
                    new=refresh(new,prior.get("advice",{}),prior["analysis_run"],prior.get("proposed_staff"))
                    new["fixture"]=prior.get("fixture",False)
                markets.save_inputs(conn,project_id,vid,new)
                audit(conn,"version.created",actor["id"],"version",vid)
        audit(conn, 'project.updated' , actor['id'], 'project', project_id)
        return public_project(project(conn, project_id, actor['id']))


@router.post('/{project_id}/archive')
def archive(project_id: uuid.UUID, data: Revision, request: Request, actor=Depends(current)):
    return set_archived(project_id, data, request, actor, True)


@router.post('/{project_id}/restore')
def restore(project_id: uuid.UUID, data: Revision, request: Request, actor=Depends(current)):
    return set_archived(project_id, data, request, actor, False)


def set_archived(pid, data, request, actor, archived):
    with request.app.state.engine.begin() as conn:
        row = project(conn, pid, actor['id'], lock=True)
        check_revision(row, data.revision)
        if bool(row['archived_at']) != archived:
            conn.execute(text('''UPDATE projects SET archived_at=CASE WHEN :archive THEN now() ELSE NULL END,
                revision=revision+1,updated_at=now() WHERE id=:id'''), {'archive': archived, 'id': pid})
            audit(conn, 'project.archived' if archived else 'project.restored', actor['id'], 'project', pid)
        return public_project(project(conn, pid, actor['id']))


@router.post('/{project_id}/copy', status_code=201)
def copy_project(project_id: uuid.UUID, data: Revision, request: Request, actor=Depends(current)):
    new_id = uuid.uuid4()
    with request.app.state.engine.begin() as conn:
        source = project(conn, project_id, actor['id'], lock=True)
        check_revision(source, data.revision)
        conn.execute(text('''INSERT INTO projects(id,owner_id,name,description)
            VALUES (:id,:owner,:name,:description)'''), {'id': new_id, 'owner': actor['id'],
              'name': (source['name'][:191] + ' (копия)'), 'description': source['description']})
        scenarios = conn.execute(text('SELECT name,description FROM project_scenarios WHERE project_id=:id'),
                                 {'id': project_id}).mappings().all()
        for item in scenarios:
            conn.execute(text('''INSERT INTO project_scenarios(id,project_id,name,description)
                VALUES (:id,:project,:name,:description)'''),
                {'id': uuid.uuid4(), 'project': new_id, **dict(item)})
        audit(conn, 'project.copied', actor['id'], 'project', new_id)
        return public_project(project(conn, new_id, actor['id']))


@router.get('/{project_id}/history')
def history(project_id: uuid.UUID, request: Request, actor=Depends(current)):
    with request.app.state.engine.connect() as conn:
        project(conn, project_id, actor['id'])
        rows = conn.execute(text('''SELECT id,actor_id,event_type,object_type,object_id,created_at FROM audit_events
            WHERE (object_type='project' AND object_id=:id)
               OR (object_type='version' AND object_id IN (SELECT id FROM project_versions WHERE project_id=:id))
               OR (object_type='scenario' AND object_id IN (SELECT id FROM project_scenarios WHERE project_id=:id))
            ORDER BY created_at DESC LIMIT 100'''), {'id': project_id}).mappings().all()
        return [dict(row) for row in rows]


@router.get('/{project_id}/versions')
def versions(project_id: uuid.UUID, request: Request, actor=Depends(current)):
    with request.app.state.engine.connect() as conn:
        project(conn, project_id, actor['id'])
        rows = conn.execute(text('''SELECT id,version_number,name,description,project_revision,created_at
            FROM project_versions WHERE project_id=:id ORDER BY version_number DESC LIMIT 100'''),
            {'id': project_id}).mappings().all()
        if request.app.state.settings.prototype_finance_enabled:
            excluded = fixture_versions(conn, project_id)
            items = [dict(row, test_fixture=row["id"] in excluded) for row in rows]
            return items if request.app.state.settings.browser_mock_ai else sorted(items, key=lambda x: x["test_fixture"])
        return [dict(row) for row in rows]


@router.post('/{project_id}/versions', status_code=201)
def create_version(project_id: uuid.UUID, data: Revision, request: Request,
                   idempotency_key: uuid.UUID | None = Header(default=None), actor=Depends(current)):
    vid = uuid.uuid4()
    with request.app.state.engine.begin() as conn:
        row = project(conn, project_id, actor['id'], lock=True)
        existing = None
        if idempotency_key:
            existing = conn.execute(text('''SELECT project_revision,version_id FROM version_requests
                WHERE project_id=:pid AND request_key=:key'''),
                {'pid': project_id, 'key': idempotency_key}).mappings().first()
        if existing:
            if existing['project_revision'] != data.revision:
                raise HTTPException(409)
            vid = existing['version_id']
        else:
            writable(row)
            check_revision(row, data.revision)
            conn.execute(text('SELECT create_project_version(:pid,:owner,:vid)'),
                         {'pid': project_id, 'owner': actor['id'], 'vid': vid})
            if idempotency_key:
                conn.execute(text('''INSERT INTO version_requests(project_id,request_key,project_revision,version_id)
                    VALUES (:pid,:key,:revision,:vid)'''), {'pid': project_id, 'key': idempotency_key,
                     'revision': data.revision, 'vid': vid})
            audit(conn, 'version.created', actor['id'], 'version', vid)
        version = conn.execute(text('''SELECT id,version_number,name,description,project_revision,created_at
            FROM project_versions WHERE id=:id'''), {'id': vid}).mappings().one()
        return dict(version)


@router.get('/{project_id}/versions/{version_id}')
def get_version(project_id: uuid.UUID, version_id: uuid.UUID, request: Request, actor=Depends(current)):
    with request.app.state.engine.connect() as conn:
        project(conn, project_id, actor['id'])
        row = conn.execute(text('''SELECT id,version_number,name,description,project_revision,created_at
            FROM project_versions WHERE id=:vid AND project_id=:pid'''),
            {'pid': project_id, 'vid': version_id}).mappings().first()
        if not row:
            raise HTTPException(404)
        snapshots = conn.execute(text('''SELECT scenario_id,name,description,scenario_revision FROM version_scenarios
            WHERE version_id=:id ORDER BY name,scenario_id'''), {'id': version_id}).mappings().all()
        return {**dict(row), 'scenarios': [dict(s) for s in snapshots], 'financial_calculation': False}


@router.get('/{project_id}/scenarios')
def scenarios(project_id: uuid.UUID, request: Request, actor=Depends(current)):
    with request.app.state.engine.connect() as conn:
        project(conn, project_id, actor['id'])
        rows = conn.execute(text('''SELECT id,name,description,revision,created_at,updated_at FROM project_scenarios
            WHERE project_id=:id ORDER BY name,id LIMIT 100'''), {'id': project_id}).mappings().all()
        return [dict(row) for row in rows]


@router.post('/{project_id}/scenarios', status_code=201)
def create_scenario(project_id: uuid.UUID, data: ProjectInput, request: Request, actor=Depends(current)):
    sid = uuid.uuid4()
    try:
        with request.app.state.engine.begin() as conn:
            row = project(conn, project_id, actor['id'], lock=True)
            writable(row)
            conn.execute(text('''INSERT INTO project_scenarios(id,project_id,name,description)
                VALUES (:id,:project,:name,:description)'''),
                {'id': sid, 'project': project_id, **data.model_dump()})
            conn.execute(text('UPDATE projects SET revision=revision+1,updated_at=now() WHERE id=:id'), {'id': project_id})
            if request.app.state.settings.prototype_finance_enabled:
                previous = (analysis_source(conn, project_id, previous=True) or {}).get("id")
                version = uuid.uuid4()
                conn.execute(text("SELECT create_project_version(:p,:owner,:version)"),
                             dict(p=project_id, owner=actor["id"], version=version))
                if previous:
                    conn.execute(text("""INSERT INTO project_input_drafts(project_id,version_id,section,scope,revision,data)
                        SELECT project_id,:version,section,scope,revision,data FROM project_input_drafts
                        WHERE project_id=:p AND version_id=:previous AND section='finance' AND scope IN ('prototype:', 'prototype-origin:')"""),
                        dict(version=version, p=project_id, previous=previous))
                audit(conn, "version.created", actor["id"], "version", version)
            audit(conn, 'scenario.created', actor['id'], 'scenario', sid)
            return {'id': sid, 'name': data.name, 'description': data.description, 'revision': 1}
    except IntegrityError:
        raise HTTPException(409) from None


@router.patch('/{project_id}/scenarios/{scenario_id}')
def update_scenario(project_id: uuid.UUID, scenario_id: uuid.UUID, data: UpdateInput, request: Request,
                    actor=Depends(current)):
    try:
        with request.app.state.engine.begin() as conn:
            row = project(conn, project_id, actor['id'], lock=True)
            writable(row)
            scenario = conn.execute(text('''SELECT revision FROM project_scenarios WHERE id=:sid AND project_id=:pid
                FOR UPDATE'''), {'sid': scenario_id, 'pid': project_id}).mappings().first()
            if not scenario:
                raise HTTPException(404)
            check_revision(scenario, data.revision)
            conn.execute(text('''UPDATE project_scenarios SET name=:name,description=:description,
                revision=revision+1,updated_at=now() WHERE id=:id'''),
                {'name': data.name, 'description': data.description, 'id': scenario_id})
            conn.execute(text('UPDATE projects SET revision=revision+1,updated_at=now() WHERE id=:id'), {'id': project_id})
            audit(conn, 'scenario.updated', actor['id'], 'scenario', scenario_id)
            return {'id': scenario_id, 'name': data.name, 'description': data.description, 'revision': data.revision+1}
    except IntegrityError:
        raise HTTPException(409) from None


def fixture_versions(conn, project_id):
    """Derive legacy test lineage from immutable job inputs, never from numeric equality."""
    return set(conn.execute(text("""
        SELECT DISTINCT j.version_id FROM calculation_jobs j
        JOIN calculation_inputs i ON i.job_id=j.id
        JOIN workflow_events e ON e.workflow_id::text=i.snapshot#>>'{workflow_provenance,scenario_request,analysis_run}'
        JOIN workflows w ON w.id=e.workflow_id AND w.project_id=j.project_id
        WHERE j.project_id=:p AND e.event='PROJECT_ANALYSIS_CONTEXT' AND e.data->>'test_fixture'='true'
        UNION SELECT version_id FROM project_input_drafts WHERE project_id=:p AND scope='industry:v1' AND data->>'fixture'='true'
        UNION SELECT w.input_version FROM workflows w JOIN workflow_steps s ON s.workflow_id=w.id
        WHERE w.project_id=:p AND w.name='pilot_project_intake'
          AND s.result->>'provider_response_id'='test-browser-intake'
          AND EXISTS (SELECT 1 FROM calculation_inputs i JOIN calculation_jobs j ON j.id=i.job_id
            WHERE j.project_id=:p AND i.snapshot#>>'{workflow_provenance,clarifications,version}'=w.input_version::text
              AND jsonb_path_exists((i.snapshot#>'{workflow_provenance,input_origins}')::jsonb,'$.* ? (@.test_fixture == true)'))
        UNION SELECT version_id FROM project_input_drafts
        WHERE project_id=:p AND section='finance' AND scope LIKE 'prototype-origin:%'
          AND jsonb_path_exists(data,'$.* ? (@.test_fixture == true)')
    """), dict(p=project_id)).scalars())


def analysis_source(conn, project_id, *, fixture=False, previous=False):
    versions = conn.execute(text("""
        SELECT v.id,v.version_number,
          (SELECT scenario_id FROM version_scenarios WHERE version_id=v.id AND name='Базовый' LIMIT 1) AS scenario
        FROM project_versions v JOIN projects p ON p.id=v.project_id
        WHERE p.id=:p AND (:previous OR p.revision=v.project_revision AND p.description=v.description)
        ORDER BY v.version_number DESC
    """), dict(p=project_id, previous=previous)).mappings()
    excluded = set() if fixture else fixture_versions(conn, project_id)
    return next((dict(v) for v in versions if v["id"] not in excluded), None)
