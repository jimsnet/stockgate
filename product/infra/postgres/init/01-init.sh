#!/bin/sh
# Runs once on first start of an empty data volume (docker-entrypoint-initdb.d).
# One Postgres instance (decision Q13):
#   wms       -> application data; per-service roles + schemas are created by the `db-roles` job
#   keycloak  -> Keycloak's own database, owned by its own role (not the superuser)
set -e

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<EOSQL
CREATE ROLE "${KEYCLOAK_DB_USER}" LOGIN PASSWORD '${KEYCLOAK_DB_PASSWORD}';
CREATE DATABASE keycloak OWNER "${KEYCLOAK_DB_USER}";

CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Nothing is reachable by default; roles are granted explicitly.
REVOKE ALL ON DATABASE "${POSTGRES_DB}" FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
EOSQL
