-- SIRASA / TAHAP 00 / AUDIT DB SCHEDULING
-- READ ONLY: menginspeksi metadata objek saja; tidak membaca data pasien.
-- Jalankan di pgAdmin Query Tool pada database SIRASA yang ingin diaudit.
-- TIDAK ADA DDL / INSERT / UPDATE / DELETE / RESET.

WITH targets(name) AS (
  VALUES ('shifts'),('weekly_schedules'),('duty_assignments'),
         ('attendances'),('clinic_sessions'),('users'),
         ('counters'),('clinics'),('rooms'),('queue_entries'),
         ('counter_services'),('visits'),('examinations')
), matched AS (
  SELECT targets.name, cls.oid AS relation_oid
  FROM targets
  LEFT JOIN pg_catalog.pg_namespace ns ON ns.nspname = 'sirasa'
  LEFT JOIN pg_catalog.pg_class cls
    ON cls.relnamespace = ns.oid AND cls.relname = targets.name
       AND cls.relkind IN ('r','p')
)
SELECT name AS nama_tabel,
       (relation_oid IS NOT NULL) AS ada,
       COALESCE((SELECT jsonb_agg(jsonb_build_object(
            'nama', a.attname, 'tipe', pg_catalog.format_type(a.atttypid, a.atttypmod),
            'wajib', a.attnotnull) ORDER BY a.attnum)
         FROM pg_catalog.pg_attribute a
         WHERE a.attrelid = m.relation_oid AND a.attnum > 0 AND NOT a.attisdropped),
         '[]'::jsonb) AS kolom,
       COALESCE((SELECT jsonb_agg(jsonb_build_object(
            'nama', c.conname, 'definisi', pg_catalog.pg_get_constraintdef(c.oid))
            ORDER BY c.conname)
         FROM pg_catalog.pg_constraint c WHERE c.conrelid=m.relation_oid),
         '[]'::jsonb) AS constraints,
       COALESCE((SELECT jsonb_agg(jsonb_build_object(
            'nama', i.indexname, 'definisi', i.indexdef) ORDER BY i.indexname)
         FROM pg_catalog.pg_indexes i
         WHERE i.schemaname='sirasa' AND i.tablename=m.name),
         '[]'::jsonb) AS indexes,
       COALESCE((SELECT jsonb_agg(t.tgname ORDER BY t.tgname)
         FROM pg_catalog.pg_trigger t
         WHERE t.tgrelid=m.relation_oid AND NOT t.tgisinternal),
         '[]'::jsonb) AS triggers
FROM matched m
ORDER BY name;

-- Fungsi yang penting untuk kontrak sesi Dokter dan penerbitan tiket.
SELECT p.proname AS nama_fungsi,
       pg_catalog.pg_get_function_identity_arguments(p.oid) AS parameter,
       pg_catalog.pg_get_function_result(p.oid) AS hasil
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='sirasa'
  AND p.proname IN (
       'available_clinic_slots','issue_counter_ticket','validate_new_visit',
       'validate_attendance','guard_active_work_on_checkout',
       'finish_loket_and_enter_poli')
ORDER BY p.proname;
