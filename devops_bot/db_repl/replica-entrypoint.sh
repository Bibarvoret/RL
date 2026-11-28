#!/bin/sh
set -eu

if [ ! -s "$PGDATA/PG_VERSION" ] || [ ! -f "$PGDATA/standby.signal" ]; then
  echo 'Ожидаю PostgreSQL Master...'
  rm -rf "$PGDATA"/*
  until PGPASSWORD="$DB_REPL_PASSWORD" pg_isready -h "$DB_HOST" -p 5432 -U repl_user >/dev/null 2>&1; do
    sleep 2
  done
  mkdir -p "$PGDATA" /var/log/postgresql
  chown -R postgres:postgres "$PGDATA" /var/log/postgresql
  su-exec postgres sh -c "PGPASSWORD=\"\$DB_REPL_PASSWORD\" pg_basebackup -h \"\$DB_HOST\" -p 5432 -U repl_user -D \"\$PGDATA\" -Fp -X stream -R -P"
  chown -R postgres:postgres "$PGDATA"
fi
mkdir -p /var/log/postgresql
chown postgres:postgres /var/log/postgresql
chmod 755 /var/log/postgresql
for log_file in /var/log/postgresql/*.log /var/log/postgresql/*.csv; do
  [ ! -f "$log_file" ] || chmod 644 "$log_file"
done
exec /usr/local/bin/docker-entrypoint.sh "$@"
