-- SCHEDULE-DB-024H-001 FIX-001: uji rollback pada sirasa_db yang ada.
-- WAJIB: backup Custom selesai, semua klien SIRASA/voice berhenti, Query Tool baru.
-- Jalankan SELURUH file sekaligus. Jangan pilih potongan SQL, jangan COMMIT.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '120s';
SET LOCAL idle_in_transaction_session_timeout = '60s';
SET LOCAL search_path = pg_catalog;
DO $test_database$
BEGIN
 IF current_database() <> 'sirasa_db' THEN
  RAISE EXCEPTION 'FIX-001 hanya untuk sirasa_db';
 END IF;
 IF EXISTS (SELECT 1 FROM pg_event_trigger WHERE evtenabled <> 'D') THEN
  RAISE EXCEPTION 'Ada event trigger aktif; hentikan audit dan periksa efek DDL terlebih dahulu';
 END IF;
 IF EXISTS (SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
    AND pid<>pg_backend_pid() AND backend_type='client backend'
    AND state IS DISTINCT FROM 'idle') THEN
  RAISE EXCEPTION 'Ada sesi lain aktif atau transaksi terbuka; tutup aplikasi dan Query Tool lain';
 END IF;
END;
$test_database$;
LOCK TABLE sirasa.shifts, sirasa.daily_shifts, sirasa.routine_service_policy_shifts,
 sirasa.duty_assignments, sirasa.attendances, sirasa.clinic_sessions, sirasa.tickets,
 sirasa.daily_ticket_sequences IN ACCESS EXCLUSIVE MODE NOWAIT;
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

-- Cyclic weekly exclusion, including Sunday -> Monday.
CREATE FUNCTION sirasa.schedule_week_gap_024h(p_weekday smallint, p_start time, p_end time)
RETURNS tsmultirange LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $f$
 WITH bounds AS (SELECT date '2000-01-03' + (p_weekday::integer-1) + p_start AS lo,
 date '2000-01-03' + (p_weekday::integer-1) + p_end + CASE WHEN p_end<p_start THEN interval '1 day' ELSE interval '0' END + interval '30 minutes' AS hi),
 edge AS (SELECT timestamp '2000-01-10' AS stop, interval '7 days' AS week)
 SELECT CASE WHEN hi>stop THEN tsmultirange(tsrange(lo,stop,'[)'),tsrange(timestamp '2000-01-03',hi-week,'[)'))
 ELSE tsmultirange(tsrange(lo,hi,'[)')) END FROM bounds CROSS JOIN edge
$f$;
ALTER TABLE sirasa.shifts DROP CONSTRAINT shifts_check,
 ADD CONSTRAINT shifts_check CHECK (start_time<>end_time AND start_time<time '24:00' AND end_time<time '24:00');
ALTER TABLE sirasa.daily_shifts DROP CONSTRAINT ck_daily_shift_hours, DROP CONSTRAINT ex_daily_shift_open_gap,
 ADD CONSTRAINT ck_daily_shift_hours CHECK (start_time<>end_time AND start_time<time '24:00' AND end_time<time '24:00'),
 ADD CONSTRAINT ex_daily_shift_open_gap EXCLUDE USING gist
 (tsrange(work_date+start_time,work_date+end_time+CASE WHEN end_time<start_time THEN interval '1 day' ELSE interval '0' END+interval '30 minutes','[)') WITH &&) WHERE (status='TERBUKA');
ALTER TABLE sirasa.routine_service_policy_shifts DROP CONSTRAINT routine_service_policy_shifts_check, DROP CONSTRAINT ex_routine_shift_gap_002,
 ADD CONSTRAINT routine_service_policy_shifts_check CHECK (start_time<>end_time AND start_time<time '24:00' AND end_time<time '24:00'),
 ADD CONSTRAINT ex_routine_shift_gap_002 EXCLUDE USING gist (policy_id WITH =, sirasa.schedule_week_gap_024h(weekday,start_time,end_time) WITH &&);

CREATE FUNCTION sirasa.effective_shift_window_004b3(p_day date,p_shift_id bigint)
RETURNS TABLE(id bigint,name varchar,start_time time,end_time time,is_active boolean,daily_shift_id bigint,daily_status varchar,starts_at timestamptz,ends_at timestamptz)
LANGUAGE sql STABLE SET search_path=pg_catalog AS $f$
 SELECT x.id,x.name,x.st,x.en,x.is_active,x.did,x.status,
 (p_day+x.st) AT TIME ZONE 'Asia/Jakarta',
 (p_day+x.en+CASE WHEN x.en<x.st THEN interval '1 day' ELSE interval '0' END) AT TIME ZONE 'Asia/Jakarta'
 FROM (SELECT s.id,s.name,coalesce(d.start_time,s.start_time) st,coalesce(d.end_time,s.end_time) en,
 s.is_active,d.id did,d.status FROM sirasa.shifts s LEFT JOIN sirasa.daily_shifts d ON d.shift_id=s.id AND d.work_date=p_day WHERE s.id=p_shift_id) x
$f$;

CREATE OR REPLACE FUNCTION sirasa.issue_counter_ticket(p_category character varying, p_attendance_id bigint, p_counter_id bigint)
 RETURNS sirasa.tickets
 LANGUAGE plpgsql
 SET search_path TO 'sirasa', 'public'
AS $function$
DECLARE
    v_now TIMESTAMPTZ := clock_timestamp();
    v_today DATE;
    v_number INTEGER;
    v_ticket sirasa.tickets%ROWTYPE;
BEGIN
    IF p_category IS NULL OR p_category NOT IN ('REGULER','PRIORITAS') THEN
        RAISE EXCEPTION 'Kategori antrean harus Reguler atau Prioritas';
    END IF;

    SELECT da.work_date INTO v_today
      FROM sirasa.attendances a
      JOIN sirasa.duty_assignments da ON da.id=a.assignment_id
      JOIN sirasa.users u ON u.id=da.user_id
      JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date,da.shift_id) sh ON TRUE
      JOIN sirasa.counters c ON c.id=da.counter_id
     WHERE a.id=p_attendance_id AND da.duty_type='LOKET'
       AND da.counter_id=p_counter_id AND da.status='TERJADWAL'
       AND sh.is_active AND c.is_active
       AND sh.daily_status IS DISTINCT FROM 'DITUTUP'
       AND sh.starts_at <= v_now AND v_now < sh.ends_at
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

-- Daily edit guard intentionally unchanged; source follow-up needed.
CREATE FUNCTION sirasa.require_loket_ticket_024h() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $f$
BEGIN
 IF NEW.station_id IS NOT NULL OR NEW.issued_at_counter_id IS NULL THEN
  RAISE EXCEPTION 'Tiket baru wajib diterbitkan Loket';
 END IF;
 RETURN NEW;
END;
$f$;
CREATE TRIGGER require_loket_ticket_024h BEFORE INSERT ON sirasa.tickets FOR EACH ROW EXECUTE FUNCTION sirasa.require_loket_ticket_024h();

DO $tests$
BEGIN
 IF NOT (sirasa.schedule_week_gap_024h(7::smallint,time '22:00',time '06:00') && sirasa.schedule_week_gap_024h(1::smallint,time '06:29',time '09:00')) THEN RAISE EXCEPTION 'Sunday overlap missing'; END IF;
 IF sirasa.schedule_week_gap_024h(7::smallint,time '22:00',time '06:00') && sirasa.schedule_week_gap_024h(1::smallint,time '06:30',time '09:00') THEN RAISE EXCEPTION 'Exact gap rejected'; END IF;
 IF NOT (sirasa.schedule_week_gap_024h(1::smallint,time '22:00',time '06:00') && sirasa.schedule_week_gap_024h(2::smallint,time '05:00',time '07:00')) THEN RAISE EXCEPTION 'Overnight overlap missing'; END IF;
 IF EXISTS (SELECT 1 FROM sirasa.daily_shifts d CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w WHERE w.daily_shift_id IS DISTINCT FROM d.id OR w.start_time IS DISTINCT FROM d.start_time OR w.end_time IS DISTINCT FROM d.end_time OR w.daily_status IS DISTINCT FROM d.status OR w.ends_at<=w.starts_at) THEN RAISE EXCEPTION 'Snapshot contract mismatch'; END IF;
 RAISE NOTICE 'Helper assertions PASS';
END;
$tests$;

-- Synthetic fixtures only in temporary tables. LIKE copies CHECKs and exclusion indexes,
-- not foreign keys or application triggers; no patient/attendance/ticket rows are inserted.
CREATE TEMP TABLE schedule_test_daily (LIKE sirasa.daily_shifts INCLUDING CONSTRAINTS INCLUDING INDEXES) ON COMMIT DROP;
CREATE TEMP TABLE schedule_test_routine (LIKE sirasa.routine_service_policy_shifts INCLUDING CONSTRAINTS INCLUDING INDEXES) ON COMMIT DROP;
CREATE TEMP TABLE schedule_test_master (LIKE sirasa.shifts INCLUDING CONSTRAINTS INCLUDING INDEXES) ON COMMIT DROP;
DO $fixtures$
DECLARE bad boolean;
BEGIN
 INSERT INTO pg_temp.schedule_test_master (id,name,start_time,end_time,is_active) VALUES (1,'TEST',time '22:00',time '06:00',true);
 bad := false;
 BEGIN
  INSERT INTO pg_temp.schedule_test_master (id,name,start_time,end_time,is_active) VALUES (2,'INVALID',time '06:00',time '06:00',true);
 EXCEPTION WHEN check_violation THEN bad := true;
 END;
 IF NOT bad THEN RAISE EXCEPTION 'Equal hours accepted'; END IF;
 INSERT INTO pg_temp.schedule_test_daily (id,period_id,shift_id,work_date,shift_index,start_time,end_time,status,created_by,created_at)
 VALUES (1,1,1,date '2030-01-01',1,time '22:00',time '06:00','TERBUKA',1,clock_timestamp());
 bad := false;
 BEGIN
  INSERT INTO pg_temp.schedule_test_daily (id,period_id,shift_id,work_date,shift_index,start_time,end_time,status,created_by,created_at)
  VALUES (2,1,2,date '2030-01-02',1,time '06:29',time '08:00','TERBUKA',1,clock_timestamp());
 EXCEPTION WHEN exclusion_violation THEN bad := true;
 END;
 IF NOT bad THEN RAISE EXCEPTION 'Daily exclusion failed'; END IF;
 INSERT INTO pg_temp.schedule_test_daily (id,period_id,shift_id,work_date,shift_index,start_time,end_time,status,created_by,created_at)
 VALUES (3,1,2,date '2030-01-02',1,time '06:30',time '08:00','TERBUKA',1,clock_timestamp());
 INSERT INTO pg_temp.schedule_test_routine (policy_id,weekday,shift_id,start_time,end_time) VALUES (1,7,1,time '22:00',time '06:00');
 bad := false;
 BEGIN
  INSERT INTO pg_temp.schedule_test_routine (policy_id,weekday,shift_id,start_time,end_time) VALUES (1,1,2,time '06:29',time '08:00');
 EXCEPTION WHEN exclusion_violation THEN bad := true;
 END;
 IF NOT bad THEN RAISE EXCEPTION 'Weekly exclusion failed'; END IF;
 INSERT INTO pg_temp.schedule_test_routine (policy_id,weekday,shift_id,start_time,end_time) VALUES (1,1,2,time '06:30',time '08:00');
 bad := false;
 BEGIN
  PERFORM sirasa.issue_ticket('REGULER',-1,-1);
 EXCEPTION WHEN raise_exception THEN
  IF SQLERRM <> 'Penerbitan tiket baru hanya melalui Loket' THEN RAISE; END IF;
  bad := true;
 END;
 IF NOT bad THEN RAISE EXCEPTION 'Legacy issuer not blocked'; END IF;
 bad := false;
 BEGIN
  PERFORM sirasa.issue_counter_ticket('REGULER',NULL::bigint,NULL::bigint);
 EXCEPTION WHEN raise_exception THEN
  IF SQLERRM <> 'Petugas Loket belum check-in atau sedang di luar jadwal' THEN RAISE; END IF;
  bad := true;
 END;
 IF NOT bad THEN RAISE EXCEPTION 'Invalid Loket attendance accepted'; END IF;
 RAISE NOTICE 'SCHEDULE-DB-024H-001 FIX-001 CANDIDATE PASS — rolling back';
END;
$fixtures$;
ROLLBACK;
