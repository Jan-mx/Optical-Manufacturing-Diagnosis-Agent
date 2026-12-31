import base64
import json

import httpx
import pytest

import simulation.telemetry as telemetry


def activate(monkeypatch, handler):
    telemetry.reset()
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(telemetry, "_CLIENT", httpx.Client(transport=transport))


def configure(monkeypatch, host="http://langfuse.local", timeout="2"):
    monkeypatch.setenv("LANGFUSE_HOST", host)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    monkeypatch.setenv("LANGFUSE_TIMEOUT_SECONDS", timeout)


def spans():
    return [
        {"name": "generate", "startedAt": 1, "finishedAt": 2, "status": "ok"},
        {"name": "diagnose", "startedAt": "2026-01-01T00:00:00Z", "finishedAt": "2026-01-01T00:00:01Z", "status": "error"},
    ]


def test_missing_host_is_disabled(monkeypatch):
    telemetry.reset()
    for name in ("LANGFUSE_HOST", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    telemetry.emit("trace-1", "A01", spans(), {})
    assert telemetry.is_active() is False


def test_redacts_metadata_before_post(monkeypatch):
    configure(monkeypatch)
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["auth"] = request.headers["Authorization"]
        captured["body"] = json.loads(request.read())
        return httpx.Response(200, json={"successes": [{"id": "trace-2", "status": 201}]})

    activate(monkeypatch, handler)
    telemetry.emit("trace-2", "A01", spans(), {
        "password": "secret-value",
        "apiKey": "pk-live-abcdef0123456789",
        "note": "Authorization Bearer abcdef",
        "count": 8,
    })
    assert telemetry.is_active() is True
    assert captured["auth"] == "Basic " + base64.b64encode(b"pk-test:sk-test").decode()
    batch = captured["body"]["batch"]
    assert [item["type"] for item in batch] == ["trace-create", "span-create", "span-create"]
    trace_item = batch[0]
    assert trace_item["body"]["id"] == "trace-2"
    metadata = trace_item["body"]["metadata"]
    assert metadata["password"] == "<redacted>"
    assert metadata["apiKey"] == "<redacted>"
    assert metadata["note"] == "Authorization <redacted-token>"
    assert metadata["count"] == 8
    assert batch[1]["body"]["traceId"] == "trace-2"
    assert batch[1]["body"]["startTime"] == "1970-01-01T00:00:01Z"
    assert batch[2]["body"]["endTime"] == "2026-01-01T00:00:01Z"


def test_sensitive_keys_are_whole_value_hidden(monkeypatch):
    telemetry.reset()
    metadata = telemetry._redact({
        "password": "plain-secret",
        "clientToken": "raw-token",
        "secretValue": "raw-secret",
        "LANGFUSE_PUBLIC_KEY": "pk-live",
        "note": "password=plain",
    })
    assert metadata["password"] == "<redacted>"
    assert metadata["clientToken"] == "<redacted>"
    assert metadata["secretValue"] == "<redacted>"
    assert metadata["LANGFUSE_PUBLIC_KEY"] == "<redacted>"
    assert metadata["note"] == "<redacted-password>"


def test_invalid_span_raises(monkeypatch):
    configure(monkeypatch)
    telemetry.reset()
    bad = [{"name": "x", "startedAt": 2, "finishedAt": 1, "status": "ok"}]
    with pytest.raises(ValueError, match="finishedAt"):
        telemetry.emit("trace-3", "A01", bad, {})
    bad = [{"name": "x", "startedAt": 1, "finishedAt": 2, "status": "maybe"}]
    with pytest.raises(ValueError, match="status"):
        telemetry.emit("trace-3", "A01", bad, {})
    bad = [{"name": "x", "startedAt": "not-a-date", "finishedAt": 2, "status": "ok"}]
    with pytest.raises(ValueError, match="RFC 3339"):
        telemetry.emit("trace-3", "A01", bad, {})


def test_invalid_host_disables_and_raises(monkeypatch):
    configure(monkeypatch, host="ftp://langfuse.local")
    telemetry.reset()
    telemetry.emit("trace-4", "A01", spans(), {})
    assert telemetry.is_active() is False


def test_timeout_failure_degrades_without_error(monkeypatch):
    configure(monkeypatch, timeout="0.01")
    telemetry.reset()

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr(telemetry, "_CLIENT", httpx.Client(transport=httpx.MockTransport(handler)))
    telemetry.emit("trace-5", "A01", spans(), {})
    assert telemetry.is_active() is False


def test_207_is_accepted(monkeypatch):
    configure(monkeypatch)
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(207, json={"errors": [{"message": "bad item"}]})

    activate(monkeypatch, handler)
    telemetry.emit("trace-6", "A01", spans(), {})
    assert telemetry.is_active() is True


def test_http_failure_degrades_without_error(monkeypatch):
    configure(monkeypatch)
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "unavailable"})

    activate(monkeypatch, handler)
    telemetry.emit("trace-6", "A01", spans(), {})
    assert telemetry.is_active() is False


def test_config_error_degrades_without_error(monkeypatch):
    configure(monkeypatch, timeout="0")
    telemetry.reset()
    telemetry.emit("trace-7", "A01", spans(), {})
    assert telemetry.is_active() is False


def test_shutdown_and_re_enable(monkeypatch):
    configure(monkeypatch)
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"successes": [{"id": "trace-8", "status": 201}]})

    activate(monkeypatch, handler)
    telemetry.emit("trace-8", "A01", spans(), {})
    assert telemetry.is_active() is True
    telemetry.reset()
    assert telemetry.is_active() is False
    activate(monkeypatch, handler)
    telemetry.emit("trace-9", "A01", spans(), {})
    assert telemetry.is_active() is True
