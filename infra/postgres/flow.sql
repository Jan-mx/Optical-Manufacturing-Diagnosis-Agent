\set ON_ERROR_STOP on
\getenv intake_password INTAKE_PASSWORD
\getenv publisher_password PUBLISHER_PASSWORD
\getenv mes_password MES_PASSWORD
\getenv qms_password QMS_PASSWORD

-- Dedicated local cluster. Database creation cannot run in a transaction.
SELECT pg_advisory_lock(730234916002);
SELECT format('CREATE ROLE %I LOGIN', role_name)
FROM (VALUES ('omda_intake'), ('omda_relay'), ('omda_mes'), ('omda_qms')) AS roles(role_name)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = role_name) \gexec
ALTER ROLE omda_intake PASSWORD :'intake_password';
ALTER ROLE omda_relay PASSWORD :'publisher_password';
ALTER ROLE omda_mes PASSWORD :'mes_password';
ALTER ROLE omda_qms PASSWORD :'qms_password';

SELECT format('CREATE DATABASE %I', db_name)
FROM (VALUES ('omda_intake'), ('omda_mes'), ('omda_qms')) AS dbs(db_name)
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = db_name) \gexec
REVOKE ALL ON DATABASE omda_intake, omda_mes, omda_qms FROM PUBLIC;
GRANT CONNECT ON DATABASE omda_intake TO omda_intake, omda_relay;
GRANT CONNECT ON DATABASE omda_mes TO omda_mes;
GRANT CONNECT ON DATABASE omda_qms TO omda_qms;

\connect omda_intake
BEGIN;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA IF NOT EXISTS intake;
CREATE TABLE IF NOT EXISTS intake.events (
    event_id uuid PRIMARY KEY,
    payload jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (event_id::text IS NOT DISTINCT FROM payload->>'eventId')
);
CREATE TABLE IF NOT EXISTS intake.attempts (
    event_id uuid NOT NULL REFERENCES intake.events,
    attempt_id uuid NOT NULL,
    device_id text NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('accepted','retry','conflict')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX IF NOT EXISTS attempt_identity ON intake.attempts(event_id,attempt_id);
CREATE TABLE IF NOT EXISTS intake.outbox (
    event_id uuid REFERENCES intake.events,
    destination text CHECK (destination IN ('mes','qms')),
    attempts integer NOT NULL DEFAULT 0,
    next_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    last_error text,
    PRIMARY KEY (event_id, destination)
);
CREATE INDEX IF NOT EXISTS ready_outbox ON intake.outbox(next_at) WHERE published_at IS NULL;
CREATE TABLE IF NOT EXISTS intake.deliveries (
    delivery_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id uuid NOT NULL,
    destination text NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('published','failed')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (event_id, destination) REFERENCES intake.outbox
);
CREATE INDEX IF NOT EXISTS deliveries_event ON intake.deliveries(event_id);
GRANT USAGE ON SCHEMA intake TO omda_intake, omda_relay;
GRANT SELECT, INSERT ON intake.events, intake.attempts, intake.outbox TO omda_intake;
GRANT SELECT ON intake.deliveries TO omda_intake;
GRANT SELECT ON intake.events, intake.outbox TO omda_relay;
GRANT UPDATE(attempts,next_at,published_at,last_error) ON intake.outbox TO omda_relay;
GRANT INSERT ON intake.deliveries TO omda_relay;
COMMIT;

\connect omda_mes
BEGIN;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA IF NOT EXISTS mes;
CREATE TABLE IF NOT EXISTS mes.events (
    event_id uuid PRIMARY KEY,
    payload jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','effective','history','disputed','review')),
    server_version bigint,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS mes_events_key ON mes.events
    ((payload->>'factoryId'),(payload->>'workOrderId'),(payload->>'productSN'),
     (payload->>'processCode'),(payload->>'routeVisit'));
CREATE TABLE IF NOT EXISTS mes.current_results (
    result_key text PRIMARY KEY,
    event_id uuid NOT NULL REFERENCES mes.events,
    server_version bigint NOT NULL CHECK (server_version > 0),
    disputed boolean NOT NULL DEFAULT false
);
GRANT USAGE ON SCHEMA mes TO omda_mes;
CREATE TABLE IF NOT EXISTS mes.transitions (
    event_id uuid NOT NULL REFERENCES mes.events,
    status text NOT NULL,
    server_version bigint,
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS transition_event ON mes.transitions(event_id,changed_at);
GRANT INSERT, SELECT ON mes.transitions TO omda_mes;
GRANT SELECT, INSERT ON mes.events, mes.current_results TO omda_mes;
GRANT UPDATE(status,server_version) ON mes.events TO omda_mes;
GRANT UPDATE(event_id,server_version,disputed) ON mes.current_results TO omda_mes;
COMMIT;

\connect omda_qms
BEGIN;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA IF NOT EXISTS qms;
CREATE TABLE IF NOT EXISTS qms.events (
    event_id uuid PRIMARY KEY,
    payload jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS qms.readings (
    event_id uuid REFERENCES qms.events,
    channel smallint CHECK (channel BETWEEN 1 AND 8),
    metric text NOT NULL,
    sample_no integer NOT NULL,
    value_text text NOT NULL,
    unit text NOT NULL,
    PRIMARY KEY(event_id,channel,metric,sample_no)
);
CREATE INDEX IF NOT EXISTS qms_history ON qms.events ((payload->>'productSN'),received_at);
GRANT USAGE ON SCHEMA qms TO omda_qms;
GRANT SELECT, INSERT ON qms.events, qms.readings TO omda_qms;
COMMIT;
