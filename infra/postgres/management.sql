\set ON_ERROR_STOP on
\connect omda
\getenv service_password MGMT_PASSWORD
\getenv reader_password MGMT_READER_PASSWORD
SELECT pg_advisory_lock(730234916006);
SELECT format('CREATE ROLE %I LOGIN', n)
FROM (VALUES ('omda_mgmt'),('omda_mgmt_reader')) AS roles(n)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname=n) \gexec
ALTER ROLE omda_mgmt PASSWORD :'service_password';
ALTER ROLE omda_mgmt_reader PASSWORD :'reader_password';
SELECT 'CREATE DATABASE omda_mgmt' WHERE NOT EXISTS
 (SELECT FROM pg_database WHERE datname='omda_mgmt') \gexec
REVOKE ALL ON DATABASE omda_mgmt FROM PUBLIC;
GRANT CONNECT ON DATABASE omda_mgmt TO omda_mgmt,omda_mgmt_reader;
\connect omda_mgmt
BEGIN;
SELECT pg_advisory_xact_lock(730234916006);
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA IF NOT EXISTS mgmt;
CREATE TABLE IF NOT EXISTS mgmt.users(
 user_id uuid PRIMARY KEY DEFAULT gen_random_uuid(), username text NOT NULL UNIQUE,
 password_hash text NOT NULL, role text NOT NULL CHECK(role IN
 ('admin','process_engineer','quality_engineer','backend_dev','station_dev','maintenance','it_ops','simulator')),
 factory_id text NOT NULL DEFAULT 'SIM', line_id text NOT NULL DEFAULT 'L2',
 device_ids text[] NOT NULL DEFAULT '{}', disabled boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS mgmt.sessions(
 token_hash text PRIMARY KEY,user_id uuid NOT NULL REFERENCES mgmt.users,
 created_at timestamptz NOT NULL DEFAULT now(),expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS mgmt_sessions_user ON mgmt.sessions(user_id);
CREATE TABLE IF NOT EXISTS mgmt.rules(
 rule_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),kind text NOT NULL,
 scope jsonb NOT NULL,spec jsonb NOT NULL,version int NOT NULL CHECK(version>0),
 status text NOT NULL CHECK(status IN ('draft','pending','approved','active','retired')),
 created_by uuid NOT NULL REFERENCES mgmt.users,approved_by uuid REFERENCES mgmt.users,
 created_at timestamptz NOT NULL DEFAULT now(), effective_at timestamptz,
 supersedes uuid REFERENCES mgmt.rules, CHECK(created_by<>approved_by),
 UNIQUE(kind,scope,version)
);
CREATE UNIQUE INDEX IF NOT EXISTS active_rule_scope ON mgmt.rules(kind,scope) WHERE status='active';
CREATE TABLE IF NOT EXISTS mgmt.rule_events(
 event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),rule_id uuid NOT NULL REFERENCES mgmt.rules,
 action text NOT NULL,actor uuid NOT NULL REFERENCES mgmt.users,at timestamptz NOT NULL DEFAULT clock_timestamp(),
 detail jsonb NOT NULL DEFAULT '{}'
);
GRANT USAGE ON SCHEMA mgmt TO omda_mgmt,omda_mgmt_reader;
GRANT SELECT,INSERT,UPDATE ON mgmt.users,mgmt.rules TO omda_mgmt;
GRANT SELECT,INSERT,DELETE ON mgmt.sessions TO omda_mgmt;
GRANT SELECT,INSERT ON mgmt.rule_events TO omda_mgmt;
GRANT SELECT(user_id,username,role,factory_id,line_id,device_ids,disabled) ON mgmt.users TO omda_mgmt_reader;
GRANT SELECT ON mgmt.rules,mgmt.rule_events TO omda_mgmt_reader;
COMMIT;
