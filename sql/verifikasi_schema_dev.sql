-- SIRASA DB-SETUP-001: hanya SELECT, aman untuk verifikasi read-only.
-- Jalankan di sirasa_db setelah schema_current.sql (dan sebelum seed pun boleh).
SELECT
  (SELECT count(*) FROM information_schema.tables
    WHERE table_schema = 'sirasa' AND table_type = 'BASE TABLE') AS tabel,
  (SELECT count(*) FROM information_schema.views
    WHERE table_schema = 'sirasa') AS views,
  (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'sirasa') AS functions,
  (SELECT count(*) FROM pg_trigger tg JOIN pg_class c ON c.oid = tg.tgrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'sirasa' AND NOT tg.tgisinternal) AS triggers;
-- Ekspektasi: tabel=25, views=4, functions=13, triggers=11.

SELECT table_name FROM information_schema.tables
 WHERE table_schema = 'sirasa' AND table_type = 'BASE TABLE'
 ORDER BY table_name;

-- Pastikan fungsi penerbit tiket Loket dan voice ada.
SELECT to_regprocedure('sirasa.issue_counter_ticket(character varying,bigint,bigint)') IS NOT NULL
    AS fungsi_issue_counter_ticket_ada;
SELECT to_regclass('sirasa.voice_settings') IS NOT NULL AS voice_settings_ada,
       to_regclass('sirasa.voice_test_requests') IS NOT NULL AS voice_test_requests_ada;
