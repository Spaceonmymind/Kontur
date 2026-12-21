"""Bounded public HTTP retrieval. DNS answers are pinned to the socket."""

from dataclasses import dataclass
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

AGENT = "KonturResearch"
MAX_BYTES = 524288


class FetchError(ValueError):
    pass


def normalize(url):
    try:
        if len(url) > 2048 or any(ord(c) < 33 or ord(c) > 126 for c in url) or "\\" in url:
            raise ValueError()
        p = urlsplit(url)
        host = p.hostname
        port = 443 if p.scheme == "https" else 80
        if (
            p.scheme not in ("http", "https")
            or not host
            or p.username is not None
            or p.port not in (None, port)
        ):
            raise ValueError()
        if not re.fullmatch(r"[a-z0-9.-]+", host) or host.endswith("."):
            raise ValueError()
        return urlunsplit((p.scheme, host, p.path or "/", p.query, ""))
    except ValueError:
        raise FetchError("INVALID_URL") from None


def public(address):
    ip = ipaddress.ip_address(address)
    return (
        ip.is_global
        and not ip.is_multicast
        and not ip.is_reserved
        and not (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))
    )


def resolve(host, port):
    addresses = {row[4][0] for row in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    if not addresses or not all(public(address) for address in addresses):
        raise FetchError("FORBIDDEN_ADDRESS")
    return sorted(addresses)[0]


def pinned(address, port):
    def connect(_host_port, timeout, source_address=None):
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            sock.connect((address, port))
            peer = sock.getpeername()[0]
            if peer != address or not public(peer):
                raise FetchError("FORBIDDEN_PEER")
            return sock
        except BaseException:
            sock.close()
            raise
    return connect


def resolve_public_https(host, port):
    if port != 443:
        raise FetchError("HTTPS_REQUIRED")
    conn = http.client.HTTPSConnection("dns.google", timeout=2)
    conn._create_connection = pinned("8.8.8.8", 443)
    try:
        conn.request("GET", "/resolve?" + urlencode({"name": host, "type": "A"}))
        response = conn.getresponse()
        if response.status != 200:
            raise FetchError("DNS_UNAVAILABLE")
        data = response.read(16385)
        if len(data) > 16384:
            raise FetchError("DNS_UNAVAILABLE")
        result = json.loads(data)
        if result.get("Status") != 0 or result.get("TC"):
            raise FetchError("DNS_UNAVAILABLE")
        addresses = {str(ipaddress.IPv4Address(item["data"])) for item in result.get("Answer", [])
                     if item["type"] == 1}
        if not addresses or not all(public(address) for address in addresses):
            raise FetchError("FORBIDDEN_ADDRESS")
        return sorted(addresses)[0]
    except (KeyError, AttributeError, TypeError, json.JSONDecodeError):
        raise FetchError("DNS_UNAVAILABLE") from None
    finally:
        conn.close()


@dataclass(frozen=True)
class Page:
    url: str
    mime: str
    body: bytes


class Fetcher:
    def __init__(self, *, public_dns=False):
        self.public_dns = public_dns
        self.deadline = time.monotonic() + 15
        self.requests = 0

    def request(self, url):
        self.requests += 1
        if self.requests > 10 or time.monotonic() >= self.deadline:
            raise FetchError("REQUEST_LIMIT")
        parts = urlsplit(url)
        secure = parts.scheme == "https"
        port = 443 if secure else 80
        try:
            address = (resolve_public_https if self.public_dns else resolve)(parts.hostname, port)
            limit = min(3, max(0.01, self.deadline - time.monotonic()))
            conn = (
                http.client.HTTPSConnection(parts.hostname, port, timeout=limit)
                if secure
                else http.client.HTTPConnection(parts.hostname, port, timeout=limit)
            )

            conn._create_connection = pinned(address, port)
            try:
                target = parts.path + ("?" + parts.query if parts.query else "")
                conn.request(
                    "GET",
                    target,
                    headers={
                        "User-Agent": AGENT,
                        "Accept-Encoding": "identity",
                        "Connection": "close",
                    },
                )
                res = conn.getresponse()
                headers = {k.lower(): v for k, v in res.getheaders()}
                if res.status != 200:
                    return res.status, headers, b""
                if headers.get("content-encoding", "identity").lower() != "identity":
                    raise FetchError("ENCODING_DENIED")
                if int(headers.get("content-length", "0")) > MAX_BYTES:
                    raise FetchError("BODY_LIMIT")
                body = bytearray()
                while True:
                    if time.monotonic() >= self.deadline:
                        raise FetchError("TIME_LIMIT")
                    chunk = res.read1(min(16384, MAX_BYTES + 1 - len(body)))
                    if not chunk:
                        break
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise FetchError("BODY_LIMIT")
                return res.status, headers, bytes(body)
            finally:
                conn.close()
        except FetchError:
            raise
        except (OSError, ValueError, ssl.SSLError, http.client.HTTPException):
            raise FetchError("NETWORK_ERROR") from None

    def fetch(self, url):
        current = normalize(url)
        origin = urlsplit(current)
        for _ in range(3):
            parts = urlsplit(current)
            if (parts.scheme, parts.netloc) != (origin.scheme, origin.netloc):
                raise FetchError("CROSS_ORIGIN_REDIRECT")
            status, _, data = self.request(f"{parts.scheme}://{parts.netloc}/robots.txt")
            if status == 200:
                rules = RobotFileParser()
                rules.parse(data.decode("utf-8-sig", errors="replace").splitlines())
                if (
                    not rules.can_fetch(AGENT, current)
                    or rules.crawl_delay(AGENT)
                    or rules.request_rate(AGENT)
                ):
                    raise FetchError("ROBOTS_DENIED")
            elif status not in (404, 410):
                raise FetchError("ROBOTS_UNAVAILABLE")
            status, headers, data = self.request(current)
            if status in (301, 302, 303, 307, 308) and headers.get("location"):
                current = normalize(urljoin(current, headers["location"]))
                continue
            if status != 200:
                raise FetchError("SOURCE_UNAVAILABLE")
            mime = headers.get("content-type", "").split(";")[0].strip().lower()
            if mime not in ("text/html", "text/plain", "application/pdf"):
                raise FetchError("UNSUPPORTED_MEDIA")
            return Page(current, mime, data)
        raise FetchError("REDIRECT_LIMIT")
