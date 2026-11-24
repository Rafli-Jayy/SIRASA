-- SIRASA / STAFF-AVAIL-02B / BACA METADATA SAJA
-- Boleh dijalankan sebelum ACC pemasangan. Tanpa perubahan database.
SELECT current_database() AS database_aktif,
       to_regnamespace('sirasa') IS NOT NULL AS schema_ada,
       to_regclass('sirasa.users') IS NOT NULL AS users_ada,
       to_regclass('sirasa.duty_assignments') IS NOT NULL AS penugasan_ada,
       to_regclass('sirasa.attendances') IS NOT NULL AS absensi_ada,
       to_regclass('sirasa.activity_logs') IS NOT NULL AS audit_log_ada,
       to_regclass('sirasa.operational_weekly_demands') IS NOT NULL AS pola_01b_ada,
       to_regclass('sirasa.operational_day_overrides') IS NOT NULL AS override_01b_ada,
       EXISTS(SELECT 1 FROM pg_extension WHERE extname = 'btree_gist') AS btree_gist_aktif,
       to_regclass('sirasa.staff_unavailability') IS NULL AS tabel_02b_belum_ada;

SELECT table_name, column_name, data_type, is_nullable
FROM information_schema.columns
WHERE table_schema='sirasa' AND table_name IN ('users','shifts','duty_assignments','activity_logs')
  AND column_name IN ('id','role','is_active','work_date','user_id','shift_id','status','start_time','end_time','actor_user_id','action','entity_name','entity_id','reason')
ORDER BY table_name, ordinal_position;
