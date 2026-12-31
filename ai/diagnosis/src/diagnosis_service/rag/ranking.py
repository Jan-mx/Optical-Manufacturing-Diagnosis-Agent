"""Fuse retrieval channels and expand authorized chapter context."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

_RANKING_CHANNELS: tuple[str, ...] = ("exact", "bm25", "vector")

_QUERY_WEIGHTS: dict[str, dict[str, float]] = {
    "error_code": {"exact": 5.0, "bm25": 3.0, "vector": 1.0},
    "natural_language": {"exact": 1.0, "bm25": 2.0, "vector": 4.0},
    "standard": {"exact": 5.0, "bm25": 3.0, "vector": 2.0},
    "protocol": {"exact": 3.0, "bm25": 4.0, "vector": 2.0},
}

_ERROR_CODE_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])[A-Z]{1,12}(?:[-_][0-9]{2,10}|[0-9]{2,10})"
    r"(?![0-9A-Za-z])"
)
_STANDARD_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])(?:IEC|ISO|ITU|GB(?:/T)?|MIL-STD|GR-[0-9]+|Telcordia)"
    r"(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_PROTOCOL_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])(?:SCPI|Modbus|GPIB|GP-IB|RS-?232|RS-?485|TCP(?:/IP)?|UDP"
    r"|HTTP|UART|USB|EtherCAT|PROFINET)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_STANDARD_TEXT_TERMS = ("标准", "规范")
_PROTOCOL_TEXT_TERMS = ("协议", "串口", "网口", "通信指令")


def _default_weights(query: str) -> dict[str, float]:
    if _ERROR_CODE_PATTERN.search(query):
        return dict(_QUERY_WEIGHTS["error_code"])
    lowered = query.casefold()
    if _STANDARD_PATTERN.search(query) or any(
        term in lowered for term in _STANDARD_TEXT_TERMS
    ):
        return dict(_QUERY_WEIGHTS["standard"])
    if _PROTOCOL_PATTERN.search(query) or any(
        term in lowered for term in _PROTOCOL_TEXT_TERMS
    ):
        return dict(_QUERY_WEIGHTS["protocol"])
    return dict(_QUERY_WEIGHTS["natural_language"])


def _require_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _chapter_key(chunk: Mapping[str, Any]) -> tuple[str, str, str]:
    return tuple(  # type: ignore[return-value]
        _require_string(chunk.get(field), field)
        for field in ("doc_id", "version", "chapter_id")
    )


def _validate_positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field} must be an integer")
    if value <= 0:
        raise ValueError(f"{field} must be greater than zero")
    return value


def _validate_rankings(rankings: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    if not isinstance(rankings, Mapping):
        raise TypeError("rankings must be a mapping")

    unknown = sorted(str(key) for key in rankings if key not in _RANKING_CHANNELS)
    if unknown:
        raise ValueError(f"unknown ranking channels: {', '.join(unknown)}")

    validated: dict[str, list[str]] = {}
    for channel in _RANKING_CHANNELS:
        ids = rankings.get(channel, ())
        if not isinstance(ids, Sequence) or isinstance(ids, (str, bytes)):
            raise TypeError(f"rankings[{channel!r}] must be a sequence of chunk ids")
        seen: set[str] = set()
        for chunk_id in ids:
            _require_string(chunk_id, f"rankings[{channel!r}] item")
            if chunk_id in seen:
                raise ValueError(f"rankings[{channel!r}] contains duplicate chunk id {chunk_id!r}")
            seen.add(chunk_id)
        validated[channel] = list(ids)
    return validated


def _validate_weights(weights: Mapping[str, float]) -> dict[str, float]:
    unknown = sorted(str(key) for key in weights if key not in _RANKING_CHANNELS)
    missing = [key for key in _RANKING_CHANNELS if key not in weights]
    if unknown:
        raise ValueError(f"unknown weight channels: {', '.join(unknown)}")
    if missing:
        raise ValueError(f"missing weight channels: {', '.join(missing)}")

    validated: dict[str, float] = {}
    for channel in _RANKING_CHANNELS:
        value = weights[channel]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"weights[{channel!r}] must be a number")
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"weights[{channel!r}] must be a finite non-negative number")
        validated[channel] = float(value)
    return validated


def _build_fuse_index(chunks: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    if isinstance(chunks, (str, bytes)) or not isinstance(chunks, Sequence):
        raise TypeError("chunks must be a sequence of mappings")

    index: dict[str, Mapping[str, Any]] = {}
    for chunk in chunks:
        if not isinstance(chunk, Mapping):
            raise TypeError("each chunk must be a mapping")
        chunk_id = _require_string(chunk.get("chunk_id"), "chunk_id")
        _chapter_key(chunk)
        if chunk_id in index:
            raise ValueError(f"duplicate chunk id: {chunk_id!r}")
        index[chunk_id] = chunk
    return index


def fuse(
    query: str,
    rankings: dict[str, list[str]],
    chunks: list[dict],
    k: int = 60,
    weights: dict[str, float] | None = None,
) -> list[dict]:
    """Fuse exact, BM25 and vector rankings with weighted RRF.

    A channel contributes only for chunks it returned. Ties keep the first
    order in which a chunk was encountered. The selected chunks are copied;
    the caller's chunk mappings are not mutated.
    """
    if not isinstance(query, str):
        raise TypeError("query must be a string")

    validated_rankings = _validate_rankings(rankings)
    validated_weights = (
        _validate_weights(weights) if weights is not None else _default_weights(query)
    )
    _validate_positive_int(k, "k")
    chunk_index = _build_fuse_index(chunks)

    scores: dict[str, float] = {}
    ranks: dict[str, dict[str, int]] = {}
    first_seen: dict[str, int] = {}
    candidate_count = 0

    for channel in _RANKING_CHANNELS:
        for position, chunk_id in enumerate(validated_rankings[channel], start=1):
            if chunk_id not in chunk_index:
                continue
            if chunk_id not in scores:
                scores[chunk_id] = 0.0
                ranks[chunk_id] = {}
                first_seen[chunk_id] = candidate_count
                candidate_count += 1
            scores[chunk_id] += validated_weights[channel] / (k + position)
            ranks[chunk_id][channel] = position

    ordered_ids = sorted(
        scores,
        key=lambda chunk_id: (-scores[chunk_id], first_seen[chunk_id]),
    )

    results: list[dict] = []
    seen_chapters: set[tuple[str, str, str]] = set()
    for chunk_id in ordered_ids:
        chapter_key = _chapter_key(chunk_index[chunk_id])
        if chapter_key in seen_chapters:
            continue
        seen_chapters.add(chapter_key)
        item = dict(chunk_index[chunk_id])
        item["score"] = scores[chunk_id]
        item["ranks"] = {
            channel: ranks[chunk_id].get(channel) for channel in _RANKING_CHANNELS
        }
        results.append(item)
    return results


def _build_expand_index(
    chunks: Sequence[Mapping[str, Any]],
) -> tuple[
    dict[str, Mapping[str, Any]],
    dict[tuple[str, str, str], list[str]],
    dict[tuple[str, str, str], list[str]],
]:
    if isinstance(chunks, (str, bytes)) or not isinstance(chunks, Sequence):
        raise TypeError("chunks must be a sequence of mappings")

    by_id: dict[str, Mapping[str, Any]] = {}
    by_chapter: dict[tuple[str, str, str], list[str]] = {}
    children_by_parent: dict[tuple[str, str, str], list[str]] = {}

    for chunk in chunks:
        if not isinstance(chunk, Mapping):
            raise TypeError("each chunk must be a mapping")
        chunk_id = _require_string(chunk.get("chunk_id"), "chunk_id")
        chapter_key = _chapter_key(chunk)
        _require_string(chunk.get("access_scope"), "access_scope")
        _require_string(chunk.get("text"), "text")
        parent_id = chunk.get("parent_id")
        if parent_id is not None:
            parent_id = _require_string(parent_id, "parent_id")
        if chunk_id in by_id:
            raise ValueError(f"duplicate chunk id: {chunk_id!r}")

        by_id[chunk_id] = chunk
        by_chapter.setdefault(chapter_key, []).append(chunk_id)
        if parent_id is not None:
            parent_key = (chapter_key[0], chapter_key[1], parent_id)
            children_by_parent.setdefault(parent_key, []).append(chunk_id)

    return by_id, by_chapter, children_by_parent


def expand_context(
    hits: list[dict],
    chunks: list[dict],
    limit: int = 8,
    budget: int = 6000,
) -> list[dict]:
    """Expand core hits with same-document, same-version parent and child chunks.

    ``limit`` bounds the returned item count and ``budget`` bounds the total
    Unicode character count of ``text``. Authorization is inherited from the
    distinct ``access_scope`` values present in the core hits. Input order is
    preserved for core hits; skipped items do not reduce the budget.
    """
    _validate_positive_int(limit, "limit")
    _validate_positive_int(budget, "budget")
    by_id, by_chapter, children_by_parent = _build_expand_index(chunks)

    hit_ids: list[str] = []
    hit_extras: dict[str, dict[str, Any]] = {}
    allowed_scopes: set[str] = set()
    for hit in hits:
        if not isinstance(hit, Mapping):
            raise TypeError("each hit must be a mapping")
        chunk_id = _require_string(hit.get("chunk_id"), "hit chunk_id")
        if chunk_id not in by_id:
            raise ValueError(f"hit chunk is missing from chunks: {chunk_id!r}")
        if chunk_id in hit_extras:
            raise ValueError(f"duplicate hit chunk id: {chunk_id!r}")

        hit_scope = _require_string(hit.get("access_scope"), "hit access_scope")
        chunk_scope = _require_string(by_id[chunk_id].get("access_scope"), "access_scope")
        if hit_scope != chunk_scope:
            raise ValueError(f"access_scope mismatch for hit chunk {chunk_id!r}")
        allowed_scopes.add(hit_scope)
        hit_ids.append(chunk_id)
        hit_extras[chunk_id] = {
            key: value for key, value in hit.items() if key != "chunk_id"
        }

    selected: list[str] = []
    selected_set: set[str] = set()
    used_budget = 0

    for chunk_id in hit_ids:
        if len(selected) >= limit:
            break
        text = _require_string(by_id[chunk_id].get("text"), "text")
        length = len(text)
        if used_budget + length > budget:
            continue
        selected.append(chunk_id)
        selected_set.add(chunk_id)
        used_budget += length

    for chunk_id in list(selected):
        if len(selected) >= limit:
            break
        chunk = by_id[chunk_id]
        doc_id, version, chapter_id = _chapter_key(chunk)
        parent_id = chunk.get("parent_id")
        related_ids: list[str] = []
        if parent_id is not None:
            related_ids.extend(by_chapter.get((doc_id, version, parent_id), ()))
        related_ids.extend(
            children_by_parent.get((doc_id, version, chapter_id), ())
        )

        for related_id in related_ids:
            if len(selected) >= limit:
                break
            if related_id in selected_set:
                continue
            related = by_id[related_id]
            related_scope = _require_string(related.get("access_scope"), "access_scope")
            if related_scope not in allowed_scopes:
                continue
            length = len(_require_string(related.get("text"), "text"))
            if used_budget + length > budget:
                continue
            selected.append(related_id)
            selected_set.add(related_id)
            used_budget += length

    results: list[dict] = []
    for chunk_id in selected:
        item = dict(by_id[chunk_id])
        item.update(hit_extras.get(chunk_id, {}))
        results.append(item)
    return results
