"""Private, owner-scoped documents and untrusted context."""

import hashlib
import re
from datetime import datetime
from uuid import UUID, uuid4
from typing import Any, Literal
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from .auth import current, StrictModel
from .document_jobs import PARSER, fragment_id, processing_enabled
from .document_storage import DocumentStorage, RejectedDocument, scanner
from .projects import project, writable

router = APIRouter(prefix="/api/v1/projects/{project_id}/documents", tags=["documents"])
OFFICE = "application/vnd.openxmlformats-officedocument."
MIME = {
    "pdf": "application/pdf",
    "docx": OFFICE + "wordprocessingml.document",
    "pptx": OFFICE + "presentationml.presentation",
    "xlsx": OFFICE + "spreadsheetml.sheet",
    "csv": "text/csv",
    "txt": "text/plain",
    "md": "text/markdown",
}


class Run(StrictModel):
    id: UUID
    version: int
    parser: str
    state: Literal["UPLOADED", "WAITING", "RUNNING", "PROCESSED", "PARTIAL", "FAILED", "REJECTED"]
    error: str | None
    attempt: int
    created_at: datetime


class Document(StrictModel):
    id: UUID
    project_id: UUID
    original_name: str
    kind: str
    mime: str
    size_bytes: int
    sha256: str
    scan: str
    archived_at: datetime | None
    created_at: datetime
    latest: Run


class Block(StrictModel):
    position: int
    kind: str
    locator: dict
    content: Any


class Normalized(StrictModel):
    document_id: UUID
    run: Run
    schema_version: str
    metadata: dict
    complete: bool
    warnings: list[str]
    blocks: list[Block]
    next_cursor: int | None


class Fragment(StrictModel):
    id: UUID
    position: int
    locator: dict
    heading: str | None
    body: str
    sha256: str


class Context(StrictModel):
    document_id: UUID
    run: Run
    untrusted: Literal[True] = True
    items: list[Fragment]
    next_cursor: int | None


def run(row):
    return Run(**{k: row[k] for k in Run.model_fields})


def get_run(conn, did, version=None):
    row = (
        conn.execute(
            text("""SELECT * FROM document_runs WHERE document_id=:id AND version=coalesce(:v,version)
        ORDER BY version DESC LIMIT 1"""),
            dict(id=did, v=version),
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404)
    return row


def metadata(conn, row):
    return Document(
        **{k: row[k] for k in Document.model_fields if k != "latest"},
        latest=run(get_run(conn, row["id"])),
    )


def owned(project_id: UUID, request: Request, actor=Depends(current)):
    with request.app.state.engine.begin() as conn:
        proj = project(conn, project_id, actor["id"], lock=request.method == "POST")
        if request.method == "POST":
            writable(proj)
        yield conn


def document(conn, pid, did):
    row = (
        conn.execute(
            text("SELECT * FROM documents WHERE project_id=:p AND id=:id"), dict(p=pid, id=did)
        )
        .mappings()
        .first()
    )
    if not row:
        raise HTTPException(404)
    return row


def capacity(conn, pid, count, limit):
    owner = conn.execute(
        text("SELECT owner_id FROM projects WHERE id=:p"), dict(p=pid)
    ).scalar_one()
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:u))"), dict(u="docs" + str(owner)))
    total = conn.execute(
        text("""SELECT count(*) FROM document_runs r JOIN documents d ON r.document_id=d.id
        JOIN projects p ON d.project_id=p.id WHERE p.owner_id=:owner AND
        (r.created_at>now()-interval '1 minute' OR r.state IN ('UPLOADED','WAITING','RUNNING'))"""),
        dict(owner=owner),
    ).scalar()
    if total + count > limit:
        raise HTTPException(429)


def new_run(conn, did, key, version, limits):
    row = (
        conn.execute(
            text("""INSERT INTO document_runs(id,document_id,version,request_key,parser,limits)
        VALUES(:id,:d,:v,:key,:parser,CAST(:limits AS jsonb)) RETURNING *"""),
            dict(
                id=uuid4(),
                d=did,
                v=version,
                key=key,
                parser=PARSER,
                limits=limits.model_dump_json(),
            ),
        )
        .mappings()
        .one()
    )
    return run(row)


def validate(file, lim):
    name = file.filename or ""
    if (
        len(name) > 180
        or not re.fullmatch(r"[\w ()+.,-]+", name)
        or "." not in name
        or ".." in name
        or name.startswith(".")
    ):
        raise HTTPException(422)
    kind = name.rpartition(".")[2].lower()
    mime = (file.content_type or "").split(";")[0].lower()
    if kind not in MIME or mime != MIME[kind]:
        raise HTTPException(415)
    if not file.size:
        raise HTTPException(422)
    if file.size > lim.bytes:
        raise HTTPException(413)
    signature = file.file.read(8)
    file.file.seek(0)
    if kind == "pdf" and not signature.startswith(b"%PDF-"):
        raise HTTPException(415)
    if kind in ("docx", "xlsx", "pptx") and not signature.startswith(b"PK\x03\x04"):
        raise HTTPException(415)
    if kind in ("csv", "md", "txt") and signature.startswith(
        (b"%PDF", b"PK\x03\x04", b"MZ", b"\x7fELF")
    ):
        raise HTTPException(415)
    return kind


def ingest(app, owner, pid, key, files):
    settings = app.state.settings
    lim = settings.document_limits
    antivirus = scanner(settings)
    storage = DocumentStorage(app.state.storage.root)
    kinds = [validate(f, lim) for f in files]
    with app.state.engine.begin() as conn:
        writable(project(conn, pid, owner, lock=True))
        existing = (
            conn.execute(
                text(
                    "SELECT * FROM documents WHERE project_id=:pid AND upload_key=:k ORDER BY position"
                ),
                dict(pid=pid, k=key),
            )
            .mappings()
            .all()
        )
        if existing:
            if len(existing) != len(files):
                raise HTTPException(409)
            for row, f in zip(existing, files):
                require_clean(row, settings.document_scan_required)
                if (
                    row["original_name"] != f.filename
                    or row["sha256"] != hashlib.file_digest(f.file, "sha256").hexdigest()
                ):
                    raise HTTPException(409)
            return [metadata(conn, row) for row in existing]
        capacity(conn, pid, len(files), lim.jobs)
        stored = []
        results = []
        try:
            for i, (f, kind) in enumerate(zip(files, kinds)):
                did = uuid4()
                size, h = storage.store(did, f.file, lim.bytes)
                stored.append(storage.path(did))
                scan = antivirus.scan(
                    storage.verified(dict(document_id=did, size_bytes=size, sha256=h))
                )
                row = (
                    conn.execute(
                        text("""INSERT INTO documents(id,project_id,original_name,kind,mime,size_bytes,sha256,scan,upload_key,position)
                    VALUES(:id,:p,:name,:kind,:mime,:size,:sha,:scan,:key,:pos) RETURNING *"""),
                        dict(
                            id=did,
                            p=pid,
                            name=f.filename,
                            kind=kind,
                            mime=MIME[kind],
                            size=size,
                            sha=h,
                            scan=scan,
                            key=key,
                            pos=i,
                        ),
                    )
                    .mappings()
                    .one()
                )
                results.append(
                    Document(
                        **{k: row[k] for k in Document.model_fields if k != "latest"},
                        latest=new_run(conn, did, key, 1, lim),
                    )
                )
        except BaseException:
            for path in stored:
                path.unlink(missing_ok=True)
            raise
        return results


FORM = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["files"],
                    "properties": {
                        "files": {"type": "array", "items": {"type": "string", "format": "binary"}}
                    },
                }
            }
        },
    }
}


@router.post("", status_code=202, openapi_extra=FORM)
async def upload(
    project_id: UUID, request: Request, idempotency_key: UUID = Header(), actor=Depends(current)
) -> list[Document]:
    s = request.app.state.settings
    if not processing_enabled(s):
        raise HTTPException(503)
    if "content-length" not in request.headers:
        raise HTTPException(411)

    def authorize():
        with request.app.state.engine.connect() as conn:
            writable(project(conn, project_id, actor["id"]))

    await run_in_threadpool(authorize)
    try:
        async with request.form(
            max_files=s.document_limits.files, max_fields=0, max_part_size=s.document_limits.bytes
        ) as form:
            files = form.getlist("files")
            if (
                not files
                or len(files) != len(form.multi_items())
                or not all(isinstance(f, UploadFile) for f in files)
            ):
                raise HTTPException(422)
            return await run_in_threadpool(
                ingest, request.app, actor["id"], project_id, idempotency_key, files
            )
    except RejectedDocument:
        raise HTTPException(422) from None
    except OverflowError:
        raise HTTPException(413) from None
    except OSError:
        raise HTTPException(503) from None


@router.get("")
def listing(
    project_id: UUID,
    archived: bool = False,
    cursor: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
    conn=Depends(owned, scope="function"),
) -> list[Document]:
    rows = (
        conn.execute(
            text("""SELECT * FROM documents WHERE project_id=:p AND (archived_at IS NOT NULL)=:a
        ORDER BY created_at DESC,id LIMIT :n OFFSET :c"""),
            dict(p=project_id, a=archived, n=limit, c=cursor),
        )
        .mappings()
        .all()
    )
    return [metadata(conn, r) for r in rows]


@router.get("/{did}")
def info(project_id: UUID, did: UUID, conn=Depends(owned, scope="function")) -> Document:
    return metadata(conn, document(conn, project_id, did))


@router.get("/{did}/status")
def status(
    project_id: UUID, did: UUID, version: int | None = None, conn=Depends(owned, scope="function")
) -> Run:
    document(conn, project_id, did)
    return run(get_run(conn, did, version))


@router.get("/{did}/history")
def history(
    project_id: UUID,
    did: UUID,
    cursor: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
    conn=Depends(owned, scope="function"),
) -> list[Run]:
    document(conn, project_id, did)
    return [
        run(r)
        for r in conn.execute(
            text(
                "SELECT * FROM document_runs WHERE document_id=:id ORDER BY version DESC LIMIT :n OFFSET :c"
            ),
            dict(id=did, n=limit, c=cursor),
        ).mappings()
    ]


@router.post("/{did}/archive")
def archive(project_id: UUID, did: UUID, conn=Depends(owned, scope="function")) -> Document:
    document(conn, project_id, did)
    conn.execute(
        text("UPDATE documents SET archived_at=coalesce(archived_at,now()) WHERE id=:id"),
        dict(id=did),
    )
    return metadata(conn, document(conn, project_id, did))


@router.post("/{did}/reprocess", status_code=202)
def repeat(
    project_id: UUID,
    did: UUID,
    request: Request,
    idempotency_key: UUID = Header(),
    conn=Depends(owned, scope="function"),
) -> Run:
    s = request.app.state.settings
    if not processing_enabled(s):
        raise HTTPException(503)
    doc = document(conn, project_id, did)
    require_clean(doc, s.document_scan_required)
    if doc["archived_at"]:
        raise HTTPException(409)
    previous = (
        conn.execute(
            text("SELECT * FROM document_runs WHERE document_id=:d AND request_key=:k"),
            dict(d=did, k=idempotency_key),
        )
        .mappings()
        .first()
    )
    if previous:
        return run(previous)
    last = get_run(conn, did)
    if last["state"] in ("RUNNING", "WAITING", "UPLOADED"):
        raise HTTPException(409)
    capacity(conn, project_id, 1, s.document_limits.jobs)
    return new_run(conn, did, idempotency_key, last["version"] + 1, s.document_limits)


@router.get("/{did}/original", response_class=Response)
def original(project_id: UUID, did: UUID, request: Request, conn=Depends(owned, scope="function")):
    row = document(conn, project_id, did)
    require_clean(row, request.app.state.settings.document_scan_required)
    if get_run(conn, did)["state"] not in ("PROCESSED", "PARTIAL"):
        raise HTTPException(409)
    try:
        data = DocumentStorage(request.app.state.storage.root).verified(dict(row, document_id=did))
    except OSError:
        raise HTTPException(503) from None
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{did}.{row["kind"]}"',
            "Content-Security-Policy": "sandbox; default-src 'none'",
        },
    )


def require_clean(doc, required):
    if required and doc["scan"] != "CLEAN":
        raise HTTPException(409)


def ready(conn, pid, did, version, *, require_scan=False):
    require_clean(document(conn, pid, did), require_scan)
    row = get_run(conn, did, version)
    if row["state"] not in ("PROCESSED", "PARTIAL"):
        raise HTTPException(409)
    return row


def context_provider(conn, row, cursor, limit, budget):
    items = []
    remaining = min(row["limits"]["context"], budget)
    rows = conn.execute(
        text("""SELECT f.position,f.heading,f.body,f.sha256,b.locator FROM document_fragments f JOIN document_blocks b
        ON f.run_id=b.run_id AND f.block_position=b.position WHERE f.run_id=:id AND f.position>=:c ORDER BY f.position LIMIT :n"""),
        dict(id=row["id"], c=cursor, n=limit + 1),
    ).mappings()
    next_cursor = None
    for part in rows:
        cost = len(part["body"]) + len(part["heading"] or "")
        if len(items) >= limit or cost > remaining:
            if not items:
                raise HTTPException(413)
            next_cursor = part["position"]
            break
        remaining -= cost
        items.append(Fragment(id=fragment_id(row["id"], part["position"]), **part))
    return Context(
        document_id=row["document_id"], run=run(row), items=items, next_cursor=next_cursor
    )


@router.get("/{did}/fragments")
def fragments(
    project_id: UUID,
    did: UUID,
    request: Request,
    version: int | None = None,
    cursor: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
    budget: int = Query(12000, ge=1, le=64000),
    conn=Depends(owned, scope="function"),
) -> Context:
    row = ready(conn, project_id, did, version, require_scan=request.app.state.settings.document_scan_required)
    return context_provider(conn, row, cursor, limit, budget)


@router.get("/{did}/{view}")
def content(
    project_id: UUID,
    did: UUID,
    view: Literal["content", "tables"],
    request: Request,
    version: int | None = None,
    cursor: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
    conn=Depends(owned, scope="function"),
) -> Normalized:
    r = ready(conn, project_id, did, version, require_scan=request.app.state.settings.document_scan_required)
    meta = (
        conn.execute(
            text(
                "SELECT schema_version,metadata,warnings,complete FROM normalized_documents WHERE run_id=:id"
            ),
            dict(id=r["id"]),
        )
        .mappings()
        .one()
    )
    rows = (
        conn.execute(
            text("""SELECT position,kind,locator,content FROM document_blocks WHERE run_id=:id AND position>=:c
        AND (:all_rows OR kind='table') ORDER BY position LIMIT :n"""),
            dict(id=r["id"], c=cursor, n=limit + 1, all_rows=view == "content"),
        )
        .mappings()
        .all()
    )
    return Normalized(
        document_id=did,
        run=run(r),
        blocks=rows[:limit],
        next_cursor=rows[limit]["position"] if len(rows) > limit else None,
        **meta,
    )
