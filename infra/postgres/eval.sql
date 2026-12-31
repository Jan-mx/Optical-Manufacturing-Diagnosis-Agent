\connect omda
\getenv eval_password EVAL_PASSWORD
SELECT 'CREATE ROLE eval_reader LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='eval_reader') \gexec
ALTER ROLE eval_reader PASSWORD :'eval_password';
SELECT 'CREATE ROLE eval_runner LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='eval_runner') \gexec
ALTER ROLE eval_runner PASSWORD :'eval_password';
SELECT 'CREATE DATABASE omda_eval'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname='omda_eval') \gexec
\connect omda_eval
REVOKE ALL ON DATABASE omda_eval FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE omda_eval TO eval_runner;
GRANT CONNECT ON DATABASE omda_eval TO eval_reader;
CREATE SCHEMA IF NOT EXISTS eval AUTHORIZATION eval_runner;
GRANT USAGE ON SCHEMA eval TO eval_runner;
GRANT USAGE ON SCHEMA eval TO eval_reader;
GRANT SELECT ON eval.runs TO eval_reader;
