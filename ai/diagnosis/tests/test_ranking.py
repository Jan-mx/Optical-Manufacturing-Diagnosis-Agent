from __future__ import annotations

import pytest

from diagnosis_service.rag.ranking import expand_context, fuse


def make_chunk(
    chunk_id: str,
    *,
    doc_id: str = "SIM-OPM-101",
    version: str = "1.0",
    chapter_id: str,
    parent_id: str | None = None,
    text: str = "",
    access_scope: str = "demo",
) -> dict:
    return {
        "doc_id": doc_id,
        "title": "模拟功率计通信超时",
        "version": version,
        "category": "instrument",
        "manufacturer": "SIM",
        "device_model": "OPM-SIM",
        "firmware_version": "1.2",
        "error_code": "E101",
        "access_scope": access_scope,
        "effective_from": "2026-01-01T00:00:00Z",
        "effective_to": None,
        "keywords": ["E101", "SCPI", "通信超时"],
        "chapter_id": chapter_id,
        "parent_id": parent_id,
        "heading": f"章节 {chapter_id}",
        "path": f"模拟功率计通信超时 > 章节 {chapter_id}",
        "anchor": f"chapter-{chapter_id}",
        "line_start": 1,
        "line_end": 2,
        "chunk_id": chunk_id,
        "text": text,
        "source": "knowledge-base/wiki/sim-opm-101.md",
        "sha256": f"sha256-{chunk_id}",
    }


def test_fuse_applies_error_code_channel_weights() -> None:
    chunks = [
        make_chunk("exact-hit", chapter_id="1", text="E101 现象"),
        make_chunk("bm25-hit", chapter_id="2", text="关键词命中"),
        make_chunk("vector-hit", chapter_id="3", text="语义命中"),
    ]
    rankings = {
        "exact": ["exact-hit"],
        "bm25": ["bm25-hit"],
        "vector": ["vector-hit"],
    }

    results = fuse("E101", rankings, chunks)

    assert [item["chunk_id"] for item in results] == [
        "exact-hit",
        "bm25-hit",
        "vector-hit",
    ]
    assert results[0]["score"] == pytest.approx(5.0 / 61.0)
    assert results[1]["score"] == pytest.approx(3.0 / 61.0)
    assert results[2]["score"] == pytest.approx(1.0 / 61.0)
    assert results[0]["ranks"] == {"exact": 1, "bm25": None, "vector": None}


def test_fuse_sums_scores_across_channels() -> None:
    chunks = [make_chunk("shared-hit", chapter_id="1", text="SCPI 协议")]
    rankings = {
        "exact": ["shared-hit"],
        "bm25": ["shared-hit"],
        "vector": ["shared-hit"],
    }

    results = fuse("SCPI 通信协议", rankings, chunks, weights={"exact": 3, "bm25": 4, "vector": 2})

    assert len(results) == 1
    assert results[0]["score"] == pytest.approx(9.0 / 61.0)
    assert results[0]["ranks"] == {"exact": 1, "bm25": 1, "vector": 1}


def test_fuse_deduplicates_by_document_version_and_chapter() -> None:
    chunks = [
        make_chunk("best-v1", chapter_id="2", parent_id="1", text="第一章块"),
        make_chunk("same-chapter-v1", chapter_id="2", parent_id="1", text="第二章块"),
        make_chunk("vector-v1", chapter_id="2", parent_id="1", text="向量块"),
        make_chunk("best-v2", chapter_id="2", parent_id="1", version="2.0", text="新版块"),
    ]
    rankings = {
        "exact": ["best-v1", "same-chapter-v1", "best-v2"],
        "bm25": [],
        "vector": ["vector-v1"],
    }

    results = fuse("E101", rankings, chunks)

    assert [item["chunk_id"] for item in results] == ["best-v1", "best-v2"]


def test_fuse_validates_channels_and_weights() -> None:
    chunks = [make_chunk("hit", chapter_id="1", text="内容")]
    rankings = {"exact": ["hit"], "bm25": [], "vector": [], "keyword": ["hit"]}

    with pytest.raises(ValueError, match="unknown ranking channels"):
        fuse("E101", rankings, chunks)

    with pytest.raises(ValueError, match="missing weight channels"):
        fuse("E101", {"exact": ["hit"], "bm25": [], "vector": []}, chunks, weights={"exact": 1})


def test_fuse_does_not_mutate_input_chunks() -> None:
    chunk = make_chunk("hit", chapter_id="1", text="内容")
    rankings = {"exact": ["hit"], "bm25": [], "vector": []}

    results = fuse("E101", rankings, [chunk])

    assert "score" not in chunk
    assert "ranks" not in chunk
    assert results[0]["score"] == pytest.approx(5.0 / 61.0)


def test_expand_context_adds_same_version_authorized_parent_and_child() -> None:
    chunks = [
        make_chunk("parent", chapter_id="1", parent_id=None, text="父章节"),
        make_chunk("core-2", chapter_id="2", parent_id="1", text="核心命中"),
        make_chunk("child-2", chapter_id="2-1", parent_id="2", text="子章节"),
        make_chunk("core-3", chapter_id="3", parent_id="1", text="另一核心"),
        make_chunk("unauthorized", chapter_id="0", parent_id="1", text="越权", access_scope="internal"),
        make_chunk("old-parent", chapter_id="1", parent_id=None, version="0.9", text="旧版本"),
    ]
    hits = [
        {**make_chunk("core-2", chapter_id="2", parent_id="1", text="核心命中"), "score": 0.2, "ranks": {"exact": 1, "bm25": None, "vector": None}},
        {**make_chunk("core-3", chapter_id="3", parent_id="1", text="另一核心"), "score": 0.1, "ranks": {"exact": 2, "bm25": None, "vector": None}},
    ]

    results = expand_context(hits, chunks)

    assert [item["chunk_id"] for item in results] == [
        "core-2",
        "core-3",
        "parent",
        "child-2",
    ]
    assert results[0]["score"] == 0.2
    assert "score" not in results[2]


def test_expand_context_prioritizes_core_hits_within_limit() -> None:
    chunks = [
        make_chunk("parent", chapter_id="1", parent_id=None, text="父章节"),
        make_chunk("core-2", chapter_id="2", parent_id="1", text="核心命中"),
        make_chunk("core-3", chapter_id="3", parent_id="1", text="另一核心"),
        make_chunk("child-2", chapter_id="2-1", parent_id="2", text="子章节"),
    ]
    hits = [
        {**make_chunk("core-2", chapter_id="2", parent_id="1", text="核心命中")},
        {**make_chunk("core-3", chapter_id="3", parent_id="1", text="另一核心")},
    ]

    results = expand_context(hits, chunks, limit=3)

    assert [item["chunk_id"] for item in results] == ["core-2", "core-3", "parent"]


def test_expand_context_enforces_character_budget() -> None:
    chunks = [
        make_chunk("parent", chapter_id="1", parent_id=None, text="父章节很长"),
        make_chunk("core-2", chapter_id="2", parent_id="1", text="核心命中"),
        make_chunk("core-3", chapter_id="3", parent_id="1", text="另一核心"),
        make_chunk("child-2", chapter_id="2-1", parent_id="2", text="子章节"),
    ]
    hits = [
        {**make_chunk("core-2", chapter_id="2", parent_id="1", text="核心命中")},
        {**make_chunk("core-3", chapter_id="3", parent_id="1", text="另一核心")},
    ]

    results = expand_context(hits, chunks, budget=12)

    assert [item["chunk_id"] for item in results] == ["core-2", "core-3", "child-2"]


def test_expand_context_requires_known_and_consistent_hits() -> None:
    chunks = [make_chunk("hit", chapter_id="1", text="内容", access_scope="demo")]

    with pytest.raises(ValueError, match="missing from chunks"):
        expand_context([{"chunk_id": "missing", "access_scope": "demo"}], chunks)

    with pytest.raises(ValueError, match="access_scope mismatch"):
        expand_context(
            [{"chunk_id": "hit", "access_scope": "internal"}],
            chunks,
        )
