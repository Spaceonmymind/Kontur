"""Small synthetic fixtures. Integration runs only on dedicated test resources."""

import hashlib
from io import BytesIO
import os
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import uuid
from zipfile import ZipFile, ZIP_DEFLATED

import httpx
import pytest
from redis import Redis
from sqlalchemy import text
import uvicorn

from kontur.auth import hash_password
from kontur.config import load_settings, DocumentLimits
from kontur.document_jobs import isolated, dispatch, process
from kontur.documents import MIME
from kontur.main import create_app

pytestmark = pytest.mark.integration


def uid():
    return str(uuid.uuid4())


def pdf(blank=False, pages=1):
    body = (
        b""
        if blank
        else b"BT /F1 12 Tf 25 130 Td (Test) Tj ET 20 20 80 80 re S 60 20 m 60 100 l S 20 60 m 100 60 l S BT /F1 10 Tf 25 75 Td (A) Tj ET"
    )
    parts = [
        b"<</Type /Catalog /Pages 2 0 R>>",
        b"<</Type /Pages /Kids [3 0 R] /Count 1>>",
        b"<</Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R /Resources <</Font <</F1 5 0 R>>>>>>",
        b"<</Length %d>>\nstream\n" % len(body) + body + b"\nendstream",
        b"<</Type /Font /Subtype /Type1 /BaseFont /Helvetica>>",
    ]
    if pages == 2:
        parts[1] = b"<</Type /Pages /Kids [3 0 R 6 0 R] /Count 2>>"
        parts.append(parts[2])
    raw = b"%PDF-1.4\n"
    offsets = []
    for i, part in enumerate(parts, 1):
        offsets.append(len(raw))
        raw += b"%d 0 obj\n" % i + part + b"\nendobj\n"
    end = len(raw)
    return (
        raw
        + b"xref\n0 %d\n0000000000 65535 f \n" % (len(parts) + 1)
        + b"".join(b"%010d 00000 n \n" % n for n in offsets)
        + b"trailer\n<</Size %d /Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(parts) + 1, end)
    )


def samples():
    from docx import Document
    from pptx import Presentation
    import xlsxwriter

    d = Document()
    d.add_heading("Пример", 1)
    d.add_paragraph("Строка", style="List Bullet")
    d.add_table(1, 1).cell(0, 0).text = "Тест"
    doc = BytesIO()
    d.save(doc)
    p = Presentation()
    slide = p.slides.add_slide(p.slide_layouts[0])
    slide.shapes.title.text = "Пример"
    slide.shapes.add_table(1, 1, 1, 1, 1000, 1000).table.cell(0, 0).text = "Тест"
    slide.notes_slide.notes_text_frame.text = "Явные заметки"
    ppt = BytesIO()
    p.save(ppt)
    excel = BytesIO()
    with xlsxwriter.Workbook(excel, {"in_memory": True}) as book:
        ws = book.add_worksheet("Данные")
        ws.add_table("A1:B2", {"columns": [{"header": "Код"}, {"header": "Число"}]})
        ws.write("A2", "001")
        ws.write_formula("B2", "=1+1", None, 2)
    return dict(
        pdf=pdf(),
        docx=doc.getvalue(),
        pptx=ppt.getvalue(),
        xlsx=excel.getvalue(),
        csv="Город;Код\nУфа;001".encode("cp1251"),
        txt="Пример\nТекст".encode(),
        md="# Пример\n\nТекст".encode(),
    )


def post(c, path, files=None, key=None):
    return c.post(
        path,
        files=files,
        headers={"x-csrf-token": c.cookies["kontur_csrf"], "Idempotency-Key": key or uid()},
    )


def files(kind, data):
    return [("files", ("тест." + kind, data, MIME[kind]))]


def wait(c, path):
    for _ in range(160):
        row = c.get(path + "/status").json()
        if row["state"] not in ("UPLOADED", "WAITING", "RUNNING"):
            return row
        time.sleep(0.15)
    pytest.fail("worker timeout")


@pytest.fixture(scope="module")
def lab():
    if not os.getenv("F07_TEST"):
        pytest.skip("requires isolated F07_TEST dependencies")
    s = load_settings()
    assert (
        s.environment == "test"
        and s.database_url.get_secret_value().endswith("/kontur_test_f07")
        and s.redis_url.get_secret_value().endswith("/13")
    )
    app = create_app(s)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, access_log=False)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    clients = []
    worker = None
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        engine = app.state.engine
        paths = []
        for role in ("USER", "ADMIN"):
            c = httpx.Client(
                base_url=f"http://127.0.0.1:{port}/api/v1/",
                headers={"origin": "http://127.0.0.1:13000"},
            )
            clients.append(c)
            cred = dict(email=uid() + "@example.test", password=uid())
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO users(id,email,password_hash,role) VALUES(:id,:email,:hash,:role)"
                    ),
                    dict(
                        id=uid(),
                        email=cred["email"],
                        hash=hash_password(cred["password"]),
                        role=role,
                    ),
                )
            assert c.post("auth/login", json=cred).status_code == 200
            pid = c.post(
                "projects",
                json={"name": "docs"},
                headers={"x-csrf-token": c.cookies["kontur_csrf"]},
            ).json()["id"]
            paths.append(f"projects/{pid}/documents")
        a, b = clients
        path, foreign = paths
        worker = subprocess.Popen([sys.executable, "-m", "kontur.worker"])
        raw = samples()
        ids = {}
        for kind, data in raw.items():
            key = uid()
            r = post(a, path, files(kind, data), key)
            assert r.status_code == 202, r.text
            ids[kind] = r.json()[0]["id"]
            assert post(a, path, files(kind, data), key).json()[0]["id"] == ids[kind]
        yield SimpleNamespace(**locals())
    finally:
        if worker:
            worker.terminate()
            worker.wait(timeout=30)
        for c in clients:
            c.close()
        server.should_exit = True
        thread.join(timeout=10)


@pytest.mark.parametrize("kind", list(MIME))
def test_roundtrip(lab, kind):
    x = lab
    p = x.path + "/" + x.ids[kind]
    r = wait(x.a, p)
    assert r["state"] in ("PROCESSED", "PARTIAL"), r
    meta = x.a.get(p).json()
    assert (
        meta["scan"] == "NOT_SCANNED" and meta["sha256"] == hashlib.sha256(x.raw[kind]).hexdigest()
    )
    original = x.a.get(p + "/original")
    assert (
        original.content == x.raw[kind] and "attachment" in original.headers["content-disposition"]
    )
    content = x.a.get(p + "/content").json()
    blocks = content["blocks"]
    assert all(t["locator"] for t in blocks) and blocks
    if kind in ("docx", "pptx", "pdf", "xlsx", "csv"):
        assert x.a.get(p + "/tables").json()["blocks"]
    if kind == "xlsx":
        assert blocks[-1]["content"] == {"formula": "=1+1", "cached": 2, "recalculated": False}
        assert blocks[-1]["locator"] == {"sheet": "Данные", "address": "B2"}
    elif kind == "csv":
        assert blocks[-1]["content"] == ["Уфа", "001"]
    elif kind == "pptx":
        assert blocks[-1]["content"] == "Явные заметки"
    elif kind != "pdf":
        assert "Пример" in blocks[0]["content"]
    chunks = x.a.get(p + "/fragments?limit=1").json()
    assert chunks["untrusted"] and chunks["items"][0]["locator"] == blocks[0]["locator"]
    assert chunks == x.a.get(p + "/fragments?limit=1").json()


def test_access(lab):
    x = lab
    p = x.path + "/" + x.ids["txt"]
    for suffix in ("", "/content", "/tables", "/status", "/fragments", "/original", "/history"):
        assert x.b.get(p + suffix).status_code == 404
        assert x.b.get(x.foreign + "/" + x.ids["txt"] + suffix).status_code == 404
    for suffix in ("/archive", "/reprocess"):
        assert post(x.b, p + suffix).status_code == 404
    assert post(x.b, x.path, files("txt", b"foreign")).status_code == 404
    assert x.a.get(p + "/fragments?budget=1").status_code == 413


def test_invalid(lab, caplog):
    x = lab
    for name, data, mime, code in [
        ("../x.txt", b"x", "text/plain", 422),
        ("x.exe", b"MZ", "text/plain", 415),
        ("x.txt", b"x", "application/pdf", 415),
        ("x.pdf", b"bad", "application/pdf", 415),
        ("x.txt", b"", "text/plain", 422),
        ("x.txt", b"a" * 950000, "text/plain", 413),
        ("x.txt", b"a" * 1100000, "text/plain", 413),
    ]:
        r = post(x.a, x.path, [("files", (name, data, mime))])
        assert r.status_code == code and "application/problem+json" in r.headers["content-type"]
    bad = post(x.a, x.path, files("pdf", b"%PDF-private-body-marker")).json()[0]
    p = x.path + "/" + bad["id"]
    row = wait(x.a, p)
    assert row["state"] == "REJECTED" and "private-body-marker" not in str(row) + caplog.text
    assert x.a.get(p + "/original").status_code == 409


def test_batch_and_history(lab):
    x = lab
    batch = files("pdf", pdf(True)) + files("txt", b" " * 3)
    response = post(x.a, x.path, batch)
    assert len(response.json()) == 2
    p = x.path + "/" + response.json()[0]["id"]
    assert wait(x.a, p)["state"] == "PARTIAL"
    assert "OCR_REQUIRED" in x.a.get(p + "/content").json()["warnings"]
    empty = x.path + "/" + response.json()[1]["id"]
    assert wait(x.a, empty)["state"] == "PARTIAL"
    assert "NO_CONTENT" in x.a.get(empty + "/content").json()["warnings"]
    p = x.path + "/" + x.ids["md"]
    first = x.a.get(p + "/content").json()
    key = uid()
    assert post(x.a, p + "/reprocess", key=key).json()["version"] == 2
    assert post(x.a, p + "/reprocess", key=key).json()["version"] == 2
    assert wait(x.a, p)["state"] == "PROCESSED"
    assert x.a.get(p + "/content?version=1").json() == first
    assert x.a.get(p + "/content").json()["blocks"] == first["blocks"]
    assert len(x.a.get(p + "/history").json()) == 2
    assert post(x.a, p + "/archive").status_code == 200
    assert post(x.a, p + "/reprocess").status_code == 409
    assert x.a.get(p + "/original").content == x.raw["md"]


@pytest.mark.parametrize(
    "name,body,code",
    [
        ("../x", b"x", "UNSAFE_PATH"),
        ("word/vbaProject.bin", b"fake", "ACTIVE_CONTENT"),
        ("x.xml", b"<!DOCTYPE x><x/>", "INVALID_CONTENT"),
        (
            "x.rels",
            b'<Relationship TargetMode="External" Target="https://example.invalid"/>',
            "EXTERNAL_LINK",
        ),
        ("bomb", b"0" * 50000, "ARCHIVE_LIMIT"),
    ],
)
def test_archive(name, body, code):
    if not os.getenv("F07_TEST"):
        pytest.skip()
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as z:
        z.writestr(name, body)
    assert isolated("docx", stream.getvalue(), DocumentLimits().model_dump())["error"] == code


def test_limits(lab):
    assert (
        isolated("txt", b"x" * 2000, DocumentLimits(output=1024).model_dump())["error"]
        == "OUTPUT_LIMIT"
    )
    assert (
        isolated("xlsx", lab.raw["xlsx"], DocumentLimits(cells=1).model_dump())["error"]
        == "CELL_LIMIT"
    )
    assert (
        isolated("txt", b"a" * 1100, DocumentLimits(bytes=1024).model_dump())["error"]
        == "SIZE_LIMIT"
    )


def test_storage_failure(lab):
    from kontur.document_storage import DocumentStorage, reconcile

    x = lab
    store = DocumentStorage(x.s.storage_root)
    did = x.ids["txt"]
    original = store.path(did)
    temporary = original.with_suffix(".hold")
    original.rename(temporary)
    try:
        assert x.a.get(x.path + "/" + did + "/original").status_code == 503
        state = reconcile(x.engine, store)
        assert did in state["unavailable"] and state["unregistered_count"] >= 1
        submitted = post(x.a, x.path + "/" + did + "/reprocess")
        assert submitted.status_code == 202
        assert x.a.get(x.path + "/" + did + "/status").json()["id"] == submitted.json()["id"]
        assert wait(x.a, x.path + "/" + did)["error"] == "STORAGE_UNAVAILABLE"
    finally:
        temporary.rename(original)
    assert post(x.a, x.path + "/" + did + "/reprocess").status_code == 202
    assert wait(x.a, x.path + "/" + did)["state"] == "PROCESSED"


def test_sandbox(lab):
    code = """import socket,os
from kontur.document_child import restrict
restrict()
assert os.getuid()!=0
for action in (socket.socket,lambda:open('/etc/passwd'),lambda:open('/tmp/forbidden','w')):
    try:action()
    except PermissionError:continue
    raise AssertionError('missing boundary')
"""
    subprocess.run([sys.executable, "-c", code], check=True, timeout=5)


def test_chunk_boundary(lab):
    x = lab
    content = "я" * 3801
    r = post(x.a, x.path, files("txt", content.encode()))
    p = x.path + "/" + r.json()[0]["id"]
    assert wait(x.a, p)["state"] == "PROCESSED"
    first = x.a.get(p + "/fragments?budget=1600").json()
    assert first["next_cursor"] == 1
    rest = x.a.get(p + "/fragments?cursor=1").json()
    chunks = first["items"] + rest["items"]
    assert "".join(c["body"] for c in chunks) == content
    assert len({c["id"] for c in chunks}) == 3
    assert all(c["sha256"] == hashlib.sha256(c["body"].encode()).hexdigest() for c in chunks)


def test_container_limits(lab):
    assert (
        isolated("pdf", pdf(pages=2), DocumentLimits(pages=1).model_dump())["error"] == "PAGE_LIMIT"
    )
    from pptx import Presentation
    from openpyxl import Workbook

    ppt = BytesIO()
    slides = Presentation()
    for _ in range(2):
        slides.slides.add_slide(slides.slide_layouts[0])
    slides.save(ppt)
    excel = BytesIO()
    wb = Workbook()
    wb.create_sheet()
    wb.save(excel)
    for kind, data, limit, code in [
        ("xlsx", excel.getvalue(), {"sheets": 1}, "SHEET_LIMIT"),
        ("pptx", ppt.getvalue(), {"slides": 1}, "SLIDE_LIMIT"),
        ("docx", lab.raw["docx"], {"entries": 1}, "ARCHIVE_LIMIT"),
        ("docx", lab.raw["docx"], {"unpacked": 1024}, "ARCHIVE_LIMIT"),
        ("pptx", lab.raw["docx"], {}, "TYPE_MISMATCH"),
    ]:
        assert isolated(kind, data, DocumentLimits(**limit).model_dump())["error"] == code


def test_ai_context_owner_and_version(lab):
    x = lab
    # Create an independent document and retain the first extraction across reprocessing.
    response = post(x.a, x.path, files("txt", "контрольный контекст".encode()))
    path = x.path + "/" + response.json()[0]["id"]
    assert wait(x.a, path)["state"] == "PROCESSED"
    fragment = x.a.get(path + "/fragments").json()["items"][0]
    selection = dict(
        document_id=response.json()[0]["id"], version=1, cursor=0, fragment_id=fragment["id"]
    )
    endpoint = x.path.removesuffix("/documents") + "/ai/context"
    assert post(x.a, path + "/reprocess").status_code == 202
    assert wait(x.a, path)["version"] == 2
    assert post(x.a, endpoint).status_code == 422

    def submit(client, url, items, **extra):
        return client.post(
            url,
            json=dict(fragments=items, **extra),
            headers={"X-CSRF-Token": client.cookies["kontur_csrf"]},
        )

    ok = submit(x.a, endpoint, [selection])
    assert ok.status_code == 200 and ok.json()["fragments"][0]["id"] == fragment["id"]
    assert submit(x.b, endpoint, [selection]).status_code == 404
    assert (
        submit(x.b, x.foreign.removesuffix("/documents") + "/ai/context", [selection]).status_code
        == 404
    )
    assert submit(x.a, endpoint, [selection, dict(selection, fragment_id=uid())]).status_code == 404
    assert submit(x.a, endpoint, [dict(selection, version=2)]).status_code == 404
    assert submit(x.a, endpoint, [selection], role="A-01").status_code == 422
    marker = "isolated-source-marker"
    email, password = uid() + "@example.test", uid()
    with x.engine.begin() as conn:
        conn.execute(
            text("INSERT INTO users(id,email,password_hash,role) VALUES(:id,:email,:hash,'USER')"),
            dict(id=uid(), email=email, hash=hash_password(password)),
        )
    with httpx.Client(base_url=x.a.base_url, headers={"origin": "http://127.0.0.1:13000"}) as third:
        assert (
            third.post("auth/login", json=dict(email=email, password=password)).status_code == 200
        )
        assert submit(third, endpoint, [selection]).status_code == 404
        created = third.post(
            "projects",
            json={"name": "separate context"},
            headers={"x-csrf-token": third.cookies["kontur_csrf"]},
        )
        other = f"projects/{created.json()['id']}/documents"
        doc = post(third, other, files("txt", marker.encode())).json()[0]["id"]
        assert wait(third, other + "/" + doc)["state"] == "PROCESSED"
        foreign = third.get(other + "/" + doc + "/fragments").json()["items"][0]
        denied = submit(
            x.a,
            endpoint,
            [selection, dict(document_id=doc, version=1, cursor=0, fragment_id=foreign["id"])],
        )
        assert (
            denied.status_code == 404
            and marker not in denied.text
            and fragment["body"] not in denied.text
        )
        assert (
            submit(
                x.b,
                other.removesuffix("/documents") + "/ai/context",
                [dict(document_id=doc, version=1, cursor=0, fragment_id=foreign["id"])],
            ).status_code
            == 404
        )


def test_restart(lab):
    x = lab
    x.worker.terminate()
    x.worker.wait(timeout=20)
    p = x.path + "/" + x.ids["pdf"]
    row = post(x.a, p + "/reprocess").json()
    with x.engine.begin() as conn:
        conn.execute(
            text("UPDATE document_runs SET state='RUNNING',attempt=1,due=now() WHERE id=:id"), row
        )
    worker = subprocess.Popen([sys.executable, "-m", "kontur.worker"])
    try:
        latest = wait(x.a, p)
        assert latest["attempt"] == 2 and latest["state"] == "PROCESSED"
        process(row["id"], 1)
        assert x.a.get(p + "/status").json() == latest
    finally:
        worker.terminate()
        worker.wait(timeout=25)


def test_dispatch_failure(lab):
    x = lab
    # Keep the new row invisible to the live pump until the dispatch transaction ends.
    from kontur.documents import new_run, capacity
    from fastapi import HTTPException

    bad = Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.1)
    with x.engine.begin() as conn:
        run = new_run(conn, x.ids["csv"], uid(), 2, x.s.document_limits)
        conn.execute(
            text("UPDATE document_runs SET due=now()+interval '1 hour' WHERE id=:id"),
            dict(id=run.id),
        )
    for _ in range(4):
        with x.engine.begin() as conn:
            conn.execute(text("UPDATE document_runs SET due=now() WHERE id=:id"), dict(id=run.id))
        dispatch(x.engine, bad)
    assert wait(x.a, x.path + "/" + x.ids["csv"])["error"] == "INFRASTRUCTURE"
    with x.engine.begin() as conn, pytest.raises(HTTPException) as exc:
        capacity(conn, x.paths[0].split("/")[1], 21, 20)
    assert exc.value.status_code == 429


def test_required_scanner_blocks_unscanned_documents(lab):
    x = lab
    previous = x.app.state.settings
    x.app.state.settings = previous.model_copy(update={"document_scan_required": True})
    try:
        path = x.path + "/" + x.ids["txt"]
        assert x.a.get(path).json()["scan"] == "NOT_SCANNED"
        for suffix in ("/content", "/fragments", "/original"):
            assert x.a.get(path + suffix).status_code == 409
        assert post(x.a, path + "/reprocess").status_code == 409
        assert post(x.a, x.path, files("txt", b"no scanner configured")).status_code == 503
    finally:
        x.app.state.settings = previous
