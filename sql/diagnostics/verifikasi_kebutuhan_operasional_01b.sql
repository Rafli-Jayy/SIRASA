-- SIRASA-01B / VERIFIKASI READ-ONLY. JANGAN anggap verifikasi sebagai tes transaksi.
SELECT current_database() AS database_aktif,
       to_regclass('sirasa.operational_weekly_demands') AS tabel_pola,
       to_regclass('sirasa.operational_day_overrides') AS tabel_override,
       EXISTS (SELECT 1 FROM pg_extension WHERE extname='btree_gist') AS btree_gist_terpasang;
SELECT c.relname AS tabel, k.conname AS constraint, pg_get_constraintdef(k.oid) AS definisi
FROM pg_constraint k
JOIN pg_class c ON c.oid=k.conrelid
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='sirasa' AND c.relname IN ('operational_weekly_demands','operational_day_overrides')
ORDER BY c.relname,k.conname;
SELECT schemaname,tablename,indexname FROM pg_indexes
WHERE schemaname='sirasa' AND tablename IN ('operational_weekly_demands','operational_day_overrides')
ORDER BY tablename,indexname;
-- Hitung baris saja, bukan isi data (tabel baru normalnya nol):
SELECT 'operational_weekly_demands' AS tabel, count(*) AS total
FROM sirasa.operational_weekly_demands
UNION ALL
SELECT 'operational_day_overrides',count(*)
FROM sirasa.operational_day_overrides;
