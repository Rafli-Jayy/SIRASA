-- Run separately after candidate; no schema or data changes.
BEGIN READ ONLY;
SET LOCAL search_path=pg_catalog;
DO $database$
BEGIN
 IF current_database() <> 'sirasa_db' THEN RAISE EXCEPTION 'Wrong database'; END IF;
 IF to_regprocedure('sirasa.schedule_week_gap_024h(smallint,time without time zone,time without time zone)') IS NOT NULL
 OR to_regprocedure('sirasa.require_loket_ticket_024h()') IS NOT NULL
 OR EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='sirasa.tickets'::regclass AND tgname='require_loket_ticket_024h') THEN
  RAISE EXCEPTION 'Candidate objects still exist; stop and investigate';
 END IF;
END;
$database$;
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
SELECT 'ROLLBACK VERIFIED: original definitions match' AS result, current_database() AS database_name,
 to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NULL AS helper_absent,
 to_regprocedure('sirasa.schedule_week_gap_024h(smallint,time without time zone,time without time zone)') IS NULL AS week_helper_absent,
 NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='sirasa.tickets'::regclass AND tgname='require_loket_ticket_024h') AS new_trigger_absent,
 (SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='sirasa.shifts'::regclass AND conname='shifts_check') AS original_master_constraint;

ROLLBACK;
