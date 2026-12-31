"""Optional self-hosted Langfuse tracing with privacy-safe redaction."""
from __future__ import annotations

import base64
import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

_LOCK = threading.Lock()
_ACTIVE = False
_CONFIG: dict | None = None
_CLIENT: httpx.Client | None = None

_SENSITIVE_KEY_MARKERS = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "apikey",
    "authorization",
    "publickey",
    "privatekey",
    "accesskey",
)
_PATTERNS = (
    (re.compile(r"(?i)\b(?:sk|rk)-[A-Za-z0-9_-]{16,}\b"), "<redacted-key>"),
    (re.compile(r"(?i)\bbearer\s+\S+"), "<redacted-token>"),
    (re.compile(r"(?i)\b(password|token|secret|api[_-]?key|authorization)\s*[=:]\s*\S+"),
     r"<redacted-\1>"),
)


def _redact_text(value: str) -> str:
    for pattern, replacement in _PATTERNS:
        value = pattern.sub(replacement, value)
    return value


def _is_sensitive_key(key: object) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "", str(key).lower())
    return any(marker in normalized for marker in _SENSITIVE_KEY_MARKERS)


def _redact(value):
    if value is None or isinstance(value, (int, float, bool)):
        return value
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, dict):
        return {
            str(key): "<redacted>" if _is_sensitive_key(key)
            else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    return _redact_text(str(value))


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _timestamp(value, field: str) -> str:
    if isinstance(value, str) and value:
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{field} is not RFC 3339") from exc
        return value
    valid_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not valid_number or not (0 <= value <= 253402300799):
        raise ValueError(f"{field} is not a Unix timestamp")
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _instant(value, field: str) -> datetime:
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{field} is not RFC 3339") from exc
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    valid_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not valid_number or not (0 <= value <= 253402300799):
        raise ValueError(f"{field} is not a Unix timestamp")
    return datetime.fromtimestamp(value, tz=timezone.utc)


def _normalize_span(raw: object, index: int) -> dict:
    if not isinstance(raw, dict):
        raise ValueError(f"spans[{index}] must be an object")
    for field in ("name", "startedAt", "finishedAt", "status"):
        if field not in raw:
            raise ValueError(f"spans[{index}] is missing {field}")
    started = _timestamp(raw["startedAt"], f"spans[{index}].startedAt")
    finished = _timestamp(raw["finishedAt"], f"spans[{index}].finishedAt")
    if _instant(raw["startedAt"], "startedAt") > _instant(raw["finishedAt"], "finishedAt"):
        raise ValueError(f"spans[{index}].finishedAt must not precede startedAt")
    if raw["status"] not in ("ok", "error"):
        raise ValueError(f"spans[{index}].status must be ok or error")
    return {
        "id": os.urandom(8).hex(),
        "type": "span",
        "name": str(raw["name"]),
        "startTime": started,
        "endTime": finished,
        "metadata": {"status": raw["status"]},
        "statusMessage": "ok" if raw["status"] == "ok" else "error",
    }


def _configure() -> dict | None:
    global _ACTIVE, _CONFIG, _CLIENT
    with _LOCK:
        if _CONFIG is not None:
            return _CONFIG
        host = os.environ.get("LANGFUSE_HOST", "").strip()
        public_key = os.environ.get("LANGFUSE_PUBLIC_KEY", "").strip()
        secret_key = os.environ.get("LANGFUSE_SECRET_KEY", "").strip()
        if not (host and public_key and secret_key):
            return None
        parsed = urlsplit(host)
        _require(parsed.scheme in ("http", "https"), "LANGFUSE_HOST must use http or https")
        _require(bool(parsed.hostname), "LANGFUSE_HOST must include a host")
        timeout = float(os.environ.get("LANGFUSE_TIMEOUT_SECONDS", "3"))
        if timeout <= 0:
            raise ValueError("LANGFUSE_TIMEOUT_SECONDS must be positive")
        _CONFIG = {"host": host.rstrip("/"), "public_key": public_key, "secret_key": secret_key}
        if _CLIENT is None:
            _CLIENT = httpx.Client(timeout=timeout, follow_redirects=False)
        _ACTIVE = True
        return _CONFIG


def _payload(trace_id: str, scenario_id: str, spans: list[dict], metadata: dict) -> dict:
    timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    trace_body = {
        "id": trace_id,
        "name": f"scenario:{scenario_id}",
        "metadata": _redact(metadata),
    }
    trace_item = {
        "id": str(uuid.uuid4()),
        "type": "trace-create",
        "timestamp": timestamp,
        "body": trace_body,
    }
    span_items = [
        {
            "id": str(uuid.uuid4()),
            "type": "span-create",
            "timestamp": timestamp,
            "body": {
                "id": span["id"],
                "traceId": trace_id,
                "name": span["name"],
                "startTime": span["startTime"],
                "endTime": span["endTime"],
                "metadata": span["metadata"],
                "statusMessage": span["statusMessage"],
            },
        }
        for span in spans
    ]
    return {"batch": [trace_item, *span_items]}


def _post(config: dict, payload: dict) -> None:
    assert _CLIENT is not None
    auth = base64.b64encode(
        f"{config['public_key']}:{config['secret_key']}".encode("utf-8")
    ).decode("ascii")
    response = _CLIENT.post(
        f"{config['host']}/api/public/ingestion",
        headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"},
        content=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
    )
    if response.status_code not in (200, 201, 202, 207):
        raise RuntimeError(f"Langfuse ingestion failed: HTTP {response.status_code}")


def _reset() -> None:
    global _ACTIVE, _CONFIG, _CLIENT
    with _LOCK:
        _ACTIVE = False
        _CONFIG = None
        client = _CLIENT
        _CLIENT = None
    if client is not None:
        client.close()


def emit(
    trace_id: str,
    scenario_id: str,
    spans: list[dict],
    metadata: dict,
) -> None:
    """Emit a scenario trace. Leave LANGFUSE_HOST unset to disable tracking."""
    _require(isinstance(trace_id, str) and bool(trace_id.strip()), "trace_id must be a non-empty string")
    _require(isinstance(scenario_id, str) and bool(scenario_id.strip()), "scenario_id must be a non-empty string")
    _require(isinstance(spans, list), "spans must be a list")
    _require(isinstance(metadata, dict), "metadata must be a dict")
    normalized = [_normalize_span(raw, index) for index, raw in enumerate(spans)]
    try:
        config = _configure()
    except ValueError:
        _reset()
        return
    if not config:
        return
    try:
        _post(config, _payload(trace_id, scenario_id, normalized, metadata))
    except Exception:
        _reset()


def is_active() -> bool:
    with _LOCK:
        return _ACTIVE


def reset() -> None:
    _reset()
