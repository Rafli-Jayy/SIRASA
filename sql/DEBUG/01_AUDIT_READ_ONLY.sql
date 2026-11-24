-- SIRASA DEV-RESET-002 / TAHAP 1: AUDIT READ-ONLY
-- Tidak ada perubahan data. Jalankan di Query Tool database sirasa_db.
BEGIN TRANSACTION READ ONLY;
SELECT current_database() AS database_terhubung,
       current_user AS pengguna_postgres,
       clock_timestamp() AT TIME ZONE 'Asia/Jakarta' AS waktu_wib;

WITH nama(n) AS (VALUES
  ('weekly_schedules'), ('duty_assignments'), ('attendances'),
  ('patients'), ('clinic_sessions'), ('daily_ticket_sequences'),
  ('tickets'), ('queue_entries'), ('counter_services'), ('visits'),
  ('call_events'), ('tts_events'), ('examinations'), ('exam_transfers'),
  ('voice_test_requests')
)
SELECT n AS tabel_calon_direset,
       to_regclass(format('sirasa.%I', n)) IS NOT NULL AS tersedia
FROM nama ORDER BY n;

-- Pastikan tidak ada FK dari tabel yang dipertahankan menuju tabel yang hendak direset.
WITH target(n) AS (VALUES
  ('weekly_schedules'), ('duty_assignments'), ('attendances'),
  ('patients'), ('clinic_sessions'), ('daily_ticket_sequences'),
  ('tickets'), ('queue_entries'), ('counter_services'), ('visits'),
  ('call_events'), ('tts_events'), ('examinations'), ('exam_transfers'),
  ('voice_test_requests')
), target_oid AS (
  SELECT to_regclass(format('sirasa.%I', n)) AS oid FROM target
)
SELECT c.conname AS constraint_fk,
       c.conrelid::regclass AS tabel_anak,
       c.confrelid::regclass AS tabel_induk,
       pg_get_constraintdef(c.oid) AS aturan_fk
FROM pg_constraint c
WHERE c.contype='f'
  AND c.confrelid IN (SELECT oid FROM target_oid)
  AND c.conrelid NOT IN (SELECT oid FROM target_oid)
ORDER BY tabel_induk, tabel_anak;
-- Idealnya 0 baris. Bila ada, STOP dan evaluasi relasinya.

DO $audit$
DECLARE
  t text;
  n bigint;
  daftar text[] := ARRAY[
    'weekly_schedules','duty_assignments','attendances',
    'patients','clinic_sessions','daily_ticket_sequences',
    'tickets','queue_entries','counter_services','visits',
    'call_events','tts_events','examinations','exam_transfers',
    'voice_test_requests'
  ];
BEGIN
  IF current_database() <> 'sirasa_db' THEN
    RAISE EXCEPTION 'BATAL: database bukan sirasa_db.';
  END IF;
  FOREACH t IN ARRAY daftar LOOP
    IF to_regclass(format('sirasa.%I', t)) IS NOT NULL THEN
      EXECUTE format('SELECT count(*) FROM sirasa.%I', t) INTO n;
      RAISE NOTICE 'CALON RESET % = % baris', t, n;
    ELSE
      RAISE NOTICE 'TABEL TIDAK ADA (opsional bila voice): %', t;
    END IF;
  END LOOP;
  RAISE NOTICE 'TABEL DIPERTAHANKAN: users, shifts, counters, clinics, rooms, ticket_stations, queue_controls, display_terminals, voice_settings, activity_logs';
END;
$audit$;
COMMIT;
