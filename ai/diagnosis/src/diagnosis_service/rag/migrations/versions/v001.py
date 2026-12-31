"""Published snapshots and restricted chapter access."""
from alembic import op

revision = "v001"
down_revision = None


def upgrade():
    op.execute("""
    CREATE TABLE kb.index_versions (
        id text PRIMARY KEY, space text NOT NULL, built_at timestamptz NOT NULL DEFAULT now(),
        active boolean NOT NULL DEFAULT false, has_vectors boolean NOT NULL,
        chunk_count int NOT NULL CHECK (chunk_count > 0)
    );
    CREATE UNIQUE INDEX single_active ON kb.index_versions(active) WHERE active;
    CREATE TABLE kb.documents (doc_id text PRIMARY KEY);
    CREATE TABLE kb.permissions (
        doc_id text PRIMARY KEY REFERENCES kb.documents,
        allowed boolean NOT NULL DEFAULT true
    );
    CREATE TABLE kb.document_versions (
        generation text REFERENCES kb.index_versions, doc_id text REFERENCES kb.documents,
        version text NOT NULL, fingerprint text NOT NULL, source text NOT NULL,
        PRIMARY KEY(generation,doc_id,version)
    );
    CREATE TABLE kb.applicability (
        generation text, doc_id text, version text, manufacturer text NOT NULL,
        device_model text NOT NULL, firmware_version text NOT NULL,
        access_scope text NOT NULL, valid_from timestamptz NOT NULL, valid_to timestamptz,
        CHECK (valid_to IS NULL OR valid_to>valid_from),
        PRIMARY KEY(generation,doc_id,version),
        FOREIGN KEY(generation,doc_id,version) REFERENCES kb.document_versions
    );
    CREATE TABLE kb.chapters (
        generation text, doc_id text, version text, chapter_id text, parent_id text,
        PRIMARY KEY(generation,chapter_id),
        FOREIGN KEY(generation,doc_id,version) REFERENCES kb.document_versions
    );
    CREATE TABLE kb.chunks (
        generation text, chunk_id text, chapter_id text NOT NULL, data jsonb NOT NULL,
        PRIMARY KEY(generation,chunk_id),
        FOREIGN KEY(generation,chapter_id) REFERENCES kb.chapters
    );
    CREATE TABLE kb.embeddings (
        generation text, chunk_id text, digest text NOT NULL, embedding vector NOT NULL,
        PRIMARY KEY(generation,chunk_id), FOREIGN KEY(generation,chunk_id) REFERENCES kb.chunks
    );
    CREATE INDEX embedding_cache ON kb.embeddings(digest);
    CREATE VIEW kb.active AS SELECT id,space,has_vectors,built_at FROM kb.index_versions WHERE active;
    CREATE VIEW kb.visible WITH (security_barrier=true) AS
        SELECT k.generation,k.chunk_id,k.data,a.valid_from,a.valid_to,
               a.manufacturer,a.device_model,a.firmware_version,e.embedding
        FROM kb.chunks k JOIN kb.active v ON v.id=k.generation
        JOIN kb.chapters c USING(generation,chapter_id)
        JOIN kb.applicability a USING(generation,doc_id,version)
        JOIN kb.permissions p USING(doc_id)
        LEFT JOIN kb.embeddings e USING(generation,chunk_id)
        WHERE p.allowed AND a.access_scope='demo';
    GRANT SELECT ON kb.active,kb.visible TO kb_reader;
    GRANT SELECT,INSERT ON kb.index_versions,kb.documents,kb.permissions,kb.document_versions,
        kb.applicability,kb.chapters,kb.chunks,kb.embeddings TO kb_indexer;
    GRANT UPDATE(active) ON kb.index_versions TO kb_indexer;
    GRANT UPDATE(allowed) ON kb.permissions TO kb_indexer;
    """)
