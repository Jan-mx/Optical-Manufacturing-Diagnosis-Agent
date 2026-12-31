from __future__ import annotations

import math
import os
from typing import Any
from urllib.parse import urlparse

import httpx


_BATCH_SIZE = 32
_MAX_CANDIDATES = 30
_REQUEST_TIMEOUT = 10.0


class KBSettings:
    """Read the cloud knowledge-base provider settings."""

    def __init__(self, env: dict[str, str] | None = None) -> None:
        self.env = dict(os.environ if env is None else env)

    @property
    def embed_url(self) -> str | None:
        return self.env.get("KB_EMBED_URL")

    @property
    def rerank_url(self) -> str | None:
        return self.env.get("KB_RERANK_URL")

    @property
    def embed_model(self) -> str:
        return self.env.get("KB_EMBED_MODEL", "BAAI/bge-m3")

    @property
    def rerank_model(self) -> str:
        return self.env.get("KB_RERANK_MODEL", "Qwen/Qwen3-Reranker-8B")

    @property
    def dimension(self) -> int:
        value = self.env.get("KB_DIM", "1024")
        try:
            parsed = int(value)
        except ValueError:
            return 0
        return parsed if parsed > 0 else 0

    @property
    def embed_enabled(self) -> bool:
        return self.env.get("KB_CLOUD") == "1" and bool(self.env.get("KB_API_KEY"))

    @property
    def rerank_enabled(self) -> bool:
        return self.env.get("KB_CLOUD") == "1" and bool(self.env.get("KB_API_KEY"))

    @property
    def embed_config_error(self) -> str | None:
        if self.env.get("KB_CLOUD") != "1":
            return "KB_CLOUD is not enabled"
        if not self.env.get("KB_API_KEY"):
            return "KB_API_KEY is missing"
        url = self.embed_url
        if url is None:
            return "KB_EMBED_URL is missing"
        if not _is_https_url(url):
            return "KB_EMBED_URL must be a complete HTTPS URL"
        return None

    @property
    def rerank_config_error(self) -> str | None:
        if self.env.get("KB_CLOUD") != "1":
            return "KB_CLOUD is not enabled"
        if not self.env.get("KB_API_KEY"):
            return "KB_API_KEY is missing"
        url = self.rerank_url
        if url is None:
            return "KB_RERANK_URL is missing"
        if not _is_https_url(url):
            return "KB_RERANK_URL must be a complete HTTPS URL"
        return None


def _is_https_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.netloc)


def _request_json(
    *,
    transport: Any | None,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
) -> dict[str, Any]:
    try:
        with httpx.Client(
            timeout=_REQUEST_TIMEOUT,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        ) as client:
            response = client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            result = response.json()
    except Exception as exc:
        raise RuntimeError(f"knowledge-base provider request failed: {exc}") from exc
    if not isinstance(result, dict):
        raise RuntimeError("knowledge-base provider response is invalid: expected object")
    return result


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_vector(
    vector: Any,
    *,
    dimension: int,
) -> list[float]:
    if not isinstance(vector, list):
        raise RuntimeError("knowledge-base provider response is invalid: embedding must be a list")
    if len(vector) != dimension:
        raise RuntimeError(
            "knowledge-base provider response is invalid: embedding dimension mismatch"
        )
    values: list[float] = []
    for value in vector:
        if not _is_number(value) or not math.isfinite(float(value)):
            raise RuntimeError(
                "knowledge-base provider response is invalid: embedding values must be finite numbers"
            )
        values.append(float(value))
    if all(value == 0 for value in values):
        raise RuntimeError("knowledge-base provider response is invalid: embedding must be non-zero")
    return values


def _embed_batch(
    *,
    transport: Any | None,
    url: str,
    api_key: str,
    model: str,
    texts: list[str],
    dimension: int,
) -> list[list[float]]:
    response = _request_json(
        transport=transport,
        url=url,
        headers={"Authorization": f"Bearer {api_key}"},
        payload={
            "model": model,
            "input": texts,
            "encoding_format": "float",
        },
    )
    data = response.get("data")
    if not isinstance(data, list):
        raise RuntimeError("knowledge-base provider response is invalid: data must be a list")
    vectors: list[list[float] | None] = [None] * len(texts)
    seen: set[int] = set()
    for item in data:
        if not isinstance(item, dict):
            raise RuntimeError("knowledge-base provider response is invalid: data item must be object")
        index = item.get("index")
        if not _is_number(index) or isinstance(index, float) or not (0 <= index < len(texts)):
            raise RuntimeError("knowledge-base provider response is invalid: embedding index is invalid")
        if index in seen:
            raise RuntimeError("knowledge-base provider response is invalid: embedding index is duplicated")
        seen.add(index)
        vectors[index] = _validate_vector(
            item.get("embedding"),
            dimension=dimension,
        )
    if len(seen) != len(texts):
        raise RuntimeError("knowledge-base provider response is invalid: embedding index count mismatch")
    return [vector for vector in vectors if vector is not None]


def embed(texts: list[str], *, transport: Any | None = None) -> list[list[float]]:
    settings = KBSettings()
    config_error = settings.embed_config_error
    if config_error is not None:
        raise RuntimeError(f"knowledge-base embed provider is not configured: {config_error}")
    dimension = settings.dimension
    if dimension <= 0:
        raise RuntimeError("knowledge-base embed provider is not configured: KB_DIM is invalid")
    if not texts:
        return []
    if not all(isinstance(text, str) for text in texts):
        raise RuntimeError("knowledge-base embed provider input is invalid: texts must be strings")
    vectors: list[list[float]] = []
    for start in range(0, len(texts), _BATCH_SIZE):
        batch = texts[start : start + _BATCH_SIZE]
        vectors.extend(
            _embed_batch(
                transport=transport,
                url=settings.embed_url or "",
                api_key=settings.env["KB_API_KEY"],
                model=settings.embed_model,
                texts=batch,
                dimension=dimension,
            )
        )
    return vectors


def _rerank_batch(
    *,
    transport: Any | None,
    url: str,
    api_key: str,
    model: str,
    query: str,
    candidates: list[dict],
) -> list[dict]:
    try:
        documents = [candidate["text"] for candidate in candidates]
    except (KeyError, TypeError) as exc:
        raise RuntimeError(
            "knowledge-base rerank provider input is invalid: candidate text is missing"
        ) from exc
    if not all(isinstance(document, str) for document in documents):
        raise RuntimeError("knowledge-base rerank provider input is invalid: candidate text must be string")
    response = _request_json(
        transport=transport,
        url=url,
        headers={"Authorization": f"Bearer {api_key}"},
        payload={
            "model": model,
            "query": query,
            "documents": documents,
        },
    )
    results = response.get("results")
    if not isinstance(results, list):
        raise RuntimeError("knowledge-base provider response is invalid: results must be a list")
    if len(results) != len(candidates):
        raise RuntimeError("knowledge-base provider response is invalid: result count mismatch")
    seen: set[int] = set()
    ranked: list[dict] = []
    for item in results:
        if not isinstance(item, dict):
            raise RuntimeError("knowledge-base provider response is invalid: result item must be object")
        index = item.get("index")
        if not _is_number(index) or isinstance(index, float) or not (0 <= index < len(candidates)):
            raise RuntimeError("knowledge-base provider response is invalid: result index is invalid")
        if index in seen:
            raise RuntimeError("knowledge-base provider response is invalid: result index is duplicated")
        seen.add(index)
        score = item.get("relevance_score")
        if not _is_number(score) or not math.isfinite(float(score)):
            raise RuntimeError(
                "knowledge-base provider response is invalid: relevance score must be a finite number"
            )
        candidate = candidates[index]
        candidate["rerank_score"] = float(score)
        ranked.append(candidate)
    return ranked


def rerank(query: str, candidates: list[dict], *, transport: Any | None = None) -> list[dict]:
    settings = KBSettings()
    config_error = settings.rerank_config_error
    if config_error is not None:
        raise RuntimeError(f"knowledge-base rerank provider is not configured: {config_error}")
    if not candidates:
        return []
    if len(candidates) > _MAX_CANDIDATES:
        raise RuntimeError("knowledge-base rerank provider input is invalid: too many candidates")
    if not all(isinstance(candidate, dict) for candidate in candidates):
        raise RuntimeError("knowledge-base rerank provider input is invalid: candidates must be objects")
    return _rerank_batch(
        transport=transport,
        url=settings.rerank_url or "",
        api_key=settings.env["KB_API_KEY"],
        model=settings.rerank_model,
        query=query,
        candidates=candidates,
    )
