import hashlib
import os
import socket
import struct
import time
from typing import Protocol
from uuid import UUID

from .storage import Storage


class Scanner(Protocol):
    def scan(self, data: bytes) -> str: ...


class NoScanner:
    def scan(self, data: bytes) -> str:
        return "NOT_SCANNED"


class RejectedDocument(ValueError):
    """The scanner returned a positive match."""


class ClamScanner:
    """Bounded INSTREAM over a dedicated local Unix socket."""

    def __init__(self, path, timeout):
        self.path = path
        self.timeout = timeout

    def scan(self, data):
        if not self.path.is_absolute():
            raise OSError("scanner socket must be absolute")
        deadline = time.monotonic() + self.timeout
        with socket.socket(socket.AF_UNIX) as transport:
            transport.settimeout(self.timeout)
            transport.connect(str(self.path))
            transport.sendall(b"zINSTREAM\0" + struct.pack("!I", len(data)) + data + b"\0" * 4)
            reply = bytearray()
            while b"\0" not in reply and len(reply) < 1024:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("scanner deadline")
                transport.settimeout(remaining)
                chunk = transport.recv(1024 - len(reply))
                if not chunk:
                    break
                reply.extend(chunk)
        if reply == b"stream: OK\0":
            return "CLEAN"
        if reply.startswith(b"stream: ") and reply.endswith(b" FOUND\0"):
            raise RejectedDocument()
        raise OSError("scanner unavailable")


def scanner(settings):
    if settings.document_scan_socket:
        return ClamScanner(settings.document_scan_socket,
                           settings.document_scan_timeout_seconds or settings.dependency_timeout_seconds)
    if settings.document_scan_required:
        raise OSError("scanner required")
    return NoScanner()


class DocumentStorage(Storage):
    def path(self, did):
        target = self.root / "documents" / UUID(str(did)).hex
        if target.parent.is_symlink() or target.is_symlink():
            raise OSError("invalid storage link")
        return target

    def store(self, did, stream, limit):
        path = self.path(did)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        size = 0
        sha = hashlib.sha256()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400)
        try:
            with os.fdopen(fd, "wb") as out:
                while chunk := stream.read(65536):
                    size += len(chunk)
                    if size > limit:
                        raise OverflowError()
                    sha.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            if not size:
                raise ValueError()
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return size, sha.hexdigest()

    def verified(self, row):
        path = self.path(row["document_id"])
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
            data = f.read(row["size_bytes"] + 1)
        if len(data) != row["size_bytes"] or hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise OSError("integrity")
        return data

    def orphans(self, known):
        return [
            p.name
            for p in (self.root / "documents").glob("*")
            if p.name not in known and p.is_file()
        ]


def reconcile(engine, storage):
    """Report only. Never remove originals during an uncertain commit or active upload."""
    from sqlalchemy import text

    invalid = []
    known = set()
    with engine.connect() as conn:
        for row in (
            conn.execution_options(stream_results=True)
            .execute(text("SELECT id AS document_id,size_bytes,sha256 FROM documents"))
            .mappings()
        ):
            known.add(row["document_id"].hex)
            try:
                storage.verified(row)
            except OSError:
                invalid.append(str(row["document_id"]))
    return {"unavailable": invalid, "unregistered_count": len(storage.orphans(known))}


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from .config import load_settings

    settings = load_settings()
    print(
        reconcile(
            create_engine(settings.database_url.get_secret_value(), hide_parameters=True),
            DocumentStorage(settings.storage_root),
        )
    )
