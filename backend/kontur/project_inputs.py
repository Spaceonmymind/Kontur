"""Owner-validated input drafts scoped to existing immutable version identities."""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text

from .auth import audit
from .finance_adapter import encode
from .projects import project, writable


def scope_params(conn, project_id, version_id, section, scenario_id=None):
    if not conn.execute(text("""
        SELECT 1 FROM project_versions WHERE id=:v AND project_id=:p
        AND (CAST(:s AS uuid) IS NULL OR EXISTS (SELECT 1 FROM version_scenarios
            WHERE version_id=:v AND scenario_id=:s))
    """), dict(p=project_id, v=version_id, s=scenario_id)).scalar():
        raise HTTPException(404)
    return dict(p=project_id, v=version_id, section=section, scope=str(scenario_id or ""))


def read(conn, params):
    row = conn.execute(text("""
        SELECT revision,data FROM project_input_drafts
        WHERE project_id=:p AND version_id=:v AND section=:section AND scope=:scope
    """), params).mappings().one_or_none()
    return dict(row) if row else {"revision": 0, "data": {}}


def save(conn, params, owner: UUID, revision, data):
    writable(project(conn, params["p"], owner, lock=True))
    if read(conn, params)["revision"] != revision:
        raise HTTPException(409)
    row = conn.execute(text("""
        INSERT INTO project_input_drafts(project_id,version_id,section,scope,revision,data)
        VALUES(:p,:v,:section,:scope,1,CAST(:data AS jsonb))
        ON CONFLICT(project_id,version_id,section,scope) DO UPDATE
        SET revision=project_input_drafts.revision+1,data=excluded.data
        RETURNING revision,data
    """), {**params, "data": encode(data)}).mappings().one()
    audit(conn, f"project.{params['section']}_inputs_saved", owner, "project", params["p"])
    return dict(row)
