-- Candidate 24 ONLY. Runner strips transaction wrapper inside the pinned 23-candidate transaction.
BEGIN;
CREATE TABLE sirasa.operational_holiday_replan_details (
 holiday_id bigint PRIMARY KEY REFERENCES sirasa.operational_holidays(id) ON DELETE RESTRICT,
 snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot)='object'),
 supported boolean NOT NULL
);
CREATE FUNCTION sirasa.guard_holiday_detail_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog,sirasa AS $$
BEGIN
 IF TG_OP <> 'INSERT' OR pg_trigger_depth() <> 2 THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Detail libur hanya dibuat oleh trigger dan tidak dapat diubah';
 END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER check_holiday_detail_rev006 BEFORE INSERT OR UPDATE OR DELETE ON sirasa.operational_holiday_replan_details
 FOR EACH ROW EXECUTE FUNCTION sirasa.guard_holiday_detail_rev006();
CREATE FUNCTION sirasa.capture_holiday_detail_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog,sirasa SET timezone TO 'UTC' AS $$
DECLARE d date:=NEW.service_date; payload jsonb; ok boolean;
BEGIN
 -- Capture BEFORE the service closes any daily rows. All rows of the day, including prior closed shifts.
 SELECT jsonb_build_object(
  'shifts',coalesce((SELECT jsonb_agg(to_jsonb(s) ORDER BY s.id) FROM sirasa.daily_shifts s WHERE s.work_date=d),'[]'::jsonb),
  'periods',coalesce((SELECT jsonb_agg(to_jsonb(p) ORDER BY p.id) FROM sirasa.scheduling_periods p WHERE d BETWEEN p.week_start AND p.week_end),'[]'::jsonb),
  'overrides',coalesce((SELECT jsonb_agg(to_jsonb(o) ORDER BY o.id) FROM sirasa.operational_day_overrides o WHERE o.service_date=d),'[]'::jsonb),
  'duties',coalesce((SELECT jsonb_agg(to_jsonb(a) ORDER BY a.id) FROM sirasa.duty_assignments a WHERE a.work_date=d),'[]'::jsonb)) INTO payload;
 -- Strict first candidate: each originally open shift has explicit positive daily demand;
 -- every legacy weekly slot and active duty on an open shift has an explicit override.
 SELECT EXISTS(SELECT 1 FROM sirasa.daily_shifts s WHERE s.work_date=d AND s.status='TERBUKA')
 AND NOT EXISTS(SELECT 1 FROM sirasa.daily_shifts s WHERE s.work_date=d AND s.status='TERBUKA'
   AND NOT EXISTS(SELECT 1 FROM sirasa.operational_day_overrides o WHERE o.service_date=d AND o.shift_id=s.shift_id AND o.needed>0))
 AND NOT EXISTS(SELECT 1 FROM sirasa.operational_day_overrides o WHERE o.service_date=d AND o.needed>0
   AND NOT EXISTS(SELECT 1 FROM sirasa.daily_shifts s WHERE s.work_date=d AND s.shift_id=o.shift_id AND s.status='TERBUKA'))
 AND NOT EXISTS(SELECT 1 FROM sirasa.duty_assignments a WHERE a.work_date=d AND a.status='TERJADWAL'
   AND NOT EXISTS(SELECT 1 FROM sirasa.operational_day_overrides o WHERE o.service_date=d AND o.shift_id=a.shift_id AND o.duty_type=a.duty_type
     AND (o.counter_id,o.clinic_id,o.room_id) IS NOT DISTINCT FROM (a.counter_id,a.clinic_id,a.room_id) AND o.needed>0))
 AND NOT EXISTS(SELECT 1 FROM sirasa.operational_weekly_demands w JOIN sirasa.daily_shifts s ON s.shift_id=w.shift_id AND s.work_date=d AND s.status='TERBUKA'
   WHERE w.is_active AND w.weekday=extract(isodow FROM d) AND w.valid_from<=d AND (w.valid_until IS NULL OR w.valid_until>=d)
     AND NOT EXISTS(SELECT 1 FROM sirasa.operational_day_overrides o WHERE o.service_date=d AND o.shift_id=w.shift_id AND o.duty_type=w.duty_type
       AND (o.counter_id,o.clinic_id,o.room_id) IS NOT DISTINCT FROM (w.counter_id,w.clinic_id,w.room_id)))
 AND NOT EXISTS(SELECT 1 FROM sirasa.operational_day_overrides o WHERE o.service_date=d AND o.needed>0 AND o.needed <
   (SELECT count(*) FROM sirasa.duty_assignments a WHERE a.work_date=d AND a.shift_id=o.shift_id AND a.duty_type=o.duty_type AND a.status='TERJADWAL'
    AND (a.counter_id,a.clinic_id,a.room_id) IS NOT DISTINCT FROM (o.counter_id,o.clinic_id,o.room_id))) INTO ok;
 INSERT INTO sirasa.operational_holiday_replan_details(holiday_id,snapshot,supported) VALUES(NEW.id,payload,ok);
 RETURN NULL;
END;
$$;
CREATE TRIGGER capture_holiday_detail_rev006 AFTER INSERT ON sirasa.operational_holidays
 FOR EACH ROW EXECUTE FUNCTION sirasa.capture_holiday_detail_rev006();
-- Candidate eligibility is calculated for the immutable original positive override and exact daily snapshot.
-- No use of master times as a substitute for an edited daily snapshot. 24:00 stays native PostgreSQL time.
CREATE FUNCTION sirasa.holiday_replan_candidates_rev006(p_id bigint)
RETURNS TABLE(override_id bigint,user_id bigint,full_name text,load_seconds bigint,facility_name text)
LANGUAGE sql STABLE SET search_path TO pg_catalog,sirasa AS $$
 SELECT o.id,u.id,u.full_name::text,
   coalesce((SELECT sum(extract(epoch FROM (ds.work_date+ds.end_time)-(ds.work_date+ds.start_time)))::bigint
     FROM sirasa.duty_assignments a JOIN sirasa.daily_shifts ds ON ds.work_date=a.work_date AND ds.shift_id=a.shift_id
     WHERE a.user_id=u.id AND a.status='TERJADWAL' AND a.work_date<>s.work_date
       AND a.work_date BETWEEN (s.work_date-extract(isodow FROM s.work_date)::int+1)
         AND (s.work_date-extract(isodow FROM s.work_date)::int+7)),0)::bigint,
   CASE o.duty_type WHEN 'LOKET' THEN c.name::text WHEN 'POLI' THEN cl.name::text ELSE rm.name::text END
 FROM sirasa.operational_holiday_replan_details r
 CROSS JOIN LATERAL jsonb_populate_recordset(NULL::sirasa.operational_day_overrides,r.snapshot->'overrides') o
 JOIN sirasa.daily_shifts s ON s.work_date=o.service_date AND s.shift_id=o.shift_id
 JOIN sirasa.shifts m ON m.id=s.shift_id AND m.is_active
 JOIN sirasa.users u ON u.is_active AND u.role=o.duty_type
 LEFT JOIN sirasa.counters c ON c.id=o.counter_id
 LEFT JOIN sirasa.clinics cl ON cl.id=o.clinic_id
 LEFT JOIN sirasa.rooms rm ON rm.id=o.room_id
 LEFT JOIN sirasa.clinics rc ON rc.id=rm.clinic_id
 WHERE r.holiday_id=p_id AND r.supported AND o.needed>0
 AND CASE o.duty_type WHEN 'LOKET' THEN c.is_active IS TRUE
      WHEN 'POLI' THEN cl.is_active IS TRUE
      WHEN 'DOKTER' THEN rm.is_active IS TRUE AND rc.is_active IS TRUE AND EXISTS(
       SELECT 1 FROM sirasa.doctor_clinic_eligibility e WHERE e.doctor_user_id=u.id AND e.clinic_id=rm.clinic_id AND e.is_active)
      ELSE false END
 AND NOT EXISTS(SELECT 1 FROM sirasa.staff_unavailability l WHERE l.staff_user_id=u.id AND l.revoked_at IS NULL
     AND l.starts_at < s.work_date+s.end_time AND l.ends_at > s.work_date+s.start_time)
 AND NOT EXISTS(SELECT 1 FROM sirasa.attendances t JOIN sirasa.duty_assignments a ON a.id=t.assignment_id
      WHERE a.user_id=u.id AND t.checked_out_at IS NULL)
 AND NOT EXISTS(SELECT 1 FROM sirasa.duty_assignments a JOIN sirasa.daily_shifts ds ON ds.work_date=a.work_date AND ds.shift_id=a.shift_id
   WHERE a.user_id=u.id AND a.status='TERJADWAL' AND a.work_date BETWEEN s.work_date-1 AND s.work_date+1 AND a.work_date<>s.work_date
     AND ds.work_date+ds.end_time+interval '30 minutes' > s.work_date+s.start_time
     AND ds.work_date+ds.start_time < s.work_date+s.end_time+interval '30 minutes')
 ORDER BY o.id,u.id;
$$;
CREATE FUNCTION sirasa.validate_holiday_replan_rev006(p_id bigint,p_final boolean) RETURNS void
LANGUAGE plpgsql SET search_path TO pg_catalog,sirasa SET timezone TO 'UTC' AS $$
DECLARE h sirasa.operational_holidays%ROWTYPE; r sirasa.operational_holiday_replan_details%ROWTYPE;
 d date; expected jsonb; actual jsonb;
BEGIN
 SELECT * INTO h FROM sirasa.operational_holidays WHERE id=p_id;
 SELECT * INTO r FROM sirasa.operational_holiday_replan_details WHERE holiday_id=p_id;
 IF h.id IS NULL OR r.holiday_id IS NULL OR NOT r.supported OR p_final IS NULL OR (h.cancelled_at IS NOT NULL) IS DISTINCT FROM p_final THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Replan memerlukan snapshot kebutuhan harian lengkap';
 END IF;
 d:=h.service_date;
 IF clock_timestamp()>h.declaration_deadline-interval '2 hours' OR d<(clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Batas replan H-3 telah lewat';
 END IF;
 IF EXISTS(SELECT 1 FROM sirasa.tickets WHERE service_date=d) OR EXISTS(SELECT 1 FROM sirasa.clinic_sessions WHERE service_date=d)
 OR EXISTS(SELECT 1 FROM sirasa.attendances t JOIN sirasa.duty_assignments a ON a.id=t.assignment_id WHERE a.work_date=d) THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Replan ditolak: kewajiban pasien atau check-in';
 END IF;
 SELECT coalesce(jsonb_agg(to_jsonb(p) ORDER BY p.id),'[]'::jsonb) INTO actual FROM sirasa.scheduling_periods p WHERE d BETWEEN p.week_start AND p.week_end;
 IF actual IS DISTINCT FROM r.snapshot->'periods' THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Metadata periode berubah'; END IF;
 SELECT coalesce(jsonb_agg(CASE WHEN p_final THEN x ELSE jsonb_set(x,'{status}','"DITUTUP"'::jsonb) END ORDER BY (x->>'id')::bigint),'[]'::jsonb)
 INTO expected FROM jsonb_array_elements(r.snapshot->'shifts') AS q(x);
 SELECT coalesce(jsonb_agg(to_jsonb(s) ORDER BY s.id),'[]'::jsonb) INTO actual FROM sirasa.daily_shifts s WHERE s.work_date=d;
 IF actual IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Snapshot shift berubah atau replan belum lengkap'; END IF;
 SELECT coalesce(jsonb_agg(CASE WHEN NOT p_final AND (x->>'needed')::int>0 THEN jsonb_set(jsonb_set(x,'{needed}','0'::jsonb),'{change_note}',to_jsonb(h.reason)) ELSE x END ORDER BY (x->>'id')::bigint),'[]'::jsonb)
 INTO expected FROM jsonb_array_elements(r.snapshot->'overrides') AS q(x);
 SELECT coalesce(jsonb_agg(to_jsonb(o) ORDER BY o.id),'[]'::jsonb) INTO actual FROM sirasa.operational_day_overrides o WHERE o.service_date=d;
 IF actual IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Kebutuhan berubah atau pemulihan belum lengkap'; END IF;
 SELECT coalesce(jsonb_agg(CASE WHEN x->>'status'='TERJADWAL' THEN jsonb_set(jsonb_set(x,'{status}','"DIBATALKAN"'::jsonb),'{change_reason}',to_jsonb(h.reason::text)) ELSE x END ORDER BY (x->>'id')::bigint),'[]'::jsonb)
 INTO expected FROM jsonb_array_elements(r.snapshot->'duties') AS q(x);
 SELECT coalesce(jsonb_agg(to_jsonb(a) ORDER BY a.id),'[]'::jsonb) INTO actual FROM sirasa.duty_assignments a WHERE a.work_date=d
 AND (NOT p_final OR EXISTS(SELECT 1 FROM jsonb_array_elements(r.snapshot->'duties') q(x) WHERE (x->>'id')::bigint=a.id));
 IF actual IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Riwayat penugasan berubah'; END IF;
 -- Do not infer new effective needs from changed weekly patterns after holiday declaration.
 IF EXISTS(SELECT 1 FROM sirasa.operational_weekly_demands w
   JOIN jsonb_populate_recordset(NULL::sirasa.daily_shifts,r.snapshot->'shifts') s ON s.shift_id=w.shift_id AND s.status='TERBUKA'
   WHERE w.is_active AND w.weekday=extract(isodow FROM d) AND w.valid_from<=d AND (w.valid_until IS NULL OR w.valid_until>=d)
     AND NOT EXISTS(SELECT 1 FROM jsonb_populate_recordset(NULL::sirasa.operational_day_overrides,r.snapshot->'overrides') o
       WHERE o.shift_id=w.shift_id AND o.duty_type=w.duty_type AND (o.counter_id,o.clinic_id,o.room_id) IS NOT DISTINCT FROM (w.counter_id,w.clinic_id,w.room_id))) THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Pola mingguan berubah tanpa override; perlu rekonsiliasi';
 END IF;
 -- Every reopened shift has an active master. Fail closed for active legacy/closed neighbors.
 IF EXISTS(SELECT 1 FROM jsonb_populate_recordset(NULL::sirasa.daily_shifts,r.snapshot->'shifts') s
    WHERE s.status='TERBUKA' AND NOT EXISTS(SELECT 1 FROM sirasa.shifts m WHERE m.id=s.shift_id AND m.is_active))
 OR EXISTS(SELECT 1 FROM sirasa.duty_assignments a LEFT JOIN sirasa.daily_shifts s ON s.work_date=a.work_date AND s.shift_id=a.shift_id
   WHERE a.status='TERJADWAL' AND a.work_date BETWEEN d-1 AND d+1 AND a.work_date<>d AND (s.id IS NULL OR s.status<>'TERBUKA')) THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Master nonaktif atau snapshot tetangga belum lengkap';
 END IF;
 -- Preview must reject a gap conflict before offering a plan; actual exclusion also checks when reopening.
 IF EXISTS(SELECT 1 FROM jsonb_populate_recordset(NULL::sirasa.daily_shifts,r.snapshot->'shifts') a
   JOIN sirasa.daily_shifts b ON b.work_date BETWEEN d-1 AND d+1 AND b.work_date<>d AND b.status='TERBUKA'
   WHERE a.status='TERBUKA' AND a.work_date+a.end_time+interval '30 minutes'>b.work_date+b.start_time
    AND b.work_date+b.end_time+interval '30 minutes'>a.work_date+a.start_time) THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Konflik jeda 30 menit dengan shift tetangga';
 END IF;
 IF p_final THEN
   IF EXISTS(SELECT 1 FROM sirasa.duty_assignments a WHERE a.work_date=d AND a.status='TERJADWAL' GROUP BY a.user_id HAVING count(*)>1) THEN
     RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Replan hanya satu shift per petugas per tanggal';
   END IF;
   IF EXISTS(SELECT 1 FROM sirasa.duty_assignments a WHERE a.work_date=d
     AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(r.snapshot->'duties') q(x) WHERE (x->>'id')::bigint=a.id)
     AND (a.status<>'TERJADWAL' OR a.created_by IS DISTINCT FROM h.cancelled_by OR a.weekly_schedule_id IS NOT NULL OR a.replaces_assignment_id IS NOT NULL
      OR NOT EXISTS(SELECT 1 FROM jsonb_populate_recordset(NULL::sirasa.operational_day_overrides,r.snapshot->'overrides') o
        JOIN sirasa.holiday_replan_candidates_rev006(p_id) c ON c.override_id=o.id AND c.user_id=a.user_id
        WHERE o.shift_id=a.shift_id AND o.duty_type=a.duty_type AND (o.counter_id,o.clinic_id,o.room_id) IS NOT DISTINCT FROM (a.counter_id,a.clinic_id,a.room_id)))) THEN
      RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Penugasan baru tidak memenuhi kebutuhan atau kualifikasi';
   END IF;
   IF EXISTS(SELECT 1 FROM jsonb_populate_recordset(NULL::sirasa.operational_day_overrides,r.snapshot->'overrides') o WHERE o.needed <>
     (SELECT count(*) FROM sirasa.duty_assignments a WHERE a.work_date=d AND a.shift_id=o.shift_id AND a.duty_type=o.duty_type AND a.status='TERJADWAL'
      AND (a.counter_id,a.clinic_id,a.room_id) IS NOT DISTINCT FROM (o.counter_id,o.clinic_id,o.room_id))) THEN
      RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Kebutuhan replan belum terpenuhi';
   END IF;
   IF NOT EXISTS(SELECT 1 FROM sirasa.activity_logs l WHERE l.actor_user_id=h.cancelled_by AND l.action='UPDATE' AND l.entity_name='operational_holidays'
       AND l.entity_id=h.id AND l.reason='Atomic Replan: '||h.cancellation_reason AND l.created_at>=h.created_at) THEN
     RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Audit Atomic Replan belum tercatat';
   END IF;
 END IF;
END;
$$;
CREATE FUNCTION sirasa.guard_holiday_replan_completion_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog,sirasa AS $$
BEGIN
 -- Empty-date cancellation retains its original guard. Replan detail has stored shifts.
 IF OLD.cancelled_at IS NULL AND NEW.cancelled_at IS NOT NULL AND EXISTS(
   SELECT 1 FROM sirasa.operational_holiday_replan_details r WHERE r.holiday_id=NEW.id AND jsonb_array_length(r.snapshot->'shifts')>0) THEN
   PERFORM sirasa.validate_holiday_replan_rev006(NEW.id,true);
 END IF;
 RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER check_holiday_replan_completion_rev006 AFTER UPDATE ON sirasa.operational_holidays
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sirasa.guard_holiday_replan_completion_rev006();
CREATE OR REPLACE FUNCTION sirasa.guard_holiday_record_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog,sirasa AS $$
DECLARE opening time; cutoff timestamptz; now_local date;
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Riwayat libur tidak boleh dihapus'; END IF;
 PERFORM sirasa.lock_holiday_day_rev006(NEW.service_date);
 now_local := (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date;
 IF NEW.service_date<now_local THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Tanggal lampau'; END IF;
 IF TG_OP='INSERT' OR sirasa.holiday_cancel_clear_rev006(NEW.service_date) THEN
   opening := sirasa.holiday_opening_rev006(NEW.service_date);
 ELSE
   opening := ((OLD.declaration_deadline AT TIME ZONE 'Asia/Jakarta') + interval '1 hour')::time;
 END IF;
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
 IF sirasa.holiday_cancel_clear_rev006(NEW.service_date) THEN
   IF clock_timestamp()>cutoff THEN
     RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Pembatalan normal ditolak; batas H-3';
   END IF;
 ELSE
   -- Service already takes configuration/closure locks. Direct writes fail closed if busy.
   LOCK TABLE sirasa.shifts, sirasa.users, sirasa.counters, sirasa.clinics,
      sirasa.rooms, sirasa.doctor_clinic_eligibility, sirasa.staff_unavailability,
      sirasa.daily_shifts, sirasa.scheduling_periods, sirasa.duty_assignments,
      sirasa.operational_day_overrides, sirasa.operational_weekly_demands, sirasa.attendances, sirasa.clinic_sessions,
      sirasa.tickets IN SHARE MODE NOWAIT;
   PERFORM sirasa.validate_holiday_replan_rev006(OLD.id,false);
 END IF;
 NEW.cancelled_at := clock_timestamp(); RETURN NEW;
END;
$$;
ROLLBACK;
