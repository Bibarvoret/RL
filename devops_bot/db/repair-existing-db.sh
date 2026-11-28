#!/bin/sh
# Run inside the master container when its PGDATA volume already exists but
# one-time init scripts were interrupted/skipped.
set -eu
DB_NAME=${POSTGRES_DB:-practice_db}

if ! psql -U postgres -d postgres -Atqc "SELECT 1 FROM pg_database WHERE datname = '$DB_NAME'" | grep -q 1; then
  createdb -U postgres "$DB_NAME"
fi

psql -U postgres -d postgres \
  -v db_password="$DB_PASSWORD" \
  -v repl_password="$DB_REPL_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE db_bot LOGIN PASSWORD %L', :'db_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'db_bot')
\gexec
ALTER ROLE db_bot WITH LOGIN PASSWORD :'db_password';

SELECT format('CREATE ROLE repl_user LOGIN REPLICATION PASSWORD %L', :'repl_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'repl_user')
\gexec
ALTER ROLE repl_user WITH LOGIN REPLICATION PASSWORD :'repl_password';
GRANT pg_read_all_stats TO repl_user;
SQL

psql -U postgres -d "$DB_NAME" -v dbname="$DB_NAME" <<'SQL'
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
GRANT CONNECT ON DATABASE :"dbname" TO db_bot, repl_user;
GRANT USAGE ON SCHEMA public TO db_bot, repl_user;
GRANT SELECT, INSERT ON emails, phone_numbers TO db_bot;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO db_bot;
GRANT SELECT ON emails, phone_numbers TO repl_user;
SQL

echo "DB roles and schema repaired for database: $DB_NAME"
