#!/bin/sh
set -eu
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v db_password="$DB_PASSWORD" -v repl_password="$DB_REPL_PASSWORD" \
  -v dbname="$POSTGRES_DB" <<'SQL'
CREATE ROLE db_bot LOGIN PASSWORD :'db_password';
CREATE ROLE repl_user LOGIN REPLICATION PASSWORD :'repl_password';
GRANT CONNECT ON DATABASE :"dbname" TO db_bot, repl_user;
GRANT USAGE ON SCHEMA public TO db_bot, repl_user;
GRANT SELECT, INSERT ON emails, phone_numbers TO db_bot;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO db_bot;
GRANT SELECT ON emails, phone_numbers TO repl_user;
GRANT pg_read_all_stats TO repl_user;
SQL
