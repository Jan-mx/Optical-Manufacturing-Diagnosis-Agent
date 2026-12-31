"""Markdown -> chapter tree -> retrieval chunks for the simulated knowledge base."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path

import yaml

MAX_TOKENS = 512
OVERLAP_TOKENS = 64
REQUIRED = ("doc_id", "title", "version", "category", "source_type", "access_scope", "effective_from")
DEFAULTS = {"manufacturer": "*", "device_model": "*", "firmware_version": "*", "error_code": "*",
            "keywords": [], "effective_to": None}
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


class WikiParseError(ValueError):
    """A knowledge document violates the indexing contract."""


def _anchor(heading: str) -> str:
    slug = re.sub(r"[^\w\-]+", "-", heading.strip().lower()).strip("-")
    return slug or "section"


def _instantiate(value: str) -> datetime:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise WikiParseError(f"invalid date: {value}") from exc


def _fence_states(lines: list[str]) -> list[bool]:
    """True for lines that sit inside a fenced code block."""
    states, fenced = [], False
    for line in lines:
        if line.lstrip().startswith("```"):
            states.append(True)
            fenced = not fenced
            continue
        states.append(fenced)
    return states


def _split(text: str) -> list[str]:
    """Token-based chunking with overlap; a single oversized token is kept whole."""
    tokens = text.split()
    if len(tokens) <= MAX_TOKENS:
        return [text]
    chunks, start = [], 0
    while start < len(tokens):
        chunks.append(" ".join(tokens[start:start + MAX_TOKENS]))
        if start + MAX_TOKENS >= len(tokens):
            break
        start += MAX_TOKENS - OVERLAP_TOKENS
    return chunks


def parse_wiki(root: Path) -> list[dict]:
    root = Path(root).resolve()
    if not root.is_dir():
        return []
    chunks: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for path in sorted(root.rglob("*.md")):
        source = path.resolve()
        if root not in source.parents:
            raise WikiParseError(f"path escapes wiki root: {path}")
        raw_bytes = source.read_bytes()
        raw = raw_bytes.decode("utf-8-sig")
        if not raw.startswith("---"):
            raise WikiParseError(f"{source}: missing YAML front matter")
        parts = raw.split("---", 2)
        if len(parts) < 3:
            raise WikiParseError(f"{source}: malformed YAML front matter")
        try:
            meta = yaml.safe_load(parts[1]) or {}
        except yaml.YAMLError as exc:
            raise WikiParseError(f"{source}: invalid YAML ({exc})") from exc
        if not isinstance(meta, dict):
            raise WikiParseError(f"{source}: front matter must be a mapping")
        for key in REQUIRED:
            if not meta.get(key):
                raise WikiParseError(f"{source}: missing required field {key}")
        if meta["source_type"] != "simulation":
            raise WikiParseError(f"{source}: source_type must be simulation")
        if meta["access_scope"] != "demo":
            raise WikiParseError(f"{source}: access_scope must be demo")
        effective_from = _instantiate(meta["effective_from"])
        if meta.get("effective_to") is not None:
            if _instantiate(meta["effective_to"]) <= effective_from:
                raise WikiParseError(f"{source}: effective_to must follow effective_from")
        meta.update({k: v for k, v in DEFAULTS.items() if k not in meta})
        if not isinstance(meta["keywords"], list):
            raise WikiParseError(f"{source}: keywords must be a list")
        key = (str(meta["doc_id"]), str(meta["version"]))
        if key in seen:
            raise WikiParseError(f"duplicate document version: {key}")
        seen.add(key)
        fingerprint = hashlib.sha256(raw_bytes).hexdigest()

        lines = raw.splitlines()
        fenced = _fence_states(lines)
        # Front matter is not content: start scanning after the closing fence.
        closing = next(i for i, line in enumerate(lines) if i > 0 and line.strip() == "---")
        body_offset = closing + 1
        headings = [(i, len(m[1]), m[2]) for i, line in enumerate(lines)
                    if i >= body_offset and not fenced[i] and (m := HEADING.match(line))]
        first_heading = headings[0][0] if headings else len(lines)
        preamble = [i for i in range(body_offset, first_heading) if lines[i].strip()]
        title = str(meta["title"])
        rel = source.relative_to(root).as_posix()

        def emit(chapter_id, parent, heading, path, anchor, text, start, end):
            chunks.append({**meta, "chapter_id": chapter_id, "parent_id": parent, "heading": heading,
                           "path": path, "anchor": anchor, "line_start": start, "line_end": end,
                           "chunk_id": f"{chapter_id}#c0", "text": text, "source": rel,
                           "sha256": fingerprint})

        if preamble:
            body = "\n".join(lines[preamble[0]:preamble[-1] + 1]).strip()
            emit(f"{meta['doc_id']}:{meta['version']}:preamble", None, "", title, "preamble",
                 body, preamble[0] + 1, preamble[-1] + 1)

        used_anchors: dict[str, int] = {}
        stack: list[tuple[int, str, str]] = []  # (level, chapter_id, heading)
        for position, (index, level, heading) in enumerate(headings):
            # A chapter owns only the lines up to the next heading of any level.
            end = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
            anchor = _anchor(heading)
            used_anchors[anchor] = used_anchors.get(anchor, 0) + 1
            if used_anchors[anchor] > 1:
                anchor = f"{anchor}-{used_anchors[anchor]}"
            chapter_id = f"{meta['doc_id']}:{meta['version']}:{anchor}"
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent = stack[-1][1] if stack else None
            path = " > ".join([title, *[h for _, _, h in stack], heading])
            stack.append((level, chapter_id, heading))

            chapter = "\n".join(lines[index:end]).rstrip()
            body_lines = [i for i in range(index + 1, end) if lines[i].strip()]
            body = "\n".join(lines[body_lines[0]:body_lines[-1] + 1]).strip() if body_lines else ""
            if len(chapter.split()) <= MAX_TOKENS:
                last = index + chapter.count("\n")
                emit(chapter_id, parent, heading, path, anchor, chapter, index + 1, last + 1)
                continue
            # Too long: emit the heading on its own, then chunk the body with overlap.
            emit(chapter_id, parent, heading, path, anchor, lines[index], index + 1, index + 1)
            for number, piece in enumerate(_split(body), start=1):
                chunk_id = f"{chapter_id}#c{number}"
                start_line = body_lines[0] + 1
                chunks.append({**meta, "chapter_id": chapter_id, "parent_id": parent, "heading": heading,
                               "path": path, "anchor": anchor, "line_start": start_line,
                               "line_end": start_line + piece.count("\n"), "chunk_id": chunk_id,
                               "text": piece, "source": rel, "sha256": fingerprint})
    return chunks
