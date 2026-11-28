#!/bin/sh
# Idempotent Compose one-shot: creates/repairs app database, roles and grants.
set -eu

: "${DB_HOST:=master}"
: "${POSTGRES_DB:=practice_db}"
: "${POSTGRES_USER:=postgres}"
: "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD is required}"
: "${DB_PASSWORD:?DB_PASSWORD is required}"
: "${DB_REPL_PASSWORD:?DB_REPL_PASSWORD is required}"

export PGPASSWORD="$POSTGRES_PASSWORD"
until pg_isready -h "$DB_HOST" -p 5432 -U "$POSTGRES_USER" -d postgres >/dev/null 2>&1; do
  echo "Waiting for PostgreSQL at $DB_HOST..."
  sleep 2
done

psql -v ON_ERROR_STOP=1 -h "$DB_HOST" -p 5432 -U "$POSTGRES_USER" -d postgres \
  -v dbname="$POSTGRES_DB" \
  -v db_password="$DB_PASSWORD" \
  -v repl_password="$DB_REPL_PASSWORD" <<'SQL'
SELECT format('CREATE DATABASE %I', :'dbname')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'dbname')
\gexec

SELECT format('CREATE ROLE db_bot LOGIN PASSWORD %L', :'db_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'db_bot')
\gexec
ALTER ROLE db_bot WITH LOGIN PASSWORD :'db_password';

SELECT format('CREATE ROLE repl_user LOGIN REPLICATION PASSWORD %L', :'repl_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'repl_user')
\gexec
ALTER ROLE repl_user WITH LOGIN REPLICATION PASSWORD :'repl_password';
GRANT pg_read_all_stats TO repl_user;
GRANT CONNECT ON DATABASE :"dbname" TO db_bot, repl_user;
SQL

psql -v ON_ERROR_STOP=1 -h "$DB_HOST" -p 5432 -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<'SQL'
CREATE TABLE IF NOT EXISTS emails (
    id SERIAL PRIMARY KEY,
    email TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS phone_numbers (
    id SERIAL PRIMARY KEY,
    phone_number TEXT NOT NULL UNIQUE
);
INSERT INTO emails (email) VALUES ('alice@example.com'), ('bob@example.com')
ON CONFLICT (email) DO NOTHING;
INSERT INTO phone_numbers (phone_number) VALUES ('8 900 123 45 67'), ('+7-900-765-43-21')
ON CONFLICT (phone_number) DO NOTHING;
GRANT USAGE ON SCHEMA public TO db_bot, repl_user;
GRANT SELECT, INSERT ON emails, phone_numbers TO db_bot;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO db_bot;
GRANT SELECT ON emails, phone_numbers TO repl_user;
SQL

echo "Database bootstrap completed: $POSTGRES_DB"
