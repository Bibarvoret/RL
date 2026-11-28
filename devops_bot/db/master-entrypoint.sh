#!/bin/sh
set -eu
# Named Docker volumes are initially root-owned; PostgreSQL runs as postgres.
mkdir -p /var/log/postgresql
chown -R postgres:postgres /var/log/postgresql
# Bot mounts this named volume read-only. Allow its unprivileged process to
# traverse the directory and read PostgreSQL logs; log_file_mode is also set
# to 0644 in Compose for newly created files.
chmod 755 /var/log/postgresql
for log_file in /var/log/postgresql/*.log /var/log/postgresql/*.csv; do
  [ ! -f "$log_file" ] || chmod 644 "$log_file"
done

# Init scripts run only for a fresh PGDATA. Ensure existing volumes also permit
# physical replication from the Compose network before starting PostgreSQL.
PGDATA_DIR=${PGDATA:-/var/lib/postgresql/data}
HBA_FILE="$PGDATA_DIR/pg_hba.conf"
REPL_RULE='host replication repl_user 172.16.0.0/12 scram-sha-256'
if [ -f "$HBA_FILE" ] && ! grep -Fqx "$REPL_RULE" "$HBA_FILE"; then
  printf '%s\n' "$REPL_RULE" >> "$HBA_FILE"
  chown postgres:postgres "$HBA_FILE"
  chmod 600 "$HBA_FILE"
fi

exec /usr/local/bin/docker-entrypoint.sh "$@"
