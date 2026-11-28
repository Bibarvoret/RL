FROM postgres:16-alpine
COPY master-entrypoint.sh /usr/local/bin/master-entrypoint.sh
COPY bootstrap-db.sh /usr/local/bin/bootstrap-db.sh
COPY schema.sql /docker-entrypoint-initdb.d/01_schema.sql
COPY test_data.sql /docker-entrypoint-initdb.d/02_test_data.sql
COPY 02_roles.sh /docker-entrypoint-initdb.d/03_roles.sh
COPY 03_pg_hba.sh /docker-entrypoint-initdb.d/04_pg_hba.sh
RUN chmod +x /usr/local/bin/master-entrypoint.sh /usr/local/bin/bootstrap-db.sh \
    /docker-entrypoint-initdb.d/03_roles.sh /docker-entrypoint-initdb.d/04_pg_hba.sh
ENTRYPOINT ["/usr/local/bin/master-entrypoint.sh"]
CMD ["postgres", "-c", "wal_level=replica", "-c", "max_wal_senders=5", \
     "-c", "max_replication_slots=5", "-c", "listen_addresses=*", \
     "-c", "logging_collector=on", "-c", "log_directory=/var/log/postgresql", \
     "-c", "log_file_mode=0644", "-c", "log_filename=postgresql-%Y-%m-%d_%H%M%S.log", \
     "-c", "log_replication_commands=on", "-c", "log_connections=on", \
     "-c", "log_line_prefix=%m [%p] %q%u@%d "]
