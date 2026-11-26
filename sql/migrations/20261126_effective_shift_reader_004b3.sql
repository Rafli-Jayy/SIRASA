-- 004B3: apply only offline after backup and git apply --check. No data rewrite.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
DO $pre$
BEGIN
    IF current_database() <> 'sirasa_db' THEN RAISE EXCEPTION 'Pilih sirasa_db'; END IF;
    IF to_regclass('sirasa.daily_shifts') IS NULL THEN RAISE EXCEPTION 'Migrasi 01G2A wajib tersedia'; END IF;
    IF to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NOT NULL THEN
        RAISE EXCEPTION '004B3 sudah terpasang atau nama bertabrakan';
    END IF;
END;
$pre$;
LOCK TABLE sirasa.duty_assignments IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE sirasa.shifts, sirasa.daily_shifts IN SHARE MODE;
DO $guard$
BEGIN
    -- At this compatibility stage, applying must not silently change actual operating times.
    IF EXISTS (SELECT 1 FROM sirasa.daily_shifts d JOIN sirasa.shifts s ON s.id=d.shift_id
        WHERE (d.start_time,d.end_time) IS DISTINCT FROM (s.start_time,s.end_time)) THEN
        RAISE EXCEPTION '004B3: snapshot dan master sudah berbeda. Audit sebelum integrasi.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_proc WHERE oid=to_regprocedure('sirasa.available_clinic_slots(bigint)')
       AND md5(btrim(regexp_replace(prosrc, '[[:space:]]+', ' ', 'g')))='04158b0820df4736f730d95685121297') THEN
        RAISE EXCEPTION '004B3: definisi sirasa.available_clinic_slots(bigint) berbeda dari baseline. Batalkan dan audit schema aktual.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_proc WHERE oid=to_regprocedure('sirasa.issue_counter_ticket(character varying,bigint,bigint)')
       AND md5(btrim(regexp_replace(prosrc, '[[:space:]]+', ' ', 'g')))='b6311d81d3442a29e76a6b13040beaf8') THEN
        RAISE EXCEPTION '004B3: definisi sirasa.issue_counter_ticket(character varying,bigint,bigint) berbeda dari baseline. Batalkan dan audit schema aktual.';
    END IF;
END;
$guard$;

CREATE FUNCTION sirasa.effective_shift_window_004b3(p_work_date date, p_shift_id bigint)
RETURNS TABLE (
    id bigint, name varchar(40), start_time time without time zone,
    end_time time without time zone, is_active boolean,
    starts_at timestamp with time zone, ends_at timestamp with time zone,
    daily_shift_id bigint, daily_status varchar(16)
)
LANGUAGE sql STABLE STRICT
SET search_path TO pg_catalog, sirasa
AS $reader$
    SELECT m.id, m.name, COALESCE(d.start_time,m.start_time),
           COALESCE(d.end_time,m.end_time), m.is_active,
           (p_work_date + COALESCE(d.start_time,m.start_time)) AT TIME ZONE 'Asia/Jakarta',
           (p_work_date + COALESCE(d.end_time,m.end_time)
              + CASE WHEN COALESCE(d.end_time,m.end_time) < COALESCE(d.start_time,m.start_time)
                     THEN INTERVAL '1 day' ELSE INTERVAL '0 days' END) AT TIME ZONE 'Asia/Jakarta',
           d.id, d.status
    FROM sirasa.shifts m
    LEFT JOIN sirasa.daily_shifts d ON d.shift_id=m.id AND d.work_date=p_work_date
    WHERE m.id=p_shift_id;
$reader$;
COMMENT ON FUNCTION sirasa.effective_shift_window_004b3(date,bigint) IS
    'Read daily snapshot, fall back to legacy master. is_active is master flag, not readiness. No overnight activation or write permissions.';

CREATE OR REPLACE FUNCTION sirasa.available_clinic_slots(p_session_id bigint) RETURNS integer
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
DECLARE
  v_session clinic_sessions%ROWTYPE;
  v_start TIMESTAMPTZ;
  v_end TIMESTAMPTZ;
  v_minutes NUMERIC;
  v_capacity INTEGER;
  v_reserved INTEGER;
BEGIN
  SELECT * INTO STRICT v_session FROM clinic_sessions WHERE id=p_session_id;
  SELECT w.starts_at, w.ends_at INTO STRICT v_start, v_end
    FROM sirasa.effective_shift_window_004b3(v_session.service_date, v_session.shift_id) w;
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

CREATE OR REPLACE FUNCTION sirasa.issue_counter_ticket(p_category character varying, p_attendance_id bigint, p_counter_id bigint) RETURNS sirasa.tickets
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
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
      JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date, da.shift_id) sh ON TRUE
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
