\set ON_ERROR_STOP on
\getenv app_password OMDA_APP_PASSWORD
\set initial `cat /fixtures/initial.json`
\set retest `cat /fixtures/retest.json`

BEGIN;
SELECT pg_advisory_xact_lock(730234916001);
DO $$
BEGIN
    IF current_database() <> 'omda' OR current_user <> 'omda_admin' THEN
        RAISE EXCEPTION 'Expected the local omda simulation database and migration owner';
    END IF;
END;
$$;

CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS app;
SELECT 'CREATE ROLE omda_app LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'omda_app') \gexec
ALTER ROLE omda_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
    PASSWORD :'app_password';
ALTER ROLE omda_app SET statement_timeout = '30s';

CREATE TABLE IF NOT EXISTS app.migration_history (
    migration_id text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT transaction_timestamp()
);

-- Read-only fixtures, not the v0.2 production event store.
CREATE TABLE IF NOT EXISTS app.simulation_baseline_events (
    event_id uuid PRIMARY KEY,
    payload jsonb NOT NULL,
    seeded_at timestamptz NOT NULL DEFAULT transaction_timestamp(),
    CHECK ((payload->>'eventId' = event_id::text
        AND payload->'schemaVersion' = '1'::jsonb
        AND payload->'channelCount' = '8'::jsonb
        AND jsonb_array_length(payload->'channels') = 8) IS TRUE)
);

CREATE TEMP TABLE fixtures ON COMMIT DROP AS
SELECT (payload->>'eventId')::uuid AS event_id, payload
FROM (VALUES (:'initial'::jsonb), (:'retest'::jsonb)) AS source(payload);

INSERT INTO app.simulation_baseline_events (event_id, payload)
SELECT event_id, payload FROM fixtures
ON CONFLICT (event_id) DO NOTHING;

-- Do not overwrite or silently accept a different payload under a known UUID.
DO $$
BEGIN
    IF (SELECT count(DISTINCT event_id) FROM fixtures) <> 2 OR EXISTS (
        SELECT event_id, payload FROM fixtures
        EXCEPT SELECT event_id, payload FROM app.simulation_baseline_events
    ) THEN
        RAISE EXCEPTION 'Simulation fixture ID or content conflict';
    END IF;
END;
$$;

INSERT INTO app.migration_history (migration_id) VALUES ('v0.1.001')
ON CONFLICT DO NOTHING;

REVOKE ALL ON DATABASE omda FROM PUBLIC, omda_app;
REVOKE ALL ON SCHEMA public, app FROM PUBLIC, omda_app;
REVOKE ALL ON app.migration_history, app.simulation_baseline_events FROM PUBLIC, omda_app;
GRANT CONNECT ON DATABASE omda TO omda_app;
GRANT USAGE ON SCHEMA app TO omda_app;
GRANT SELECT ON app.migration_history, app.simulation_baseline_events TO omda_app;
COMMIT;
