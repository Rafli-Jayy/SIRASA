-- SIRASA PATCH DEV-004B: tiket diterbitkan oleh Loket, bukan Kios.
-- Jalankan SEKALI di sirasa_db melalui pgAdmin Query Tool sebelum patch Python.
-- Tidak ada DROP TABLE, DELETE, atau penghapusan tiket dan penugasan lama.
BEGIN;
SET LOCAL search_path TO sirasa, public;
SET LOCAL TIME ZONE 'Asia/Jakarta';

-- Tiket historis dari Kios tetap disimpan. Tiket baru memakai counter_id.
ALTER TABLE sirasa.tickets
    ADD COLUMN IF NOT EXISTS issued_at_counter_id BIGINT;
ALTER TABLE sirasa.tickets
    ALTER COLUMN station_id DROP NOT NULL;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conrelid='sirasa.tickets'::regclass
                     AND conname='fk_tickets_issued_counter') THEN
        ALTER TABLE sirasa.tickets
            ADD CONSTRAINT fk_tickets_issued_counter
            FOREIGN KEY (issued_at_counter_id) REFERENCES sirasa.counters(id) ON DELETE RESTRICT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                   WHERE conrelid='sirasa.tickets'::regclass
                     AND conname='ck_tickets_issuer_location') THEN
        ALTER TABLE sirasa.tickets
            ADD CONSTRAINT ck_tickets_issuer_location
            CHECK (num_nonnulls(station_id, issued_at_counter_id) = 1);
    END IF;
END;
$$;
COMMENT ON COLUMN sirasa.tickets.issued_at_counter_id IS
    'Loket yang menerbitkan nomor; station_id dipertahankan hanya untuk riwayat Kios lama.';

-- Fungsi baru: penerbitan nomor hanya oleh petugas Loket dengan tugas LOKET.
-- Nomor dikeluarkan secara atomik dengan daily_ticket_sequences.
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

COMMIT;
