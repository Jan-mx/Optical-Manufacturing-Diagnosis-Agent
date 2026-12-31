"""All channels share the same published snapshot and authorization predicate."""
import os
import re
from datetime import datetime, timezone

from pgvector import Vector
from sqlalchemy import text

from .admin import digest
from .database import database, space
from .lexical import bm25_search, tokenize
from .providers import embed, rerank
from .ranking import expand_context, fuse

CODE = re.compile(r"(?<![A-Z0-9])E[0-9]{3,6}(?![A-Z0-9])", re.I)
MODEL = re.compile(r"\b(?:OPM|OLS|OSA|OSW)-[A-Z0-9-]+", re.ASCII | re.I)
PUBLIC = ("doc_id", "title", "version", "category", "manufacturer", "device_model", "firmware_version",
          "error_code", "keywords", "chapter_id", "parent_id", "heading", "path", "anchor", "line_start", "line_end",
          "chunk_id", "text", "source", "sha256", "score", "ranks", "rerank_score", "effective_from",
          "effective_to")
VALID = """generation=:gen AND valid_from<=:at AND (valid_to IS NULL OR :at<valid_to)"""
SCOPE = VALID + """
    AND (manufacturer='*' OR upper(manufacturer)=:maker OR (:maker='' AND :model<>''))
    AND (device_model='*' OR upper(device_model)=:model)
    AND (firmware_version='*' OR firmware_version=:firmware OR :firmware='')
    AND (:code='' OR upper(data->>'error_code')=:code)
    AND (:category='' OR data->>'category'=:category)
"""


def expose(row):
    return {key: row[key] for key in PUBLIC if key in row}


def response(status, message, version="", channels=None, hits=None, context=None):
    return dict(status=status, message=message, index_version=version, channels=channels or [],
                hits=hits or [], context=context or [])


class Knowledge:
    def __init__(self, at=None):
        self.at = at or datetime.now(timezone.utc)

    def health(self):
        with database().connect() as conn:
            row = conn.execute(text("SELECT id,has_vectors,built_at FROM kb.active")).first()
            return (dict(status="ok", index_version=row.id, vectors=row.has_vectors,
                         built_at=row.built_at.isoformat()) if row else {"status": "unavailable"})

    def facets(self):
        """Distinct scoped values from the published generation, for filter pickers."""
        fields = ("manufacturer", "device_model", "firmware_version")
        with database().connect() as conn:
            rows = list(conn.execute(text(f"""
                SELECT DISTINCT {",".join(fields)}, data->>'error_code' AS error_code
                FROM kb.visible WHERE {VALID} ORDER BY 1,2,3,4
            """), dict(gen=self._generation(conn), at=self.at)).mappings())
            return {**{f: sorted({r[f] for r in rows if r[f] and r[f] != "*"}) for f in fields},
                    "error_code": sorted({r["error_code"] for r in rows if r["error_code"] and r["error_code"] != "*"})}

    def _generation(self, conn):
        return conn.scalar(text("SELECT id FROM kb.active"))

    def detail(self, chunk_id, version):
        with database().connect() as conn:
            row = conn.scalar(text(f"SELECT data FROM kb.visible WHERE {VALID} AND chunk_id=:id"),
                              dict(gen=version, at=self.at, id=chunk_id))
            return expose(row) if row else {"status": "missing"}

    def search(self, query, manufacturer="", device_model="", firmware_version="", category=""):
        codes = set(CODE.findall(query.upper()))
        models = set(MODEL.findall(query.upper()))
        if device_model:
            models.add(device_model.upper())
        maker = manufacturer.upper()
        if len(codes) > 1 or len(models) > 1 or (codes and not models):
            return response("clarify", "请指定一个错误码和对应的设备型号，再核对适用版本。")
        model = next(iter(models), "")
        code = next(iter(codes), "")
        params = dict(at=self.at, code=code, model=model, maker=maker, firmware=firmware_version,
                      category=category)
        with database().connect() as conn:
            active = conn.execute(text("SELECT * FROM kb.active")).first()
            if not active:
                return response("unavailable", "尚无已发布的知识索引。")
            params["gen"] = version = active.id
            chunks = list(conn.scalars(text(f"SELECT data FROM kb.visible WHERE {SCOPE} ORDER BY chunk_id"), params))
            if not chunks:
                return response("empty", "没有符合设备、版本和访问范围的章节。", version)
            for field, supplied in (("manufacturer", maker), ("firmware_version", firmware_version)):
                if not supplied and len({c[field] for c in chunks} - {"*"}) > 1:
                    return response("clarify", "匹配到多个厂商或固件版本，请补全设备信息。", version)
            params["terms"] = tokenize(query)
            exact = list(conn.scalars(text(f"""
                SELECT chunk_id FROM kb.visible WHERE {SCOPE}
                AND (:code<>'' OR (:model<>'' AND upper(device_model)=:model)
                     OR EXISTS (SELECT FROM jsonb_array_elements_text(data->'keywords') k
                                WHERE lower(k)=ANY(CAST(:terms AS text[]))))
                ORDER BY (data->>'category'='error_code') DESC, data->>'doc_id', (data->>'line_start')::int
                LIMIT 20"""), params))
            ranks = {"exact": exact, "bm25": bm25_search(query, chunks)}
            channels = ["exact", "bm25"]
            cloud = os.getenv("KB_CLOUD") == "1"
            if cloud and active.has_vectors and active.space == digest(space()):
                try:
                    vector = Vector(embed([query])[0]).to_text()
                    ranks["vector"] = list(conn.scalars(text(f"""
                        SELECT chunk_id FROM kb.visible WHERE {SCOPE} AND embedding IS NOT NULL
                        ORDER BY embedding <=> CAST(:q AS vector),chunk_id LIMIT 30"""), dict(params, q=vector)))
                    channels.append("vector")
                except RuntimeError:
                    pass
        ranked = fuse(query, ranks, chunks)[:30]
        if cloud and ranked:
            try:
                ranked = rerank(query, ranked)
                channels.append("rerank")
            except RuntimeError:
                pass
        hits = ranked[:5]
        context = expand_context(hits, chunks) if hits else []
        message = "已按厂商、型号和有效期筛选。" if len(channels) == 4 else "当前使用可用通道检索，未启用的通道不参与排序。"
        if not hits:
            return response("empty", "未找到匹配章节，请补充故障现象或设备型号。", version, channels)
        # Recheck publication and ACLs after any external request.
        ids = {h["chunk_id"] for h in hits + context}
        with database().connect() as conn:
            allowed = set(conn.scalars(text(f"SELECT chunk_id FROM kb.visible WHERE {SCOPE} AND chunk_id=ANY(:ids)"),
                                       dict(params, ids=list(ids))))
        if ids != allowed:
            return response("unavailable", "索引或权限发生变化，请重新查询。")
        return response("ok", message, version, channels, list(map(expose, hits)), list(map(expose, context)))
