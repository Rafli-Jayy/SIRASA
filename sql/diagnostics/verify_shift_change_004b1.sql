-- Diagnosis saja. Jalankan pada sirasa_db. Tidak ada migrasi maupun perubahan data.
BEGIN TRANSACTION READ ONLY;
SELECT d.id AS daily_id, d.work_date AS tanggal, s.name AS shift,
       d.shift_index AS indeks, d.start_time AS mulai, d.end_time AS selesai,
       d.status, p.status AS periode,
       (d.start_time IS DISTINCT FROM s.start_time OR d.end_time IS DISTINCT FROM s.end_time) AS jam_berbeda_dari_master
FROM sirasa.daily_shifts d
JOIN sirasa.shifts s ON s.id=d.shift_id
JOIN sirasa.scheduling_periods p ON p.id=d.period_id
WHERE d.work_date >= (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
ORDER BY d.work_date,d.start_time,d.id;

-- Kandidat fungsi yang harus diperiksa sebelum jam khusus dapat disimpan.
-- Pencarian tekstual, bukan jaminan daftar dependensi lengkap.
SELECT p.proname AS fungsi, pg_get_function_identity_arguments(p.oid) AS argumen
FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
WHERE n.nspname='sirasa' AND p.prokind='f'
  AND p.prosrc ~* '\m(shifts|start_time|end_time)\M'
ORDER BY p.proname;
ROLLBACK;
