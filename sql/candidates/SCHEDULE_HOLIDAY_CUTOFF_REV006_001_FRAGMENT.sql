-- Candidate extension 23: execute only inside verified candidate 22 transaction.
BEGIN;
ALTER TABLE sirasa.operational_holidays ADD COLUMN declaration_deadline timestamptz NOT NULL;
CREATE OR REPLACE FUNCTION sirasa.holiday_opening_rev006(p_day date) RETURNS time
LANGUAGE plpgsql STABLE SET search_path TO pg_catalog,sirasa AS $$
DECLARE n bigint; indexed bigint; unique_indices bigint; drafts bigint; ones bigint; result time;
BEGIN
 SELECT count(*),count(d.shift_index),count(DISTINCT d.shift_index),
        count(*) FILTER (WHERE p.status='DRAFT'), count(*) FILTER (WHERE d.shift_index=1)
 INTO n,indexed,unique_indices,drafts,ones
 FROM sirasa.daily_shifts d JOIN sirasa.scheduling_periods p ON p.id=d.period_id
 WHERE d.work_date=p_day;
 IF EXISTS(SELECT 1 FROM sirasa.duty_assignments a WHERE a.work_date=p_day AND NOT EXISTS(
    SELECT 1 FROM sirasa.daily_shifts d WHERE d.work_date=a.work_date AND d.shift_id=a.shift_id)) THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Jadwal legacy perlu rekonsiliasi';
 END IF;
 IF n>0 THEN
   IF indexed=0 AND drafts=n THEN
      SELECT min(start_time) INTO result FROM sirasa.daily_shifts WHERE work_date=p_day;
   ELSIF indexed=n AND unique_indices=n AND ones=1 THEN
      SELECT min(start_time) INTO result FROM sirasa.daily_shifts WHERE work_date=p_day AND (shift_index=1 OR status='TERBUKA');
   ELSE RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Indeks shift belum konsisten';
   END IF;
 ELSE
   SELECT min(t) INTO result FROM (
     SELECT s.start_time AS t FROM sirasa.routine_service_policy_shifts s
       WHERE s.policy_id=(SELECT p.id FROM sirasa.routine_service_policies p WHERE p.effective_from<=p_day ORDER BY p.effective_from DESC,p.id DESC LIMIT 1)
       AND s.weekday=extract(isodow FROM p_day)
     UNION ALL
     SELECT m.start_time FROM sirasa.operational_weekly_demands w JOIN sirasa.shifts m ON m.id=w.shift_id
       WHERE w.is_active AND w.needed>0 AND w.weekday=extract(isodow FROM p_day)
       AND w.valid_from<=p_day AND (w.valid_until IS NULL OR w.valid_until>=p_day)
   ) q;
 END IF;
 RETURN result;
END;
$$;
CREATE OR REPLACE FUNCTION sirasa.guard_holiday_record_rev006() RETURNS trigger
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
   IF clock_timestamp()>cutoff
      OR EXISTS(SELECT 1 FROM sirasa.clinic_sessions WHERE service_date=NEW.service_date)
      OR EXISTS(SELECT 1 FROM sirasa.tickets WHERE service_date=NEW.service_date)
      OR EXISTS(SELECT 1 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id WHERE d.work_date=NEW.service_date) THEN
      RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Libur ditolak: cutoff atau masih ada kewajiban';
   END IF;
   -- Record cutoff BEFORE closures. Cannot be supplied or edited by caller.
   NEW.declaration_deadline := cutoff;
   NEW.created_at := clock_timestamp(); RETURN NEW;
 END IF;
 IF OLD.cancelled_at IS NOT NULL OR NEW.cancelled_by IS NULL OR NEW.cancelled_at IS NULL OR NEW.cancellation_reason IS NULL
    OR (NEW.id,NEW.service_date,NEW.reason,NEW.created_by,NEW.created_at,NEW.declaration_deadline) IS DISTINCT FROM (OLD.id,OLD.service_date,OLD.reason,OLD.created_by,OLD.created_at,OLD.declaration_deadline) THEN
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
CREATE FUNCTION sirasa.guard_holiday_completion_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog,sirasa AS $$
BEGIN
 IF clock_timestamp()>NEW.declaration_deadline
    OR EXISTS(SELECT 1 FROM sirasa.daily_shifts WHERE work_date=NEW.service_date AND status='TERBUKA')
    OR EXISTS(SELECT 1 FROM sirasa.duty_assignments WHERE work_date=NEW.service_date AND status='TERJADWAL')
    OR EXISTS(SELECT 1 FROM sirasa.operational_day_overrides WHERE service_date=NEW.service_date AND needed>0)
    OR EXISTS(SELECT 1 FROM sirasa.clinic_sessions WHERE service_date=NEW.service_date)
    OR EXISTS(SELECT 1 FROM sirasa.tickets WHERE service_date=NEW.service_date)
    OR EXISTS(SELECT 1 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id WHERE d.work_date=NEW.service_date) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Libur belum lengkap atau batas H-1 telah lewat';
 END IF;
 RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER check_holiday_completion_rev006 AFTER INSERT ON sirasa.operational_holidays
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sirasa.guard_holiday_completion_rev006();
ROLLBACK;
