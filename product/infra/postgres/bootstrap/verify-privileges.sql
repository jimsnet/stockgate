-- Verifies the per-service database privilege model. Run as the Postgres superuser; prints PASS or the violations.
--   Get-Content infra/postgres/bootstrap/verify-privileges.sql | docker compose exec -T postgres psql -U $POSTGRES_USER -d wms -f -
--
-- Rules checked:
--   1. A service's app role has no access (USAGE) to any other service's schema (the worker may see all schemas).
--   2. No app role can create objects (DDL) in any schema; only owner roles run migrations.
--   3. The worker can SELECT/UPDATE/DELETE every outbox (but not INSERT) and read nothing else.
--   4. Roles' search_path is "<schema>, public".
WITH svc(name) AS (
    VALUES ('platform'), ('catalog'), ('inventory'), ('workflow'), ('commerce'), ('qr'), ('notification')
), violations AS (
    SELECT format('%s app role can use schema %s', a.name, b.name) AS violation
    FROM svc a CROSS JOIN (SELECT name FROM svc UNION ALL SELECT 'worker') b
    WHERE a.name <> b.name AND has_schema_privilege('wms_' || a.name || '_app', b.name, 'USAGE')

    UNION ALL
    SELECT format('%s app role can CREATE in schema %s', a.name, b.name)
    FROM (SELECT name FROM svc UNION ALL SELECT 'worker') a
    CROSS JOIN (SELECT name FROM svc UNION ALL SELECT 'worker') b
    WHERE has_schema_privilege('wms_' || a.name || '_app', b.name, 'CREATE')

    UNION ALL
    SELECT format('worker lacks %s on %s.outbox', p.priv, o.schemaname)
    FROM pg_tables o CROSS JOIN (VALUES ('SELECT'), ('UPDATE'), ('DELETE')) AS p(priv)
    WHERE o.tablename = 'outbox'
      AND NOT has_table_privilege('wms_worker_app', format('%I.%I', o.schemaname, o.tablename), p.priv)

    UNION ALL
    SELECT format('worker can INSERT into %s.outbox', o.schemaname)
    FROM pg_tables o
    WHERE o.tablename = 'outbox'
      AND has_table_privilege('wms_worker_app', format('%I.%I', o.schemaname, o.tablename), 'INSERT')

    UNION ALL
    SELECT format('worker can read %s.%s', t.schemaname, t.tablename)
    FROM pg_tables t
    WHERE t.schemaname IN (SELECT name FROM svc) AND t.tablename NOT IN ('outbox', 'alembic_version')
      AND has_table_privilege('wms_worker_app', format('%I.%I', t.schemaname, t.tablename), 'SELECT')

    UNION ALL
    SELECT format('%s has unexpected search_path %s', r.rolname, s.setconfig)
    FROM pg_roles r
    JOIN pg_db_role_setting s ON s.setrole = r.oid
    WHERE r.rolname ~ '^wms_(platform|catalog|inventory|workflow|commerce|qr|notification|worker)_(app|owner)$'
      AND s.setconfig::text NOT LIKE format('{"search_path=%s, public"}', split_part(r.rolname, '_', 2))
)
SELECT CASE WHEN count(*) = 0 THEN 'PASS: all privilege checks hold' ELSE 'FAIL' END AS result,
       coalesce(string_agg(violation, E'\n'), '') AS violations
FROM violations;
