#!/bin/sh
# Creates the NON-superuser runtime role. Superusers bypass Row Level Security, so the API must
# never connect as one. Tables are created later by Alembic (run as the owner/admin role); default
# privileges below grant the runtime role DML access to them.
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
  CREATE EXTENSION IF NOT EXISTS vector;
  CREATE ROLE eka_app LOGIN PASSWORD '${APP_DB_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
  GRANT CONNECT ON DATABASE "$POSTGRES_DB" TO eka_app;
  GRANT USAGE ON SCHEMA public TO eka_app;
  ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eka_app;
  ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO eka_app;
EOSQL
