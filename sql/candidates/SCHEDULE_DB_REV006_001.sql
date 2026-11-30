-- SCHEDULE-DB-REV006-001: CANDIDATE ONLY. ALWAYS ROLLBACK.
-- Backup Custom verified; stop every SIRASA client + voice worker.
-- New pgAdmin Query Tool, sirasa_db, execute entire file; never COMMIT.
BEGIN;
SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SET LOCAL idle_in_transaction_session_timeout = '60s';
SET LOCAL search_path = pg_catalog;
DO $environment$
BEGIN
 IF current_database() <> 'sirasa_db' THEN RAISE EXCEPTION 'REV006 only for sirasa_db'; END IF;
 IF EXISTS (SELECT 1 FROM pg_event_trigger WHERE evtenabled <> 'D') THEN RAISE EXCEPTION 'Active event trigger; stop'; END IF;
 IF EXISTS (SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
   AND pid<>pg_backend_pid() AND backend_type='client backend'
   AND state IS DISTINCT FROM 'idle') THEN RAISE EXCEPTION 'Other active session; stop SIRASA and close other Query Tools'; END IF;
END;
$environment$;
LOCK TABLE sirasa.shifts, sirasa.daily_shifts, sirasa.routine_service_policy_shifts,
 sirasa.routine_service_policies, sirasa.scheduling_periods, sirasa.users,
 sirasa.counters, sirasa.clinics, sirasa.rooms, sirasa.doctor_clinic_eligibility,
 sirasa.staff_unavailability, sirasa.duty_assignments, sirasa.attendances,
 sirasa.clinic_sessions, sirasa.tickets, sirasa.daily_ticket_sequences,
 sirasa.operational_day_overrides, sirasa.operational_weekly_demands,
 sirasa.visits, sirasa.queue_entries, sirasa.examinations IN ACCESS EXCLUSIVE MODE NOWAIT;
DO $check$
BEGIN
 IF to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NOT NULL THEN
  RAISE EXCEPTION 'Candidate already installed or schema differs'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='sirasa.shifts'::regclass AND conname='shifts_check' AND pg_get_constraintdef(oid)=$expected$CHECK ((start_time < end_time))$expected$) THEN RAISE EXCEPTION 'Constraint differs: shifts_check'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='sirasa.daily_shifts'::regclass AND conname='ck_daily_shift_hours' AND pg_get_constraintdef(oid)=$expected$CHECK (((start_time >= '07:00:00'::time without time zone) AND (end_time <= '21:30:00'::time without time zone) AND (start_time < end_time)))$expected$) THEN RAISE EXCEPTION 'Constraint differs: ck_daily_shift_hours'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='sirasa.daily_shifts'::regclass AND conname='ex_daily_shift_open_gap' AND pg_get_constraintdef(oid)=$expected$EXCLUDE USING gist (tsrange((work_date + start_time), ((work_date + end_time) + '00:30:00'::interval), '[)'::text) WITH &&) WHERE (((status)::text = 'TERBUKA'::text))$expected$) THEN RAISE EXCEPTION 'Constraint differs: ex_daily_shift_open_gap'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='sirasa.routine_service_policy_shifts'::regclass AND conname='routine_service_policy_shifts_check' AND pg_get_constraintdef(oid)=$expected$CHECK (((start_time >= '07:00:00'::time without time zone) AND (end_time <= '21:30:00'::time without time zone) AND (start_time < end_time)))$expected$) THEN RAISE EXCEPTION 'Constraint differs: routine_service_policy_shifts_check'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='sirasa.routine_service_policy_shifts'::regclass AND conname='ex_routine_shift_gap_002' AND pg_get_constraintdef(oid)=$expected$EXCLUDE USING gist (policy_id WITH =, weekday WITH =, tsrange(('2000-01-03'::date + start_time), (('2000-01-03'::date + end_time) + '00:30:00'::interval), '[)'::text) WITH &&)$expected$) THEN RAISE EXCEPTION 'Constraint differs: ex_routine_shift_gap_002'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.issue_counter_ticket(character varying,bigint,bigint)') AND prosrc=$expected$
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
$expected$) THEN RAISE EXCEPTION 'Routine differs: issue_counter_ticket'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.issue_ticket(character varying,bigint,bigint)') AND prosrc=$expected$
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
$expected$) THEN RAISE EXCEPTION 'Routine differs: issue_ticket'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.available_clinic_slots(bigint)') AND prosrc=$expected$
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
$expected$) THEN RAISE EXCEPTION 'Routine differs: available_clinic_slots'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.guard_daily_shift_01g2a()') AND prosrc=$expected$
DECLARE p sirasa.scheduling_periods%ROWTYPE;
        m sirasa.shifts%ROWTYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        SELECT * INTO p FROM sirasa.scheduling_periods WHERE id = OLD.period_id FOR UPDATE;
        IF OLD.shift_index IS NOT NULL OR p.status = 'PUBLISHED' THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: shift berindeks atau terbit tidak boleh dihapus.';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.id IS DISTINCT FROM OLD.id OR NEW.period_id IS DISTINCT FROM OLD.period_id
           OR NEW.shift_id IS DISTINCT FROM OLD.shift_id OR NEW.work_date IS DISTINCT FROM OLD.work_date
           OR NEW.created_by IS DISTINCT FROM OLD.created_by OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: identitas shift dan metadata penciptaan tidak boleh berubah.';
        END IF;
        IF OLD.shift_index IS NOT NULL AND NEW.shift_index IS DISTINCT FROM OLD.shift_index THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: indeks yang sudah ditetapkan tidak boleh berubah.';
        END IF;
        IF NEW.start_time IS DISTINCT FROM OLD.start_time OR NEW.end_time IS DISTINCT FROM OLD.end_time THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: perubahan jam harian belum dibuka pada tahap fondasi.';
        END IF;
    END IF;
    -- Serialize child validation with changes to publication state of the parent.
    SELECT * INTO p FROM sirasa.scheduling_periods WHERE id = NEW.period_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '23503', MESSAGE = '01G2A: periode tidak ditemukan.';
    END IF;
    IF NEW.work_date NOT BETWEEN p.week_start AND p.week_end THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: tanggal shift di luar periode.';
    END IF;
    IF p.status = 'PUBLISHED' AND (NEW.shift_index IS NULL OR NEW.work_date < p.published_from) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: shift terbit memerlukan indeks dan tanggal dalam cakupan publikasi.';
    END IF;
    IF TG_OP = 'INSERT' THEN
        PERFORM sirasa.require_schedule_admin_01g2a(NEW.created_by);
        SELECT * INTO m FROM sirasa.shifts WHERE id = NEW.shift_id FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION USING ERRCODE = '23503', MESSAGE = '01G2A: master shift tidak ditemukan.';
        END IF;
        IF NOT m.is_active OR NEW.start_time IS DISTINCT FROM m.start_time OR NEW.end_time IS DISTINCT FROM m.end_time THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: snapshot awal harus sama dengan master shift aktif.';
        END IF;
        NEW.created_at := clock_timestamp();
    END IF;
    RETURN NEW;
END;
$expected$) THEN RAISE EXCEPTION 'Routine differs: guard_daily_shift_01g2a'; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.validate_attendance()') AND prosrc=$expected$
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
$expected$) THEN RAISE EXCEPTION 'Routine differs: validate_attendance'; END IF;
END;
$check$;

DO $drift$
BEGIN
 IF to_regprocedure('sirasa.schedule_week_gap_rev006(smallint,time,time)') IS NOT NULL
 OR to_regprocedure('sirasa.require_loket_ticket_024h()') IS NOT NULL THEN RAISE EXCEPTION 'Unexpected candidate helper'; END IF;
 IF pg_get_functiondef(to_regprocedure('sirasa.issue_counter_ticket(character varying,bigint,bigint)')) IS DISTINCT FROM $def$CREATE OR REPLACE FUNCTION sirasa.issue_counter_ticket(p_category character varying, p_attendance_id bigint, p_counter_id bigint)
 RETURNS sirasa.tickets
 LANGUAGE plpgsql
 SET search_path TO 'sirasa', 'public'
AS $function$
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
$function$
$def$ THEN RAISE EXCEPTION 'Function metadata drift: issue_counter_ticket'; END IF;
 IF pg_get_functiondef(to_regprocedure('sirasa.issue_ticket(character varying,bigint,bigint)')) IS DISTINCT FROM $def$CREATE OR REPLACE FUNCTION sirasa.issue_ticket(p_category character varying, p_attendance_id bigint, p_station_id bigint)
 RETURNS sirasa.tickets
 LANGUAGE plpgsql
 SET search_path TO 'sirasa', 'public'
AS $function$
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
$function$
$def$ THEN RAISE EXCEPTION 'Function metadata drift: issue_ticket'; END IF;
 IF pg_get_functiondef(to_regprocedure('sirasa.available_clinic_slots(bigint)')) IS DISTINCT FROM $def$CREATE OR REPLACE FUNCTION sirasa.available_clinic_slots(p_session_id bigint)
 RETURNS integer
 LANGUAGE plpgsql
 SET search_path TO 'sirasa', 'public'
AS $function$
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
$function$
$def$ THEN RAISE EXCEPTION 'Function metadata drift: available_clinic_slots'; END IF;
 IF pg_get_functiondef(to_regprocedure('sirasa.guard_daily_shift_01g2a()')) IS DISTINCT FROM $def$CREATE OR REPLACE FUNCTION sirasa.guard_daily_shift_01g2a()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'sirasa'
AS $function$
DECLARE p sirasa.scheduling_periods%ROWTYPE;
        m sirasa.shifts%ROWTYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        SELECT * INTO p FROM sirasa.scheduling_periods WHERE id = OLD.period_id FOR UPDATE;
        IF OLD.shift_index IS NOT NULL OR p.status = 'PUBLISHED' THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: shift berindeks atau terbit tidak boleh dihapus.';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.id IS DISTINCT FROM OLD.id OR NEW.period_id IS DISTINCT FROM OLD.period_id
           OR NEW.shift_id IS DISTINCT FROM OLD.shift_id OR NEW.work_date IS DISTINCT FROM OLD.work_date
           OR NEW.created_by IS DISTINCT FROM OLD.created_by OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: identitas shift dan metadata penciptaan tidak boleh berubah.';
        END IF;
        IF OLD.shift_index IS NOT NULL AND NEW.shift_index IS DISTINCT FROM OLD.shift_index THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: indeks yang sudah ditetapkan tidak boleh berubah.';
        END IF;
        IF NEW.start_time IS DISTINCT FROM OLD.start_time OR NEW.end_time IS DISTINCT FROM OLD.end_time THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: perubahan jam harian belum dibuka pada tahap fondasi.';
        END IF;
    END IF;
    -- Serialize child validation with changes to publication state of the parent.
    SELECT * INTO p FROM sirasa.scheduling_periods WHERE id = NEW.period_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '23503', MESSAGE = '01G2A: periode tidak ditemukan.';
    END IF;
    IF NEW.work_date NOT BETWEEN p.week_start AND p.week_end THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: tanggal shift di luar periode.';
    END IF;
    IF p.status = 'PUBLISHED' AND (NEW.shift_index IS NULL OR NEW.work_date < p.published_from) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: shift terbit memerlukan indeks dan tanggal dalam cakupan publikasi.';
    END IF;
    IF TG_OP = 'INSERT' THEN
        PERFORM sirasa.require_schedule_admin_01g2a(NEW.created_by);
        SELECT * INTO m FROM sirasa.shifts WHERE id = NEW.shift_id FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION USING ERRCODE = '23503', MESSAGE = '01G2A: master shift tidak ditemukan.';
        END IF;
        IF NOT m.is_active OR NEW.start_time IS DISTINCT FROM m.start_time OR NEW.end_time IS DISTINCT FROM m.end_time THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: snapshot awal harus sama dengan master shift aktif.';
        END IF;
        NEW.created_at := clock_timestamp();
    END IF;
    RETURN NEW;
END;
$function$
$def$ THEN RAISE EXCEPTION 'Function metadata drift: guard_daily_shift_01g2a'; END IF;
 IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='sirasa.shifts'::regclass AND NOT tgisinternal) THEN RAISE EXCEPTION 'Unexpected master shift trigger'; END IF;
 IF (SELECT count(*) FROM pg_trigger WHERE tgrelid='sirasa.daily_shifts'::regclass AND NOT tgisinternal) <> 1
 OR NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='sirasa.daily_shifts'::regclass AND tgname='check_daily_shift_01g2a'
 AND tgenabled='O' AND tgfoid=to_regprocedure('sirasa.guard_daily_shift_01g2a()') AND tgtype=31)
 THEN RAISE EXCEPTION 'Daily shift trigger drift'; END IF;
END;
$drift$;
DO $data$
DECLARE blocked text;
BEGIN
 WITH
master_invalid AS (
 SELECT id FROM sirasa.shifts
 WHERE start_time >= end_time OR (start_time=time '00:00' AND end_time=time '24:00')
), daily_invalid AS (
 SELECT id FROM sirasa.daily_shifts
 WHERE start_time >= end_time OR (start_time=time '00:00' AND end_time=time '24:00')
), routine_invalid AS (
 SELECT policy_id,weekday,shift_id FROM sirasa.routine_service_policy_shifts
 WHERE start_time >= end_time OR (start_time=time '00:00' AND end_time=time '24:00')
), daily_windows AS (
 SELECT work_date+start_time AS lo, work_date+end_time AS hi, id
 FROM sirasa.daily_shifts WHERE status='TERBUKA' AND start_time<end_time
), daily_gaps AS (
 SELECT lo, max(hi) OVER(ORDER BY lo,id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prior_end
 FROM daily_windows
), routine_windows AS (
 SELECT policy_id,weekday,shift_id,week_no,
   date '2000-01-03'+(weekday::integer-1+7*week_no)+start_time AS lo,
   date '2000-01-03'+(weekday::integer-1+7*week_no)+end_time AS hi
 FROM sirasa.routine_service_policy_shifts CROSS JOIN (VALUES(0),(1)) AS w(week_no)
 WHERE start_time<end_time
), routine_gaps AS (
 SELECT week_no, hi, lead(lo) OVER(PARTITION BY policy_id ORDER BY lo,shift_id) AS next_start
 FROM routine_windows
), active_duties AS (
 SELECT a.id,a.user_id,a.work_date,a.shift_id,d.id AS daily_id,d.status AS daily_status,
   coalesce(d.start_time,s.start_time) AS st,coalesce(d.end_time,s.end_time) AS en
 FROM sirasa.duty_assignments a JOIN sirasa.shifts s ON s.id=a.shift_id
 LEFT JOIN sirasa.daily_shifts d ON d.work_date=a.work_date AND d.shift_id=a.shift_id
 WHERE a.status='TERJADWAL'
), effective_staff AS (
 SELECT DISTINCT user_id,work_date,shift_id,work_date+st AS lo,work_date+en AS hi
 FROM active_duties WHERE st<en AND daily_status IS DISTINCT FROM 'DITUTUP'
), staff_gaps AS (
 SELECT lo,max(hi) OVER(PARTITION BY user_id ORDER BY lo,shift_id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prior_end
 FROM effective_staff
), extra_staff AS (
 SELECT user_id,work_date FROM effective_staff GROUP BY user_id,work_date HAVING count(*)>1
), expected_constraints(table_name, constraint_name, definition) AS (
 VALUES
 ('daily_shifts', 'ck_daily_shift_hours', 'CHECK (((start_time >= ''07:00:00''::time without time zone) AND (end_time <= ''21:30:00''::time without time zone) AND (start_time < end_time)))'),
 ('daily_shifts', 'ex_daily_shift_open_gap', 'EXCLUDE USING gist (tsrange((work_date + start_time), ((work_date + end_time) + ''00:30:00''::interval), ''[)''::text) WITH &&) WHERE (((status)::text = ''TERBUKA''::text))'),
 ('routine_service_policy_shifts', 'ex_routine_shift_gap_002', 'EXCLUDE USING gist (policy_id WITH =, weekday WITH =, tsrange((''2000-01-03''::date + start_time), ((''2000-01-03''::date + end_time) + ''00:30:00''::interval), ''[)''::text) WITH &&)'),
 ('routine_service_policy_shifts', 'routine_service_policy_shifts_check', 'CHECK (((start_time >= ''07:00:00''::time without time zone) AND (end_time <= ''21:30:00''::time without time zone) AND (start_time < end_time)))'),
 ('shifts', 'shifts_check', 'CHECK ((start_time < end_time))')
), drift AS (
 SELECT e.constraint_name FROM expected_constraints e
 LEFT JOIN pg_namespace n ON n.nspname='sirasa'
 LEFT JOIN pg_class t ON t.relnamespace=n.oid AND t.relname=e.table_name
 LEFT JOIN pg_constraint c ON c.conrelid=t.oid AND c.conname=e.constraint_name
 WHERE c.oid IS NULL OR NOT c.convalidated OR pg_get_constraintdef(c.oid) IS DISTINCT FROM e.definition
), checks(no,kind,check_name,total) AS (
 SELECT 1,'INFO','database_is_sirasa_db',(current_database()='sirasa_db')::integer::bigint
 UNION ALL SELECT 2,'INFO','master_total',count(*) FROM sirasa.shifts
 UNION ALL SELECT 3,'INFO','daily_total',count(*) FROM sirasa.daily_shifts
 UNION ALL SELECT 4,'INFO','routine_total',count(*) FROM sirasa.routine_service_policy_shifts
 UNION ALL SELECT 5,'BLOCK','invalid_master_same_day',count(*) FROM master_invalid
 UNION ALL SELECT 6,'BLOCK','invalid_daily_same_day',count(*) FROM daily_invalid
 UNION ALL SELECT 7,'BLOCK','invalid_routine_same_day',count(*) FROM routine_invalid
 UNION ALL SELECT 8,'BLOCK','daily_open_gap_lt_30m',count(*) FROM daily_gaps WHERE lo<prior_end+interval '30 minutes'
 UNION ALL SELECT 9,'BLOCK','routine_gap_lt_30m_including_week_wrap',count(*) FROM routine_gaps WHERE week_no=0 AND next_start<hi+interval '30 minutes'
 UNION ALL SELECT 10,'BLOCK','staff_effective_gap_lt_30m',count(*) FROM staff_gaps WHERE lo<prior_end+interval '30 minutes'
 UNION ALL SELECT 11,'BLOCK','active_duty_on_closed_snapshot',count(*) FROM active_duties WHERE daily_status='DITUTUP'
 UNION ALL SELECT 12,'REVIEW','active_duty_without_daily_snapshot',count(*) FROM active_duties WHERE daily_id IS NULL
 UNION ALL SELECT 13,'REVIEW','staff_multiple_shifts_per_day',count(*) FROM extra_staff
 UNION ALL SELECT 14,'REVIEW','constraint_drift_from_previous_audit',count(*) FROM drift
 UNION ALL SELECT 15,'REVIEW','effective_helper_already_exists',(to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NOT NULL)::integer::bigint
 UNION ALL SELECT 16,'REVIEW','active_event_triggers',count(*) FROM pg_event_trigger WHERE evtenabled<>'D'
 UNION ALL SELECT 17,'INFO','open_attendances',count(*) FROM sirasa.attendances WHERE checked_out_at IS NULL
 UNION ALL SELECT 18,'INFO','master_ending_24',count(*) FROM sirasa.shifts WHERE end_time=time '24:00'
 UNION ALL SELECT 19,'INFO','guard_time_edit_marker_present',coalesce((obj_description(to_regprocedure('sirasa.guard_daily_shift_01g2a()'),'pg_proc')='SIRASA daily time edit 001')::integer,0)::bigint
)
SELECT string_agg(check_name || '=' || total::text, ', ' ORDER BY no) INTO blocked
 FROM checks WHERE (kind IN ('BLOCK','REVIEW') AND total <> 0)
 OR (check_name='open_attendances' AND total <> 0)
 OR (check_name='database_is_sirasa_db' AND total <> 1)
 OR (check_name='guard_time_edit_marker_present' AND total <> 0);
 IF blocked IS NOT NULL THEN RAISE EXCEPTION 'REV006 precheck changed: %', blocked; END IF;
 RAISE NOTICE 'REV006 precheck under locks PASS';
END;
$data$;
-- Cyclic weekly exclusion, including Sunday -> Monday.
CREATE FUNCTION sirasa.schedule_week_gap_rev006(p_weekday smallint, p_start time, p_end time)
RETURNS tsmultirange LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $f$
 WITH bounds AS (SELECT date '2000-01-03' + (p_weekday::integer-1) + p_start AS lo,
 date '2000-01-03' + (p_weekday::integer-1) + p_end + interval '30 minutes' AS hi),
 edge AS (SELECT timestamp '2000-01-10' AS stop, interval '7 days' AS week)
 SELECT CASE WHEN hi>stop THEN tsmultirange(tsrange(lo,stop,'[)'),tsrange(timestamp '2000-01-03',hi-week,'[)'))
 ELSE tsmultirange(tsrange(lo,hi,'[)')) END FROM bounds CROSS JOIN edge
$f$;
ALTER TABLE sirasa.shifts DROP CONSTRAINT shifts_check,
 ADD CONSTRAINT shifts_check CHECK (start_time < end_time AND NOT (start_time=time '00:00' AND end_time=time '24:00'));
ALTER TABLE sirasa.daily_shifts DROP CONSTRAINT ck_daily_shift_hours,
 ADD CONSTRAINT ck_daily_shift_hours CHECK (start_time < end_time AND NOT (start_time=time '00:00' AND end_time=time '24:00'));
ALTER TABLE sirasa.routine_service_policy_shifts DROP CONSTRAINT routine_service_policy_shifts_check, DROP CONSTRAINT ex_routine_shift_gap_002,
 ADD CONSTRAINT routine_service_policy_shifts_check CHECK (start_time < end_time AND NOT (start_time=time '00:00' AND end_time=time '24:00')),
 ADD CONSTRAINT ex_routine_shift_gap_002 EXCLUDE USING gist (policy_id WITH =, sirasa.schedule_week_gap_rev006(weekday,start_time,end_time) WITH &&);

CREATE FUNCTION sirasa.effective_shift_window_004b3(p_day date,p_shift_id bigint)
RETURNS TABLE(id bigint,name varchar,start_time time,end_time time,is_active boolean,daily_shift_id bigint,daily_status varchar,starts_at timestamptz,ends_at timestamptz)
LANGUAGE sql STABLE SET search_path=pg_catalog AS $f$
 SELECT x.id,x.name,x.st,x.en,x.is_active,x.did,x.status,
 (p_day+x.st) AT TIME ZONE 'Asia/Jakarta',
 (p_day+x.en) AT TIME ZONE 'Asia/Jakarta'
 FROM (SELECT s.id,s.name,coalesce(d.start_time,s.start_time) st,coalesce(d.end_time,s.end_time) en,
 s.is_active,d.id did,d.status FROM sirasa.shifts s LEFT JOIN sirasa.daily_shifts d ON d.shift_id=s.id AND d.work_date=p_day WHERE s.id=p_shift_id) x
$f$;

CREATE OR REPLACE FUNCTION sirasa.issue_counter_ticket(p_category character varying, p_attendance_id bigint, p_counter_id bigint)
 RETURNS sirasa.tickets
 LANGUAGE plpgsql
 SET search_path TO 'sirasa', 'public'
AS $function$
DECLARE
    v_now TIMESTAMPTZ;
    v_start TIMESTAMPTZ;
    v_end TIMESTAMPTZ;
    v_today DATE;
    v_number INTEGER;
    v_ticket sirasa.tickets%ROWTYPE;
BEGIN
    IF p_category IS NULL OR p_category NOT IN ('REGULER','PRIORITAS') THEN
        RAISE EXCEPTION 'Kategori antrean harus Reguler atau Prioritas';
    END IF;

    SELECT da.work_date, sh.starts_at, sh.ends_at INTO v_today, v_start, v_end
      FROM sirasa.attendances a
      JOIN sirasa.duty_assignments da ON da.id=a.assignment_id
      JOIN sirasa.users u ON u.id=da.user_id
      JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date,da.shift_id) sh ON TRUE
      JOIN sirasa.counters c ON c.id=da.counter_id
     WHERE a.id=p_attendance_id AND da.duty_type='LOKET'
       AND da.counter_id=p_counter_id AND da.status='TERJADWAL'
       AND sh.is_active AND c.is_active
       AND sh.daily_status IS DISTINCT FROM 'DITUTUP'
       AND u.role='LOKET' AND u.is_active
       AND a.checked_out_at IS NULL AND a.availability='AKTIF'
     FOR UPDATE OF a,da;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Petugas Loket belum check-in atau sedang di luar jadwal';
    END IF;
    v_now := clock_timestamp();
    IF v_today <> (v_now AT TIME ZONE 'Asia/Jakarta')::date OR v_now < v_start OR v_now >= v_end THEN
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
$function$;

CREATE OR REPLACE FUNCTION sirasa.available_clinic_slots(p_session_id bigint)
 RETURNS integer
 LANGUAGE plpgsql
 SET search_path TO 'sirasa', 'public'
AS $function$
DECLARE
  v_session clinic_sessions%ROWTYPE;
  v_shift RECORD;
  v_start TIMESTAMPTZ;
  v_end TIMESTAMPTZ;
  v_minutes NUMERIC;
  v_capacity INTEGER;
  v_reserved INTEGER;
BEGIN
  SELECT * INTO STRICT v_session FROM clinic_sessions WHERE id=p_session_id;
  SELECT * INTO STRICT v_shift FROM sirasa.effective_shift_window_004b3(v_session.service_date,v_session.shift_id);
  IF NOT v_shift.is_active OR v_shift.daily_status = 'DITUTUP' THEN RETURN 0; END IF;
  v_start := v_shift.starts_at;
  v_end := v_shift.ends_at;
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
$function$;

CREATE OR REPLACE FUNCTION sirasa.issue_ticket(p_category character varying, p_attendance_id bigint, p_station_id bigint)
 RETURNS sirasa.tickets
 LANGUAGE plpgsql
 SET search_path TO 'sirasa', 'public'
AS $function$
BEGIN
 RAISE EXCEPTION 'Penerbitan tiket baru hanya melalui Loket';
END;
$function$;

CREATE OR REPLACE FUNCTION sirasa.guard_daily_shift_01g2a()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO 'pg_catalog', 'sirasa'
AS $function$
DECLARE p sirasa.scheduling_periods%ROWTYPE;
        m sirasa.shifts%ROWTYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        SELECT * INTO p FROM sirasa.scheduling_periods WHERE id = OLD.period_id FOR UPDATE;
        IF OLD.shift_index IS NOT NULL OR p.status = 'PUBLISHED' THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: shift berindeks atau terbit tidak boleh dihapus.';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.id IS DISTINCT FROM OLD.id OR NEW.period_id IS DISTINCT FROM OLD.period_id
           OR NEW.shift_id IS DISTINCT FROM OLD.shift_id OR NEW.work_date IS DISTINCT FROM OLD.work_date
           OR NEW.created_by IS DISTINCT FROM OLD.created_by OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: identitas shift dan metadata penciptaan tidak boleh berubah.';
        END IF;
        IF OLD.shift_index IS NOT NULL AND NEW.shift_index IS DISTINCT FROM OLD.shift_index THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: indeks yang sudah ditetapkan tidak boleh berubah.';
        END IF;
        IF NEW.start_time IS DISTINCT FROM OLD.start_time OR NEW.end_time IS DISTINCT FROM OLD.end_time THEN
            -- App service must still authenticate Admin, confirm preview and write audit.
            -- DB connection identity is not the SIRASA application user.
            IF OLD.status <> 'TERBUKA' OR NEW.status IS DISTINCT FROM OLD.status
               OR NEW.shift_index IS DISTINCT FROM OLD.shift_index THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: edit hanya jam shift terbuka.';
            END IF;
            IF NEW.start_time >= NEW.end_time OR (NEW.start_time=time '00:00' AND NEW.end_time=time '24:00') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: jam Same-Day tidak valid.';
            END IF;
            IF current_setting('transaction_isolation') <> 'read committed' THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: edit wajib READ COMMITTED.';
            END IF;
            -- Existing service takes stronger locks first; direct SQL fails closed if busy.
            LOCK TABLE sirasa.shifts, sirasa.users, sirasa.counters, sirasa.clinics,
              sirasa.rooms, sirasa.doctor_clinic_eligibility, sirasa.staff_unavailability,
              sirasa.duty_assignments, sirasa.attendances, sirasa.clinic_sessions,
              sirasa.tickets IN SHARE MODE NOWAIT;
            IF (clock_timestamp() AT TIME ZONE 'Asia/Jakarta') >
              NEW.work_date + LEAST(OLD.start_time,NEW.start_time) - interval '3 hours' THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: batas H-3 terlewati.';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM sirasa.shifts WHERE id=NEW.shift_id AND is_active)
              OR NOT EXISTS (SELECT 1 FROM sirasa.duty_assignments a WHERE a.work_date=NEW.work_date AND a.shift_id=NEW.shift_id AND a.status='TERJADWAL') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: master atau penugasan aktif tidak tersedia.';
            END IF;
            IF EXISTS (SELECT 1 FROM sirasa.attendances t JOIN sirasa.duty_assignments a ON a.id=t.assignment_id
                  WHERE a.work_date=NEW.work_date AND a.shift_id=NEW.shift_id)
              OR EXISTS (SELECT 1 FROM sirasa.clinic_sessions WHERE service_date=NEW.work_date AND shift_id=NEW.shift_id)
              OR EXISTS (SELECT 1 FROM sirasa.tickets WHERE service_date=NEW.work_date) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: ada riwayat check-in, sesi atau tiket.';
            END IF;
            IF EXISTS (SELECT 1 FROM sirasa.duty_assignments a
                  LEFT JOIN sirasa.users u ON u.id=a.user_id
                  LEFT JOIN sirasa.counters c ON c.id=a.counter_id
                  LEFT JOIN sirasa.clinics cl ON cl.id=a.clinic_id
                  LEFT JOIN sirasa.rooms r ON r.id=a.room_id
                  LEFT JOIN sirasa.clinics rc ON rc.id=r.clinic_id
                  WHERE a.work_date=NEW.work_date AND a.shift_id=NEW.shift_id AND a.status='TERJADWAL'
                    AND (u.is_active IS DISTINCT FROM TRUE OR u.role IS DISTINCT FROM a.duty_type
                         OR CASE a.duty_type WHEN 'LOKET' THEN c.is_active IS DISTINCT FROM TRUE
                           WHEN 'POLI' THEN cl.is_active IS DISTINCT FROM TRUE
                           WHEN 'DOKTER' THEN r.is_active IS DISTINCT FROM TRUE OR rc.is_active IS DISTINCT FROM TRUE
                             OR NOT EXISTS (SELECT 1 FROM sirasa.doctor_clinic_eligibility e
                                 WHERE e.doctor_user_id=a.user_id AND e.clinic_id=r.clinic_id AND e.is_active)
                           ELSE TRUE END)) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: akun, fasilitas atau kualifikasi tidak valid.';
            END IF;
            IF EXISTS (SELECT 1 FROM sirasa.duty_assignments a JOIN sirasa.staff_unavailability l ON l.staff_user_id=a.user_id
                  WHERE a.work_date=NEW.work_date AND a.shift_id=NEW.shift_id AND a.status='TERJADWAL'
                    AND l.revoked_at IS NULL AND l.starts_at < NEW.work_date+NEW.end_time
                    AND l.ends_at > NEW.work_date+NEW.start_time) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: konflik izin petugas.';
            END IF;
            IF EXISTS (SELECT 1 FROM sirasa.duty_assignments a JOIN sirasa.duty_assignments b
                    ON b.user_id=a.user_id AND b.id<>a.id AND b.work_date=a.work_date AND b.status='TERJADWAL'
                  WHERE a.work_date=NEW.work_date AND a.shift_id=NEW.shift_id AND a.status='TERJADWAL') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: ada shift tambahan pada tanggal sama.';
            END IF;
            -- Open daily snapshots use the existing cross-date exclusion constraint.
            -- Missing/closed legacy snapshots with active duties must never be ignored.
            IF EXISTS (SELECT 1 FROM sirasa.duty_assignments a
                  LEFT JOIN sirasa.daily_shifts d ON d.work_date=a.work_date AND d.shift_id=a.shift_id
                  WHERE a.status='TERJADWAL' AND a.work_date BETWEEN NEW.work_date-2 AND NEW.work_date+2
                    AND (d.id IS NULL OR d.status='DITUTUP')) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: snapshot tetangga belum lengkap atau tertutup.';
            END IF;
        END IF;
    END IF;
    -- Serialize child validation with changes to publication state of the parent.
    SELECT * INTO p FROM sirasa.scheduling_periods WHERE id = NEW.period_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '23503', MESSAGE = '01G2A: periode tidak ditemukan.';
    END IF;
    IF NEW.work_date NOT BETWEEN p.week_start AND p.week_end THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: tanggal shift di luar periode.';
    END IF;
    IF p.status = 'PUBLISHED' AND (NEW.shift_index IS NULL OR NEW.work_date < p.published_from) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: shift terbit memerlukan indeks dan tanggal dalam cakupan publikasi.';
    END IF;
    IF TG_OP = 'INSERT' THEN
        PERFORM sirasa.require_schedule_admin_01g2a(NEW.created_by);
        SELECT * INTO m FROM sirasa.shifts WHERE id = NEW.shift_id FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION USING ERRCODE = '23503', MESSAGE = '01G2A: master shift tidak ditemukan.';
        END IF;
        IF NOT m.is_active OR NEW.start_time IS DISTINCT FROM m.start_time OR NEW.end_time IS DISTINCT FROM m.end_time THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: snapshot awal harus sama dengan master shift aktif.';
        END IF;
        NEW.created_at := clock_timestamp();
    END IF;
    RETURN NEW;
END;
$function$;
COMMENT ON FUNCTION sirasa.guard_daily_shift_01g2a() IS 'SIRASA daily time edit 001';
CREATE FUNCTION sirasa.require_loket_ticket_024h() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $f$
BEGIN
 IF NEW.station_id IS NOT NULL OR NEW.issued_at_counter_id IS NULL THEN
  RAISE EXCEPTION 'Tiket baru wajib diterbitkan Loket';
 END IF;
 RETURN NEW;
END;
$f$;
CREATE TRIGGER require_loket_ticket_024h BEFORE INSERT ON sirasa.tickets FOR EACH ROW EXECUTE FUNCTION sirasa.require_loket_ticket_024h();


-- Test range arithmetic and existing effective snapshots without modifying rows.
DO $helper_tests$
BEGIN
 IF date '2030-01-01'+time '24:00' <> timestamp '2030-01-02 00:00:00' THEN
   RAISE EXCEPTION '24:00 arithmetic mismatch'; END IF;
 IF NOT (sirasa.schedule_week_gap_rev006(7::smallint,time '22:00',time '24:00') &&
         sirasa.schedule_week_gap_rev006(1::smallint,time '00:29',time '08:00')) THEN
   RAISE EXCEPTION 'Sunday to Monday 29-minute gap accepted'; END IF;
 IF sirasa.schedule_week_gap_rev006(7::smallint,time '22:00',time '24:00') &&
    sirasa.schedule_week_gap_rev006(1::smallint,time '00:30',time '08:00') THEN
   RAISE EXCEPTION 'Sunday to Monday exact gap rejected'; END IF;
 IF EXISTS (SELECT 1 FROM sirasa.daily_shifts d
     CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w
     WHERE w.daily_shift_id IS DISTINCT FROM d.id OR w.start_time IS DISTINCT FROM d.start_time
       OR w.end_time IS DISTINCT FROM d.end_time OR w.daily_status IS DISTINCT FROM d.status
       OR w.starts_at IS DISTINCT FROM ((d.work_date+d.start_time) AT TIME ZONE 'Asia/Jakarta')
       OR w.ends_at IS DISTINCT FROM ((d.work_date+d.end_time) AT TIME ZONE 'Asia/Jakarta')) THEN
   RAISE EXCEPTION 'Effective snapshot mismatch'; END IF;
 IF (SELECT count(*) FROM sirasa.daily_shifts d CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w)
       <> (SELECT count(*) FROM sirasa.daily_shifts) THEN RAISE EXCEPTION 'Missing effective row'; END IF;
 RAISE NOTICE 'REV006 helper and weekly boundary PASS';
END;
$helper_tests$;

-- Explicit synthetic master only, with a fixed unused ID; no identity sequence advancement.
-- Nested exception rolls back the synthetic row before the rest of the tests.
DO $midnight_fixture$
DECLARE w record;
BEGIN
 IF EXISTS (SELECT 1 FROM sirasa.shifts WHERE id=-900006 OR name='__REV006_ROLLBACK_FIXTURE__') THEN
    RAISE EXCEPTION 'Reserved fixture identity already exists'; END IF;
 BEGIN
   INSERT INTO sirasa.shifts(id,name,start_time,end_time,is_active) OVERRIDING SYSTEM VALUE
     VALUES (-900006,'__REV006_ROLLBACK_FIXTURE__',time '23:00',time '24:00',true);
   SELECT * INTO STRICT w FROM sirasa.effective_shift_window_004b3(date '2030-01-01',-900006::bigint);
   IF w.daily_shift_id IS NOT NULL OR w.end_time IS DISTINCT FROM time '24:00'
      OR w.ends_at IS DISTINCT FROM (timestamp '2030-01-02 00:00:00' AT TIME ZONE 'Asia/Jakarta')
      OR w.ends_at-w.starts_at <> interval '1 hour' THEN RAISE EXCEPTION '24:00 helper fixture mismatch'; END IF;
   RAISE EXCEPTION USING ERRCODE='PZ006', MESSAGE='Rollback synthetic master fixture';
 EXCEPTION WHEN SQLSTATE 'PZ006' THEN NULL;
 END;
 IF EXISTS (SELECT 1 FROM sirasa.shifts WHERE id=-900006) THEN RAISE EXCEPTION 'Fixture not rolled back'; END IF;
 RAISE NOTICE 'REV006 actual helper with 24:00 PASS (fixture reverted)';
END;
$midnight_fixture$;

-- Copied CHECKs and exclusions only (no application triggers or foreign keys).
CREATE TEMP TABLE rev006_test_master (LIKE sirasa.shifts INCLUDING CONSTRAINTS INCLUDING INDEXES) ON COMMIT DROP;
CREATE TEMP TABLE rev006_test_daily (LIKE sirasa.daily_shifts INCLUDING CONSTRAINTS INCLUDING INDEXES) ON COMMIT DROP;
CREATE TEMP TABLE rev006_test_routine (LIKE sirasa.routine_service_policy_shifts INCLUDING CONSTRAINTS INCLUDING INDEXES) ON COMMIT DROP;
DO $constraints_tests$
DECLARE pair record; bad boolean;
BEGIN
 INSERT INTO pg_temp.rev006_test_master(id,name,start_time,end_time,is_active) VALUES
   (1,'EARLY',time '00:00',time '06:00',true),(2,'LATE',time '23:00',time '24:00',true);
 FOR pair IN SELECT * FROM (VALUES (time '23:00',time '01:00'),(time '08:00',time '08:00'),
    (time '00:00',time '24:00'),(time '24:00',time '06:00')) AS v(st,en) LOOP
   bad:=false;
   BEGIN INSERT INTO pg_temp.rev006_test_master(id,name,start_time,end_time,is_active) VALUES(3,'INVALID',pair.st,pair.en,true);
   EXCEPTION WHEN check_violation THEN bad:=true; END;
   IF NOT bad THEN RAISE EXCEPTION 'Master invalid interval accepted: %/%',pair.st,pair.en; END IF;
   bad:=false;
   BEGIN INSERT INTO pg_temp.rev006_test_daily(id,period_id,shift_id,work_date,shift_index,start_time,end_time,status,created_by,created_at)
     VALUES(90,1,90,date '2030-01-08',90,pair.st,pair.en,'TERBUKA',1,clock_timestamp());
   EXCEPTION WHEN check_violation THEN bad:=true; END;
   IF NOT bad THEN RAISE EXCEPTION 'Daily invalid interval accepted'; END IF;
   bad:=false;
   BEGIN INSERT INTO pg_temp.rev006_test_routine(policy_id,weekday,shift_id,start_time,end_time) VALUES(90,3,90,pair.st,pair.en);
   EXCEPTION WHEN check_violation THEN bad:=true; END;
   IF NOT bad THEN RAISE EXCEPTION 'Routine invalid interval accepted'; END IF;
 END LOOP;
 INSERT INTO pg_temp.rev006_test_daily(id,period_id,shift_id,work_date,shift_index,start_time,end_time,status,created_by,created_at)
 VALUES(1,1,1,date '2030-01-01',1,time '23:00',time '24:00','TERBUKA',1,clock_timestamp());
 bad:=false;
 BEGIN INSERT INTO pg_temp.rev006_test_daily(id,period_id,shift_id,work_date,shift_index,start_time,end_time,status,created_by,created_at)
   VALUES(2,1,2,date '2030-01-02',1,time '00:29',time '08:00','TERBUKA',1,clock_timestamp());
 EXCEPTION WHEN exclusion_violation THEN bad:=true; END;
 IF NOT bad THEN RAISE EXCEPTION 'Daily 29-minute gap accepted'; END IF;
 INSERT INTO pg_temp.rev006_test_daily(id,period_id,shift_id,work_date,shift_index,start_time,end_time,status,created_by,created_at)
 VALUES(3,1,2,date '2030-01-02',1,time '00:30',time '08:00','TERBUKA',1,clock_timestamp());
 INSERT INTO pg_temp.rev006_test_routine(policy_id,weekday,shift_id,start_time,end_time) VALUES(1,7,1,time '23:00',time '24:00');
 bad:=false;
 BEGIN INSERT INTO pg_temp.rev006_test_routine(policy_id,weekday,shift_id,start_time,end_time) VALUES(1,1,2,time '00:29',time '08:00');
 EXCEPTION WHEN exclusion_violation THEN bad:=true; END;
 IF NOT bad THEN RAISE EXCEPTION 'Routine 29-minute gap accepted'; END IF;
 INSERT INTO pg_temp.rev006_test_routine(policy_id,weekday,shift_id,start_time,end_time) VALUES(1,1,2,time '00:30',time '08:00');
 RAISE NOTICE 'REV006 constraints PASS: invalid intervals rejected and exact cross-date gap accepted';
END;
$constraints_tests$;

-- Actual guard function attached to an isolated temporary row. No genuine row altered here.
CREATE TEMP TABLE rev006_guard_fixture (LIKE sirasa.daily_shifts INCLUDING CONSTRAINTS) ON COMMIT DROP;
INSERT INTO pg_temp.rev006_guard_fixture(id,period_id,shift_id,work_date,shift_index,start_time,end_time,status,created_by,created_at)
 VALUES(1,1,1,date '2000-01-03',1,time '08:00',time '12:00','TERBUKA',1,clock_timestamp());
CREATE TRIGGER rev006_guard_fixture BEFORE UPDATE ON pg_temp.rev006_guard_fixture
 FOR EACH ROW EXECUTE FUNCTION sirasa.guard_daily_shift_01g2a();
DO $guard_tests$
DECLARE bad boolean;
BEGIN
 bad:=false;
 BEGIN UPDATE pg_temp.rev006_guard_fixture SET end_time=time '01:00';
 EXCEPTION WHEN check_violation THEN
   IF SQLERRM <> 'REV006: jam Same-Day tidak valid.' THEN RAISE; END IF; bad:=true;
 END;
 IF NOT bad THEN RAISE EXCEPTION 'Guard allowed overnight edit'; END IF;
 bad:=false;
 BEGIN UPDATE pg_temp.rev006_guard_fixture SET end_time=time '13:00';
 EXCEPTION WHEN check_violation THEN
   IF SQLERRM <> 'REV006: batas H-3 terlewati.' THEN RAISE; END IF; bad:=true;
 END;
 IF NOT bad THEN RAISE EXCEPTION 'Guard allowed expired edit'; END IF;
 bad:=false;
 BEGIN UPDATE pg_temp.rev006_guard_fixture SET end_time=time '13:00',shift_index=2;
 EXCEPTION WHEN check_violation THEN bad:=true; END;
 IF NOT bad THEN RAISE EXCEPTION 'Guard allowed renumber'; END IF;
 bad:=false;
 BEGIN UPDATE pg_temp.rev006_guard_fixture SET end_time=time '13:00',status='DITUTUP';
 EXCEPTION WHEN check_violation THEN
   IF SQLERRM <> 'REV006: edit hanya jam shift terbuka.' THEN RAISE; END IF; bad:=true;
 END;
 IF NOT bad THEN RAISE EXCEPTION 'Guard allowed edit plus closure'; END IF;
 RAISE NOTICE 'REV006 guard negative tests PASS';
END;
$guard_tests$;

-- Optional actual row edit, shortened by one minute, in a nested rollback.
-- Only known business blockers are skippable; unknown errors fail the candidate.
DO $actual_edit$
DECLARE d record; changed boolean:=false; affected bigint;
BEGIN
 FOR d IN SELECT id,end_time FROM sirasa.daily_shifts
    WHERE status='TERBUKA' AND work_date+start_time > (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')+interval '3 hours'
      AND end_time-start_time>interval '1 minute' ORDER BY work_date,start_time,id LOOP
   BEGIN
     UPDATE sirasa.daily_shifts SET end_time=d.end_time-interval '1 minute' WHERE id=d.id;
     GET DIAGNOSTICS affected=ROW_COUNT;
     IF affected<>1 THEN RAISE EXCEPTION 'Expected exactly one edited row'; END IF;
     RAISE EXCEPTION USING ERRCODE='PZ006', MESSAGE='Rollback actual edit fixture';
   EXCEPTION WHEN SQLSTATE 'PZ006' THEN changed:=true;
     WHEN check_violation THEN
       IF SQLERRM NOT IN ('REV006: batas H-3 terlewati.', 'REV006: master atau penugasan aktif tidak tersedia.',
         'REV006: ada riwayat check-in, sesi atau tiket.', 'REV006: akun, fasilitas atau kualifikasi tidak valid.',
         'REV006: konflik izin petugas.', 'REV006: ada shift tambahan pada tanggal sama.',
         'REV006: snapshot tetangga belum lengkap atau tertutup.') THEN RAISE; END IF;
   END;
   IF changed THEN
     IF (SELECT end_time FROM sirasa.daily_shifts WHERE id=d.id) IS DISTINCT FROM d.end_time THEN
       RAISE EXCEPTION 'Actual shift edit fixture not rolled back'; END IF;
     RAISE NOTICE 'REV006 actual daily shift guard positive PASS (row reverted)';
     EXIT;
   END IF;
 END LOOP;
 IF NOT changed THEN RAISE NOTICE 'REV006 actual daily shift guard positive SKIP: no eligible existing row; integration test still needed'; END IF;
END;
$actual_edit$;

-- Negative issuer calls cannot allocate a number. Existing sessions: read-only capacity smoke test.
DO $issuer_tests$
DECLARE bad boolean; cs record; n integer; tested integer:=0;
BEGIN
 bad:=false;
 BEGIN PERFORM sirasa.issue_ticket('REGULER',-1::bigint,-1::bigint);
 EXCEPTION WHEN raise_exception THEN
   IF SQLERRM <> 'Penerbitan tiket baru hanya melalui Loket' THEN RAISE; END IF; bad:=true;
 END;
 IF NOT bad THEN RAISE EXCEPTION 'Legacy issuer accepted'; END IF;
 bad:=false;
 BEGIN PERFORM sirasa.issue_counter_ticket('REGULER',NULL::bigint,NULL::bigint);
 EXCEPTION WHEN raise_exception THEN
   IF SQLERRM <> 'Petugas Loket belum check-in atau sedang di luar jadwal' THEN RAISE; END IF; bad:=true;
 END;
 IF NOT bad THEN RAISE EXCEPTION 'Invalid Loket attendance accepted'; END IF;
 FOR cs IN SELECT id FROM sirasa.clinic_sessions ORDER BY id LIMIT 20 LOOP
   n:=sirasa.available_clinic_slots(cs.id);
   IF n IS NULL OR n<0 THEN RAISE EXCEPTION 'Capacity invalid'; END IF;
   tested:=tested+1;
 END LOOP;
 RAISE NOTICE 'REV006 issuer negative PASS; capacity sessions checked=% (0 means SKIP)',tested;
 RAISE NOTICE 'SCHEDULE-DB-REV006-001 SQL CANDIDATE PASS (mandatory assertions only) — rolling back';
END;
$issuer_tests$;
ROLLBACK;
