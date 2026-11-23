-- SIRASA CLEAN-SCHEDULE-DEV-001
-- PERMANEN. HANYA jalankan SETELAH backup database format Custom berhasil dan sudah diverifikasi.
-- Ketika belum ada backup terverifikasi, pengaman berikut HARUS tetap BELUM.
-- Pastikan terhubung ke sirasa_db yang benar, dan aplikasi SIRASA ditutup.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '30s';
-- WAJIB ubah BELUM menjadi SUDAH_BACKUP hanya setelah file .backup benar-benar ada.
SET LOCAL sirasa.backup_confirmed = 'BELUM';
LOCK TABLE sirasa.weekly_schedules, sirasa.duty_assignments, sirasa.attendances
IN SHARE ROW EXCLUSIVE MODE;

DO $cleanup$
DECLARE
    v_database text;
    v_total bigint;
    v_hadir bigint;
    v_pengganti bigint;
    v_hadir_awal bigint;
    v_fk_total bigint;
    v_fk_aman bigint;
    v_deleted bigint;
    v_weekly_deleted bigint;
    v_linked_protected bigint;
BEGIN
    IF current_setting('sirasa.backup_confirmed', true) IS DISTINCT FROM 'SUDAH_BACKUP' THEN
        RAISE EXCEPTION 'BATAL: backup database belum dikonfirmasi. Buat dan verifikasi .backup terlebih dahulu.';
    END IF;
    v_database := current_database();
    IF v_database <> 'sirasa_db' THEN
        RAISE EXCEPTION 'BATAL: terhubung ke %, bukan sirasa_db', v_database;
    END IF;

    SELECT count(*), count(*) FILTER (WHERE EXISTS (
               SELECT 1 FROM sirasa.attendances a WHERE a.assignment_id = da.id)),
           count(*) FILTER (WHERE EXISTS (
               SELECT 1 FROM sirasa.duty_assignments p WHERE p.replaces_assignment_id = da.id))
    INTO v_total, v_hadir, v_pengganti
    FROM sirasa.duty_assignments da;
    SELECT count(*) INTO v_hadir_awal FROM sirasa.attendances;

    IF (v_total, v_hadir, v_pengganti) IS DISTINCT FROM (45::bigint, 7::bigint, 0::bigint) THEN
        RAISE EXCEPTION 'BATAL: data berubah (total %, terkait kehadiran %, dirujuk pengganti %); periksa ulang',
            v_total, v_hadir, v_pengganti;
    END IF;

    -- Pastikan TIDAK ada foreign key baru yang merujuk ke kedua tabel jadwal,
    -- dan aturan ON DELETE masih sama dengan hasil pemeriksaan pgAdmin.
    SELECT count(*), count(*) FILTER (WHERE
        (c.conrelid = 'sirasa.duty_assignments'::regclass
            AND c.confrelid = 'sirasa.weekly_schedules'::regclass
            AND c.conname = 'duty_assignments_weekly_schedule_id_fkey'
            AND c.confdeltype = 'n')
        OR (c.conrelid = 'sirasa.duty_assignments'::regclass
            AND c.confrelid = 'sirasa.duty_assignments'::regclass
            AND c.conname = 'duty_assignments_replaces_assignment_id_fkey'
            AND c.confdeltype = 'r')
        OR (c.conrelid = 'sirasa.attendances'::regclass
            AND c.confrelid = 'sirasa.duty_assignments'::regclass
            AND c.conname = 'attendances_assignment_id_fkey'
            AND c.confdeltype = 'r'))
    INTO v_fk_total, v_fk_aman
    FROM pg_constraint c
    WHERE c.contype = 'f'
      AND c.confrelid IN ('sirasa.duty_assignments'::regclass,
                          'sirasa.weekly_schedules'::regclass);

    IF v_fk_total <> 3 OR v_fk_aman <> 3 THEN
        RAISE EXCEPTION 'BATAL: relasi FK tidak sesuai hasil audit (total %, cocok %).',
            v_fk_total, v_fk_aman;
    END IF;

    SELECT count(*) INTO v_linked_protected
    FROM sirasa.duty_assignments da
    WHERE da.weekly_schedule_id IS NOT NULL
      AND EXISTS (SELECT 1 FROM sirasa.attendances a WHERE a.assignment_id=da.id);
    RAISE NOTICE 'Penugasan terlindungi dengan tautan pola mingguan: % (tautan akan SET NULL)', v_linked_protected;

    DELETE FROM sirasa.duty_assignments da
    WHERE NOT EXISTS (
        SELECT 1 FROM sirasa.attendances a WHERE a.assignment_id = da.id)
      AND NOT EXISTS (
        SELECT 1 FROM sirasa.duty_assignments p WHERE p.replaces_assignment_id = da.id);
    GET DIAGNOSTICS v_deleted = ROW_COUNT;
    IF v_deleted <> 38 THEN
        RAISE EXCEPTION 'BATAL: seharusnya 38 penugasan terhapus sementara, aktual %', v_deleted;
    END IF;

    DELETE FROM sirasa.weekly_schedules;
    GET DIAGNOSTICS v_weekly_deleted = ROW_COUNT;

    IF (SELECT count(*) FROM sirasa.duty_assignments) <> 7
       OR (SELECT count(*) FROM sirasa.weekly_schedules) <> 0
       OR (SELECT count(*) FROM sirasa.attendances) <> v_hadir_awal THEN
        RAISE EXCEPTION 'BATAL: pemeriksaan akhir gagal.';
    END IF;
    RAISE NOTICE 'PEMERIKSAAN OK: % penugasan dan % pola mingguan dihapus sementara; 7 penugasan terlindungi, % kehadiran tetap.',
        v_deleted, v_weekly_deleted, v_hadir_awal;
END;
$cleanup$;

-- Setelah pengaman lolos, perintah ini menyimpan penghapusan secara permanen.
COMMIT;

-- Hasil akhir. Jika transaksi gagal/rollback, angka akan berbeda dari target.
SELECT CASE WHEN (SELECT count(*) FROM sirasa.duty_assignments) = 7
              AND (SELECT count(*) FROM sirasa.weekly_schedules) = 0
            THEN 'HASIL SESUAI TARGET (periksa tab Messages juga)'
            ELSE 'BELUM SESUAI TARGET -- JANGAN LANJUT GENERATOR' END AS status,
       (SELECT count(*) FROM sirasa.duty_assignments) AS penugasan_tersisa,
       (SELECT count(*) FROM sirasa.weekly_schedules) AS jadwal_mingguan_tersisa,
       (SELECT count(*) FROM sirasa.attendances) AS kehadiran_tetap;
