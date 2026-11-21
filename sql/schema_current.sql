-- =============================================================================
-- SIRASA | DB-SETUP-001 | SKEMA CURRENT UNTUK DATABASE DEVELOPMENT BARU
-- GitHub sumber: Rafli-Jayy/SIRASA main @ a2b3d26 (21 Nov 2026)
-- Hasil penyatuan: schema_reference_14nov.sql + DEV-004B + DEV-023 +
--                  DEV-023B-02 + DEV-023E
--
-- KHUSUS database sirasa_db BARU dengan schema sirasa KOSONG.
-- JANGAN jalankan di database utama atau schema sirasa berisi data.
-- TIDAK ada DROP/RESET/SEED dan tidak mengubah DB secara otomatis.
-- Membuat struktur akhir secara langsung; TIDAK menjalankan ALTER migrasi.
-- Verifikasi PostgreSQL nyata belum dilakukan pada saat file ini dibuat.
-- =============================================================================

-- ============================================================================
-- SIRASA v1.0 - FILE LENGKAP UNTUK PGADMIN 4 (FIX RUN, 14 NOVEMBER 2026)
-- Cara menjalankan: pilih database sirasa_db -> Query Tool -> buka file ini.
-- PENTING: JANGAN BLOK/SELEKSI SEBAGIAN TEKS. Tekan F5 untuk SELURUH file.
-- Skrip dipakai sekali pada schema sirasa yang MASIH KOSONG.
-- Skrip TIDAK MENGHAPUS database / tabel lama, dan TIDAK menyentuh bimbel_db.
-- Perubahan dari sumber tanggal 14 Nov: fungsi check_staff_role dibuat eksplisit
-- agar mudah dibaca; queue_order diwajibkan tidak NULL; syarat pengalihan
-- dokter setelah konfirmasi Poli diperketat; tambahkan ringkasan hasil install.
-- Ini tidak berarti seluruh pengujian skenario bisnis Python telah selesai.
-- ============================================================================

-- ============================================================================
-- SIRASA - FINAL POSTGRESQL DATABASE SCHEMA
-- Versi : 1.0 (14 November 2026)
-- Basis : keputusan alur bisnis FLOW-01 s.d. FLOW-13 beserta revisinya
-- Ruang lingkup: antrean rawat jalan berbasis CLI, bukan rekam medis
-- ============================================================================
-- Jalankan SATU KALI pada database baru / schema yang belum memuat SIRASA.
-- Tidak ada DROP TABLE / DROP SCHEMA agar tidak menghapus data pengguna.
-- Seluruh contoh NIK di sini adalah ID SIMULASI 6 digit, BUKAN NIK resmi.
-- Catatan: tanggal operasional sistem mengikuti zona waktu Asia/Jakarta.

BEGIN;
SET LOCAL TIME ZONE 'Asia/Jakarta';
CREATE SCHEMA IF NOT EXISTS sirasa;
SET LOCAL search_path TO sirasa, public;

-- 1. Pengguna dan fasilitas --------------------------------------------------
CREATE TABLE users (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username VARCHAR(50) NOT NULL,
    password_hash TEXT NOT NULL,
    full_name VARCHAR(120) NOT NULL,
    role VARCHAR(16) NOT NULL CHECK (role IN ('ADMIN','LOKET','POLI','DOKTER')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (length(btrim(username)) > 0),
    CHECK (length(btrim(full_name)) > 0)
);
CREATE UNIQUE INDEX uq_users_username_ci ON users ((lower(username)));

CREATE TABLE clinics (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code VARCHAR(12) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL UNIQUE,
    estimated_exam_minutes INTEGER NOT NULL DEFAULT 15 CHECK (estimated_exam_minutes > 0),
    buffer_minutes INTEGER NOT NULL DEFAULT 15 CHECK (buffer_minutes >= 0),
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE rooms (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    clinic_id BIGINT NOT NULL REFERENCES clinics(id) ON DELETE RESTRICT,
    code VARCHAR(20) NOT NULL,
    name VARCHAR(100) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (clinic_id, code),
    UNIQUE (id, clinic_id)
);

CREATE TABLE counters (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code VARCHAR(20) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE ticket_stations (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code VARCHAR(20) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

-- 2. Jadwal rutin, penugasan tanggal tertentu, dan absensi ------------------
CREATE TABLE shifts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name VARCHAR(40) NOT NULL UNIQUE,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    CHECK (start_time < end_time) -- model Poli rawat jalan: shift dalam satu hari
);

CREATE TABLE weekly_schedules (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    weekday SMALLINT NOT NULL CHECK (weekday BETWEEN 1 AND 7), -- ISO: 1=Senin
    shift_id BIGINT NOT NULL REFERENCES shifts(id) ON DELETE RESTRICT,
    duty_type VARCHAR(20) NOT NULL CHECK (duty_type IN ('PENERBIT_TIKET','LOKET','POLI','DOKTER')),
    station_id BIGINT REFERENCES ticket_stations(id) ON DELETE RESTRICT,
    counter_id BIGINT REFERENCES counters(id) ON DELETE RESTRICT,
    clinic_id BIGINT REFERENCES clinics(id) ON DELETE RESTRICT,
    room_id BIGINT REFERENCES rooms(id) ON DELETE RESTRICT,
    valid_from DATE NOT NULL DEFAULT CURRENT_DATE,
    valid_until DATE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    CHECK (valid_until IS NULL OR valid_until >= valid_from),
    CONSTRAINT ck_weekly_location CHECK (
        (duty_type='PENERBIT_TIKET' AND station_id IS NOT NULL AND counter_id IS NULL AND clinic_id IS NULL AND room_id IS NULL) OR
        (duty_type='LOKET' AND station_id IS NULL AND counter_id IS NOT NULL AND clinic_id IS NULL AND room_id IS NULL) OR
        (duty_type='POLI' AND station_id IS NULL AND counter_id IS NULL AND clinic_id IS NOT NULL AND room_id IS NULL) OR
        (duty_type='DOKTER' AND station_id IS NULL AND counter_id IS NULL AND clinic_id IS NULL AND room_id IS NOT NULL)
    )
);
CREATE INDEX ix_weekly_schedules_lookup ON weekly_schedules(weekday, shift_id) WHERE is_active;

CREATE TABLE duty_assignments (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    work_date DATE NOT NULL,
    shift_id BIGINT NOT NULL REFERENCES shifts(id) ON DELETE RESTRICT,
    duty_type VARCHAR(20) NOT NULL CHECK (duty_type IN ('PENERBIT_TIKET','LOKET','POLI','DOKTER')),
    station_id BIGINT REFERENCES ticket_stations(id) ON DELETE RESTRICT,
    counter_id BIGINT REFERENCES counters(id) ON DELETE RESTRICT,
    clinic_id BIGINT REFERENCES clinics(id) ON DELETE RESTRICT,
    room_id BIGINT REFERENCES rooms(id) ON DELETE RESTRICT,
    weekly_schedule_id BIGINT REFERENCES weekly_schedules(id) ON DELETE SET NULL,
    replaces_assignment_id BIGINT REFERENCES duty_assignments(id) ON DELETE RESTRICT,
    status VARCHAR(16) NOT NULL DEFAULT 'TERJADWAL'
       CHECK (status IN ('TERJADWAL','DIGANTIKAN','DIBATALKAN')),
    change_reason TEXT,
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_duty_location CHECK (
        (duty_type='PENERBIT_TIKET' AND station_id IS NOT NULL AND counter_id IS NULL AND clinic_id IS NULL AND room_id IS NULL) OR
        (duty_type='LOKET' AND station_id IS NULL AND counter_id IS NOT NULL AND clinic_id IS NULL AND room_id IS NULL) OR
        (duty_type='POLI' AND station_id IS NULL AND counter_id IS NULL AND clinic_id IS NOT NULL AND room_id IS NULL) OR
        (duty_type='DOKTER' AND station_id IS NULL AND counter_id IS NULL AND clinic_id IS NULL AND room_id IS NOT NULL)
    ),
    CHECK (replaces_assignment_id IS NULL OR replaces_assignment_id <> id)
);
CREATE UNIQUE INDEX uq_duty_user_shift ON duty_assignments(user_id,work_date,shift_id)
  WHERE status='TERJADWAL';
CREATE UNIQUE INDEX uq_duty_room_shift ON duty_assignments(work_date,shift_id,room_id)
  WHERE status='TERJADWAL' AND duty_type='DOKTER';
CREATE UNIQUE INDEX uq_duty_counter_shift ON duty_assignments(work_date,shift_id,counter_id)
  WHERE status='TERJADWAL' AND duty_type='LOKET';
CREATE UNIQUE INDEX uq_duty_station_shift ON duty_assignments(work_date,shift_id,station_id)
  WHERE status='TERJADWAL' AND duty_type='PENERBIT_TIKET';
CREATE INDEX ix_duty_schedule_date ON duty_assignments(work_date,shift_id,status);

CREATE TABLE attendances (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    assignment_id BIGINT NOT NULL UNIQUE REFERENCES duty_assignments(id) ON DELETE RESTRICT,
    checked_in_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    checked_out_at TIMESTAMPTZ,
    availability VARCHAR(16) NOT NULL DEFAULT 'AKTIF'
      CHECK (availability IN ('AKTIF','ISTIRAHAT','BELUM_SIAP','SIAP')),
    corrected_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    correction_reason TEXT,
    CHECK (checked_out_at IS NULL OR checked_out_at >= checked_in_at)
);
CREATE INDEX ix_attendances_active ON attendances(assignment_id) WHERE checked_out_at IS NULL;

-- 3. Pasien, nomor harian, dan sesi layanan -------------------------------
CREATE TABLE patients (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    simulated_nik VARCHAR(6) NOT NULL UNIQUE CHECK (simulated_nik ~ '^[0-9]{6}$'),
    full_name VARCHAR(120) NOT NULL CHECK (length(btrim(full_name)) > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE clinic_sessions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    clinic_id BIGINT NOT NULL REFERENCES clinics(id) ON DELETE RESTRICT,
    service_date DATE NOT NULL,
    shift_id BIGINT NOT NULL REFERENCES shifts(id) ON DELETE RESTRICT,
    estimated_exam_minutes INTEGER NOT NULL CHECK (estimated_exam_minutes > 0),
    buffer_minutes INTEGER NOT NULL CHECK (buffer_minutes >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (clinic_id,service_date,shift_id),
    UNIQUE (id,clinic_id)
);
CREATE INDEX ix_clinic_sessions_date ON clinic_sessions(service_date,shift_id);

CREATE TABLE daily_ticket_sequences (
    service_date DATE PRIMARY KEY,
    last_number INTEGER NOT NULL CHECK (last_number > 0)
);

CREATE TABLE tickets (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    service_date DATE NOT NULL,
    daily_number INTEGER NOT NULL CHECK (daily_number > 0),
    category VARCHAR(12) NOT NULL CHECK (category IN ('PRIORITAS','REGULER')),
    issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    issued_by_attendance_id BIGINT NOT NULL REFERENCES attendances(id) ON DELETE RESTRICT,
    station_id BIGINT REFERENCES ticket_stations(id) ON DELETE RESTRICT,
    issued_at_counter_id BIGINT,
    CONSTRAINT fk_tickets_issued_counter
        FOREIGN KEY (issued_at_counter_id) REFERENCES counters(id) ON DELETE RESTRICT,
    CONSTRAINT ck_tickets_issuer_location
        CHECK (num_nonnulls(station_id, issued_at_counter_id) = 1),
    final_status VARCHAR(18) NOT NULL DEFAULT 'AKTIF'
      CHECK (final_status IN ('AKTIF','SELESAI','DIBATALKAN','TIDAK_HADIR','GAGAL_DAFTAR')),
    closed_at TIMESTAMPTZ,
    UNIQUE (service_date,daily_number),
    CHECK ((final_status='AKTIF' AND closed_at IS NULL) OR
           (final_status<>'AKTIF' AND closed_at IS NOT NULL))
);
CREATE INDEX ix_tickets_active ON tickets(service_date,category,issued_at) WHERE final_status='AKTIF';

-- 4. Antrean bersama Loket dan antrean per Poli ---------------------------
CREATE TABLE queue_controls (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    queue_kind VARCHAR(8) NOT NULL CHECK (queue_kind IN ('LOKET','POLI')),
    clinic_id BIGINT REFERENCES clinics(id) ON DELETE RESTRICT,
    priority_streak SMALLINT NOT NULL DEFAULT 0 CHECK (priority_streak BETWEEN 0 AND 2),
    CONSTRAINT ck_queue_kind_location CHECK (
       (queue_kind='LOKET' AND clinic_id IS NULL) OR
       (queue_kind='POLI' AND clinic_id IS NOT NULL)
    )
);
CREATE UNIQUE INDEX uq_queue_loket ON queue_controls(queue_kind) WHERE queue_kind='LOKET';
CREATE UNIQUE INDEX uq_queue_clinic ON queue_controls(clinic_id) WHERE queue_kind='POLI';

CREATE TABLE queue_entries (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id BIGINT NOT NULL REFERENCES tickets(id) ON DELETE RESTRICT,
    queue_control_id BIGINT NOT NULL REFERENCES queue_controls(id) ON DELETE RESTRICT,
    stage VARCHAR(8) NOT NULL CHECK (stage IN ('LOKET','POLI')),
    queue_order NUMERIC(30,10) NOT NULL, -- diisi otomatis oleh BEFORE INSERT trigger
    status VARCHAR(20) NOT NULL DEFAULT 'MENUNGGU'
       CHECK (status IN ('MENUNGGU','DIPANGGIL','DILAYANI','DITANGGUHKAN','SELESAI','DIBATALKAN','TIDAK_HADIR')),
    call_cycles SMALLINT NOT NULL DEFAULT 0 CHECK (call_cycles BETWEEN 0 AND 3),
    claimed_counter_id BIGINT REFERENCES counters(id) ON DELETE RESTRICT,
    claimed_room_id BIGINT REFERENCES rooms(id) ON DELETE RESTRICT,
    entered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at TIMESTAMPTZ,
    UNIQUE (ticket_id,stage),
    CONSTRAINT ck_claimed_location CHECK (
      (stage='LOKET' AND claimed_room_id IS NULL) OR
      (stage='POLI' AND claimed_counter_id IS NULL)
    ),
    CHECK (
      (status IN ('SELESAI','DIBATALKAN','TIDAK_HADIR') AND closed_at IS NOT NULL)
      OR (status NOT IN ('SELESAI','DIBATALKAN','TIDAK_HADIR') AND closed_at IS NULL)
    )
);
CREATE INDEX ix_queue_waiting ON queue_entries(queue_control_id,queue_order,id)
  WHERE status='MENUNGGU';
CREATE INDEX ix_queue_active ON queue_entries(queue_control_id,status);
CREATE UNIQUE INDEX uq_counter_busy ON queue_entries(claimed_counter_id)
  WHERE stage='LOKET' AND status IN ('DIPANGGIL','DILAYANI') AND claimed_counter_id IS NOT NULL;
CREATE UNIQUE INDEX uq_room_called ON queue_entries(claimed_room_id)
  WHERE stage='POLI' AND status IN ('DIPANGGIL','DILAYANI') AND claimed_room_id IS NOT NULL;

-- 5. Pendaftaran pada Loket dan kunjungan yang benar-benar diterima --------
CREATE TABLE counter_services (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id BIGINT NOT NULL UNIQUE REFERENCES tickets(id) ON DELETE RESTRICT,
    queue_entry_id BIGINT NOT NULL UNIQUE REFERENCES queue_entries(id) ON DELETE RESTRICT,
    counter_id BIGINT NOT NULL REFERENCES counters(id) ON DELETE RESTRICT,
    staff_attendance_id BIGINT NOT NULL REFERENCES attendances(id) ON DELETE RESTRICT,
    patient_id BIGINT REFERENCES patients(id) ON DELETE RESTRICT,
    requested_clinic_id BIGINT REFERENCES clinics(id) ON DELETE RESTRICT,
    result VARCHAR(26) NOT NULL DEFAULT 'SEDANG_PROSES'
      CHECK (result IN ('SEDANG_PROSES','BERHASIL','KAPASITAS_TIDAK_CUKUP','KUNJUNGAN_SUDAH_AKTIF','DIBATALKAN')),
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    result_note TEXT,
    CHECK ((result='SEDANG_PROSES' AND finished_at IS NULL) OR
           (result<>'SEDANG_PROSES' AND finished_at IS NOT NULL)),
    CHECK (result<>'BERHASIL' OR (patient_id IS NOT NULL AND requested_clinic_id IS NOT NULL))
);
CREATE INDEX ix_counter_services_staff ON counter_services(staff_attendance_id,started_at);

CREATE TABLE visits (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id BIGINT NOT NULL UNIQUE REFERENCES tickets(id) ON DELETE RESTRICT,
    patient_id BIGINT NOT NULL REFERENCES patients(id) ON DELETE RESTRICT,
    clinic_session_id BIGINT NOT NULL REFERENCES clinic_sessions(id) ON DELETE RESTRICT,
    counter_service_id BIGINT NOT NULL UNIQUE REFERENCES counter_services(id) ON DELETE RESTRICT,
    status VARCHAR(24) NOT NULL DEFAULT 'MENUNGGU_POLI'
      CHECK (status IN ('MENUNGGU_POLI','DIPANGGIL_POLI','SEDANG_DIPERIKSA',
                       'MENUNGGU_PENGALIHAN','SELESAI','DIBATALKAN','TIDAK_HADIR')),
    registered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at TIMESTAMPTZ,
    CHECK ((status IN ('SELESAI','DIBATALKAN','TIDAK_HADIR') AND ended_at IS NOT NULL) OR
           (status NOT IN ('SELESAI','DIBATALKAN','TIDAK_HADIR') AND ended_at IS NULL))
);
CREATE UNIQUE INDEX uq_patient_active_visit ON visits(patient_id)
  WHERE status IN ('MENUNGGU_POLI','DIPANGGIL_POLI','SEDANG_DIPERIKSA','MENUNGGU_PENGALIHAN');
CREATE INDEX ix_visits_session_status ON visits(clinic_session_id,status);

-- 6. Event pemanggilan dan antrean TTS -----------------------------------
CREATE TABLE call_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    queue_entry_id BIGINT NOT NULL REFERENCES queue_entries(id) ON DELETE RESTRICT,
    cycle_number SMALLINT NOT NULL CHECK (cycle_number BETWEEN 1 AND 3),
    attempt_number SMALLINT NOT NULL CHECK (attempt_number BETWEEN 1 AND 3),
    call_type VARCHAR(8) NOT NULL CHECK (call_type IN ('AWAL','ULANG')),
    caller_attendance_id BIGINT NOT NULL REFERENCES attendances(id) ON DELETE RESTRICT,
    counter_id BIGINT REFERENCES counters(id) ON DELETE RESTRICT,
    room_id BIGINT REFERENCES rooms(id) ON DELETE RESTRICT,
    called_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (queue_entry_id,cycle_number,attempt_number),
    CHECK ((attempt_number=1 AND call_type='AWAL') OR
           (attempt_number>1 AND call_type='ULANG')),
    CHECK ((counter_id IS NOT NULL AND room_id IS NULL) OR
           (counter_id IS NULL AND room_id IS NOT NULL))
);
CREATE INDEX ix_calls_recent ON call_events(called_at DESC,id DESC);

CREATE TABLE display_terminals (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code VARCHAR(40) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    is_tts_controller BOOLEAN NOT NULL DEFAULT FALSE,
    last_heartbeat_at TIMESTAMPTZ,
    voice_runtime JSONB
);
CREATE UNIQUE INDEX uq_one_active_tts_controller ON display_terminals(is_tts_controller)
  WHERE is_active AND is_tts_controller;

CREATE TABLE tts_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    call_event_id BIGINT NOT NULL UNIQUE REFERENCES call_events(id) ON DELETE RESTRICT,
    state VARCHAR(14) NOT NULL DEFAULT 'MENUNGGU'
      CHECK (state IN ('MENUNGGU','DIPROSES','DIPUTAR','DILEWATI','GAGAL')),
    display_terminal_id BIGINT REFERENCES display_terminals(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    claimed_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    failure_note TEXT,
    CHECK (finished_at IS NULL OR finished_at >= created_at)
);
CREATE INDEX ix_tts_pending ON tts_events(state,created_at,id)
  WHERE state IN ('MENUNGGU','GAGAL');

-- 6B. Konfigurasi voice (DEV-023, multi-engine DEV-023B-02, Sherpa DEV-023E) --
CREATE TABLE voice_settings (
    id SMALLINT PRIMARY KEY CHECK (id = 1),
    model_name VARCHAR(180) NOT NULL,
    length_scale NUMERIC(5,3) NOT NULL CHECK (length_scale BETWEEN 0.5 AND 2.0),
    volume SMALLINT NOT NULL CHECK (volume BETWEEN 0 AND 100),
    version BIGINT NOT NULL DEFAULT 1 CHECK (version > 0),
    updated_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    engine_name VARCHAR(12) NOT NULL DEFAULT 'piper',
    engine_options JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(engine_options) = 'object'),
    CONSTRAINT voice_settings_engine_023e_check
        CHECK (engine_name IN ('piper','pocket','sherpa'))
);

CREATE TABLE voice_test_requests (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    requested_by BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    model_name VARCHAR(180) NOT NULL,
    length_scale NUMERIC(5,3) NOT NULL CHECK (length_scale BETWEEN 0.5 AND 2.0),
    volume SMALLINT NOT NULL CHECK (volume BETWEEN 0 AND 100),
    state VARCHAR(14) NOT NULL DEFAULT 'MENUNGGU'
        CHECK (state IN ('MENUNGGU','DIPROSES','DIPUTAR','GAGAL','DILEWATI')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    failure_note TEXT,
    engine_name VARCHAR(12) NOT NULL DEFAULT 'piper',
    engine_options JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(engine_options) = 'object'),
    CONSTRAINT voice_test_requests_engine_023e_check
        CHECK (engine_name IN ('piper','pocket','sherpa'))
);
CREATE UNIQUE INDEX uq_voice_one_test ON voice_test_requests ((1))
    WHERE state IN ('MENUNGGU','DIPROSES');

-- 7. Pemeriksaan serta pemindahan dokter/ruang ----------------------------
CREATE TABLE examinations (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    visit_id BIGINT NOT NULL REFERENCES visits(id) ON DELETE RESTRICT,
    room_id BIGINT NOT NULL REFERENCES rooms(id) ON DELETE RESTRICT,
    doctor_attendance_id BIGINT NOT NULL REFERENCES attendances(id) ON DELETE RESTRICT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at TIMESTAMPTZ,
    outcome VARCHAR(16) CHECK (outcome IN ('SELESAI','DIALIHKAN','TERHENTI')),
    CHECK ((ended_at IS NULL AND outcome IS NULL) OR
           (ended_at IS NOT NULL AND outcome IS NOT NULL AND ended_at >= started_at))
);
CREATE UNIQUE INDEX uq_exam_active_visit ON examinations(visit_id) WHERE ended_at IS NULL;
CREATE UNIQUE INDEX uq_exam_active_room ON examinations(room_id) WHERE ended_at IS NULL;
CREATE UNIQUE INDEX uq_exam_active_doctor ON examinations(doctor_attendance_id) WHERE ended_at IS NULL;

CREATE TABLE exam_transfers (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    visit_id BIGINT NOT NULL REFERENCES visits(id) ON DELETE RESTRICT,
    from_examination_id BIGINT NOT NULL REFERENCES examinations(id) ON DELETE RESTRICT,
    to_room_id BIGINT NOT NULL REFERENCES rooms(id) ON DELETE RESTRICT,
    to_doctor_attendance_id BIGINT NOT NULL REFERENCES attendances(id) ON DELETE RESTRICT,
    initiated_by_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    confirmed_by_poli_attendance_id BIGINT REFERENCES attendances(id) ON DELETE RESTRICT,
    accepted_by_doctor_attendance_id BIGINT REFERENCES attendances(id) ON DELETE RESTRICT,
    reason TEXT NOT NULL CHECK (length(btrim(reason)) > 0),
    status VARCHAR(18) NOT NULL DEFAULT 'DIAJUKAN'
      CHECK (status IN ('DIAJUKAN','DIKONFIRMASI_POLI','DITERIMA','DIBATALKAN')),
    initiated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    poli_confirmed_at TIMESTAMPTZ,
    accepted_at TIMESTAMPTZ,
    CHECK (status<>'DIKONFIRMASI_POLI' OR (confirmed_by_poli_attendance_id IS NOT NULL AND poli_confirmed_at IS NOT NULL)),
    CHECK (status<>'DITERIMA' OR (
      confirmed_by_poli_attendance_id IS NOT NULL
      AND poli_confirmed_at IS NOT NULL
      AND accepted_by_doctor_attendance_id IS NOT NULL
      AND accepted_at IS NOT NULL
      AND accepted_at >= poli_confirmed_at
    ))
);
CREATE UNIQUE INDEX uq_transfer_in_progress ON exam_transfers(visit_id)
  WHERE status IN ('DIAJUKAN','DIKONFIRMASI_POLI');

-- 8. Audit append-only ---------------------------------------------------
CREATE TABLE activity_logs (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    action VARCHAR(80) NOT NULL,
    entity_name VARCHAR(80) NOT NULL,
    entity_id BIGINT,
    old_data JSONB,
    new_data JSONB,
    reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_logs_when ON activity_logs(created_at DESC);
CREATE INDEX ix_logs_entity ON activity_logs(entity_name,entity_id,created_at DESC);

-- 9. Integritas lintas tabel dan pemrosesan otomatis ---------------------
CREATE OR REPLACE FUNCTION check_staff_role()
RETURNS TRIGGER LANGUAGE plpgsql SET search_path = sirasa, public AS $$
DECLARE
    v_role VARCHAR(16);
    v_required_role VARCHAR(16);
BEGIN
    SELECT role INTO v_role FROM users WHERE id = NEW.user_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Pengguna % tidak ditemukan', NEW.user_id;
    END IF;

    v_required_role := CASE NEW.duty_type
        WHEN 'DOKTER' THEN 'DOKTER'
        WHEN 'POLI' THEN 'POLI'
        ELSE 'LOKET'
    END;

    IF v_role IS DISTINCT FROM v_required_role THEN
        RAISE EXCEPTION 'Role pengguna tidak sesuai penugasan %', NEW.duty_type;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER check_weekly_role BEFORE INSERT OR UPDATE OF user_id,duty_type
ON weekly_schedules FOR EACH ROW EXECUTE FUNCTION check_staff_role();
CREATE TRIGGER check_assignment_role BEFORE INSERT OR UPDATE OF user_id,duty_type
ON duty_assignments FOR EACH ROW EXECUTE FUNCTION check_staff_role();

CREATE OR REPLACE FUNCTION validate_attendance()
RETURNS TRIGGER LANGUAGE plpgsql SET search_path = sirasa, public AS $$
DECLARE v_type TEXT; v_status TEXT;
BEGIN
  SELECT duty_type,status INTO v_type,v_status FROM duty_assignments WHERE id=NEW.assignment_id;
  IF v_status<>'TERJADWAL' THEN RAISE EXCEPTION 'Penugasan tidak aktif untuk check-in'; END IF;
  IF TG_OP='INSERT' AND v_type='DOKTER' AND NEW.availability='AKTIF' THEN
    NEW.availability:='BELUM_SIAP';
  END IF;
  IF (v_type='DOKTER' AND NEW.availability NOT IN ('BELUM_SIAP','SIAP','ISTIRAHAT')) OR
     (v_type<>'DOKTER' AND NEW.availability NOT IN ('AKTIF','ISTIRAHAT')) THEN
     RAISE EXCEPTION 'Status ketersediaan tidak sesuai jenis petugas';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER check_attendance BEFORE INSERT OR UPDATE OF availability,assignment_id
ON attendances FOR EACH ROW EXECUTE FUNCTION validate_attendance();

-- Check-out tak boleh melepas pemeriksaan atau pendaftaran yang masih aktif.
CREATE OR REPLACE FUNCTION guard_active_work_on_checkout()
RETURNS TRIGGER LANGUAGE plpgsql SET search_path = sirasa, public AS $$
BEGIN
  IF OLD.checked_out_at IS NULL AND NEW.checked_out_at IS NOT NULL THEN
    IF EXISTS (SELECT 1 FROM examinations e
               WHERE e.doctor_attendance_id=OLD.id AND e.ended_at IS NULL)
       OR EXISTS (SELECT 1 FROM counter_services cs
                  WHERE cs.staff_attendance_id=OLD.id AND cs.result='SEDANG_PROSES') THEN
       RAISE EXCEPTION 'Tidak bisa check-out: masih ada pekerjaan aktif';
    END IF;
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER guard_checkout BEFORE UPDATE OF checked_out_at ON attendances
FOR EACH ROW EXECUTE FUNCTION guard_active_work_on_checkout();

-- Pembuatan antrian Poli saat master Poli didaftarkan.
CREATE OR REPLACE FUNCTION create_clinic_queue()
RETURNS TRIGGER LANGUAGE plpgsql SET search_path = sirasa, public AS $$
BEGIN
  INSERT INTO queue_controls(queue_kind,clinic_id) VALUES ('POLI',NEW.id);
  RETURN NEW;
END;
$$;
CREATE TRIGGER create_queue_on_clinic AFTER INSERT ON clinics
FOR EACH ROW EXECUTE FUNCTION create_clinic_queue();
INSERT INTO queue_controls(queue_kind) VALUES ('LOKET');

-- Urutan antrean awal. Reposisi 5 orang dilakukan oleh service transaksi
-- dengan mengunci baris queue_controls terkait sebelum mengubah queue_order.
CREATE OR REPLACE FUNCTION allocate_queue_order()
RETURNS TRIGGER LANGUAGE plpgsql SET search_path = sirasa, public AS $$
DECLARE v_type TEXT; v_cat TEXT;
BEGIN
  SELECT queue_kind INTO v_type FROM queue_controls WHERE id=NEW.queue_control_id FOR UPDATE;
  IF v_type IS DISTINCT FROM NEW.stage THEN
     RAISE EXCEPTION 'Tahap antrean % tidak sesuai jenis queue %',NEW.stage,v_type;
  END IF;
  IF NEW.queue_order IS NULL THEN
    SELECT category INTO v_cat FROM tickets WHERE id=NEW.ticket_id;
    SELECT COALESCE(MAX(qe.queue_order),0)+1024 INTO NEW.queue_order
      FROM queue_entries qe JOIN tickets t ON t.id=qe.ticket_id
     WHERE qe.queue_control_id=NEW.queue_control_id AND t.category=v_cat;
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER allocate_queue_order_before_insert BEFORE INSERT ON queue_entries
FOR EACH ROW EXECUTE FUNCTION allocate_queue_order();

CREATE OR REPLACE FUNCTION add_loket_queue_entry()
RETURNS TRIGGER LANGUAGE plpgsql SET search_path = sirasa, public AS $$
DECLARE v_queue BIGINT;
BEGIN
  SELECT id INTO v_queue FROM queue_controls WHERE queue_kind='LOKET';
  INSERT INTO queue_entries(ticket_id,queue_control_id,stage)
  VALUES (NEW.id,v_queue,'LOKET');
  RETURN NEW;
END;
$$;
CREATE TRIGGER ticket_to_loket AFTER INSERT ON tickets FOR EACH ROW
EXECUTE FUNCTION add_loket_queue_entry();

-- Estimasi kapasitas AMAN per sesi. Dokter harus check-in dan tidak sedang
-- istirahat; pemeriksaan yang berlangsung memakan satu estimasi durasi penuh.
-- Hasil merupakan perkiraan, bukan jaminan bahwa semua pasien selesai tepat jam.
CREATE OR REPLACE FUNCTION available_clinic_slots(p_session_id BIGINT)
RETURNS INTEGER LANGUAGE plpgsql VOLATILE SET search_path = sirasa, public AS $$
DECLARE
  v_session clinic_sessions%ROWTYPE;
  v_shift shifts%ROWTYPE;
  v_start TIMESTAMPTZ;
  v_end TIMESTAMPTZ;
  v_minutes NUMERIC;
  v_capacity INTEGER;
  v_reserved INTEGER;
BEGIN
  SELECT * INTO STRICT v_session FROM clinic_sessions WHERE id=p_session_id;
  SELECT * INTO STRICT v_shift FROM shifts WHERE id=v_session.shift_id;
  v_start := (v_session.service_date + v_shift.start_time) AT TIME ZONE 'Asia/Jakarta';
  v_end := (v_session.service_date + v_shift.end_time) AT TIME ZONE 'Asia/Jakarta';
  v_minutes := GREATEST(0,EXTRACT(EPOCH FROM (v_end - GREATEST(clock_timestamp(),v_start)))/60);

  SELECT COALESCE(SUM(FLOOR(GREATEST(0,
      v_minutes-v_session.buffer_minutes-
      CASE WHEN EXISTS (
        SELECT 1 FROM examinations e
         WHERE e.doctor_attendance_id=a.id AND e.ended_at IS NULL
      ) THEN v_session.estimated_exam_minutes ELSE 0 END
    )/v_session.estimated_exam_minutes)),0)::INTEGER
    INTO v_capacity
    FROM duty_assignments da
    JOIN rooms r ON r.id=da.room_id
    JOIN attendances a ON a.assignment_id=da.id
   WHERE da.duty_type='DOKTER' AND da.status='TERJADWAL'
     AND da.work_date=v_session.service_date AND da.shift_id=v_session.shift_id
     AND r.clinic_id=v_session.clinic_id AND r.is_active
     AND a.checked_out_at IS NULL AND a.availability IN ('BELUM_SIAP','SIAP');

  SELECT COUNT(*)::INTEGER INTO v_reserved FROM visits
   WHERE clinic_session_id=p_session_id
     AND status IN ('MENUNGGU_POLI','DIPANGGIL_POLI','MENUNGGU_PENGALIHAN');
  RETURN GREATEST(0,v_capacity-v_reserved);
END;
$$;

-- Pemeriksaan kapasitas dan konsistensi wajib berlaku saat INSERT kunjungan.
-- FOR UPDATE pada sesi mensinkronkan dua Loket yang mendaftar serentak.
CREATE OR REPLACE FUNCTION validate_new_visit()
RETURNS TRIGGER LANGUAGE plpgsql SET search_path = sirasa, public AS $$
DECLARE v_s clinic_sessions%ROWTYPE; v_cs counter_services%ROWTYPE;
        v_ticket tickets%ROWTYPE;
BEGIN
  IF NEW.status<>'MENUNGGU_POLI' THEN
    RAISE EXCEPTION 'Kunjungan baru harus berstatus MENUNGGU_POLI';
  END IF;
  SELECT * INTO STRICT v_s FROM clinic_sessions WHERE id=NEW.clinic_session_id FOR UPDATE;
  SELECT * INTO STRICT v_cs FROM counter_services WHERE id=NEW.counter_service_id FOR UPDATE;
  SELECT * INTO STRICT v_ticket FROM tickets WHERE id=NEW.ticket_id FOR UPDATE;
  IF v_ticket.final_status<>'AKTIF' OR v_ticket.service_date<>v_s.service_date THEN
    RAISE EXCEPTION 'Tiket tidak aktif atau tanggal tiket berbeda dengan sesi Poli';
  END IF;
  IF v_cs.ticket_id<>NEW.ticket_id OR v_cs.patient_id IS DISTINCT FROM NEW.patient_id
       OR v_cs.requested_clinic_id IS DISTINCT FROM v_s.clinic_id
       OR v_cs.result NOT IN ('SEDANG_PROSES','BERHASIL') THEN
    RAISE EXCEPTION 'Data pelayanan Loket tidak sesuai kunjungan';
  END IF;
  IF available_clinic_slots(NEW.clinic_session_id) < 1 THEN
    RAISE EXCEPTION 'Kapasitas Poli tidak mencukupi untuk shift ini';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER validate_visit_before_insert BEFORE INSERT ON visits
FOR EACH ROW EXECUTE FUNCTION validate_new_visit();

CREATE OR REPLACE FUNCTION finish_loket_and_enter_poli()
RETURNS TRIGGER LANGUAGE plpgsql SET search_path = sirasa, public AS $$
DECLARE v_clinic BIGINT; v_queue BIGINT;
BEGIN
  SELECT clinic_id INTO v_clinic FROM clinic_sessions WHERE id=NEW.clinic_session_id;
  SELECT id INTO v_queue FROM queue_controls WHERE queue_kind='POLI' AND clinic_id=v_clinic;
  IF v_queue IS NULL THEN RAISE EXCEPTION 'Antrean Poli belum ada'; END IF;
  INSERT INTO queue_entries(ticket_id,queue_control_id,stage)
    VALUES (NEW.ticket_id,v_queue,'POLI');
  UPDATE queue_entries SET status='SELESAI',closed_at=now(),claimed_counter_id=NULL
    WHERE ticket_id=NEW.ticket_id AND stage='LOKET'
      AND status NOT IN ('SELESAI','DIBATALKAN','TIDAK_HADIR');
  UPDATE counter_services SET result='BERHASIL',finished_at=now()
    WHERE id=NEW.counter_service_id;
  RETURN NEW;
END;
$$;
CREATE TRIGGER auto_enter_clinic_queue AFTER INSERT ON visits
FOR EACH ROW EXECUTE FUNCTION finish_loket_and_enter_poli();

-- Hanya panggilan/recall yang menciptakan pekerjaan suara, bukan refresh layar.
CREATE OR REPLACE FUNCTION add_tts_job()
RETURNS TRIGGER LANGUAGE plpgsql SET search_path = sirasa, public AS $$
BEGIN
  INSERT INTO tts_events(call_event_id) VALUES (NEW.id);
  RETURN NEW;
END;
$$;
CREATE TRIGGER auto_tts_job AFTER INSERT ON call_events
FOR EACH ROW EXECUTE FUNCTION add_tts_job();

CREATE OR REPLACE FUNCTION keep_activity_logs_immutable()
RETURNS TRIGGER LANGUAGE plpgsql SET search_path = sirasa, public AS $$
BEGIN
  RAISE EXCEPTION 'Log aktivitas bersifat append-only';
END;
$$;
CREATE TRIGGER no_edit_activity_log BEFORE UPDATE OR DELETE ON activity_logs
FOR EACH ROW EXECUTE FUNCTION keep_activity_logs_immutable();

-- Tiket nomor global harian atomik; hanya petugas penerbit tiket yang check-in.
CREATE OR REPLACE FUNCTION issue_ticket(
    p_category VARCHAR, p_attendance_id BIGINT, p_station_id BIGINT
) RETURNS tickets LANGUAGE plpgsql SET search_path = sirasa, public AS $$
DECLARE v_today DATE := (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::DATE;
        v_number INTEGER; v_ticket tickets%ROWTYPE;
BEGIN
  IF p_category NOT IN ('PRIORITAS','REGULER') OR p_category IS NULL THEN
    RAISE EXCEPTION 'Kategori tiket tidak valid';
  END IF;
  PERFORM 1 FROM attendances a
    JOIN duty_assignments da ON da.id=a.assignment_id
   WHERE a.id=p_attendance_id AND da.duty_type='PENERBIT_TIKET'
     AND da.station_id=p_station_id AND da.work_date=v_today
     AND da.status='TERJADWAL' AND a.checked_out_at IS NULL
     AND a.availability='AKTIF';
  IF NOT FOUND THEN RAISE EXCEPTION 'Petugas penerbit tiket belum check-in atau penugasan tidak sesuai'; END IF;

  INSERT INTO daily_ticket_sequences(service_date,last_number) VALUES (v_today,1)
  ON CONFLICT (service_date) DO UPDATE
    SET last_number=daily_ticket_sequences.last_number+1
  RETURNING last_number INTO v_number;

  INSERT INTO tickets(service_date,daily_number,category,issued_by_attendance_id,station_id)
    VALUES(v_today,v_number,p_category,p_attendance_id,p_station_id)
    RETURNING * INTO v_ticket;
  RETURN v_ticket;
END;
$$;

-- DEV-004B: tiket baru diterbitkan Loket, bukan Kios.
-- issue_ticket historis tetap ada untuk kompatibilitas data lama.
CREATE OR REPLACE FUNCTION sirasa.issue_counter_ticket(
    p_category VARCHAR, p_attendance_id BIGINT, p_counter_id BIGINT
) RETURNS sirasa.tickets
LANGUAGE plpgsql SET search_path = sirasa, public AS $$
DECLARE
    v_now TIMESTAMP := clock_timestamp() AT TIME ZONE 'Asia/Jakarta';
    v_today DATE := v_now::DATE;
    v_number INTEGER;
    v_ticket sirasa.tickets%ROWTYPE;
BEGIN
    IF p_category IS NULL OR p_category NOT IN ('REGULER','PRIORITAS') THEN
        RAISE EXCEPTION 'Kategori antrean harus Reguler atau Prioritas';
    END IF;

    PERFORM a.id
      FROM sirasa.attendances a
      JOIN sirasa.duty_assignments da ON da.id=a.assignment_id
      JOIN sirasa.users u ON u.id=da.user_id
      JOIN sirasa.shifts sh ON sh.id=da.shift_id
      JOIN sirasa.counters c ON c.id=da.counter_id
     WHERE a.id=p_attendance_id AND da.duty_type='LOKET'
       AND da.counter_id=p_counter_id AND da.status='TERJADWAL'
       AND da.work_date=v_today AND sh.is_active AND c.is_active
       AND sh.start_time <= v_now::TIME AND v_now::TIME < sh.end_time
       AND u.role='LOKET' AND u.is_active
       AND a.checked_out_at IS NULL AND a.availability='AKTIF'
     FOR UPDATE OF a,da;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Petugas Loket belum check-in atau sedang di luar jadwal';
    END IF;

    INSERT INTO sirasa.daily_ticket_sequences(service_date,last_number)
        VALUES (v_today, 1)
    ON CONFLICT (service_date) DO UPDATE
        SET last_number=sirasa.daily_ticket_sequences.last_number+1
    RETURNING last_number INTO v_number;

    INSERT INTO sirasa.tickets
        (service_date,daily_number,category,issued_by_attendance_id,
         station_id,issued_at_counter_id)
        VALUES (v_today,v_number,p_category,p_attendance_id,NULL,p_counter_id)
    RETURNING * INTO v_ticket;
    RETURN v_ticket;
END;
$$;

-- 10. Read models: display dan pemantauan ----------------------------------
CREATE VIEW v_public_active_calls AS
SELECT qe.stage,
       t.service_date,
       lpad(t.daily_number::TEXT,3,'0') AS ticket_number,
       t.category,
       c.code AS counter_code,
       r.name AS room_name,
       cl.name AS clinic_name,
       ce.called_at,
       ce.id AS call_event_id
  FROM queue_entries qe
  JOIN tickets t ON t.id=qe.ticket_id
  JOIN LATERAL (
       SELECT ce0.* FROM call_events ce0
        WHERE ce0.queue_entry_id=qe.id
        ORDER BY ce0.called_at DESC,ce0.id DESC LIMIT 1
  ) ce ON TRUE
  LEFT JOIN counters c ON c.id=ce.counter_id
  LEFT JOIN rooms r ON r.id=ce.room_id
  LEFT JOIN clinics cl ON cl.id=r.clinic_id
 WHERE qe.status='DIPANGGIL';

CREATE VIEW v_queue_monitor AS
SELECT qc.id AS queue_id, qc.queue_kind,cl.name AS clinic_name,
       t.service_date,lpad(t.daily_number::TEXT,3,'0') AS ticket_number,
       t.category,qe.status,qe.call_cycles,qe.queue_order,qe.entered_at,
       qe.claimed_counter_id,qe.claimed_room_id
  FROM queue_entries qe
  JOIN queue_controls qc ON qc.id=qe.queue_control_id
  JOIN tickets t ON t.id=qe.ticket_id
  LEFT JOIN clinics cl ON cl.id=qc.clinic_id;

CREATE VIEW v_staff_attendance AS
SELECT da.work_date,s.name AS shift_name,u.full_name,u.role,
       da.duty_type,da.status AS assignment_status,
       a.checked_in_at,a.checked_out_at,a.availability,
       c.name AS clinic_name, r.name AS room_name,
       ct.name AS counter_name,ts.name AS station_name
  FROM duty_assignments da
  JOIN users u ON u.id=da.user_id JOIN shifts s ON s.id=da.shift_id
  LEFT JOIN attendances a ON a.assignment_id=da.id
  LEFT JOIN clinics c ON c.id=da.clinic_id
  LEFT JOIN rooms r ON r.id=da.room_id
  LEFT JOIN counters ct ON ct.id=da.counter_id
  LEFT JOIN ticket_stations ts ON ts.id=da.station_id;

CREATE VIEW v_tts_pending_relevant AS
SELECT te.id AS tts_event_id,ce.id AS call_event_id,
       t.service_date,lpad(t.daily_number::TEXT,3,'0') AS ticket_number,
       qe.stage,ce.counter_id,ce.room_id,ce.called_at
  FROM tts_events te
  JOIN call_events ce ON ce.id=te.call_event_id
  JOIN queue_entries qe ON qe.id=ce.queue_entry_id
  JOIN tickets t ON t.id=qe.ticket_id
 WHERE te.state='MENUNGGU' AND qe.status='DIPANGGIL'
   AND ce.cycle_number=qe.call_cycles
   AND ce.id=(SELECT MAX(ce2.id) FROM call_events ce2 WHERE ce2.queue_entry_id=qe.id);

COMMENT ON SCHEMA sirasa IS 'SIRASA: sistem antrean rawat jalan proyek kuliah, satu nomor tiket global per tanggal.';
COMMENT ON COLUMN patients.simulated_nik IS 'Nomor identifikasi fiktif 6 digit untuk pengujian; bukan NIK penduduk resmi.';
COMMENT ON COLUMN tickets.daily_number IS 'Nomor tampilan antrean: direset per hari, tanpa awalan L atau Poli.';
COMMENT ON COLUMN tickets.issued_at_counter_id IS
    'Loket yang menerbitkan nomor; station_id dipertahankan hanya untuk riwayat Kios lama.';
COMMENT ON COLUMN queue_entries.queue_order IS 'Urutan logis di dalam kategori antrean; petugas memundurkan setelah 5 pasien sejenis dengan transaksi yang terkunci.';
COMMENT ON FUNCTION available_clinic_slots(BIGINT) IS 'Estimasi slot tersisa. Hanya dokter check-in yang tidak istirahat, reservasi pasien dan waktu pemeriksaan aktif dihitung.';

COMMIT;

-- HASIL YANG DIHARAPKAN: tabel=25, view=4, function=13, trigger=11.
SELECT
  'SIRASA: skrip selesai dieksekusi' AS status,
  (SELECT count(*) FROM information_schema.tables
    WHERE table_schema = 'sirasa' AND table_type = 'BASE TABLE') AS jumlah_tabel,
  (SELECT count(*) FROM information_schema.views
    WHERE table_schema = 'sirasa') AS jumlah_view,
  (SELECT count(*) FROM pg_proc p
    JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'sirasa') AS jumlah_function,
  (SELECT count(*) FROM pg_trigger tg
    JOIN pg_class c ON c.oid = tg.tgrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'sirasa' AND NOT tg.tgisinternal) AS jumlah_trigger;
-- End of SIRASA schema_current.sql (database baru saja).
