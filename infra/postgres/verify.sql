\set ON_ERROR_STOP on

DO $$
DECLARE
    relation regclass;
BEGIN
    IF ('[0,0]'::vector <-> '[3,4]'::vector) <> 5 THEN
        RAISE EXCEPTION 'pgvector distance check failed';
    END IF;
    IF NOT EXISTS (SELECT FROM app.migration_history WHERE migration_id = 'v0.1.001') THEN
        RAISE EXCEPTION 'Missing migration record';
    END IF;

    IF (SELECT count(*) FROM app.simulation_baseline_events
        WHERE event_id IN ('531079f2-70b7-4cea-99c3-d40979fd25b9', '294a0cba-96f6-44d1-b710-f9ffb463daae')
          AND jsonb_path_query_array(payload, '$.channels[*].channel') = '[1,2,3,4,5,6,7,8]'::jsonb
    ) <> 2 THEN
        RAISE EXCEPTION 'Expected two complete eight-channel fixtures';
    END IF;

    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'omda_app' AND
        (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls))
        OR NOT has_database_privilege('omda_app', current_database(), 'CONNECT')
        OR has_database_privilege('omda_app', current_database(), 'CREATE,TEMP')
        OR NOT has_schema_privilege('omda_app', 'app', 'USAGE')
        OR has_schema_privilege('omda_app', 'app', 'CREATE')
        OR has_schema_privilege('omda_app', 'public', 'USAGE,CREATE') THEN
        RAISE EXCEPTION 'Unexpected omda_app privileges';
    END IF;
    FOREACH relation IN ARRAY ARRAY['app.migration_history'::regclass, 'app.simulation_baseline_events'::regclass]
    LOOP
        IF NOT has_table_privilege('omda_app', relation, 'SELECT')
            OR has_table_privilege('omda_app', relation, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') THEN
            RAISE EXCEPTION 'Expected read-only access on %', relation;
        END IF;
    END LOOP;
END;
$$;
