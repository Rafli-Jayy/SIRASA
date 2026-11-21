-- =============================================================================
-- SIRASA | RESET ISI DATA + SEED MASTER TANPA ANTRIAN
-- PostgreSQL 14+ | database: sirasa_db | schema: sirasa | 23 tabel
--
-- PERINGATAN: SELURUH DATA LAMA DIHAPUS, termasuk akun, pasien, tiket,
-- antrean, kunjungan, pemeriksaan, absensi, TTS, log audit.
-- Backup sirasa_db sebelum menjalankan. Tutup semua aplikasi dan Voice Worker.
--
-- SETELAH SEED:
--  13 akun, 24 pasien, 3 poli, 4 ruang, 3 loket, 3 shift;
--  20 jadwal rutin, 20 penugasan H dan H+1, 6 sesi Poli;
--  4 baris queue_controls hanya KONFIGURASI internal (1 Loket + 3 Poli).
--  0 tiket, 0 nomor harian, 0 entri antrean, 0 panggilan, 0 kunjungan,
--  0 pemeriksaan, 0 TTS event, 0 absensi/check-in.
--
-- Jalankan KESELURUHAN FILE di pgAdmin 4 -> sirasa_db -> Query Tool -> F5.
-- Jika gagal, transaksi dibatalkan. Jangan jalankan TRUNCATE sendirian.
-- Tidak ada DROP DATABASE/TABLE, CASCADE, atau perubahan skema.
-- =============================================================================

BEGIN;
SET LOCAL TIME ZONE 'Asia/Jakarta';
SET LOCAL search_path TO sirasa, public;

DO $validasi$
DECLARE v_tabel INTEGER;
BEGIN
    IF current_database() <> 'sirasa_db' THEN
        RAISE EXCEPTION 'BATAL: database harus sirasa_db, bukan %.', current_database();
    END IF;
    SELECT COUNT(*) INTO v_tabel FROM information_schema.tables
    WHERE table_schema='sirasa' AND table_type='BASE TABLE';
    IF v_tabel <> 23 THEN
        RAISE EXCEPTION 'BATAL: diperlukan 23 tabel di schema sirasa, ditemukan %.',v_tabel;
    END IF;
    IF EXISTS (
       SELECT nama FROM (VALUES
          ('users'),
          ('clinics'),
          ('rooms'),
          ('counters'),
          ('ticket_stations'),
          ('shifts'),
          ('weekly_schedules'),
          ('duty_assignments'),
          ('attendances'),
          ('patients'),
          ('clinic_sessions'),
          ('daily_ticket_sequences'),
          ('tickets'),
          ('queue_controls'),
          ('queue_entries'),
          ('counter_services'),
          ('visits'),
          ('call_events'),
          ('display_terminals'),
          ('tts_events'),
          ('examinations'),
          ('exam_transfers'),
          ('activity_logs')
       ) AS wajib(nama)
       EXCEPT
       SELECT table_name::text FROM information_schema.tables
         WHERE table_schema='sirasa' AND table_type='BASE TABLE'
    ) THEN
      RAISE EXCEPTION 'BATAL: daftar tabel sirasa tidak sesuai schema SIRASA utama.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
          WHERE table_schema='sirasa' AND table_name='tickets'
            AND column_name='issued_at_counter_id') THEN
       RAISE EXCEPTION 'BATAL: migrasi DEV-004B Loket belum terpasang.';
    END IF;
END;
$validasi$;

-- Siapkan penghash password sebelum menghapus data. Hanya untuk demo offline.
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;
DO $bcrypt$
BEGIN
    IF to_regprocedure('public.crypt(text,text)') IS NULL
       OR to_regprocedure('public.gen_salt(text,integer)') IS NULL THEN
        RAISE EXCEPTION 'BATAL: fungsi pgcrypto tidak ditemukan pada schema public.';
    END IF;
END;
$bcrypt$;

-- Reset data pada semua 23 tabel dalam satu transaksi, tanpa CASCADE.
-- Trigger/view/fungsi dan definisi tabel tetap terpasang.
TRUNCATE TABLE
    sirasa.users,
    sirasa.clinics,
    sirasa.rooms,
    sirasa.counters,
    sirasa.ticket_stations,
    sirasa.shifts,
    sirasa.weekly_schedules,
    sirasa.duty_assignments,
    sirasa.attendances,
    sirasa.patients,
    sirasa.clinic_sessions,
    sirasa.daily_ticket_sequences,
    sirasa.tickets,
    sirasa.queue_controls,
    sirasa.queue_entries,
    sirasa.counter_services,
    sirasa.visits,
    sirasa.call_events,
    sirasa.display_terminals,
    sirasa.tts_events,
    sirasa.examinations,
    sirasa.exam_transfers,
    sirasa.activity_logs
RESTART IDENTITY;

-- Konfigurasi dasar antrean saja; BUKAN tiket atau pasien yang mengantre.
-- Trigger bawaan otomatis membuat satu pengendali antrean per Poli baru.
INSERT INTO sirasa.queue_controls(queue_kind) VALUES ('LOKET');

-- A. AKUN DEMO (password bcrypt; tidak menyimpan kata sandi teks biasa)
INSERT INTO sirasa.users(username,full_name,role,password_hash,is_active)
VALUES
    ('admin1','Administrator SIRASA','ADMIN',public.crypt('admin1_2026',public.gen_salt('bf',10)),TRUE),
    ('admin2','Maya Kartika','ADMIN',public.crypt('admin2_2026',public.gen_salt('bf',10)),TRUE),
    ('Jaya','Jaya Wijaya','LOKET',public.crypt('Jaya_2026',public.gen_salt('bf',10)),TRUE),
    ('Raka','Raka Saputra','LOKET',public.crypt('Raka_2026',public.gen_salt('bf',10)),TRUE),
    ('Nisa','Nisa Kirana','LOKET',public.crypt('Nisa_2026',public.gen_salt('bf',10)),TRUE),
    ('Rafi','Rafi Nugraha','LOKET',public.crypt('Rafi_2026',public.gen_salt('bf',10)),TRUE),
    ('Nadya','Nadya Lestari','POLI',public.crypt('Nadya_2026',public.gen_salt('bf',10)),TRUE),
    ('Dina','Dina Maharani','POLI',public.crypt('Dina_2026',public.gen_salt('bf',10)),TRUE),
    ('Alya','Alya Putri','POLI',public.crypt('Alya_2026',public.gen_salt('bf',10)),TRUE),
    ('Bima','Bima Saputra','DOKTER',public.crypt('Bima_2026',public.gen_salt('bf',10)),TRUE),
    ('Arif','Arif Pratama','DOKTER',public.crypt('Arif_2026',public.gen_salt('bf',10)),TRUE),
    ('Salsa','Salsa Permata','DOKTER',public.crypt('Salsa_2026',public.gen_salt('bf',10)),TRUE),
    ('Hana','Hana Azzahra','DOKTER',public.crypt('Hana_2026',public.gen_salt('bf',10)),TRUE);

-- B. MASTER POLI / RUANG / LOKET. Tidak menambah Kios.
INSERT INTO sirasa.clinics(code,name,estimated_exam_minutes,buffer_minutes,is_active)
VALUES
    ('DM-UMUM','Poli Umum - Demo',15,10,TRUE),
    ('DM-GIGI','Poli Gigi - Demo',20,10,TRUE),
    ('DM-ANAK','Poli Anak - Demo',20,10,TRUE);

INSERT INTO sirasa.rooms(clinic_id,code,name,is_active)
SELECT c.id,r.code,r.name,TRUE
FROM (VALUES
    ('DM-UMUM','DM-U1','Ruang Umum 1 - Demo'),
    ('DM-UMUM','DM-U2','Ruang Umum 2 - Demo'),
    ('DM-GIGI','DM-G1','Ruang Gigi 1 - Demo'),
    ('DM-ANAK','DM-A1','Ruang Anak 1 - Demo')
) AS r(clinic_code,code,name)
JOIN sirasa.clinics c ON c.code=r.clinic_code;

INSERT INTO sirasa.counters(code,name,is_active)
VALUES
    ('DM-L1','Loket 1 - Demo',TRUE),
    ('DM-L2','Loket 2 - Demo',TRUE),
    ('DM-L3','Loket 3 - Demo',TRUE);

-- Kios/ticket_stations sengaja kosong: penerbitan nomor hanya lewat Loket.
-- Display terminal juga dibiarkan kosong agar Voice Worker dapat diatur dari UI.

INSERT INTO sirasa.shifts(name,start_time,end_time,is_active)
VALUES
    ('Demo Pagi','07:00','12:00',TRUE),
    ('Demo Siang','12:00','17:00',TRUE),
    ('Demo Fleksibel','00:00','23:59',TRUE);

-- C. DATA PASIEN FIKTIF (ID simulasi enam digit; bukan NIK sesungguhnya)
INSERT INTO sirasa.patients(simulated_nik,full_name)
VALUES
    ('990001','Adit Prasetyo'),
    ('990002','Kirana Putri'),
    ('990003','Bagas Maulana'),
    ('990004','Nadia Safitri'),
    ('990005','Dimas Firmansyah'),
    ('990006','Ratih Wulandari'),
    ('990007','Farhan Akbar'),
    ('990008','Salma Nuraini'),
    ('990009','Gilang Ramadhan'),
    ('990010','Putri Maharani'),
    ('990011','Reza Mahendra'),
    ('990012','Aulia Permata'),
    ('990013','Yusuf Hidayat'),
    ('990014','Melati Azzahra'),
    ('990015','Ilham Fauzi'),
    ('990016','Tiara Anggraini'),
    ('990017','Fikri Maulana'),
    ('990018','Nabila Rahma'),
    ('990019','Akmal Syahputra'),
    ('990020','Sinta Anindya'),
    ('990021','Alvin Saputra'),
    ('990022','Nisa Khairunnisa'),
    ('990023','Daffa Putra'),
    ('990024','Anisa Kamila');

-- D. JADWAL DAN PENUGASAN HARI INI + BESOK.
-- Belum ada check-in; petugas melakukan check-in dari aplikasi.
-- Akun Rafi merupakan cadangan, belum punya lokasi penugasan.
DO $jadwal$
DECLARE
    v_today DATE := (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date;
    v_tanggal DATE;
    v_shift_id BIGINT;
    v_admin_id BIGINT;
    v_user_id BIGINT;
    v_counter_id BIGINT;
    v_clinic_id BIGINT;
    v_room_id BIGINT;
    v_weekly_id BIGINT;
    v_hari INTEGER;
    v_data RECORD;
BEGIN
    SELECT id INTO STRICT v_shift_id FROM sirasa.shifts WHERE name='Demo Fleksibel';
    SELECT id INTO STRICT v_admin_id FROM sirasa.users WHERE username='admin1';
    FOR v_data IN SELECT * FROM (VALUES
        ('Jaya','LOKET','DM-L1'::TEXT,NULL::TEXT,NULL::TEXT),
        ('Raka','LOKET','DM-L2',NULL,NULL),
        ('Nisa','LOKET','DM-L3',NULL,NULL),
        ('Nadya','POLI',NULL,'DM-UMUM',NULL),
        ('Dina','POLI',NULL,'DM-GIGI',NULL),
        ('Alya','POLI',NULL,'DM-ANAK',NULL),
        ('Bima','DOKTER',NULL,NULL,'DM-U1'),
        ('Arif','DOKTER',NULL,NULL,'DM-U2'),
        ('Salsa','DOKTER',NULL,NULL,'DM-G1'),
        ('Hana','DOKTER',NULL,NULL,'DM-A1')
    ) AS data(username,duty_type,counter_code,clinic_code,room_code)
    LOOP
        SELECT id INTO STRICT v_user_id FROM sirasa.users WHERE username=v_data.username;
        SELECT id INTO v_counter_id FROM sirasa.counters WHERE code=v_data.counter_code;
        SELECT id INTO v_clinic_id FROM sirasa.clinics WHERE code=v_data.clinic_code;
        SELECT id INTO v_room_id FROM sirasa.rooms WHERE code=v_data.room_code;

        FOR v_hari IN 0..1 LOOP
            v_tanggal := v_today + v_hari;
            INSERT INTO sirasa.weekly_schedules(
                user_id,weekday,shift_id,duty_type,counter_id,clinic_id,room_id,
                valid_from,created_by
            ) VALUES (
                v_user_id, EXTRACT(ISODOW FROM v_tanggal)::SMALLINT,
                v_shift_id, v_data.duty_type, v_counter_id, v_clinic_id,v_room_id,
                v_today,v_admin_id
            ) RETURNING id INTO v_weekly_id;

            INSERT INTO sirasa.duty_assignments(
                user_id,work_date,shift_id,duty_type,counter_id,clinic_id,room_id,
                weekly_schedule_id,created_by,status
            ) VALUES (
                v_user_id,v_tanggal,v_shift_id,v_data.duty_type,
                v_counter_id,v_clinic_id,v_room_id,v_weekly_id,v_admin_id,'TERJADWAL'
            );
        END LOOP;
    END LOOP;

    -- Sesi pelayanan tersedia hari ini dan besok; belum ada pasien terdaftar.
    INSERT INTO sirasa.clinic_sessions(
       clinic_id,service_date,shift_id,estimated_exam_minutes,buffer_minutes
    )
    SELECT c.id,d.tanggal,v_shift_id,c.estimated_exam_minutes,c.buffer_minutes
    FROM sirasa.clinics c
    CROSS JOIN (VALUES(v_today),(v_today+1)) AS d(tanggal)
    WHERE c.code IN ('DM-UMUM','DM-GIGI','DM-ANAK');
END;
$jadwal$;

-- E. TIDAK ADA DATA ANTRIAN / RIWAYAT TRANSAKSI.
-- Tabel tickets, daily_ticket_sequences, queue_entries, visits,
-- call_events, tts_events, counter_services, examinations,
-- exam_transfers, attendances, activity_logs sengaja kosong.

-- Pengaman terakhir sebelum COMMIT; ketidaksesuaian membatalkan seluruh reset.
DO $pastikan_kosong$
DECLARE v_nama TEXT; v_jumlah BIGINT;
BEGIN
    FOREACH v_nama IN ARRAY ARRAY[
        'daily_ticket_sequences','tickets','queue_entries','counter_services',
        'visits','call_events','tts_events','examinations','exam_transfers',
        'attendances','activity_logs'
    ] LOOP
        EXECUTE format('SELECT COUNT(*) FROM sirasa.%I',v_nama) INTO v_jumlah;
        IF v_jumlah <> 0 THEN
           RAISE EXCEPTION 'BATAL: tabel % harus kosong, ditemukan % baris.',v_nama,v_jumlah;
        END IF;
    END LOOP;
    IF (SELECT COUNT(*) FROM sirasa.queue_controls) <> 4 THEN
        RAISE EXCEPTION 'BATAL: konfigurasi queue_controls harus 4 baris.';
    END IF;
END;
$pastikan_kosong$;

COMMIT;

-- Laporan pemeriksaan (hanya dibaca; tidak membuat antrean).
SELECT 'Jumlah pengguna' AS komponen,COUNT(*) AS jumlah FROM sirasa.users
UNION ALL SELECT 'Pasien',COUNT(*) FROM sirasa.patients
UNION ALL SELECT 'Penugasan (H dan H+1)',COUNT(*) FROM sirasa.duty_assignments
UNION ALL SELECT 'Tiket (harus 0)',COUNT(*) FROM sirasa.tickets
UNION ALL SELECT 'Antrean pasien (harus 0)',COUNT(*) FROM sirasa.queue_entries
UNION ALL SELECT 'Kunjungan (harus 0)',COUNT(*) FROM sirasa.visits;
