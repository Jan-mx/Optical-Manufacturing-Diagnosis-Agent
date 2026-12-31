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

BEGIN;
SELECT pg_advisory_xact_lock(730234916002);
DO $$
BEGIN
    IF current_database() <> 'omda_eval' THEN
        RAISE EXCEPTION 'Expected the isolated omda_eval database';
    END IF;
END;
$$;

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

CREATE TABLE IF NOT EXISTS eval.batches (
    batch_id uuid PRIMARY KEY, dataset text NOT NULL,
    config jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz,
    status text NOT NULL, summary jsonb
);
ALTER TABLE eval.batches OWNER TO eval_runner;

CREATE TABLE IF NOT EXISTS eval.datasets (
    name text PRIMARY KEY, config jsonb NOT NULL DEFAULT '{}'::jsonb
);
ALTER TABLE eval.datasets OWNER TO eval_runner;

CREATE TABLE IF NOT EXISTS eval.injections (
    run_id uuid PRIMARY KEY REFERENCES eval.runs(run_id) ON DELETE CASCADE,
    payload jsonb NOT NULL
);
ALTER TABLE eval.injections OWNER TO eval_runner;

CREATE TABLE IF NOT EXISTS eval.assertions (
    run_id uuid PRIMARY KEY REFERENCES eval.runs(run_id) ON DELETE CASCADE,
    payload jsonb NOT NULL
);
ALTER TABLE eval.assertions OWNER TO eval_runner;

CREATE TABLE IF NOT EXISTS eval.metrics (
    batch_id uuid PRIMARY KEY REFERENCES eval.batches(batch_id) ON DELETE CASCADE,
    payload jsonb NOT NULL
);
ALTER TABLE eval.metrics OWNER TO eval_runner;

CREATE TABLE IF NOT EXISTS eval.artifacts (
    batch_id uuid NOT NULL REFERENCES eval.batches(batch_id) ON DELETE CASCADE,
    format text NOT NULL, content text NOT NULL,
    PRIMARY KEY (batch_id, format)
);
ALTER TABLE eval.artifacts OWNER TO eval_runner;

CREATE TABLE IF NOT EXISTS eval.run_truth (
    run_id uuid PRIMARY KEY REFERENCES eval.runs(run_id) ON DELETE CASCADE,
    payload jsonb NOT NULL
);
ALTER TABLE eval.run_truth OWNER TO eval_runner;

ALTER TABLE eval.runs ADD COLUMN IF NOT EXISTS batch_id uuid;
ALTER TABLE eval.runs ADD COLUMN IF NOT EXISTS trace_id text;
ALTER TABLE eval.runs OWNER TO eval_runner;

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_constraint
                   WHERE conrelid = 'eval.runs'::regclass AND conname = 'runs_batch_id_fkey') THEN
        ALTER TABLE eval.runs ADD CONSTRAINT runs_batch_id_fkey
            FOREIGN KEY (batch_id) REFERENCES eval.batches(batch_id);
    END IF;
    IF NOT EXISTS (SELECT FROM pg_constraint
                   WHERE conrelid = 'eval.batches'::regclass AND conname = 'batches_status_check') THEN
        ALTER TABLE eval.batches ADD CONSTRAINT batches_status_check
            CHECK (status IN ('running', 'completed', 'failed', 'fixture_error'));
    END IF;
    IF NOT EXISTS (SELECT FROM pg_constraint
                   WHERE conrelid = 'eval.runs'::regclass AND conname = 'runs_status_check') THEN
        ALTER TABLE eval.runs ADD CONSTRAINT runs_status_check
            CHECK (status IN ('running', 'completed', 'failed', 'fixture_error'));
    END IF;
END;
$$;

CREATE INDEX IF NOT EXISTS batches_started_idx ON eval.batches(started_at DESC);
CREATE INDEX IF NOT EXISTS runs_batch_started_idx ON eval.runs(batch_id, started_at DESC);

REVOKE ALL ON eval.runs, eval.ground_truth, eval.batches, eval.datasets,
    eval.injections, eval.assertions, eval.metrics, eval.artifacts, eval.run_truth
    FROM PUBLIC, eval_runner, eval_reader;
GRANT SELECT, INSERT, UPDATE, DELETE ON eval.runs, eval.ground_truth, eval.batches,
    eval.datasets, eval.injections, eval.assertions, eval.metrics, eval.artifacts,
    eval.run_truth TO eval_runner;
-- Keep legacy per-event assertion keys and private reports out of the diagnostic process.
REVOKE SELECT (run_id, scenario_id, seed, started_at, finished_at, status, metrics, trace_id, batch_id)
    ON eval.runs FROM eval_reader;
CREATE OR REPLACE VIEW eval.visible_runs AS
    SELECT run_id, scenario_id, seed, started_at, finished_at, status, trace_id, batch_id,
           CASE WHEN metrics IS NULL THEN NULL ELSE jsonb_build_object(
              'passed', metrics->'passed', 'failed', metrics->'failed', 'error', metrics->'error',
              'details', (SELECT coalesce(jsonb_agg(jsonb_build_object(
                  'id', CASE WHEN d->>'id' LIKE 'event.%' THEN 'event.link' ELSE d->>'id' END,
                  'ok', d->'ok') ORDER BY pos), '[]'::jsonb)
                  FROM jsonb_array_elements(metrics->'details') WITH ORDINALITY AS a(d,pos))
           ) END AS metrics
      FROM eval.runs;
ALTER VIEW eval.visible_runs OWNER TO eval_runner;
GRANT SELECT ON eval.visible_runs TO eval_reader;
GRANT SELECT (batch_id, dataset, status, started_at, finished_at, summary) ON eval.batches TO eval_reader;

COMMIT;
