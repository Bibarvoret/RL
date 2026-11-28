#!/bin/sh
set -eu
# Docker bridge CIDR can vary; restrict this rule to the private Compose network
# in production, or provide a narrower CIDR here.
echo 'host replication repl_user 172.16.0.0/12 scram-sha-256' >> "$PGDATA/pg_hba.conf"
