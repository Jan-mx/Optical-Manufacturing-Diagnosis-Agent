import asyncio
import json

import httpx
import pytest

from diagnosis_service.model import MODEL_ENV_KEYS, summarize

COUNTS = {"tests": 100, "keys": 3, "retests": 1, "matched": 95, "mesEffective": 95}

ENABLED_ENV = {
    "OMDA_MODEL_ENABLED": "1",
    "OMDA_MODEL_URL": "https://model.example.com/v1/chat/completions",
    "OMDA_MODEL_KEY": "test-key",
    "OMDA_MODEL_NAME": "test-model",
}

WHITELIST_COUNTS = {
    "tests": 100,
    "keys": 3,
    "retests": 1,
    "matched": 95,
    "mesEffective": 95,
}


def _set_env(monkeypatch, env):
    for key in MODEL_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)


def _cloud_response(content="ok", status_code=200):
    return httpx.Response(
        status_code,
        json={"choices": [{"message": {"content": content}}]},
    )


def _run(monkeypatch, env, counts=COUNTS, transport=None):
    _set_env(monkeypatch, env)
    return asyncio.run(summarize(counts, transport=transport))


def _run_capture(monkeypatch, env, response, counts=COUNTS):
    captured = {}

    def handler(request):
        captured["request"] = request
        return response

    result = _run(
        monkeypatch,
        env,
        counts=counts,
        transport=httpx.MockTransport(handler),
    )
    return result, captured["request"]


def _no_call_transport(calls):
    def handler(request):
        calls.append(request)
        return _cloud_response()

    return httpx.MockTransport(handler)


def test_no_credentials_returns_rules_without_summary(monkeypatch):
    assert _run(monkeypatch, {}) == ("rules", None)


@pytest.mark.parametrize(
    "env",
    [
        {"OMDA_MODEL_ENABLED": "1"},
        {"OMDA_MODEL_ENABLED": "1", "OMDA_MODEL_URL": ENABLED_ENV["OMDA_MODEL_URL"]},
        {
            "OMDA_MODEL_ENABLED": "1",
            "OMDA_MODEL_URL": ENABLED_ENV["OMDA_MODEL_URL"],
            "OMDA_MODEL_KEY": "test-key",
        },
        {**ENABLED_ENV, "OMDA_MODEL_ENABLED": "0"},
        {**ENABLED_ENV, "OMDA_MODEL_KEY": "  "},
        {**ENABLED_ENV, "OMDA_MODEL_NAME": "  "},
    ],
)
def test_incomplete_or_disabled_settings_keep_rules(monkeypatch, env):
    calls = []
    assert _run(monkeypatch, env, transport=_no_call_transport(calls)) == ("rules", None)
    assert calls == []


@pytest.mark.parametrize(
    "url",
    [
        "http://model.example.com/v1/chat/completions",
        "https://model.example.com:8080/v1/chat/completions",
        "https://",
    ],
)
def test_invalid_endpoint_never_calls_network(monkeypatch, url):
    calls = []
    env = {**ENABLED_ENV, "OMDA_MODEL_URL": url}
    assert _run(monkeypatch, env, transport=_no_call_transport(calls)) == ("rules", None)
    assert calls == []


def test_cloud_success_sends_whitelist_and_returns_summary(monkeypatch):
    result, request = _run_capture(
        monkeypatch,
        ENABLED_ENV,
        _cloud_response(" 检测总数与MES匹配数一致。 "),
    )
    assert result == ("cloud", "检测总数与MES匹配数一致。")
    assert request.method == "POST"
    assert str(request.url) == ENABLED_ENV["OMDA_MODEL_URL"]
    assert request.headers["Authorization"] == "Bearer test-key"
    assert request.headers["content-type"].startswith("application/json")
    assert request.extensions["timeout"]["read"] == 10.0

    body = json.loads(request.content)
    assert body["model"] == "test-model"
    assert body["temperature"] == 0
    assert body["max_tokens"] == 64
    assert body["messages"][0]["role"] == "system"
    assert json.loads(body["messages"][1]["content"]) == WHITELIST_COUNTS


def test_only_whitelisted_numbers_leave_the_process(monkeypatch):
    counts = {
        **COUNTS,
        "question": "为什么100与95不一致",
        "factory": "demo-factory",
        "records": ["SN-0001"],
        "nested": {"raw": "value"},
    }
    result, request = _run_capture(
        monkeypatch,
        ENABLED_ENV,
        _cloud_response("数量一致。"),
        counts=counts,
    )
    assert result[0] == "cloud"
    body = json.loads(request.content)
    assert json.loads(body["messages"][1]["content"]) == WHITELIST_COUNTS


def test_missing_counts_are_sent_as_zero(monkeypatch):
    result, request = _run_capture(
        monkeypatch,
        ENABLED_ENV,
        _cloud_response("数量一致。"),
        counts={},
    )
    assert result[0] == "cloud"
    body = json.loads(request.content)
    assert json.loads(body["messages"][1]["content"]) == {
        "tests": 0,
        "keys": 0,
        "retests": 0,
        "matched": 0,
        "mesEffective": 0,
    }


def test_non_numeric_whitelist_value_falls_back(monkeypatch):
    counts = {**COUNTS, "tests": "100"}
    assert _run(
        monkeypatch,
        ENABLED_ENV,
        counts=counts,
        transport=httpx.MockTransport(lambda request: _cloud_response()),
    ) == ("fallback", None)


@pytest.mark.parametrize(
    "response",
    [
        _cloud_response(status_code=500),
        _cloud_response(content=""),
        _cloud_response(content="   "),
        _cloud_response(content="长" * 61),
        httpx.Response(200, content=b"{bad-json"),
        httpx.Response(200, json={}),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": 123}}]}),
    ],
)
def test_bad_cloud_responses_fall_back(monkeypatch, response):
    transport = httpx.MockTransport(lambda request: response)
    assert _run(monkeypatch, ENABLED_ENV, transport=transport) == ("fallback", None)


def test_transport_timeout_falls_back(monkeypatch):
    def handler(request):
        raise httpx.ConnectTimeout("mock timeout")

    transport = httpx.MockTransport(handler)
    assert _run(monkeypatch, ENABLED_ENV, transport=transport) == ("fallback", None)


def test_redirects_are_not_followed(monkeypatch):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(
            307,
            headers={"Location": "https://model.example.com/redirected"},
        )

    transport = httpx.MockTransport(handler)
    assert _run(monkeypatch, ENABLED_ENV, transport=transport) == ("fallback", None)
    assert calls == [ENABLED_ENV["OMDA_MODEL_URL"]]
