-- SIRASA / SCHEDULE-DEMAND-001B / AUDIT DATABASE KHUSUS METADATA
-- READ-ONLY: hanya SELECT atas katalog PostgreSQL, bukan data pasien.
-- Jalankan di pgAdmin Query Tool pada DATABASE YANG AKAN DIREVIEW.
-- Tidak membuat, menghapus, atau memodifikasi objek/data.

-- A. Identitas database, keberadaan schema, dan versi PostgreSQL.
SELECT current_database() AS nama_database,
       current_setting('server_version') AS versi_postgresql,
       EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname='sirasa') AS schema_sirasa_ada;

-- B. Apakah tabel fondasi penjadwalan dan calon tabel baru sudah ada?
WITH target(nama) AS (
    VALUES ('users'), ('shifts'), ('counters'), ('clinics'), ('rooms'),
           ('weekly_schedules'), ('duty_assignments'), ('attendances'),
           ('clinic_sessions'), ('activity_logs'),
           ('operational_weekly_demands'), ('operational_day_overrides')
)
SELECT t.nama AS nama_objek,
       CASE c.relkind WHEN 'r' THEN 'tabel' WHEN 'p' THEN 'tabel_partisi'
                      WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized_view'
                      ELSE COALESCE(c.relkind::text, 'BELUM ADA') END AS jenis,
       (c.oid IS NOT NULL) AS ada_di_schema_sirasa
FROM target t
LEFT JOIN pg_catalog.pg_namespace n ON n.nspname='sirasa'
LEFT JOIN pg_catalog.pg_class c ON c.relnamespace=n.oid AND c.relname=t.nama
ORDER BY t.nama;

-- C. Kolom, tipe, nullability, dan default objek penjadwalan (bukan isi baris).
SELECT c.relname AS tabel, a.attnum AS urutan, a.attname AS kolom,
       pg_catalog.format_type(a.atttypid, a.atttypmod) AS tipe,
       a.attnotnull AS wajib,
       pg_catalog.pg_get_expr(d.adbin, d.adrelid) AS nilai_default
FROM pg_catalog.pg_namespace n
JOIN pg_catalog.pg_class c ON c.relnamespace=n.oid
JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
LEFT JOIN pg_catalog.pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
WHERE n.nspname='sirasa' AND c.relname IN
    ('shifts','weekly_schedules','duty_assignments','attendances',
     'clinic_sessions','operational_weekly_demands','operational_day_overrides')
  AND c.relkind IN ('r','p') AND a.attnum>0 AND NOT a.attisdropped
ORDER BY c.relname,a.attnum;

-- D. Constraints (PK, FK, CHECK, UNIQUE), indeks, dan trigger terkait.
SELECT c.relname AS tabel, 'CONSTRAINT' AS jenis,
       k.conname AS nama, pg_catalog.pg_get_constraintdef(k.oid) AS definisi
FROM pg_catalog.pg_namespace n
JOIN pg_catalog.pg_class c ON c.relnamespace=n.oid
JOIN pg_catalog.pg_constraint k ON k.conrelid=c.oid
WHERE n.nspname='sirasa' AND c.relname IN
    ('shifts','weekly_schedules','duty_assignments','attendances',
     'clinic_sessions','operational_weekly_demands','operational_day_overrides')
UNION ALL
SELECT i.tablename, 'INDEX', i.indexname, i.indexdef
FROM pg_catalog.pg_indexes i
WHERE i.schemaname='sirasa' AND i.tablename IN
    ('weekly_schedules','duty_assignments',
     'operational_weekly_demands','operational_day_overrides')
UNION ALL
SELECT c.relname, 'TRIGGER', t.tgname,
       pg_catalog.pg_get_triggerdef(t.oid)
FROM pg_catalog.pg_namespace n
JOIN pg_catalog.pg_class c ON c.relnamespace=n.oid
JOIN pg_catalog.pg_trigger t ON t.tgrelid=c.oid
WHERE n.nspname='sirasa' AND NOT t.tgisinternal
  AND c.relname IN ('weekly_schedules','duty_assignments',
                    'operational_weekly_demands','operational_day_overrides')
ORDER BY tabel, jenis, nama;

-- E. Hanya nama/parameter fungsi pendukung (tidak mengeksekusinya).
SELECT p.proname AS nama_fungsi,
       pg_catalog.pg_get_function_identity_arguments(p.oid) AS parameter,
       pg_catalog.pg_get_function_result(p.oid) AS hasil
FROM pg_catalog.pg_namespace n
JOIN pg_catalog.pg_proc p ON p.pronamespace=n.oid
WHERE n.nspname='sirasa'
  AND p.proname IN ('check_staff_role','validate_attendance',
                   'available_clinic_slots','validate_new_visit',
                   'issue_counter_ticket')
ORDER BY p.proname;
