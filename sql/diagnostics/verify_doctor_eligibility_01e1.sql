-- Metadata dan jumlah saja, tidak membaca password/hash.
BEGIN TRANSACTION READ ONLY;
SELECT current_database() AS database_aktif,
       count(*) FILTER (WHERE table_type='BASE TABLE') AS jumlah_tabel,
       count(*) FILTER (WHERE table_type='VIEW') AS jumlah_view
FROM information_schema.tables WHERE table_schema='sirasa';
SELECT column_name, data_type, is_nullable FROM information_schema.columns
WHERE table_schema='sirasa' AND table_name='doctor_clinic_eligibility'
ORDER BY ordinal_position;
SELECT conname, contype, pg_get_constraintdef(oid) AS definisi
FROM pg_constraint WHERE conrelid=to_regclass('sirasa.doctor_clinic_eligibility')
ORDER BY conname;
SELECT tgname, tgenabled FROM pg_trigger
WHERE tgrelid=to_regclass('sirasa.doctor_clinic_eligibility') AND NOT tgisinternal;
SELECT count(*) AS akun_petugas FROM sirasa.users;
SELECT count(*) AS penugasan_61_sampai_65 FROM sirasa.duty_assignments WHERE id BETWEEN 61 AND 65;
SELECT count(*) AS pemetaan_total, count(*) FILTER (WHERE is_active) AS pemetaan_aktif
FROM sirasa.doctor_clinic_eligibility;
COMMIT;
