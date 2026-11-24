-- SIRASA DEV-RESET-002 / RESET PERMANEN: hanya bila token disetujui
-- HANYA untuk database sirasa_db berisi DATA UJI FIKTIF.
-- Hentikan aplikasi/voice worker dan ambil backup Custom penuh sebelumnya.
-- Tidak mengubah skema, trigger, akun, fasilitas, shift, pengaturan voice, atau audit.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
-- Pengaman. File permanen harus dikonfirmasi SECARA MANUAL setelah backup.
SET LOCAL sirasa.dev_reset_confirmation = 'SUDAH_BACKUP_DAN_SETUJU_RESET';

DO $reset$
DECLARE
    tables_to_reset text[] := ARRAY[
        'weekly_schedules',
        'duty_assignments',
        'attendances',
        'patients',
        'clinic_sessions',
        'daily_ticket_sequences',
        'tickets',
        'queue_entries',
        'counter_services',
        'visits',
        'call_events',
        'tts_events',
        'examinations',
        'exam_transfers'
    ];
    table_name text;
    amount bigint;
    object_names text;
    unexpected text;
BEGIN
    IF current_database() <> 'sirasa_db' THEN
        RAISE EXCEPTION 'BATAL: database aktif %, harus sirasa_db.', current_database();
    END IF;
    IF current_setting('sirasa.dev_reset_confirmation', true) <> 'SUDAH_BACKUP_DAN_SETUJU_RESET' THEN
        RAISE EXCEPTION 'BATAL: konfirmasi reset/backup belum diberikan. Baca PANDUAN.md.';
    END IF;
    -- Tabel voice test adalah opsional (tergantung migrasi lokal).
    IF to_regclass('sirasa.voice_test_requests') IS NOT NULL THEN
        tables_to_reset := array_append(tables_to_reset, 'voice_test_requests');
    END IF;
    FOREACH table_name IN ARRAY tables_to_reset LOOP
        IF to_regclass(format('sirasa.%I', table_name)) IS NULL THEN
            RAISE EXCEPTION 'BATAL: tabel sirasa.% tidak ada. Skema lokal harus diperiksa.', table_name;
        END IF;
    END LOOP;
    -- FK dari tabel yang dipertahankan ke tabel target harus nihil.
    -- Jika ditemukan tabel baru/migrasi lain yang bergantung, BATAL; tidak pakai CASCADE.
    SELECT string_agg(c.conrelid::regclass::text || ' -> ' ||
                      c.confrelid::regclass::text || ' (' || c.conname || ')', '; ')
      INTO unexpected
      FROM pg_constraint c
     WHERE c.contype='f'
       AND c.confrelid IN (
           SELECT to_regclass(format('sirasa.%I', x))
           FROM unnest(tables_to_reset) AS x
       )
       AND c.conrelid NOT IN (
           SELECT to_regclass(format('sirasa.%I', x))
           FROM unnest(tables_to_reset) AS x
       );
    IF unexpected IS NOT NULL THEN
        RAISE EXCEPTION 'BATAL: ditemukan FK dari tabel yang tidak direset: %', unexpected;
    END IF;
    FOREACH table_name IN ARRAY tables_to_reset LOOP
        EXECUTE format('SELECT count(*) FROM sirasa.%I', table_name) INTO amount;
        RAISE NOTICE 'SEBELUM RESET: % = % baris', table_name, amount;
    END LOOP;
    SELECT string_agg(format('sirasa.%I', x), ', ')
      INTO object_names FROM unnest(tables_to_reset) AS x;
    -- SEMUA tabel anak/induk transaksi ikut dalam SATU TRUNCATE eksplisit.
    -- RESTRICT menolak FK tidak dikenal, CONTINUE IDENTITY mencegah reuse ID audit.
    EXECUTE 'TRUNCATE TABLE ' || object_names || ' CONTINUE IDENTITY RESTRICT';
    FOREACH table_name IN ARRAY tables_to_reset LOOP
        EXECUTE format('SELECT count(*) FROM sirasa.%I', table_name) INTO amount;
        IF amount <> 0 THEN
            RAISE EXCEPTION 'BATAL: setelah reset tabel % masih % baris', table_name, amount;
        END IF;
    END LOOP;
    RAISE NOTICE 'RESET PERMANEN SIAP COMMIT. Semua data operasional dummy dalam daftar kosong; master dan audit dipertahankan.';
END;
$reset$;

SELECT 'VERIFIKASI (SEBELUM COMMIT)' AS tahap,
       (SELECT count(*) FROM sirasa.duty_assignments) AS jadwal_harian,
       (SELECT count(*) FROM sirasa.weekly_schedules) AS jadwal_mingguan,
       (SELECT count(*) FROM sirasa.attendances) AS check_in,
       (SELECT count(*) FROM sirasa.tickets) AS tiket,
       (SELECT count(*) FROM sirasa.visits) AS kunjungan,
       (SELECT count(*) FROM sirasa.users) AS akun_tetap;

COMMIT;
