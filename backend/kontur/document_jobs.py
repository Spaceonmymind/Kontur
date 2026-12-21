"""Durable job ledger, delivery fencing and normalized content persistence."""

import asyncio
import hashlib
import json
import logging
from pathlib import Path
import subprocess
import sys
from uuid import uuid5

from rq import Queue
from rq.serializers import JSONSerializer
from sqlalchemy import create_engine, text
from .config import load_settings
from .document_storage import DocumentStorage

PARSER = "kontur-doc/1"
QUEUE = "kontur-documents"


def encode(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, allow_nan=False)


def isolated(kind, data, limits):
    root = Path(__file__).resolve().parents[1]
    code = (
        f"import sys;sys.path.insert(0,{str(root)!r});from kontur.document_child import main;main()"
    )
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-c", code, kind, encode(limits)],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=limits["seconds"],
        env={"LANG": "C.UTF-8"},
        cwd="/",
        close_fds=True,
        check=True,
    )
    if len(proc.stdout) > limits["output"]:
        return {"error": "OUTPUT_LIMIT"}
    return json.loads(proc.stdout)


def dispatch(engine, redis):
    with engine.begin() as conn:
        rows = (
            conn.execute(
                text("""SELECT id,attempt,limits FROM document_runs WHERE
          state IN ('UPLOADED','WAITING','RUNNING') AND due<=now() ORDER BY due LIMIT 6 FOR UPDATE SKIP LOCKED""")
            )
            .mappings()
            .all()
        )
        pending = []
        for r in rows:
            if r["attempt"] >= 3:
                conn.execute(
                    text(
                        "UPDATE document_runs SET state='FAILED',error='INFRASTRUCTURE' WHERE id=:id"
                    ),
                    r,
                )
            else:
                conn.execute(
                    text(
                        """UPDATE document_runs SET state='WAITING',attempt=attempt+1,due=now()+interval '90 seconds' WHERE id=:id"""
                    ),
                    r,
                )
                pending.append(r)
    q = Queue(QUEUE, connection=redis, serializer=JSONSerializer)
    for r in pending:
        try:
            q.enqueue(
                process,
                str(r["id"]),
                r["attempt"] + 1,
                job_timeout=r["limits"]["seconds"] + 15,
                ttl=80,
                result_ttl=0,
                failure_ttl=0,
            )
        except Exception:
            with engine.begin() as conn:
                conn.execute(
                    text("""UPDATE document_runs SET due=now()+interval '5 seconds'
                    WHERE id=:id AND state='WAITING' AND attempt=:attempt+1"""),
                    r,
                )


async def pump(app):
    while True:
        try:
            await asyncio.to_thread(dispatch, app.state.engine, app.state.redis)
        except Exception:
            logging.getLogger("kontur").warning("document dispatch unavailable")
        await asyncio.sleep(1)


def fragments(blocks, limit):
    heading = None
    for i, b in enumerate(blocks):
        v = b["content"]
        body = v if isinstance(v, str) else encode(v)
        if b["kind"] == "heading":
            heading = body[: min(limit, 200)]
        for j in range(0, len(body), limit):
            part = body[j : j + limit]
            yield dict(
                block=i, heading=heading, body=part, sha=hashlib.sha256(part.encode()).hexdigest()
            )


def save(conn, row, result):
    rid = row["id"]
    conn.execute(
        text(
            """INSERT INTO normalized_documents VALUES(:id,'1',CAST(:meta AS jsonb),CAST(:warnings AS jsonb),:complete)"""
        ),
        dict(
            id=rid,
            meta=encode(result["metadata"]),
            warnings=encode(result["warnings"]),
            complete=result["complete"],
        ),
    )
    blocks = result["blocks"]
    if not blocks:
        return
    conn.execute(
        text(
            """INSERT INTO document_blocks VALUES(:id,:i,:kind,CAST(:loc AS jsonb),CAST(:body AS json))"""
        ),
        [
            dict(id=rid, i=i, kind=b["kind"], loc=encode(b["locator"]), body=encode(b["content"]))
            for i, b in enumerate(blocks)
        ],
    )
    chunks = [
        dict(id=rid, i=i, **f) for i, f in enumerate(fragments(blocks, row["limits"]["fragment"]))
    ]
    if chunks:
        conn.execute(
            text("""INSERT INTO document_fragments VALUES(:id,:i,:block,:heading,:body,:sha)"""),
            chunks,
        )


def processing_enabled(settings):
    if not settings.document_processing:
        return False
    if not settings.research_enabled:
        return True
    return (settings.environment == "test" and settings.research_document_processing
            and settings.document_scan_required and settings.document_scan_socket is not None)


def process(rid, n):
    s = load_settings()
    if not processing_enabled(s):
        return
    engine = create_engine(s.database_url.get_secret_value(), hide_parameters=True)
    params = dict(id=rid, n=n)
    try:
        with engine.begin() as conn:
            row = (
                conn.execute(
                    text("""UPDATE document_runs r SET state='RUNNING',due=now()+interval '90 seconds'
                FROM documents d WHERE r.id=:id AND r.attempt=:n AND r.state='WAITING' AND r.document_id=d.id
                RETURNING r.*,d.kind,d.size_bytes,d.sha256,d.scan"""),
                    params,
                )
                .mappings()
                .first()
            )
        if not row:
            return
        error = None
        try:
            if s.document_scan_required and row["scan"] != "CLEAN":
                state, error = "REJECTED", "SCAN_REQUIRED"
            else:
                data = DocumentStorage(s.storage_root).verified(row)
                if row["parser"] != PARSER:
                    raise RuntimeError("version mismatch")
                result = isolated(row["kind"], data, row["limits"])
                error = result.get("error")
                state = "REJECTED" if error else ("PROCESSED" if result["complete"] else "PARTIAL")
        except OSError:
            state, error = "FAILED", "STORAGE_UNAVAILABLE"
        except subprocess.TimeoutExpired:
            state, error = "FAILED", "TIME_LIMIT"
        except (subprocess.CalledProcessError, RuntimeError, ValueError):
            state, error = "FAILED", "PARSER_UNAVAILABLE"
        with engine.begin() as conn:
            if not conn.execute(
                text(
                    "SELECT 1 FROM document_runs WHERE id=:id AND attempt=:n AND state='RUNNING' FOR UPDATE"
                ),
                params,
            ).scalar():
                return
            if not error:
                save(conn, row, result)
            conn.execute(
                text("UPDATE document_runs SET state=:state,error=:error WHERE id=:id"),
                dict(id=rid, state=state, error=error),
            )
    finally:
        engine.dispose()


def fragment_id(run_id, position):
    return str(uuid5(run_id, str(position)))
