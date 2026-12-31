"""Optional cloud summary adapter for diagnosis counts.

The generated summary is auxiliary text. It never becomes a diagnosis
conclusion and no raw question, factory, or record data leaves this module.
"""

import json
import math
import os

import httpx

MODEL_ENV_KEYS = (
    "OMDA_MODEL_ENABLED",
    "OMDA_MODEL_URL",
    "OMDA_MODEL_KEY",
    "OMDA_MODEL_NAME",
)

_REQUEST_TIMEOUT_SECONDS = 10.0
_MAX_SUMMARY_CHARS = 60
_COUNT_FIELDS = ("tests", "keys", "retests", "matched", "mesEffective")

_SYSTEM_PROMPT = (
    "你是光通信器件制造排障助手的辅助摘要模块。"
    "输入只包含白名单统计数字：tests=送检总数，keys=使用过的key数量，"
    "retests=复测次数，matched=与MES匹配数量，mesEffective=MES判定有效数量。"
    "请用一句不超过60个字的简体中文概括数字一致性，"
    "不要给出诊断结论或建议，不要使用数字之外的信息。"
)


def _count_payload(counts: dict) -> dict[str, int | float]:
    payload: dict[str, int | float] = {}
    for name in _COUNT_FIELDS:
        value = counts.get(name, 0)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(f"count is not a finite number: {name}")
        payload[name] = value
    return payload


def _cloud_settings() -> dict[str, str] | None:
    values = {key: os.environ.get(key) for key in MODEL_ENV_KEYS}
    if values["OMDA_MODEL_ENABLED"] != "1":
        return None
    for key in MODEL_ENV_KEYS[1:]:
        value = values[key]
        if value is None or not value.strip():
            return None
    try:
        url = httpx.URL(values["OMDA_MODEL_URL"].strip())
    except (TypeError, ValueError):
        return None
    if (
        url.scheme != "https"
        or (url.port is not None and url.port != 443)
        or url.path in ("", "/")
    ):
        return None
    return {
        "url": str(url),
        "key": values["OMDA_MODEL_KEY"].strip(),
        "name": values["OMDA_MODEL_NAME"].strip(),
    }


def _summary_from_response(response: httpx.Response) -> str | None:
    try:
        content = response.json()["choices"][0]["message"]["content"]
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return None
    if not isinstance(content, str):
        return None
    summary = content.strip()
    if not summary or len(summary) > _MAX_SUMMARY_CHARS:
        return None
    return summary


async def summarize(
    counts: dict,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[str, str | None]:
    """Return a summary mode and optional auxiliary summary text."""
    try:
        payload = _count_payload(counts)
        settings = _cloud_settings()
    except (AttributeError, TypeError, ValueError):
        return "fallback", None
    if settings is None:
        return "rules", None

    body = {
        "model": settings["name"],
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    payload,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
            },
        ],
        "max_tokens": 64,
        "temperature": 0,
    }
    try:
        async with httpx.AsyncClient(
            transport=transport,
            timeout=_REQUEST_TIMEOUT_SECONDS,
            trust_env=False,
            follow_redirects=False,
        ) as client:
            response = await client.post(
                settings["url"],
                json=body,
                headers={"Authorization": f"Bearer {settings['key']}"},
            )
    except httpx.HTTPError:
        return "fallback", None
    if not 200 <= response.status_code < 300:
        return "fallback", None

    summary = _summary_from_response(response)
    if summary is None:
        return "fallback", None
    return "cloud", summary
