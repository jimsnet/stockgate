-- Ad-hoc verification of the platform schema privilege model (run as the Postgres superuser).
--   docker compose exec -T postgres psql -U $POSTGRES_USER -d wms -f - < infra/postgres/bootstrap/verify-platform.sql
\set ON_ERROR_STOP off
SELECT 'owner of platform tables' AS check, tableowner, count(*) FROM pg_tables WHERE schemaname = 'platform' GROUP BY tableowner;
SELECT 'search_path (app)' AS check, setconfig FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole WHERE r.rolname = 'wms_platform_app';

SELECT 'app DML on tenants' AS check, has_table_privilege('wms_platform_app', 'platform.tenants', 'SELECT,INSERT,UPDATE,DELETE') AS ok;
SELECT 'app cannot DDL (create in schema)' AS check, NOT has_schema_privilege('wms_platform_app', 'platform', 'CREATE') AS ok;
SELECT 'worker can read outbox' AS check, has_table_privilege('wms_worker_app', 'platform.outbox', 'SELECT,UPDATE,DELETE') AS ok;
SELECT 'worker cannot insert outbox' AS check, NOT has_table_privilege('wms_worker_app', 'platform.outbox', 'INSERT') AS ok;
SELECT 'worker cannot read tenants' AS check, NOT has_table_privilege('wms_worker_app', 'platform.tenants', 'SELECT') AS ok;
SELECT 'catalog app cannot read platform' AS check, NOT has_table_privilege('wms_catalog_app', 'platform.tenants', 'SELECT') AS ok;
SELECT 'catalog app has no schema usage' AS check, NOT has_schema_privilege('wms_catalog_app', 'platform', 'USAGE') AS ok;
