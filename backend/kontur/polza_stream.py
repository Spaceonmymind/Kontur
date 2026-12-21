"""Decode a single Polza Chat Completions event stream into a normal gateway reply."""

import hashlib
import json
import re
import time
from decimal import Decimal

import httpx


class IncompleteStream(ValueError):
    """The peer ended a valid HTTP body without the SSE terminal marker."""


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_ .,:+/-]{1,120}", value)


def _partial_usage(usage):
    # Unsettled diagnostics only. Never copy arbitrary provider metadata or use it for billing.
    safe = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = usage.get(key)
        if type(value) is int and 0 <= value < 2**63:
            safe[key] = value
    for group, keys in (("prompt_tokens_details", ("cached_tokens", "cache_write_tokens")),
                        ("completion_tokens_details", ("reasoning_tokens",))):
        counts = usage.get(group)
        if isinstance(counts, dict):
            safe[group] = {k: counts[k] for k in keys
                           if type(counts.get(k)) is int and 0 <= counts[k] < 2**63}
    for key in ("cost_rub", "cost"):
        value = str(usage.get(key))
        if re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,24})?(?:[eE][+-]?[0-9]{1,3})?", value):
            safe[key] = value
    return safe


def _events(response, diag, digest):
    # Limit decompressed bytes, including reasoning, comments and SSE framing.
    # Split bytes before decoding so network boundaries cannot corrupt UTF-8.
    pending = bytearray()
    fields = []
    field_bytes = 0
    for chunk in response.iter_bytes():
        diag["received_bytes"] += len(chunk)
        if diag["received_bytes"] > 16 * 1024 * 1024:
            raise ValueError("oversized stream")
        digest.update(chunk)
        pending.extend(chunk)
        while (end := pending.find(b"\n")) >= 0:
            line = bytes(pending[:end]).rstrip(b"\r")
            del pending[: end + 1]
            if not line and fields:
                yield b"\n".join(fields).decode("utf-8-sig")
                fields = []
                field_bytes = 0
            elif line.startswith(b"data:"):
                field_bytes += len(line)
                fields.append(line[5:].removeprefix(b" "))
            elif line.startswith(b"event:") and line[6:].strip() == b"error":
                raise ValueError("provider stream error")
            if field_bytes > 262144:
                raise ValueError("oversized event")
        if len(pending) > 262144:
            raise ValueError("oversized line")
    raise IncompleteStream("stream ended without DONE")


def read_completion(response, started):
    diag = dict(
        http_status=response.status_code,
        transport="sse",
        phase="body",
        headers_ms=round((time.monotonic() - started) * 1000),
        received_bytes=0,
        events=0,
        done=False,
    )
    for name in ("request", "trace"):
        value = response.headers.get(f"x-{name}-id")
        if identifier(value):
            diag[name + "_id"] = value
    digest = hashlib.sha256()
    raw = {}
    parts = []
    finish = None
    refusal = False
    size = 0
    try:
        for event in _events(response, diag, digest):
            if event.strip() == "[DONE]":
                diag["done"] = True
                break
            frame = json.loads(event, parse_float=Decimal)
            if not isinstance(frame, dict) or frame.get("error"):
                raise ValueError("invalid stream event")
            diag["events"] += 1
            for key in ("id", "model", "provider", "trace_id"):
                value = frame.get(key)
                if value is None:
                    continue
                if key in ("id", "model") and value != raw.get(key, value):
                    raise ValueError("mixed responses")
                raw[key] = value
                if key == "id" and identifier(value):
                    diag["provider_response_id"] = value
                if key == "trace_id" and identifier(value):
                    diag["trace_id"] = value
            if frame.get("usage") is not None:
                if not isinstance(frame["usage"], dict):
                    raise ValueError("invalid usage")
                raw.setdefault("usage", {}).update(frame["usage"])
            for choice in frame.get("choices", []):
                if choice.get("index", 0) != 0 or choice.get("error"):
                    raise ValueError("unexpected stream choice")
                delta = choice.get("delta") or {}
                refusal |= bool(delta.get("refusal"))
                content = delta.get("content")
                if content is not None:
                    if not isinstance(content, str) or (finish and content):
                        raise ValueError("invalid stream content")
                    size += len(content.encode())
                    if size > 262144:
                        raise ValueError("oversized response")
                    if content:
                        parts.append(content)
                reason = choice.get("finish_reason")
                if reason is not None:
                    if finish and finish != reason:
                        raise ValueError("conflicting end of stream")
                    finish = reason
        if not finish or not raw.get("model"):
            raise ValueError("missing final choice")
    except (httpx.RequestError, ValueError, TypeError, AttributeError) as exc:
        # Never pass an unfinished proposal to the parsers. Keep the provider ID for reconciliation.
        if identifier(finish):
            diag["finish_reason"] = finish
        if "usage" in raw:
            diag["partial_usage"] = _partial_usage(raw["usage"])
        exc.received = dict(diag, body_sha256=digest.hexdigest(), content_bytes=size)
        raise
    raw["choices"] = [
        dict(message=dict(content="".join(parts), refusal=refusal), finish_reason=finish)
    ]
    diag.update(body_sha256=digest.hexdigest(), content_bytes=size, phase="complete")
    return raw, diag
