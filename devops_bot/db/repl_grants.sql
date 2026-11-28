-- Выполнить на Master ПОСЛЕ создания таблиц (init_db.py или вручную).
-- Замените repl_user на ваше имя роли из DB_REPL_USER, если оно другое.
GRANT USAGE ON SCHEMA public TO repl_user;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO repl_user;

-- Нужно, чтобы /get_repl_logs видел status из pg_stat_wal_receiver,
-- а не показывал «wal_receiver=нет данных».
GRANT pg_read_all_stats TO repl_user;
