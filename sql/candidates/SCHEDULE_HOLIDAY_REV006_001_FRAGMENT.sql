-- Never execute directly. Rollback-only candidate; runner strips the wrapper inside the pinned REV006 transaction.
BEGIN;
-- CANDIDATE FRAGMENT ONLY. Run exclusively from the rollback runner after REV006.
-- No transaction control here. The runner holds the existing REV006 table locks.
DO $gate$
BEGIN
 IF current_database() <> 'sirasa_db'
    OR to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NULL
    OR to_regclass('sirasa.operational_holidays') IS NOT NULL THEN
   RAISE EXCEPTION 'Holiday requires fresh REV006 candidate transaction';
 END IF;
END;
$gate$;
CREATE TABLE sirasa.operational_holidays (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 service_date date NOT NULL CHECK (isfinite(service_date)),
 reason varchar(150) NOT NULL CHECK (char_length(btrim(reason)) BETWEEN 3 AND 150),
 created_by bigint NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 cancelled_by bigint REFERENCES sirasa.users(id) ON DELETE RESTRICT,
 cancelled_at timestamptz,
 cancellation_reason varchar(150),
 CHECK ((cancelled_at IS NULL AND cancelled_by IS NULL AND cancellation_reason IS NULL)
     OR (cancelled_at IS NOT NULL AND cancelled_by IS NOT NULL AND cancellation_reason IS NOT NULL
         AND char_length(btrim(cancellation_reason)) BETWEEN 3 AND 150 AND cancelled_at >= created_at))
);
CREATE UNIQUE INDEX uq_operational_holiday_active_rev006 ON sirasa.operational_holidays(service_date) WHERE cancelled_at IS NULL;
-- Serialize date-level holiday/scheduling changes, even for direct DML at READ COMMITTED.
-- All writers should still use existing table lock order and explicit Admin service.
CREATE FUNCTION sirasa.lock_holiday_day_rev006(p_day date) RETURNS void
LANGUAGE plpgsql SET search_path TO pg_catalog,sirasa AS $$
BEGIN
 IF p_day IS NULL OR NOT isfinite(p_day) THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Tanggal libur tidak valid'; END IF;
 IF current_setting('transaction_isolation') <> 'read committed' THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Mutasi jadwal/libur memerlukan READ COMMITTED';
 END IF;
 PERFORM pg_advisory_xact_lock(904006, p_day-date '2000-01-01');
END;
$$;
CREATE FUNCTION sirasa.holiday_opening_rev006(p_day date) RETURNS time
LANGUAGE sql STABLE SET search_path TO pg_catalog,sirasa AS $$
 SELECT CASE WHEN EXISTS(SELECT 1 FROM sirasa.daily_shifts WHERE work_date=p_day)
 THEN (SELECT min(start_time) FROM sirasa.daily_shifts WHERE work_date=p_day)
 ELSE (SELECT min(t) FROM (
   SELECT s.start_time AS t FROM sirasa.routine_service_policy_shifts s
   WHERE s.policy_id=(SELECT p.id FROM sirasa.routine_service_policies p WHERE p.effective_from<=p_day ORDER BY p.effective_from DESC,p.id DESC LIMIT 1)
     AND s.weekday=extract(isodow FROM p_day)
   UNION ALL
   SELECT m.start_time FROM sirasa.operational_weekly_demands w JOIN sirasa.shifts m ON m.id=w.shift_id
   WHERE w.is_active AND w.needed>0 AND w.weekday=extract(isodow FROM p_day)
     AND w.valid_from<=p_day AND (w.valid_until IS NULL OR w.valid_until>=p_day)
 ) q) END;
$$;
CREATE FUNCTION sirasa.holiday_cancel_clear_rev006(p_day date) RETURNS boolean
LANGUAGE sql STABLE SET search_path TO pg_catalog,sirasa AS $$
 SELECT NOT (EXISTS(SELECT 1 FROM sirasa.daily_shifts WHERE work_date=p_day)
   OR EXISTS(SELECT 1 FROM sirasa.duty_assignments WHERE work_date=p_day)
   OR EXISTS(SELECT 1 FROM sirasa.operational_day_overrides WHERE service_date=p_day)
   OR EXISTS(SELECT 1 FROM sirasa.clinic_sessions WHERE service_date=p_day)
   OR EXISTS(SELECT 1 FROM sirasa.tickets WHERE service_date=p_day)
   OR EXISTS(SELECT 1 FROM sirasa.scheduling_periods WHERE status='PUBLISHED' AND p_day BETWEEN week_start AND week_end));
$$;
CREATE FUNCTION sirasa.guard_holiday_record_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog,sirasa AS $$
DECLARE opening time; cutoff timestamptz; now_local date;
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Riwayat libur tidak boleh dihapus'; END IF;
 PERFORM sirasa.lock_holiday_day_rev006(NEW.service_date);
 now_local := (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date;
 IF NEW.service_date<now_local THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Tanggal lampau'; END IF;
 opening := sirasa.holiday_opening_rev006(NEW.service_date);
 IF opening IS NULL AND NEW.service_date=now_local THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Hari ini tanpa acuan pembukaan'; END IF;
 IF TG_OP='INSERT' THEN
   PERFORM sirasa.require_schedule_admin_01g2a(NEW.created_by);
   IF NEW.cancelled_at IS NOT NULL OR NEW.cancelled_by IS NOT NULL OR NEW.cancellation_reason IS NOT NULL THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Libur baru harus aktif'; END IF;
   cutoff := (NEW.service_date+coalesce(opening,time '00:00')-interval '1 hour') AT TIME ZONE 'Asia/Jakarta';
   IF clock_timestamp()>cutoff OR EXISTS(SELECT 1 FROM sirasa.daily_shifts WHERE work_date=NEW.service_date AND status='TERBUKA')
      OR EXISTS(SELECT 1 FROM sirasa.duty_assignments WHERE work_date=NEW.service_date AND status='TERJADWAL')
      OR EXISTS(SELECT 1 FROM sirasa.operational_day_overrides WHERE service_date=NEW.service_date AND needed>0)
      OR EXISTS(SELECT 1 FROM sirasa.clinic_sessions WHERE service_date=NEW.service_date)
      OR EXISTS(SELECT 1 FROM sirasa.tickets WHERE service_date=NEW.service_date)
      OR EXISTS(SELECT 1 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id WHERE d.work_date=NEW.service_date) THEN
      RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Libur ditolak: cutoff atau masih ada kewajiban';
   END IF;
   NEW.created_at := clock_timestamp(); RETURN NEW;
 END IF;
 IF OLD.cancelled_at IS NOT NULL OR NEW.cancelled_by IS NULL OR NEW.cancelled_at IS NULL OR NEW.cancellation_reason IS NULL
    OR (NEW.id,NEW.service_date,NEW.reason,NEW.created_by,NEW.created_at) IS DISTINCT FROM (OLD.id,OLD.service_date,OLD.reason,OLD.created_by,OLD.created_at) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Hanya satu transisi aktif ke batal diizinkan; metadata asli tetap';
 END IF;
 PERFORM sirasa.require_schedule_admin_01g2a(NEW.cancelled_by);
 cutoff := (NEW.service_date+coalesce(opening,time '00:00')-interval '3 hours') AT TIME ZONE 'Asia/Jakarta';
 IF clock_timestamp()>cutoff OR NOT sirasa.holiday_cancel_clear_rev006(NEW.service_date) THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Pembatalan normal ditolak; perlu rekonsiliasi/HSC terpisah';
 END IF;
 NEW.cancelled_at := clock_timestamp(); RETURN NEW;
END;
$$;
CREATE TRIGGER check_holiday_record_rev006 BEFORE INSERT OR UPDATE OR DELETE ON sirasa.operational_holidays FOR EACH ROW EXECUTE FUNCTION sirasa.guard_holiday_record_rev006();
CREATE FUNCTION sirasa.block_holiday_schedule_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog,sirasa AS $$
DECLARE d date; creates_work boolean := true;
BEGIN
 IF TG_TABLE_NAME='daily_shifts' THEN
   d:=NEW.work_date; creates_work:=NEW.status='TERBUKA';
 ELSIF TG_TABLE_NAME='duty_assignments' THEN
   d:=NEW.work_date; creates_work:=NEW.status='TERJADWAL';
 ELSIF TG_TABLE_NAME='operational_day_overrides' THEN
   d:=NEW.service_date; creates_work:=NEW.needed>0;
 ELSIF TG_TABLE_NAME='attendances' THEN
   SELECT work_date INTO d FROM sirasa.duty_assignments WHERE id=NEW.assignment_id;
 ELSE d:=NEW.service_date;
 END IF;
 IF NOT creates_work THEN RETURN NEW; END IF;
 PERFORM sirasa.lock_holiday_day_rev006(d);
 IF EXISTS(SELECT 1 FROM sirasa.operational_holidays WHERE service_date=d AND cancelled_at IS NULL) THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Tanggal merupakan hari libur aktif';
 END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER block_holiday_daily_rev006 BEFORE INSERT OR UPDATE ON sirasa.daily_shifts FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();
CREATE TRIGGER block_holiday_duty_rev006 BEFORE INSERT OR UPDATE ON sirasa.duty_assignments FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();
CREATE TRIGGER block_holiday_override_rev006 BEFORE INSERT OR UPDATE ON sirasa.operational_day_overrides FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();
CREATE TRIGGER block_holiday_session_rev006 BEFORE INSERT OR UPDATE ON sirasa.clinic_sessions FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();
CREATE TRIGGER block_holiday_ticket_rev006 BEFORE INSERT OR UPDATE ON sirasa.tickets FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();
CREATE TRIGGER block_holiday_attendance_rev006 BEFORE INSERT OR UPDATE ON sirasa.attendances FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();

ROLLBACK;
