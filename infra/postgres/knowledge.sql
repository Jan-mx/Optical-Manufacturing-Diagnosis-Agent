\connect omda
\getenv migration KB_MIGRATOR_PASSWORD
\getenv writer KB_INDEXER_PASSWORD
\getenv reader KB_READER_PASSWORD
SELECT format('CREATE ROLE %I LOGIN', n)
FROM (VALUES ('kb_migrator'), ('kb_indexer'), ('kb_reader')) roles(n)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname=n) \gexec
ALTER ROLE kb_migrator PASSWORD :'migration';
ALTER ROLE kb_indexer PASSWORD :'writer';
ALTER ROLE kb_reader PASSWORD :'reader';
SELECT 'CREATE DATABASE omda_knowledge'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname='omda_knowledge') \gexec
\connect omda_knowledge
REVOKE ALL ON DATABASE omda_knowledge FROM PUBLIC;
GRANT CONNECT ON DATABASE omda_knowledge TO kb_migrator,kb_indexer,kb_reader;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS kb AUTHORIZATION kb_migrator;
GRANT USAGE ON SCHEMA public,kb TO kb_migrator,kb_indexer,kb_reader;
ALTER ROLE kb_reader IN DATABASE omda_knowledge SET default_transaction_read_only=on;
