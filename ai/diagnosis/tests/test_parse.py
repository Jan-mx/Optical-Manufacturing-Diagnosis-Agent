import hashlib
from pathlib import Path

import pytest

from diagnosis_service.rag.parse import WikiParseError, parse_wiki


def _meta(**overrides: str) -> list[str]:
    defaults = {
        "doc_id": '"SIM-OPM-101"',
        "title": '"模拟功率计通信超时手册"',
        "version": '"1.0"',
        "category": "instrument",
        "source_type": "simulation",
        "access_scope": "demo",
        "effective_from": '"2026-01-01T00:00:00Z"',
    }
    defaults.update(overrides)
    return [f"{key}: {value}" for key, value in defaults.items()]


def _write_doc(root: Path, name: str, meta_lines: list[str], body: str) -> tuple[Path, str]:
    text = "---\n" + "\n".join(meta_lines) + "\n---\n" + body
    path = root / name
    path.write_text(text, encoding="utf-8")
    return path, text


def test_empty_directory_returns_no_slices(tmp_path):
    assert parse_wiki(tmp_path) == []


def test_parses_chapter_tree_tables_and_defaults(tmp_path):
    body = (
        "# 模拟功率计通信超时\n"
        "\n"
        "## 现象\n"
        "输出功率异常下降。\n"
        "\n"
        "| 参数 | 数值 |\n"
        "| --- | --- |\n"
        "| 功率 | 低于阈值 |\n"
        "\n"
        "## 排查步骤\n"
        "检查光纤连接。\n"
    )
    root = tmp_path / "wiki"
    root.mkdir()
    path, text = _write_doc(root, "opm.md", _meta(keywords="[E101, SCPI]"), body)

    slices = parse_wiki(root)

    assert len(slices) == 3
    first = slices[0]
    assert first["doc_id"] == "SIM-OPM-101"
    assert first["title"] == "模拟功率计通信超时手册"
    assert first["version"] == "1.0"
    assert first["category"] == "instrument"
    assert first["manufacturer"] == "*"
    assert first["device_model"] == "*"
    assert first["firmware_version"] == "*"
    assert first["error_code"] == "*"
    assert first["access_scope"] == "demo"
    assert first["effective_from"] == "2026-01-01T00:00:00Z"
    assert first["effective_to"] is None
    assert first["keywords"] == ["E101", "SCPI"]
    assert first["source"] == "opm.md"
    assert first["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()

    h1, phenomenon, steps = slices
    assert h1["heading"] == "模拟功率计通信超时"
    assert h1["parent_id"] is None
    assert h1["path"] == "模拟功率计通信超时手册 > 模拟功率计通信超时"
    assert ":1.0:" in h1["chapter_id"]
    assert phenomenon["parent_id"] == h1["chapter_id"]
    assert phenomenon["path"] == "模拟功率计通信超时手册 > 模拟功率计通信超时 > 现象"
    assert phenomenon["anchor"] == "现象"
    assert steps["parent_id"] == h1["chapter_id"]
    assert steps["anchor"] == "排查步骤"
    assert all(s["chunk_id"].startswith(s["chapter_id"] + "#c") for s in slices)

    lines = text.splitlines()
    assert h1["text"] == "# 模拟功率计通信超时"
    assert h1["line_start"] == lines.index("# 模拟功率计通信超时") + 1
    assert phenomenon["text"].startswith("## 现象")
    assert "| 功率 | 低于阈值 |" in phenomenon["text"]
    assert phenomenon["line_start"] == lines.index("## 现象") + 1
    assert phenomenon["line_end"] == lines.index("| 功率 | 低于阈值 |") + 1


def test_long_paragraph_is_chunked_with_overlap(tmp_path):
    words = " ".join(f"w{index:03d}" for index in range(600))
    body = f"# 手册\n\n{words}\n"
    root = tmp_path / "wiki"
    root.mkdir()
    _, text = _write_doc(root, "long.md", _meta(), body)

    slices = parse_wiki(root)

    assert [len(s["text"].split()) for s in slices[1:]] == [512, 152]
    first_words = slices[1]["text"].split()
    second_words = slices[2]["text"].split()
    assert first_words[-64:] == second_words[:64]
    words_line = text.splitlines().index(words) + 1
    assert slices[1]["line_start"] == slices[2]["line_start"] == words_line


def test_code_blocks_keep_content_and_tables_whole(tmp_path):
    body = (
        "# 手册\n"
        "\n"
        "## 配置\n"
        "```text\n"
        "# 不是标题\n"
        "\n"
        "SET:POWER 1.0\n"
        "```\n"
        "\n"
        "| 通道 | 单位 |\n"
        "| --- | --- |\n"
        "| CH1 | dBm |\n"
    )
    root = tmp_path / "wiki"
    root.mkdir()
    _write_doc(root, "config.md", _meta(), body)

    slices = parse_wiki(root)

    assert all(s["heading"] != "不是标题" for s in slices)
    config_slices = [s for s in slices if s["heading"] == "配置"]
    assert len(config_slices) == 1
    config = config_slices[0]
    assert "# 不是标题" in config["text"]
    assert "\n\nSET:POWER 1.0\n```" in config["text"]
    assert all(line in config["text"] for line in body.splitlines() if line.startswith("|"))


def test_body_before_first_heading_becomes_preamble_slice(tmp_path):
    body = "开头说明。\n\n# 正文\n\n内容。\n"
    root = tmp_path / "wiki"
    root.mkdir()
    _, text = _write_doc(root, "intro.md", _meta(), body)

    slices = parse_wiki(root)

    assert slices[0]["heading"] == ""
    assert slices[0]["anchor"] == "preamble"
    assert slices[0]["parent_id"] is None
    assert slices[0]["path"] == "模拟功率计通信超时手册"
    assert slices[0]["text"] == "开头说明。"
    assert slices[0]["line_start"] == text.splitlines().index("开头说明。") + 1
    assert slices[1]["parent_id"] is None


def test_duplicate_headings_get_stable_unique_anchors(tmp_path):
    body = "# 现象\n\n内容一。\n\n# 现象\n\n内容二。\n"
    root = tmp_path / "wiki"
    root.mkdir()
    _write_doc(root, "dup.md", _meta(), body)

    slices = parse_wiki(root)

    assert [s["anchor"] for s in slices] == ["现象", "现象-2"]
    assert parse_wiki(root) == slices


def test_duplicate_document_version_is_rejected(tmp_path):
    _write_doc(tmp_path, "a.md", _meta(), "正文")
    _write_doc(tmp_path, "b.md", _meta(), "另一段")

    with pytest.raises(WikiParseError, match="duplicate document version"):
        parse_wiki(tmp_path)


def test_missing_required_field_is_rejected(tmp_path):
    meta = _meta()
    meta.remove(next(line for line in meta if line.startswith("effective_from")))
    _write_doc(tmp_path, "doc.md", meta, "# 正文")

    with pytest.raises(WikiParseError, match="effective_from"):
        parse_wiki(tmp_path)


@pytest.mark.parametrize(
    "overrides",
    [
        {"doc_id": '""'},
        {"title": '""'},
        {"version": '""'},
        {"source_type": "production"},
        {"access_scope": "public"},
        {"effective_from": "not-a-date"},
        {"effective_to": '"2025-01-01T00:00:00Z"'},
        {"keywords": "E101"},
    ],
)
def test_invalid_metadata_is_rejected(tmp_path, overrides):
    _write_doc(tmp_path, "doc.md", _meta(**overrides), "# 正文")

    with pytest.raises(WikiParseError):
        parse_wiki(tmp_path)


def test_file_outside_root_is_rejected(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("# 外部文档\n", encoding="utf-8")
    root = tmp_path / "wiki"
    root.mkdir()
    try:
        (root / "link.md").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is not permitted on this host")

    with pytest.raises(WikiParseError, match="escapes"):
        parse_wiki(root)
