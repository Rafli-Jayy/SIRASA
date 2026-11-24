-- SIRASA / STAFF-AVAIL-02B / READ-ONLY PASCA MIGRASI
SELECT current_database() AS database_aktif,
       to_regclass('sirasa.staff_unavailability') AS tabel_02b,
       EXISTS (
           SELECT 1 FROM pg_constraint
           WHERE conrelid='sirasa.staff_unavailability'::regclass
             AND conname='ex_staff_unavailability_active_period' AND convalidated
       ) AS anti_bentrok_aktif,
       EXISTS (
           SELECT 1 FROM pg_constraint
           WHERE conrelid='sirasa.staff_unavailability'::regclass
             AND conname='ck_staff_unavailability_period' AND convalidated
       ) AS validasi_periode,
       EXISTS (
           SELECT 1 FROM pg_constraint
           WHERE conrelid='sirasa.staff_unavailability'::regclass
             AND conname='ck_staff_unavailability_revocation' AND convalidated
       ) AS validasi_pencabutan,
       to_regclass('sirasa.ix_staff_unavailability_active_lookup') IS NOT NULL AS indeks_lookup,
       to_regclass('sirasa.ix_staff_unavailability_staff') IS NOT NULL AS indeks_petugas;

SELECT COUNT(*) AS jumlah_pengecualian
FROM sirasa.staff_unavailability;
