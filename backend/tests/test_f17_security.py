"""Defensive checks of the local scanner and browser session policy."""

import socket
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response

from kontur.auth import COOKIE, CSRF_COOKIE, issue_cookies
from kontur.document_storage import ClamScanner, NoScanner, RejectedDocument, scanner
from kontur.documents import require_clean


def test_secure_session_cookie_attributes():
    response = Response()
    issue_cookies(response, "synthetic-token", "synthetic-csrf",
                  SimpleNamespace(cookie_secure=True, session_seconds=600))
    cookies = {header.split("=", 1)[0]: header for header in response.headers.getlist("set-cookie")}
    assert {"HttpOnly", "Secure", "SameSite=strict"} <= set(cookies[COOKIE].split("; ")[1:])
    assert {"Secure", "SameSite=strict"} <= set(cookies[CSRF_COOKIE].split("; ")[1:])
    assert "HttpOnly" not in cookies[CSRF_COOKIE]


@pytest.mark.parametrize(("reply", "failure"), [
    (b"stream: OK\0", None),
    (b"stream: Synthetic signature FOUND\0", RejectedDocument),
    (b"stream: operation ERROR\0", OSError),
    (b"stream: OK", OSError),
])
def test_local_scanner_decisions(reply, failure):
    # macOS pytest paths can exceed sun_path even with a two-letter basename.
    with TemporaryDirectory(prefix="av-") as directory:
        check_scanner(Path(directory).absolute() / "av", reply, failure)


def check_scanner(path, reply, failure):
    data = b"benign synthetic document"
    expected = b"zINSTREAM\0" + struct.pack("!I", len(data)) + data + b"\0" * 4
    with socket.socket(socket.AF_UNIX) as server:
        server.settimeout(3)
        server.bind(str(path))
        server.listen(1)

        def answer():
            conn, _ = server.accept()
            with conn:
                conn.settimeout(3)
                with conn.makefile("rb") as stream:
                    assert stream.read(len(expected)) == expected
                conn.sendall(reply)

        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(answer)
            if failure:
                with pytest.raises(failure):
                    ClamScanner(path, 2).scan(data)
            else:
                assert ClamScanner(path, 2).scan(data) == "CLEAN"
            result.result()


def test_required_scanner_fails_closed():
    settings = SimpleNamespace(document_scan_socket=None, document_scan_required=True)
    with pytest.raises(OSError):
        scanner(settings)
    with pytest.raises(HTTPException) as unavailable:
        require_clean({"scan": "NOT_SCANNED"}, True)
    assert unavailable.value.status_code == 409
    assert NoScanner().scan(b"benign fixture") == "NOT_SCANNED"
