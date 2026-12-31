\connect omda
\getenv eval_password EVAL_PASSWORD
\getenv reader_password EVAL_READER_PASSWORD
SELECT 'CREATE ROLE eval_reader LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='eval_reader') \gexec
ALTER ROLE eval_reader PASSWORD :'reader_password';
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
CREATE TABLE IF NOT EXISTS eval.runs (
    run_id uuid PRIMARY KEY, scenario_id text NOT NULL, seed bigint NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
    status text NOT NULL, report jsonb, metrics jsonb
);
ALTER TABLE eval.runs OWNER TO eval_runner;
CREATE TABLE IF NOT EXISTS eval.ground_truth (
    scenario_id text PRIMARY KEY, payload jsonb NOT NULL
);
ALTER TABLE eval.ground_truth OWNER TO eval_runner;
GRANT SELECT ON eval.runs TO eval_reader;
