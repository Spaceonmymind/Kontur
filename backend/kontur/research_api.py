"""Owner-scoped research datasets and untrusted evidence context."""

import json
from datetime import date
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import Field
from sqlalchemy import text

from .auth import StrictModel, current
from .projects import project, writable
from .research_fetch import FetchError, normalize

router = APIRouter(prefix="/api/v1/projects/{project_id}/web-research", tags=["web-research"])


class Specification(StrictModel):
    query: str = Field(min_length=1, max_length=200)
    category: str = Field(default="general", max_length=50)
    region: str | None = Field(default=None, max_length=50)
    period_start: date | None = None
    period_end: date | None = None
    urls: list[str] = Field(default_factory=list, max_length=3)
    cache: bool = True


def scoped(project_id: UUID, request: Request, actor=Depends(current)):
    with request.app.state.engine.begin() as conn:
        row = project(conn, project_id, actor["id"], lock=request.method == "POST")
        if request.method == "POST":
            settings = request.app.state.settings
            if settings.research_enabled and settings.prototype_web_research and not settings.web_research_allowed(actor["id"]):
                raise HTTPException(503)
            writable(row)
        yield conn


def create_job(conn, pid, key, spec, parent=None):
    existing = (
        conn.execute(
            text("SELECT * FROM web_research_jobs WHERE project_id=:p AND request_key=:k"),
            dict(p=pid, k=key),
        )
        .mappings()
        .first()
    )
    if existing:
        if existing["spec"] != spec or existing["parent"] != parent:
            raise HTTPException(409)
        return {"id": existing["id"], "state": existing["state"]}
    ident = uuid4()
    conn.execute(text("SELECT pg_advisory_xact_lock(803119)"))
    if (
        conn.execute(
            text("""SELECT count(*) FROM web_research_jobs
        WHERE state IN ('WAITING','RUNNING') OR created_at>now()-interval '1 minute'""")
        ).scalar_one()
        >= 12
    ):
        raise HTTPException(429)
    conn.execute(
        text("""INSERT INTO web_research_jobs(id,project_id,request_key,parent,spec)
        VALUES(:id,:p,:k,:parent,CAST(:spec AS jsonb))"""),
        dict(id=ident, p=pid, k=key, parent=parent, spec=json.dumps(spec)),
    )
    return {"id": ident, "state": "WAITING"}


def job(conn, pid, jid):
    row = (
        conn.execute(
            text("SELECT * FROM web_research_jobs WHERE id=:id AND project_id=:p"),
            dict(id=jid, p=pid),
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404)
    return {k: v for k, v in row.items() if k not in ("request_key", "due")}


def gate(request):
    if not request.app.state.settings.web_research_available():
        raise HTTPException(503)


@router.post("", status_code=202)
def start(
    project_id: UUID,
    data: Specification,
    request: Request,
    idempotency_key: UUID = Header(),
    conn=Depends(scoped, scope="function"),
):
    gate(request)
    spec = data.model_dump(mode="json")
    if data.period_start and data.period_end and data.period_start > data.period_end:
        raise HTTPException(422)
    try:
        spec["urls"] = list(dict.fromkeys(normalize(url) for url in data.urls))
    except FetchError:
        raise HTTPException(422) from None
    return create_job(conn, project_id, idempotency_key, spec)


@router.post("/{job_id}/repeat", status_code=202)
def repeat(
    project_id: UUID,
    job_id: UUID,
    request: Request,
    idempotency_key: UUID = Header(),
    conn=Depends(scoped, scope="function"),
):
    gate(request)
    spec = dict(job(conn, project_id, job_id)["spec"], cache=False)
    return create_job(conn, project_id, idempotency_key, spec, job_id)


@router.get("")
def history(
    project_id: UUID,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    conn=Depends(scoped),
):
    return (
        conn.execute(
            text("""SELECT id,state,created_at,finished_at,parent FROM web_research_jobs
        WHERE project_id=:p ORDER BY created_at DESC,id LIMIT :n OFFSET :off"""),
            dict(p=project_id, n=limit, off=offset),
        )
        .mappings()
        .all()
    )


@router.get("/{job_id}")
def status(project_id: UUID, job_id: UUID, conn=Depends(scoped)):
    return job(conn, project_id, job_id)


@router.get("/{job_id}/{view}")
def dataset(
    project_id: UUID,
    job_id: UUID,
    view: Literal["sources", "evidence", "fragments", "result", "context"],
    limit: int = Query(20, ge=1, le=30),
    offset: int = Query(0, ge=0),
    conn=Depends(scoped),
):
    record = job(conn, project_id, job_id)
    rows = conn.execute(
        text("""SELECT id,url,digest,fetched_at,data FROM web_research_sources
        WHERE job_id=:id ORDER BY url"""),
        dict(id=job_id),
    ).mappings()
    sources = []
    evidence = []
    for row in rows:
        meta = dict(row["data"])
        excerpts = meta.pop("evidence", [])
        source = {**dict(row), "data": meta}
        sources.append(source)
        for i, entry in enumerate(excerpts):
            evidence.append(
                dict(
                    id=f"{row['id']}:{i}",
                    source_id=row["id"],
                    url=row["url"],
                    retrieved_at=meta.get("original_retrieved_at", row["fetched_at"]),
                    publication_date=meta.get("publication_date", "UNKNOWN"),
                    version=meta["extractor_version"],
                    **entry,
                )
            )
    if view == "sources":
        return sources[offset : offset + limit]
    if view == "result":
        return {"job": record, "source_count": len(sources), "evidence_count": len(evidence)}
    return {
        "untrusted": True,
        "items": evidence[offset : offset + limit],
        "next_offset": offset + limit if len(evidence) > offset + limit else None,
    }
