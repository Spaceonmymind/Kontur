"""One reservation per generation. Only a proven pre-send failure can retry setup."""

from dataclasses import dataclass, replace
from decimal import Decimal
import hashlib
import json
import logging
import re
import ssl
import time
from typing import Protocol

import httpx
from . import polza_stream
from .pilot_policy import SOL, EXPERT_CHARS, message_limit
from jsonschema import Draft202012Validator, ValidationError
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text

URL = "https://polza.ai/api/v1"
SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "integer"}},
    "required": ["value"],
    "additionalProperties": False,
}


class Call(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    key: str = Field(min_length=1, max_length=100)
    model: str
    system: str = Field(max_length=1000)
    message: str = Field(max_length=EXPERT_CHARS)
    response_schema: dict | None = None
    max_tokens: int = Field(32, ge=1, le=12288)
    project: str = "synthetic"
    user: str = "operator"
    workflow: str = "f08"
    role: str | None = None
    temperature: float | None = Field(None, ge=0, le=2)
    configuration: dict[str, str | int] = Field(default_factory=dict)
    prompt_version: str = "synthetic/1"

    @model_validator(mode="after")
    def check_message_budget(self):
        if len(self.message) > message_limit(self.role):
            raise ValueError("Role context exceeded")
        return self


@dataclass(frozen=True)
class Route:
    model: str
    provider: str
    context: int
    prompt: Decimal
    completion: Decimal
    cached: Decimal | None
    structured: bool
    tariff: str
    candidates: tuple[str, ...] = ()
    excluded: tuple[str, ...] = ()

    def reserve(self, call):
        if self.model != call.model or (call.response_schema is not None and not self.structured):
            raise ValueError("unsupported route")
        amount = (
            self.context * max(self.prompt, self.cached or self.prompt)
            + call.max_tokens * self.completion
        ) / 1000000
        if not amount.is_finite() or not 0 < amount <= 5:
            raise ValueError("unknown or excessive cost")
        return amount


class Provider(Protocol):
    def complete(self, call: Call, route: Route) -> dict: ...


class _SetupTrace:
    """httpcore 1.0.x shares extensions between CONNECT and the origin request."""

    def __init__(self):
        self.phase = None
        self.failed = None
        self.origin_started = False
        self.proxy_status = None

    def __call__(self, event, info):
        if self.origin_started:
            return
        if event.endswith(".send_request_headers.started"):
            request = info.get("request")
            if getattr(request, "method", None) != b"CONNECT":
                # Latch before the first possible origin write, even on a reused socket.
                self.origin_started = True
                self.failed = None
                return
            self.phase = "proxy_connect"
            # Bound the proxy handshake independently of the long SSE idle timeout.
            limits = request.extensions["timeout"]
            request.extensions = {**request.extensions, "timeout": {**limits, "read": limits["connect"]}}
        elif event == "connection.connect_tcp.failed":
            self.failed = "tcp"
        elif event in ("proxy.start_tls.failed", "connection.start_tls.failed"):
            self.failed = "tls"
        elif self.phase == "proxy_connect" and event == "http11.receive_response_headers.failed":
            self.failed = self.phase
        elif self.phase == "proxy_connect" and event == "http11.receive_response_headers.complete":
            self.phase = None
            self.proxy_status = info["return_value"][1]
            if not 200 <= self.proxy_status < 300:
                self.failed = "proxy_rejected"

    def evidence(self, exc):
        if self.origin_started:
            return None
        if isinstance(exc, httpx.PoolTimeout):
            return "pool"
        return self.failed

    def transient(self, exc):
        if self.failed == "proxy_rejected":
            return self.proxy_status in (502, 503, 504)
        if self.failed == "tls" and isinstance(exc, httpx.ConnectError):
            # HTTPX -> httpcore -> TLS. Never retry a trust failure.
            cause = getattr(exc.__cause__, "__cause__", None)
            return isinstance(cause, (ssl.SSLEOFError, ConnectionResetError))
        return True


class Polza:
    def __init__(self, key, transport=None, *, proxy=None):
        self.retry_before = None
        self.client = httpx.Client(
            base_url=URL,
            headers={"Authorization": "Bearer " + key},
            timeout=15,
            trust_env=False,
            transport=transport,
            proxy=proxy,
        )

    def catalog(self):
        response = self.client.get(
            "models", params={"include_providers": "true", "include_capabilities": "true"}
        )
        response.raise_for_status()
        return response.json()["data"]

    def complete(self, call, route):
        payload = dict(
            model=call.model,
            max_tokens=call.max_tokens,
            stream=False,
            messages=[
                dict(role="system", content=call.system),
                dict(role="user", content=call.message),
            ],
            provider=dict(
                allow_fallbacks=False,
                max_price=dict(
                    prompt=float(route.prompt), completion=float(route.completion), request=0
                ),
            ),
        )
        if route.provider == "auto":
            if not route.candidates:
                raise ValueError("Automatic route requires a verified catalog")
            if route.excluded:
                payload["provider"]["ignore"] = list(route.excluded)
        else:
            payload["provider"]["only"] = [route.provider]
        if route.provider in {"direct_auto", "pilot"}:
            payload.pop("provider")
        elif call.temperature is not None:
            payload["temperature"] = call.temperature
        if call.response_schema is not None:
            payload["response_format"] = dict(
                type="json_schema",
                json_schema=dict(name="launch_month_check" if route.provider == "direct_auto" else "result",
                                 strict=True, schema=call.response_schema),
            )
        if route.provider == "pilot" and call.model == SOL:
            payload.update(stream=True, stream_options={"include_usage": True})
        started = time.monotonic()
        attempts = []
        for attempt in (1, 2):
            trace = _SetupTrace()
            try:
                raw = self._receive(payload, route, started, trace)
            except Exception as exc:
                if isinstance(exc, httpx.RequestError) and not hasattr(exc, "received"):
                    exc.received = dict(phase="before_headers", streaming=payload["stream"])
                    if isinstance(exc, httpx.RemoteProtocolError):
                        exc.received["peer_eof"] = "disconnected without sending a response" in str(exc)
                    proof = trace.evidence(exc)
                    if proof:
                        failure = dict(phase=proof, error=type(exc).__name__)
                        if proof == "proxy_rejected":
                            failure["proxy_status"] = trace.proxy_status
                        attempts.append(failure)
                        if (attempt == 1 and route.provider == "pilot"
                                and self.retry_before is not None and time.monotonic() < self.retry_before
                                and trace.transient(exc)):
                            continue
                        exc.received.update(not_sent=True, phase=proof)
                if attempts:
                    exc.setup_failures = attempts
                raise
            if attempts and isinstance(raw, dict):
                raw["_polza_diagnostics"]["setup_failures"] = attempts
            return raw

    def _receive(self, payload, route, started, trace):
        with self.client.stream("POST", "chat/completions", json=payload, extensions={"trace": trace}) as response:
            http_status = response.status_code
            trace_header = response.headers.get("X-Trace-Id")
            request_header = response.headers.get("X-Request-Id")
            if response.is_error:
                diagnostic = {}
                try:
                    raw = next(response.iter_bytes(chunk_size=4096), b"")
                    parsed = json.loads(raw)
                    error = parsed.get("error") or {}
                    for key, value in {
                        "error_code": error.get("code"),
                        "trace_id": parsed.get("trace_id") or error.get("trace_id") or trace_header,
                        "request_id": request_header,
                        "retry_after": response.headers.get("Retry-After"),
                    }.items():
                        if isinstance(value, str) and re.fullmatch(
                            r"[a-zA-Z0-9_ .,:+-]{1,100}", value
                        ):
                            diagnostic[key] = value
                    metadata = error.get("metadata")
                    if isinstance(metadata, dict):
                        diagnostic["metadata_present"] = True
                except (httpx.RequestError, ValueError, TypeError, AttributeError):
                    pass
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    exc.diagnostic = diagnostic
                    raise
            response.raise_for_status()
            mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if payload["stream"] and mime == "text/event-stream":
                raw, diagnostics = polza_stream.read_completion(response, started)
                return self._diagnostics(raw, diagnostics, request_header, trace_header)
            # Some routes return an ordinary JSON response to this same request.
            body = bytearray()
            try:
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > (262144 if route.provider == "pilot" else 65536):
                        raise ValueError("oversized response")
            except (httpx.RequestError, ValueError) as exc:
                exc.received = dict(http_status=http_status, received_bytes=len(body))
                raise
        # Decode exactly once after the complete body, even across UTF-8 boundaries.
        try:
            raw = json.loads(body.decode("utf-8-sig", errors="strict"), parse_float=Decimal)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            exc.received = dict(http_status=http_status, received_bytes=len(body),
                                body_sha256=hashlib.sha256(body).hexdigest())
            raise
        diagnostics = dict(http_status=http_status, body_sha256=hashlib.sha256(body).hexdigest(),
                           received_bytes=len(body), transport="json")
        return self._diagnostics(raw, diagnostics, request_header, trace_header)

    @staticmethod
    def _diagnostics(raw, diagnostics, request_header, trace_header):
        if isinstance(raw, dict):
            for field, value in {
                "provider_response_id": raw.get("id"), "request_id": request_header,
                "trace_id": raw.get("trace_id") or trace_header, "provider_name": raw.get("provider"),
            }.items():
                if polza_stream.identifier(value):
                    diagnostics[field] = value
            if isinstance(raw.get("choices"),list) and raw["choices"]:
                first=raw["choices"][0]
                msg=first.get("message") if isinstance(first,dict) else None
                if isinstance(msg,dict) and isinstance(msg.get("content"),str):
                    diagnostics["replacement_chars"]=msg["content"].count("\ufffd")
            raw["_polza_diagnostics"] = diagnostics
        return raw


def route_from_catalog(model, provider):
    pricing = provider["pricing"]
    allowed = {
        "currency",
        "prompt_per_million",
        "completion_per_million",
        "input_cache_read_per_million",
    }
    if pricing["currency"] != "RUB" or pricing.keys() - allowed:
        raise ValueError("unsupported pricing")
    caps = provider.get("capabilities") or {}
    if (provider.get("reasoning") or {}).get("default_enabled"):
        raise ValueError("reasoning billing not established")
    rates = [Decimal(pricing[k]) for k in ("prompt_per_million", "completion_per_million")]
    cached = (
        Decimal(pricing["input_cache_read_per_million"])
        if "input_cache_read_per_million" in pricing
        else None
    )
    context = provider.get("context_length")
    if (
        type(context) is not int
        or context < 1
        or any(not v.is_finite() or v < 0 for v in rates + ([] if cached is None else [cached]))
    ):
        raise ValueError("unverified pricing or context")
    return Route(
        model["id"],
        provider["name"],
        context,
        *rates,
        cached,
        caps.get("structured_outputs", {}).get("status") == "supported"
        or caps.get("json_schema_strict", {}).get("status") == "supported",
        hashlib.sha256(json.dumps(provider, sort_keys=True).encode()).hexdigest(),
    )


def automatic_route(model, call, ceiling):
    eligible = []
    providers = model["providers"]
    names = [entry.get("name") for entry in providers]
    if any(not isinstance(name, str) or not name.strip() for name in names) or len(set(names)) != len(names):
        raise ValueError("Cannot identify all catalog routes")
    for provider in providers:
        try:
            route = route_from_catalog(model, provider)
            if (route.cached is None or route.cached <= route.prompt) and route.reserve(call) <= ceiling:
                eligible.append(route)
        except (ValueError, KeyError, TypeError, ArithmeticError):
            continue
    if not eligible:
        raise ValueError("No compatible route under budget")
    candidates = tuple(sorted(r.provider for r in eligible))
    excluded = tuple(sorted(set(names) - set(candidates)))
    combined = Route(
        call.model, "auto", max(r.context for r in eligible),
        max(r.prompt for r in eligible), max(r.completion for r in eligible),
        max(r.cached or r.prompt for r in eligible), True,
        hashlib.sha256(json.dumps([sorted((r.provider, r.tariff) for r in eligible), excluded]).encode()).hexdigest(),
        candidates, excluded,
    )
    if combined.reserve(call) > ceiling:
        raise ValueError("Combined automatic route bound exceeds budget")
    return combined


def pilot_route(model):
    # This is an accounting hold, independent of the provider's final tariff.
    from .pilot_policy import HOLD, MODEL, PROFILES
    return Route(model, "pilot", 1000000, HOLD if model == MODEL or model in PROFILES else Decimal("0.05"), Decimal(0), None, True, "pilot-hold-v1")


def direct_auto_route(model):
    routes = [route_from_catalog(model, provider) for provider in model["providers"]]
    if not routes or not any(route.structured for route in routes):
        raise ValueError("No structured route in catalog")
    return Route(
        model["id"], "direct_auto", max(route.context for route in routes),
        max(route.prompt for route in routes), max(route.completion for route in routes),
        max(route.cached if route.cached is not None else route.prompt for route in routes),
        True, hashlib.sha256(json.dumps(sorted((r.provider, r.tariff) for r in routes)).encode()).hexdigest(),
        tuple(sorted({r.provider for r in routes})),
    )


def validate_schema(schema):
    if schema is None:
        return

    def check_refs(node):
        if isinstance(node, dict):
            if any(key in node for key in ("$ref", "$dynamicRef", "$id", "$schema")):
                raise ValueError("schema references disabled")
            for child in node.values():
                check_refs(child)
        elif isinstance(node, list):
            for child in node:
                check_refs(child)

    check_refs(schema)
    Draft202012Validator.check_schema(schema)


class CircuitOpen(ValueError):
    """No provider request was made."""


def circuit_open(conn, route):
    blocked = conn.execute(
        text("""SELECT count(*) FROM (
            SELECT status FROM ai_calls WHERE model=:model AND route=:route
            AND created_at + coalesce((details->>'duration_ms')::bigint,0)*interval '1 millisecond'
                >now()-interval '2 minutes' ORDER BY attempt_order DESC LIMIT 2
        ) AS latest WHERE status='UNKNOWN'"""),
        dict(model=route.model, route=route.provider),
    ).scalar_one()
    return blocked >= 2


class Gateway:
    def __init__(self, engine, provider, *, preserve_review=False, synthetic_two_cycles=False, manual_trial=False, pilot_budget=None, pilot_settings=None):
        self.engine = engine
        self.provider = provider
        self.preserve_review = preserve_review
        self.synthetic_two_cycles = synthetic_two_cycles
        self.manual_trial = manual_trial
        self.pilot_settings = pilot_settings
        self.pilot_budget = pilot_budget

    def reservation_time(self, conn):
        return conn.execute(text("SELECT clock_timestamp()")).scalar_one()

    def invoke(self, call, route):
        if route.provider == "direct_auto" and (
            not self.manual_trial or not isinstance(self.provider, Polza)
            or call.role != "A-06" or call.max_tokens > 32 or call.response_schema is None
            or not route.candidates
        ):
            raise ValueError("direct_auto requires a manual structured A-06 trial")
        pilot = route.provider == "pilot"
        if pilot and (self.pilot_budget is None or not isinstance(self.provider, Polza)):
            raise ValueError("Pilot budget required")
        if not pilot and call.max_tokens > 256:
            raise ValueError("non-pilot token limit")
        reserve = route.reserve(call)
        validate_schema(call.response_schema)
        fingerprint = hashlib.sha256(call.model_dump_json().encode()).hexdigest()
        with self.engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(803111)"))
            reserved_at = self.reservation_time(conn)
            previous = conn.execute(
                text("SELECT fingerprint,status,details,route FROM ai_calls WHERE id=:id"),
                {"id": call.key},
            ).first()
            if previous:
                if previous.fingerprint != fingerprint or previous.route != route.provider:
                    raise ValueError("idempotency conflict")
                details = dict(previous.details or {})
                if self.preserve_review and previous.status == "SUCCEEDED":
                    details["result"] = conn.execute(
                        text("SELECT opinion FROM review_call_results WHERE call_id=:id"),
                        {"id": call.key},
                    ).scalar_one()
                    if isinstance(details["result"], dict) and "_validated_plan" in details["result"]:
                        details["result"] = details["result"]["_validated_plan"]
                    elif isinstance(details["result"], dict) and details["result"].get("receipt_version")==2:
                        details["result"] = details["result"]["raw"]
                    elif isinstance(details["result"], dict) and details["result"].get("receipt_version")==1:
                        from .analysis_content import read_analysis
                        receipt = details["result"]
                        plan, _ = read_analysis(receipt["raw"], call.response_schema, call.role, receipt["finish"])
                        Draft202012Validator(call.response_schema).validate(plan)
                        if analysis_hash(plan) != details.get("analysis_hash"):
                            raise ValueError("stored analysis changed")
                        details["result"] = plan
                return dict(status=previous.status, **details)
            if circuit_open(conn, route) or any(
                circuit_open(conn, replace(route, provider=candidate)) for candidate in route.candidates
            ):
                raise CircuitOpen("circuit open")
            active = conn.execute(
                text("""SELECT count(*) FROM ai_calls WHERE status='RUNNING'
                AND created_at>now()-interval '1 minute'""")
            ).scalar_one()
            if active >= 10:
                raise ValueError("parallel limit")
            count, spent = conn.execute(
                text("SELECT count(*),coalesce(sum(coalesce(charged,reserved)),0) FROM ai_calls")
            ).one()
            if self.manual_trial and (
                reserve > Decimal("2.41") or spent + Decimal("9.51577186560") + reserve > 100
            ):
                raise ValueError("Manual trial budget exhausted")
            from .pilot_policy import accounting_only
            record_only = (pilot and not self.manual_trial and accounting_only(self.pilot_settings, call.user)
                           and conn.execute(text("SELECT current_database()")).scalar_one() == "kontur_test_f064")
            if pilot and not record_only and spent + Decimal("14.33594758776") + reserve > self.pilot_budget:
                raise ValueError("Pilot budget exhausted")
            limit = 10
            if self.synthetic_two_cycles:
                database = conn.execute(text("SELECT current_database()")).scalar_one()
                if (
                    not database.startswith("kontur_test_f11_review_cycles_")
                    or route.provider != "mock"
                    or isinstance(self.provider, Polza)
                ):
                    raise ValueError("isolated synthetic budget required")
                limit = 12
            if not pilot and (count >= limit or (not self.manual_trial and spent + reserve > 50)):
                raise ValueError("budget exhausted")
            if not record_only:
                for column, identity, cap in (
                    ("project_key", call.project, 50),
                    ("user_key", call.user, 50),
                    ("workflow", call.workflow, 50),
                ):
                    committed = conn.execute(
                        text(
                            f"SELECT coalesce(sum(coalesce(charged,reserved)),0) FROM ai_calls WHERE {column}=:scope"
                        ),
                        {"scope": identity},
                    ).scalar_one()
                    if committed + reserve > cap:
                        raise ValueError("scope budget exhausted")
            # Explicitly configured spending limits apply even in accounting-only mode.
            policies = conn.execute(
                text("""SELECT DISTINCT ON (name) body FROM ai_configuration
                WHERE kind='budget' ORDER BY name,version DESC""")
            ).scalars()
            owners = {
                "project": call.project,
                "user": call.user,
                "workflow": call.workflow,
                "system": "all",
            }
            for policy in policies:
                scope = policy["scope"]
                if scope == "call":
                    if reserve > Decimal(policy["rub"]):
                        raise ValueError("call budget exhausted")
                    continue
                if owners[scope] != policy["target"]:
                    continue
                total = conn.execute(
                    text("""SELECT coalesce(sum(coalesce(charged,reserved)),0)
                    FROM ai_calls WHERE (created_at>:at-make_interval(secs=>:seconds)
                      OR charged IS NULL AND status IN ('RUNNING','UNKNOWN'))
                      AND CASE :scope WHEN 'project' THEN project_key WHEN 'user' THEN user_key
                        WHEN 'workflow' THEN workflow ELSE 'all' END=:target"""),
                    {**policy, "at": reserved_at},
                ).scalar_one()
                if total + reserve > Decimal(policy["rub"]):
                    raise ValueError("period budget exhausted")
            conn.execute(
                text("""INSERT INTO ai_calls(id,fingerprint,model,route,tariff,reserved,project_key,user_key,workflow,details,created_at)
                VALUES(:id,:hash,:model,:route,:tariff,:reserve,:project,:user,:workflow,CAST(:initial AS jsonb),:at)"""),
                dict(
                    id=call.key,
                    at=reserved_at,
                    initial=json.dumps({"configuration": call.configuration}),
                    hash=fingerprint,
                    model=route.model,
                    route=route.provider,
                    tariff=route.tariff,
                    reserve=reserve,
                    project=call.project,
                    user=call.user,
                    workflow=call.workflow,
                ),
            )
        started = time.monotonic()
        result = None
        details = {"configuration": call.configuration, "ceiling_routes": list(route.candidates)}
        charged = None
        status = "UNKNOWN"
        captured = False
        received = None
        try:
            raw = self.provider.complete(call, route)
            received = time.monotonic()
            if isinstance(self.provider, Polza) and isinstance(raw, dict):
                details.update(raw.get("_polza_diagnostics", {}))
            analytical = (pilot and self.preserve_review and call.response_schema is not None
                          and (call.role in {"A-03", "A-05", "A-10", *(f"A-{i}" for i in range(13, 23))}
                               or call.role=="A-06" and "answer" in call.response_schema.get("properties", {})))
            structured = (pilot and self.preserve_review and call.response_schema is None
                          and str(call.configuration.get("prompt","")).startswith("iftp2_"))
            if analytical or structured:
                # The immutable receipt survives a crash during normalization.
                first = (raw.get("choices") or [{}])[0]
                msg = first.get("message") or {}
                receipt = dict(receipt_version=2 if structured else 1, raw=msg.get("content"), refusal=msg.get("refusal"),
                               model=raw.get("model"), role=call.role, finish=first.get("finish_reason"),
                               usage=raw.get("usage"), http=details.get("http_status"),
                               transport="received", received_at=time.time(), configuration=call.configuration)
                with self.engine.begin() as store:
                    store.execute(text("""INSERT INTO review_call_results(call_id,opinion)
                        VALUES(:id,CAST(:receipt AS jsonb) || jsonb_build_object('input_version',
                         (SELECT input_version FROM workflows WHERE id::text=:run AND project_id::text=:project)))"""),
                        dict(id=call.key, receipt=json.dumps(receipt, default=str),run=call.workflow,project=call.project))
                captured = True
            usage = raw.get("usage") or {}
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                value = usage.get(key)
                details[key] = value if type(value) is int and value >= 0 else None
            for field, key in (
                ("prompt_tokens_details", "cached_tokens"),
                ("completion_tokens_details", "reasoning_tokens"),
            ):
                value = (usage.get(field) or {}).get(key)
                details[key] = value if type(value) is int and value >= 0 else None
            actual = usage.get("cost_rub")
            if actual is not None:
                amount = Decimal(str(actual))
                if amount.is_finite() and amount >= 0:
                    charged = amount
            p, c, cached = (
                details[key] for key in ("prompt_tokens", "completion_tokens", "cached_tokens")
            )
            if p is not None and c is not None and not pilot and not route.candidates and (cached is not None or route.cached is None):
                hits = min(p, cached or 0)
                details["calculated_rub"] = str(
                    (
                        (p - hits) * route.prompt
                        + hits * (route.cached or route.prompt)
                        + c * route.completion
                    )
                    / 1000000
                )
            details["actual_rub"] = str(charged) if charged is not None else None
            details["model"] = raw.get("model")
            choice = raw["choices"][0]
            details["finish"] = choice.get("finish_reason")
            message = choice["message"]
            status = "INVALID"
            if (not message.get("refusal") and raw.get("model") == call.model
                    and (details["finish"] == "stop" or (analytical or structured) and details["finish"] == "length")):
                result = message["content"]
                if analytical:
                    from .analysis_content import read_analysis
                    result, details["content_mode"] = read_analysis(result, call.response_schema, call.role, details["finish"])
                elif not isinstance(result, str) or not result.strip():
                    raise ValueError("empty content")
                elif call.response_schema is not None:
                    result = json.loads(result, parse_constant=lambda _: None)
                if call.response_schema is not None:
                    Draft202012Validator(call.response_schema).validate(result)
                if captured:
                    details["analysis_hash"] = analysis_hash(result)
                status = "SUCCEEDED"
        except Exception as exc:
            details.update(getattr(exc, "received", {}))
            if hasattr(exc, "setup_failures"):
                details["setup_failures"] = exc.setup_failures
            details["error"] = type(exc).__name__
            if details.get("not_sent"):
                status, charged = "ERROR", Decimal(0)
                details["failure_kind"] = "NOT_SENT"
                if isinstance(exc, httpx.PoolTimeout):
                    details["error"] = "NOT_SENT_POOL_TIMEOUT"
            elif isinstance(exc, httpx.HTTPStatusError):
                details.update(getattr(exc, "diagnostic", {}))
                details.update(http_status=exc.response.status_code, failure_kind="PROVIDER_HTTP")
                # An HTTP failure does not settle a possible provider charge.
                status = "ERROR" if exc.response.status_code < 500 else "UNKNOWN"
            elif isinstance(exc, (httpx.RequestError, polza_stream.IncompleteStream)):
                details["failure_kind"] = "DELIVERY_UNKNOWN"
            elif received is not None or details.get("http_status") is not None:
                details["failure_kind"] = "RESPONSE_PROCESSING"
                if isinstance(exc, (ValidationError, json.JSONDecodeError)):
                    status = "INVALID" if received is not None and details.get("finish") else "UNKNOWN"
            else:
                details["failure_kind"] = "GATEWAY"
        if status == "INVALID":
            details.setdefault("failure_kind", "RESPONSE_PROCESSING")
        if status=="UNKNOWN" and pilot and self.preserve_review:
            details["history_check"]=True
        end = time.monotonic()
        details.update(provider_ms=round(((received or end)-started)*1000),
                       validation_ms=round((end-(received or end))*1000))
        details.update(
            duration_ms=round((time.monotonic() - started) * 1000), reserved_rub=str(reserve)
        )
        with self.engine.begin() as conn:
            conn.execute(
                text("""UPDATE ai_calls SET status=:status,charged=:charged,details=CAST(:details AS jsonb)
                WHERE id=:id"""),
                dict(id=call.key, status=status, charged=charged, details=json.dumps(details)),
            )
            if self.preserve_review and status == "SUCCEEDED" and not captured:
                archived = {"_validated_plan": result} if isinstance(result, str) else result
                conn.execute(
                    text("""INSERT INTO review_call_results(call_id,opinion)
                    VALUES(:id,CAST(:opinion AS jsonb))"""),
                    dict(id=call.key, opinion=json.dumps(archived)),
                )
        if pilot:
            _log_transport(call, status, details)
        return dict(status=status, result=result if status == "SUCCEEDED" else None, **details)


def _log_transport(call, status, details):
    # Never log caller-supplied strings, provider headers, errors or payloads.
    fields = {k: details[k] for k in ("http_status", "duration_ms", "events", "received_bytes",
                                      "content_bytes", "done") if type(details.get(k)) in (int, bool)}
    for key, value in (("workflow_id", call.workflow), ("call_id", call.key)):
        if re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value):
            fields[key] = value
    if re.fullmatch(r"A-[0-9]{2}|ASSISTANT", call.role or ""):
        fields["role"] = call.role
    for key in ("failure_kind", "phase", "transport"):
        if key in details:
            fields[key] = details[key]
    failures = details.get("setup_failures", [])
    fields.update(outcome=status, setup_failures=len(failures))
    if failures:
        fields["setup_phase"] = failures[0]["phase"]
    if details.get("error") in ("RemoteProtocolError", "ConnectTimeout", "ReadTimeout",
                                "WriteTimeout", "ConnectError", "ReadError", "WriteError",
                                "ProxyError", "IncompleteStream", "JSONDecodeError",
                                "HTTPStatusError", "ValidationError", "NOT_SENT_POOL_TIMEOUT"):
        fields["error_type"] = details["error"]
    logging.getLogger(__name__).info("gateway_transport", extra={
        "event": "gateway_transport", "component": "worker", **fields,
    })


def analysis_hash(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
