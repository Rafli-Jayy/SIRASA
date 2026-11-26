-- Read-only. Select sirasa_db first. Run entire file.
BEGIN READ ONLY;
SELECT current_database() AS database_name, current_schema() AS current_schema;
SELECT COUNT(*) AS total_tabel FROM information_schema.tables
WHERE table_schema = 'sirasa' AND table_type = 'BASE TABLE';
SELECT table_name, column_name, data_type, is_nullable
FROM information_schema.columns WHERE table_schema = 'sirasa'
AND table_name IN ('scheduling_periods','daily_shifts') ORDER BY table_name, ordinal_position;
SELECT c.conrelid::regclass AS tabel, c.conname AS constraint_name, pg_get_constraintdef(c.oid) AS definisi
FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace
WHERE n.nspname = 'sirasa' AND t.relname IN ('scheduling_periods','daily_shifts') ORDER BY 1,2;
SELECT event_object_table, trigger_name, event_manipulation FROM information_schema.triggers
WHERE trigger_schema = 'sirasa' AND event_object_table IN ('scheduling_periods','daily_shifts') ORDER BY 1,2,3;
SELECT 'scheduling_periods' AS tabel, COUNT(*) AS jumlah FROM sirasa.scheduling_periods
UNION ALL SELECT 'daily_shifts', COUNT(*) FROM sirasa.daily_shifts
UNION ALL SELECT 'users', COUNT(*) FROM sirasa.users
UNION ALL SELECT 'duty_assignments', COUNT(*) FROM sirasa.duty_assignments
UNION ALL SELECT 'staff_unavailability', COUNT(*) FROM sirasa.staff_unavailability
UNION ALL SELECT 'doctor_clinic_eligibility', COUNT(*) FROM sirasa.doctor_clinic_eligibility
UNION ALL SELECT 'operational_day_overrides', COUNT(*) FROM sirasa.operational_day_overrides;
COMMIT;
