"""Domain-aware lexical recall adapted from MarkHarness (see THIRD_PARTY_NOTICES.md)."""
import logging
import re

import jieba
from rank_bm25 import BM25Okapi

jieba.setLogLevel(logging.WARNING)
PROTECTED = re.compile(r"[-+]?\d+(?:\.\d+)?\s*(?:dbm|db|nm|ms|ghz)|[*:a-zA-Z0-9][\w.?:*-]*", re.I | re.ASCII)
SYNONYMS = {"cwdm": "粗波分复用", "dwdm": "密集波分复用", "il": "插入损耗",
            "插损": "插入损耗", "掉线": "断开连接", "无响应": "通信超时",
            "过站": "MES", "质检": "QMS", "功率计": "光功率计"}
for word in {*SYNONYMS, *SYNONYMS.values(), "通信协议", "隔离度", "光开关", "光谱分析仪", "超量程"}:
    jieba.add_word(word)


def expand(query: str) -> str:
    extra = [v for k, v in SYNONYMS.items() if k in tokenize(query) or
             (not k.isascii() and k in query)]
    return " ".join([query, *extra])


def tokenize(text: str) -> list[str]:
    tokens = []
    def chinese(part):
        tokens.extend(w for w in jieba.cut(part) if len(w) > 1 and w.isalnum() and w not in {"为什么","如何","什么","怎么","设备","需要","可以"})
    pos = 0
    for match in PROTECTED.finditer(text):
        chinese(text[pos:match.start()])
        word = match[0].strip(".:?").replace(" ", "").lower()
        if word:
            tokens.append(word)
        pos = match.end()
    chinese(text[pos:])
    return tokens


def bm25_search(query: str, chunks: list[dict], limit: int = 30) -> list[str]:
    tokens = set(tokenize(expand(query)))
    if not chunks or not tokens:
        return []
    corpus = [c.get("tokens") or tokenize(c["text"]) for c in chunks]
    if not any(corpus):
        return []
    bm = BM25Okapi(corpus)
    # Small filtered corpora can give every exact keyword a non-positive IDF.
    bm.idf = {key: max(score, 0.1) for key, score in bm.idf.items()}
    scores = bm.get_scores(sorted(tokens))
    ranked = sorted((-s, c["chunk_id"]) for s,c in zip(scores,chunks) if s > 0)
    return [cid for _,cid in ranked[:limit]]
