FROM postgres:16-alpine
COPY replica-entrypoint.sh /usr/local/bin/replica-entrypoint.sh
RUN chmod +x /usr/local/bin/replica-entrypoint.sh
ENTRYPOINT ["/usr/local/bin/replica-entrypoint.sh"]
CMD ["postgres", "-c", "hot_standby=on", "-c", "listen_addresses=*", \
     "-c", "logging_collector=on", "-c", "log_directory=/var/log/postgresql", \
     "-c", "log_file_mode=0644", "-c", "log_filename=postgresql-%Y-%m-%d_%H%M%S.log", \
     "-c", "log_line_prefix=%m [%p] %q%u@%d "]
