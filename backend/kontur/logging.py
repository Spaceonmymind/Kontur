import json
import logging
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # Explicit allowlist: never format arbitrary exception messages, headers or payloads.
        event = {
            "time": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "component": getattr(record, "component", "backend"),
            "event": getattr(record, "event", "event"),
            "request_id": getattr(record, "request_id", None),
            "task_id": getattr(record, "task_id", None),
            "error_type": getattr(record, "error_type", None),
        }
        if event["event"] == "gateway_transport":
            for key in ("workflow_id", "call_id", "role", "outcome", "failure_kind", "phase",
                        "transport", "http_status", "duration_ms", "events", "received_bytes",
                        "content_bytes", "done", "setup_failures", "setup_phase"):
                if hasattr(record, key):
                    event[key] = getattr(record, key)
        return json.dumps(event, ensure_ascii=False)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("kontur")
    logger.handlers[:] = [handler]
    logger.setLevel(level)
    logger.propagate = False
