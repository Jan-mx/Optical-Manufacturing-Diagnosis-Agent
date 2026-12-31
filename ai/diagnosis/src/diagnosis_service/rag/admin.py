"""Offline index administration. Not registered with the diagnosis API."""
import hashlib
import json
import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from pgvector import Vector
from sqlalchemy import text

from .database import database, space


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def migrate():
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
    with database().begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def switch(conn, version):
    row = conn.execute(text("""
        SELECT chunk_count,has_vectors,
          (SELECT count(*) FROM kb.chunks WHERE generation=id),
          (SELECT count(*) FROM kb.embeddings WHERE generation=id)
        FROM kb.index_versions WHERE id=:id
    """), {"id": version}).first()
    if not row or row[0] != row[2] or (row[1] and row[3] != row[0]):
        raise ValueError("Missing or incomplete generation")
    conn.execute(text("UPDATE kb.index_versions SET active=false WHERE active"))
    conn.execute(text("UPDATE kb.index_versions SET active=true WHERE id=:id"), {"id": version})


def build(conn, rows):
    from .lexical import tokenize
    from .providers import embed

    if not rows:
        raise ValueError("Refusing to publish an empty corpus")
    cloud = os.getenv("KB_CLOUD") == "1"
    model = digest(space())
    chunks = []
    for row in rows:
        snippet = " ".join([row["title"], row["path"], " ".join(row["keywords"]), row["text"]])
        chunks.append({**row, "tokens": tokenize(snippet), "snippet": snippet})
    gen = digest(["v1", model, cloud, chunks])[:24]
    if conn.scalar(text("SELECT count(*) FROM kb.index_versions WHERE id=:v"), {"v": gen}):
        switch(conn, gen)
        print("Reused generation", gen)
        return

    def run(sql, args):
        return conn.execute(text(sql), args)

    run("INSERT INTO kb.index_versions(id,space,has_vectors,chunk_count) VALUES (:id,:model,:cloud,:n)",
        dict(id=gen, model=model, cloud=cloud, n=len(chunks)))
    vectors, missing = {}, {}
    for chunk in chunks:
        row = dict(chunk, gen=gen)
        run("INSERT INTO kb.documents VALUES (:doc_id) ON CONFLICT DO NOTHING", row)
        run("INSERT INTO kb.permissions(doc_id) VALUES (:doc_id) ON CONFLICT DO NOTHING", row)
        run("""INSERT INTO kb.document_versions VALUES (:gen,:doc_id,:version,:sha256,:source)
               ON CONFLICT DO NOTHING""", row)
        run("""INSERT INTO kb.applicability VALUES (:gen,:doc_id,:version,:manufacturer,
               :device_model,:firmware_version,:access_scope,:effective_from,:effective_to)
               ON CONFLICT DO NOTHING""", row)
        run("""INSERT INTO kb.chapters VALUES (:gen,:doc_id,:version,:chapter_id,:parent_id)
               ON CONFLICT DO NOTHING""", row)
        run("""INSERT INTO kb.chunks VALUES (:gen,:chunk_id,:chapter_id,CAST(:data AS jsonb))""",
            dict(row, data=json.dumps(chunk, ensure_ascii=False, default=str)))
        if cloud:
            if chunk["access_scope"] != "demo" or not run(
                "SELECT allowed FROM kb.permissions WHERE doc_id=:doc_id", row).scalar_one():
                raise ValueError("Cannot embed non-public or revoked sources")
            key = digest([model, row["snippet"]])
            cached = run("SELECT embedding::text FROM kb.embeddings WHERE digest=:key LIMIT 1",
                         {"key": key}).scalar()
            if cached:
                vectors[key] = cached
            else:
                missing[key] = row["snippet"]
    if missing:
        for key, vec in zip(missing, embed(list(missing.values())), strict=True):
            vectors[key] = Vector(vec).to_text()
    if cloud:
        for row in chunks:
            key = digest([model, row["snippet"]])
            run("INSERT INTO kb.embeddings VALUES (:g,:id,:d,CAST(:v AS vector))",
                dict(g=gen,id=row["chunk_id"],d=key,v=vectors[key]))
    switch(conn, gen)
    print("Published", gen, "chunks", len(chunks), "new vectors", len(missing))


def main():
    action = sys.argv[1]
    if action == "migrate":
        migrate()
        return
    with database().begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(804004)"))
        if action == "build":
            from .parse import parse_wiki
            build(conn, parse_wiki(Path("/wiki")))
        elif action == "activate":
            switch(conn, sys.argv[2])
        elif action == "list":
            for row in conn.execute(text("SELECT id,active,built_at,chunk_count,has_vectors FROM kb.index_versions ORDER BY built_at DESC")):
                print(*row)
        elif action in ("revoke", "allow"):
            change = conn.execute(text("UPDATE kb.permissions SET allowed=:allowed WHERE doc_id=:doc"),
                                  dict(allowed=action == "allow", doc=sys.argv[2]))
            if not change.rowcount:
                raise KeyError("Unknown document")
        else:
            raise ValueError("Unknown index command")


if __name__ == "__main__":
    main()
