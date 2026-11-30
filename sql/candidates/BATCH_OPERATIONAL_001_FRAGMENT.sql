-- Candidate only; requires candidate 26; execute exclusively in rollback preflight.
BEGIN;
SET LOCAL lock_timeout='3s';
CREATE TABLE sirasa.operational_checkout_countdowns (
 attendance_id bigint PRIMARY KEY REFERENCES sirasa.attendances(id) ON DELETE RESTRICT,
 started_at timestamptz NOT NULL,
 last_seen_at timestamptz NOT NULL,
 CHECK(last_seen_at>=started_at)
);
-- All outstanding obligations of the original date/shift. Conservatively keep
-- the whole clinic's checked-in team until its accepted tickets are settled.
CREATE FUNCTION sirasa.operational_pending_rev006(p_att bigint) RETURNS integer
LANGUAGE sql STABLE SET search_path=pg_catalog,sirasa AS $f$
 SELECT CASE WHEN a.id IS NULL THEN 1 ELSE
 (SELECT count(*)::integer FROM sirasa.tickets t
   LEFT JOIN sirasa.ticket_capacity_reservations res ON res.ticket_id=t.id
   LEFT JOIN sirasa.clinic_sessions s ON s.id=res.clinic_session_id
   LEFT JOIN sirasa.visits v ON v.ticket_id=t.id
   LEFT JOIN sirasa.clinic_sessions vs ON vs.id=v.clinic_session_id
   WHERE (t.final_status='AKTIF' OR (v.id IS NOT NULL AND v.ended_at IS NULL))
     AND t.service_date=d.work_date
     AND (coalesce(s.shift_id,vs.shift_id)=d.shift_id OR (s.id IS NULL AND vs.id IS NULL))
     AND (d.duty_type='LOKET' AND v.id IS NULL OR d.duty_type IN ('POLI','DOKTER')
       AND (coalesce(s.clinic_id,vs.clinic_id)=coalesce(d.clinic_id,room.clinic_id) OR (s.id IS NULL AND vs.id IS NULL))))
 + CASE WHEN EXISTS(SELECT 1 FROM sirasa.counter_services cs WHERE cs.staff_attendance_id=a.id AND cs.result='SEDANG_PROSES')
     OR EXISTS(SELECT 1 FROM sirasa.examinations e WHERE e.doctor_attendance_id=a.id AND e.ended_at IS NULL)
     OR EXISTS(SELECT 1 FROM sirasa.queue_entries q JOIN sirasa.tickets t ON t.id=q.ticket_id
       WHERE q.status IN ('DIPANGGIL','DILAYANI') AND (d.duty_type='LOKET' AND q.stage='LOKET' AND q.claimed_counter_id=d.counter_id
         OR d.duty_type='DOKTER' AND q.stage='POLI' AND q.claimed_room_id=d.room_id)
       AND t.service_date<=d.work_date)
     OR EXISTS(SELECT 1 FROM sirasa.queue_entries q JOIN sirasa.call_events ce ON ce.queue_entry_id=q.id
       WHERE ce.caller_attendance_id=a.id AND q.status='DIPANGGIL' AND ce.cycle_number=q.call_cycles)
   THEN 1 ELSE 0 END END
 FROM (SELECT 1) seed LEFT JOIN sirasa.attendances a ON a.id=p_att
 LEFT JOIN sirasa.duty_assignments d ON d.id=a.assignment_id LEFT JOIN sirasa.rooms room ON room.id=d.room_id
$f$;
-- Earlier open duty wins when actual overtime overlaps the next planned duty.
CREATE FUNCTION sirasa.operational_clear_rev006(p_duty bigint,p_at timestamptz) RETURNS boolean
LANGUAGE sql STABLE SET search_path=pg_catalog,sirasa AS $f$
 SELECT NOT EXISTS(SELECT 1 FROM sirasa.duty_assignments d
  CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w
  JOIN sirasa.duty_assignments prior ON prior.id<>d.id AND (prior.user_id=d.user_id
     OR (d.counter_id IS NOT NULL AND prior.counter_id=d.counter_id)
     OR (d.room_id IS NOT NULL AND prior.room_id=d.room_id))
  JOIN sirasa.attendances a ON a.assignment_id=prior.id AND a.checked_out_at IS NULL AND a.checked_in_at<=p_at
  CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(prior.work_date,prior.shift_id) pw
  WHERE d.id=p_duty AND pw.starts_at<w.starts_at)
$f$;
CREATE FUNCTION sirasa.operational_status_rev006(p_att bigint)
RETURNS TABLE(ended boolean,pending integer,seconds_left integer,worker_fresh boolean)
LANGUAGE sql STABLE SET search_path=pg_catalog,sirasa AS $f$
 SELECT coalesce(w.ends_at<=statement_timestamp(),false),sirasa.operational_pending_rev006(a.id),
 CASE WHEN w.ends_at<=statement_timestamp() AND sirasa.operational_pending_rev006(a.id)=0 AND cd.last_seen_at>=statement_timestamp()-interval '10 seconds' THEN
 greatest(0,ceil(extract(epoch FROM cd.started_at+interval '60 seconds'-statement_timestamp()))::integer) END,
 coalesce(cd.last_seen_at>=statement_timestamp()-interval '10 seconds',false)
 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
 LEFT JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w ON true
 LEFT JOIN sirasa.operational_checkout_countdowns cd ON cd.attendance_id=a.id
 WHERE a.id=p_att AND a.checked_out_at IS NULL
$f$;
-- Pure step for precise boundary tests. Stale executor heartbeats restart the full timer.
CREATE FUNCTION sirasa.operational_countdown_step_rev006(p_start timestamptz,p_last timestamptz,p_now timestamptz,p_eligible boolean)
RETURNS text LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $f$
 SELECT CASE WHEN p_eligible IS DISTINCT FROM true THEN 'CANCEL'
 WHEN p_start IS NULL OR p_last IS NULL OR p_last<p_now-interval '10 seconds' OR p_last>p_now THEN 'START'
 WHEN p_now>=p_start+interval '60 seconds' THEN 'CHECKOUT' ELSE 'WAIT' END
$f$;
CREATE FUNCTION sirasa.guard_operational_checkout_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF OLD.checked_out_at IS NULL AND NEW.checked_out_at IS NOT NULL THEN
  IF NOT pg_try_advisory_xact_lock(692006,25001) THEN RAISE EXCEPTION USING ERRCODE='55P03',MESSAGE='Operasional sedang berubah, coba lagi'; END IF;
  IF sirasa.operational_pending_rev006(OLD.id)>0 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Masih ada kewajiban pelayanan shift'; END IF;
 END IF;
 RETURN NEW;
END; $f$;
CREATE TRIGGER check_operational_checkout_rev006 BEFORE UPDATE OF checked_out_at ON sirasa.attendances
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_operational_checkout_rev006();
CREATE FUNCTION sirasa.clear_operational_countdown_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF NEW.checked_out_at IS NOT NULL THEN DELETE FROM sirasa.operational_checkout_countdowns WHERE attendance_id=NEW.id; END IF;
 RETURN NEW;
END; $f$;
CREATE TRIGGER clear_operational_countdown_rev006 AFTER UPDATE OF checked_out_at ON sirasa.attendances
FOR EACH ROW EXECUTE FUNCTION sirasa.clear_operational_countdown_rev006();
-- Only actual database clock is accepted for writes. All launchers may run this
-- executor; nonblocking global lock ensures only one transaction advances it.
CREATE FUNCTION sirasa.operational_tick_rev006(p_att bigint) RETURNS text
LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
DECLARE row_ record; timer record; n timestamptz; step text;
BEGIN
 IF NOT pg_try_advisory_xact_lock(692006,25001) THEN RETURN 'BUSY'; END IF;
 SELECT a.id,a.checked_in_at,a.checked_out_at,d.status,d.duty_type,w.ends_at
 INTO row_ FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
 LEFT JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w ON true
 WHERE a.id=p_att FOR UPDATE OF a,d;
 IF NOT FOUND THEN RETURN 'MISSING'; END IF;
 n:=clock_timestamp();
 SELECT * INTO timer FROM sirasa.operational_checkout_countdowns WHERE attendance_id=p_att FOR UPDATE;
 step:=sirasa.operational_countdown_step_rev006(timer.started_at,timer.last_seen_at,n,
    row_.checked_out_at IS NULL AND row_.checked_in_at<=n AND row_.status='TERJADWAL'
    AND row_.duty_type IN ('LOKET','POLI','DOKTER') AND row_.ends_at<=n AND sirasa.operational_pending_rev006(p_att)=0);
 IF step='CANCEL' THEN DELETE FROM sirasa.operational_checkout_countdowns WHERE attendance_id=p_att;
 ELSIF step='START' THEN INSERT INTO sirasa.operational_checkout_countdowns VALUES(p_att,n,n)
     ON CONFLICT(attendance_id) DO UPDATE SET started_at=excluded.started_at,last_seen_at=excluded.last_seen_at;
 ELSIF step='WAIT' THEN UPDATE sirasa.operational_checkout_countdowns SET last_seen_at=n WHERE attendance_id=p_att;
 ELSE
  UPDATE sirasa.attendances SET checked_out_at=clock_timestamp() WHERE id=p_att AND checked_out_at IS NULL;
  INSERT INTO sirasa.activity_logs(actor_user_id,action,entity_name,entity_id,reason)
    VALUES(NULL,'AUTO_CHECK_OUT','attendances',p_att,'Executor operasional: shift selesai, kewajiban kosong, countdown 60 detik');
  PERFORM pg_notify('sirasa_ui_v1','ADMIN');
 END IF;
 RETURN step;
END; $f$;
-- Guard original reservation scope for calls (including overtime and midnight).
CREATE FUNCTION sirasa.guard_operational_call_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF NOT pg_try_advisory_xact_lock(692006,25001) THEN RAISE EXCEPTION USING ERRCODE='55P03',MESSAGE='Operasional sedang berubah, coba lagi'; END IF;
 IF NOT EXISTS(SELECT 1 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
   JOIN sirasa.users u ON u.id=d.user_id AND u.is_active AND u.role=d.duty_type
   JOIN sirasa.queue_entries q ON q.id=NEW.queue_entry_id JOIN sirasa.tickets t ON t.id=q.ticket_id AND t.final_status='AKTIF'
   JOIN sirasa.ticket_capacity_reservations res ON res.ticket_id=t.id JOIN sirasa.clinic_sessions s ON s.id=res.clinic_session_id
   CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w
   WHERE a.id=NEW.caller_attendance_id AND a.checked_out_at IS NULL AND a.checked_in_at<=clock_timestamp()
     AND d.status='TERJADWAL' AND d.work_date=s.service_date AND d.shift_id=s.shift_id
     AND w.is_active AND w.daily_status IS DISTINCT FROM 'DITUTUP' AND w.starts_at<=clock_timestamp()
     AND sirasa.operational_clear_rev006(d.id,clock_timestamp())
     AND sirasa.clinical_availability_rev006(a.id,a.availability,d.duty_type,clock_timestamp())='AKTIF'
     AND ((d.duty_type='LOKET' AND q.stage='LOKET' AND NEW.counter_id=d.counter_id)
       OR (d.duty_type='POLI' AND q.stage='POLI' AND d.clinic_id=s.clinic_id))) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Panggilan harus sesuai reservasi, kehadiran dan shift asal';
 END IF;
 RETURN NEW;
END; $f$;
CREATE TRIGGER check_operational_call_rev006 BEFORE INSERT ON sirasa.call_events
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_operational_call_rev006();
-- Extend existing history to Loket rest, preserve existing enum and history IDs.
DO $patch$
DECLARE src text; old text; new text;
BEGIN
 SELECT pg_get_functiondef('sirasa.record_readiness_rev006(bigint,character varying,bigint)'::regprocedure) INTO src;
 old:=$old$a.duty_type NOT IN ('POLI','DOKTER')$old$;new:=$new$a.duty_type NOT IN ('LOKET','POLI','DOKTER')$new$;
 IF strpos(src,old)=0 THEN RAISE EXCEPTION 'Readiness source drift'; END IF;EXECUTE replace(src,old,new);
 SELECT pg_get_functiondef('sirasa.capture_readiness_rev006()'::regprocedure) INTO src;
 old:=$old$duty_type IN ('POLI','DOKTER')$old$;new:=$new$duty_type IN ('LOKET','POLI','DOKTER')$new$;
 IF strpos(src,old)=0 THEN RAISE EXCEPTION 'Readiness trigger source drift'; END IF;EXECUTE replace(src,old,new);
 -- Starting an exam after shift end is allowed ONLY with original accepted claim;
 -- all existing identity, readiness, visit, room and eligibility checks remain.
 SELECT pg_get_functiondef('sirasa.guard_clinical_exam_rev006()'::regprocedure) INTO src;
 old:=$old$AND clock_timestamp()<w.ends_at$old$;
 new:=$new$AND (clock_timestamp()<w.ends_at OR sirasa.operational_pending_rev006(a.id)>0) AND sirasa.operational_clear_rev006(d.id,clock_timestamp())$new$;
 IF strpos(src,old)=0 THEN RAISE EXCEPTION 'Clinical exam source drift'; END IF;EXECUTE replace(src,old,new);
 -- A new shift must not allocate staff still tied to an earlier open attendance.
 SELECT pg_get_functiondef('sirasa.capacity_quote_rev006(date,bigint,bigint,bigint,timestamptz)'::regprocedure) INTO src;
 old:=$old$WHERE d.work_date=p_day AND d.shift_id=p_shift AND d.status='TERJADWAL'$old$;
 new:=$new$WHERE d.work_date=p_day AND d.shift_id=p_shift AND d.status='TERJADWAL' AND sirasa.operational_clear_rev006(d.id,n)$new$;
 IF strpos(src,old)=0 THEN RAISE EXCEPTION 'Capacity staff source drift'; END IF;src:=replace(src,old,new);
 old:=$old$WHERE t.service_date=p_day AND t.final_status='AKTIF'$old$;
 new:=$new$WHERE t.service_date<=p_day AND t.final_status='AKTIF'$new$;
 IF strpos(src,old)=0 THEN RAISE EXCEPTION 'Capacity backlog source drift'; END IF;src:=replace(src,old,new);
 old:=$old$(r.ticket_id IS NULL OR s.shift_id IS DISTINCT FROM p_shift)$old$;
 new:=$new$(r.ticket_id IS NULL OR s.service_date IS DISTINCT FROM p_day OR s.shift_id IS DISTINCT FROM p_shift)$new$;
 IF strpos(src,old)=0 THEN RAISE EXCEPTION 'Capacity shift source drift'; END IF;EXECUTE replace(src,old,new);
 SELECT pg_get_functiondef('sirasa.capacity_loket_context_rev006(bigint,bigint)'::regprocedure) INTO src;
 old:=$old$WHERE a.id=p_attendance AND d.counter_id=p_counter$old$;
 new:=$new$WHERE a.id=p_attendance AND d.counter_id=p_counter AND sirasa.operational_clear_rev006(d.id,clock_timestamp())$new$;
 IF strpos(src,old)=0 THEN RAISE EXCEPTION 'Loket context source drift'; END IF;EXECUTE replace(src,old,new);
END; $patch$;
ROLLBACK;
