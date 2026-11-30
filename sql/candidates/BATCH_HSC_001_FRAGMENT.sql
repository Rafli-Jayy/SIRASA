-- Candidate 28, after verified candidate 27. Rollback preflight only.
BEGIN;
CREATE TABLE sirasa.hsc_action_log (
 transaction_id text PRIMARY KEY DEFAULT pg_current_xact_id()::text,
 actor_user_id bigint NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
 action varchar(24) NOT NULL CHECK(action IN ('FORCE_SHIFT','FORCE_HOLIDAY','FORCE_CANCEL','SOFT_RESET','FULL_RESET')),
 service_date date NOT NULL,
 target_id bigint NOT NULL CHECK(target_id>=0),
 reason text NOT NULL CHECK(char_length(btrim(reason)) BETWEEN 3 AND 150),
 before_data jsonb NOT NULL CHECK(jsonb_typeof(before_data)='object'),
 after_data jsonb CHECK(jsonb_typeof(after_data)='object'),
 started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 completed_at timestamptz,
 CHECK((after_data IS NULL)=(completed_at IS NULL)),
 CHECK(completed_at IS NULL OR completed_at>=started_at),
 CHECK((action IN ('FORCE_SHIFT','FORCE_CANCEL') AND target_id>0) OR (action IN ('FORCE_HOLIDAY','SOFT_RESET','FULL_RESET') AND target_id=0))
);
CREATE FUNCTION sirasa.guard_hsc_action_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Audit HSC tidak boleh dihapus'; END IF;
 IF NEW.transaction_id<>pg_current_xact_id()::text THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='HSC hanya dalam transaksi yang sama'; END IF;
 PERFORM sirasa.require_schedule_admin_01g2a(NEW.actor_user_id);
 IF TG_OP='INSERT' THEN
   IF NEW.completed_at IS NOT NULL OR NEW.after_data IS NOT NULL THEN RAISE EXCEPTION 'HSC baru harus belum selesai'; END IF;
   NEW.started_at:=clock_timestamp();
 ELSE
   IF OLD.completed_at IS NOT NULL OR NEW.after_data IS NULL OR NEW.completed_at IS NULL OR
     (NEW.transaction_id,NEW.actor_user_id,NEW.action,NEW.service_date,NEW.target_id,NEW.reason,NEW.before_data,NEW.started_at)
       IS DISTINCT FROM (OLD.transaction_id,OLD.actor_user_id,OLD.action,OLD.service_date,OLD.target_id,OLD.reason,OLD.before_data,OLD.started_at)
   THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Audit HSC tidak boleh diubah'; END IF;
   NEW.completed_at:=clock_timestamp();
 END IF;
 RETURN NEW;
END; $f$;
CREATE TRIGGER check_hsc_action_rev006 BEFORE INSERT OR UPDATE OR DELETE ON sirasa.hsc_action_log
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_hsc_action_rev006();
CREATE FUNCTION sirasa.guard_hsc_complete_rev006() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM sirasa.hsc_action_log x WHERE x.transaction_id=NEW.transaction_id AND x.completed_at IS NOT NULL) THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='HSC tidak lengkap'; END IF;
 RETURN NULL;
END; $f$;
CREATE CONSTRAINT TRIGGER check_hsc_complete_rev006 AFTER INSERT ON sirasa.hsc_action_log
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sirasa.guard_hsc_complete_rev006();
-- No GUC, no process-global switch. Exact action/date/target/actor, current transaction only.
-- App password reauthentication is required before writing this scope. Shared DB
-- owner privileges are not an independent security boundary (see README).
CREATE FUNCTION sirasa.hsc_force_rev006(p_action text,p_day date,p_target bigint,p_actor bigint DEFAULT NULL)
RETURNS boolean LANGUAGE sql VOLATILE SET search_path=pg_catalog,sirasa AS $f$
 SELECT EXISTS(SELECT 1 FROM sirasa.hsc_action_log x JOIN sirasa.users u ON u.id=x.actor_user_id AND u.role='ADMIN' AND u.is_active
 WHERE x.transaction_id=pg_current_xact_id_if_assigned()::text AND x.completed_at IS NULL AND x.action=p_action AND x.service_date=p_day
 AND x.target_id=p_target AND (p_actor IS NULL OR x.actor_user_id=p_actor)
 AND p_day>=(clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date)
$f$;
-- Patch exactly the cutoff clauses, retaining every original business guard.
DO $patch$
DECLARE src text; old text; new text;
BEGIN
 SELECT pg_get_functiondef('sirasa.guard_daily_shift_01g2a()'::regprocedure) INTO src;
 old:=$old$NEW.work_date + LEAST(OLD.start_time,NEW.start_time) - interval '3 hours' THEN$old$;
 new:=$new$NEW.work_date + LEAST(OLD.start_time,NEW.start_time) - interval '3 hours'
              AND NOT (sirasa.hsc_force_rev006('FORCE_SHIFT',NEW.work_date,NEW.id) AND
                (clock_timestamp() AT TIME ZONE 'Asia/Jakarta') < NEW.work_date+LEAST(OLD.start_time,NEW.start_time)) THEN$new$;
 IF length(src)-length(replace(src,old,''))<>length(old) THEN RAISE EXCEPTION 'HSC daily cutoff anchor drift'; END IF; EXECUTE replace(src,old,new);
 SELECT pg_get_functiondef('sirasa.guard_holiday_record_rev006()'::regprocedure) INTO src;
 old:=$old$IF clock_timestamp()>cutoff
      OR EXISTS$old$;
 new:=$new$IF (clock_timestamp()>cutoff AND NOT (sirasa.hsc_force_rev006('FORCE_HOLIDAY',NEW.service_date,0,NEW.created_by) AND clock_timestamp()<cutoff+interval '1 hour'))
      OR EXISTS$new$;
 IF length(src)-length(replace(src,old,''))<>length(old) THEN RAISE EXCEPTION 'HSC holiday declaration anchor drift'; END IF; src:=replace(src,old,new);
 old:=$old$IF clock_timestamp()>cutoff THEN$old$;
 new:=$new$IF clock_timestamp()>cutoff AND NOT (sirasa.hsc_force_rev006('FORCE_CANCEL',NEW.service_date,NEW.id,NEW.cancelled_by) AND clock_timestamp()<cutoff+interval '3 hours') THEN$new$;
 IF length(src)-length(replace(src,old,''))<>length(old) THEN RAISE EXCEPTION 'HSC holiday cancel anchor drift'; END IF; EXECUTE replace(src,old,new);
 SELECT pg_get_functiondef('sirasa.guard_holiday_completion_rev006()'::regprocedure) INTO src;
 old:=$old$IF clock_timestamp()>NEW.declaration_deadline$old$;
 new:=$new$IF (clock_timestamp()>NEW.declaration_deadline AND NOT (sirasa.hsc_force_rev006('FORCE_HOLIDAY',NEW.service_date,0,NEW.created_by) AND clock_timestamp()<NEW.declaration_deadline+interval '1 hour'))$new$;
 IF length(src)-length(replace(src,old,''))<>length(old) THEN RAISE EXCEPTION 'HSC holiday completion anchor drift'; END IF; EXECUTE replace(src,old,new);
 SELECT pg_get_functiondef('sirasa.validate_holiday_replan_rev006(bigint,boolean)'::regprocedure) INTO src;
 old:=$old$IF clock_timestamp()>h.declaration_deadline-interval '2 hours' OR d<$old$;
 new:=$new$IF (clock_timestamp()>h.declaration_deadline-interval '2 hours' AND NOT
   (sirasa.hsc_force_rev006('FORCE_CANCEL',d,h.id,CASE WHEN p_final THEN h.cancelled_by ELSE NULL END) AND clock_timestamp()<h.declaration_deadline+interval '1 hour')) OR d<$new$;
 IF length(src)-length(replace(src,old,''))<>length(old) THEN RAISE EXCEPTION 'HSC replan cutoff anchor drift'; END IF; EXECUTE replace(src,old,new);
END; $patch$;
-- Queue controls are global, so reset requires no outstanding work across all dates.
CREATE FUNCTION sirasa.hsc_reset_blocked_rev006() RETURNS boolean
LANGUAGE sql STABLE SET search_path=pg_catalog,sirasa AS $f$
 SELECT EXISTS(SELECT 1 FROM sirasa.tickets WHERE final_status='AKTIF')
 OR EXISTS(SELECT 1 FROM sirasa.visits WHERE ended_at IS NULL)
 OR EXISTS(SELECT 1 FROM sirasa.queue_entries WHERE status IN ('MENUNGGU','DIPANGGIL','DILAYANI','DITANGGUHKAN'))
 OR EXISTS(SELECT 1 FROM sirasa.counter_services WHERE result='SEDANG_PROSES')
 OR EXISTS(SELECT 1 FROM sirasa.examinations WHERE ended_at IS NULL)
 OR EXISTS(SELECT 1 FROM sirasa.tts_events WHERE state='DIPROSES')
$f$;
-- Read-only snapshot, deliberately excludes identity and credentials of patients/users.
CREATE FUNCTION sirasa.hsc_snapshot_rev006(p_day date) RETURNS jsonb
LANGUAGE sql STABLE SET search_path=pg_catalog,sirasa SET timezone='UTC' AS $f$
 SELECT jsonb_build_object(
 'shifts',coalesce((SELECT jsonb_agg(to_jsonb(s) ORDER BY id) FROM sirasa.daily_shifts s WHERE work_date=p_day),'[]'::jsonb),
 'duties',coalesce((SELECT jsonb_agg(to_jsonb(d) ORDER BY id) FROM sirasa.duty_assignments d WHERE work_date=p_day),'[]'::jsonb),
 'overrides',coalesce((SELECT jsonb_agg(to_jsonb(o) ORDER BY id) FROM sirasa.operational_day_overrides o WHERE service_date=p_day),'[]'::jsonb),
 'holidays',coalesce((SELECT jsonb_agg(to_jsonb(h) ORDER BY id) FROM sirasa.operational_holidays h WHERE service_date=p_day),'[]'::jsonb),
 'sessions',coalesce((SELECT jsonb_agg(to_jsonb(s) ORDER BY id) FROM sirasa.clinic_sessions s WHERE service_date=p_day),'[]'::jsonb),
 'attendance',coalesce((SELECT jsonb_agg(jsonb_build_object('id',a.id,'assignment_id',a.assignment_id,'checked_in_at',a.checked_in_at,'checked_out_at',a.checked_out_at,'availability',a.availability) ORDER BY a.id) FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id WHERE d.work_date=p_day),'[]'::jsonb),
 'countdowns',coalesce((SELECT jsonb_agg(to_jsonb(c) ORDER BY c.attendance_id) FROM sirasa.operational_checkout_countdowns c JOIN sirasa.attendances a ON a.id=c.attendance_id JOIN sirasa.duty_assignments d ON d.id=a.assignment_id WHERE d.work_date=p_day),'[]'::jsonb),
 'queue_controls',coalesce((SELECT jsonb_agg(jsonb_build_object('id',id,'priority_streak',priority_streak) ORDER BY id) FROM sirasa.queue_controls),'[]'::jsonb),
 'tickets',coalesce((SELECT jsonb_agg(jsonb_build_object('id',id,'number',daily_number,'status',final_status) ORDER BY id) FROM sirasa.tickets WHERE service_date=p_day),'[]'::jsonb),
 'tts',coalesce((SELECT jsonb_agg(jsonb_build_object('id',te.id,'state',te.state) ORDER BY te.id) FROM sirasa.tts_events te JOIN sirasa.call_events ce ON ce.id=te.call_event_id JOIN sirasa.queue_entries q ON q.id=ce.queue_entry_id JOIN sirasa.tickets t ON t.id=q.ticket_id WHERE t.service_date=p_day),'[]'::jsonb),
 'blocked',sirasa.hsc_reset_blocked_rev006())
$f$;
CREATE FUNCTION sirasa.hsc_reset_rev006(p_day date,p_full boolean,p_actor bigint) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF p_full IS NULL OR NOT sirasa.hsc_force_rev006(CASE WHEN p_full THEN 'FULL_RESET' ELSE 'SOFT_RESET' END,p_day,0,p_actor)
 OR p_day<>(clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Reset HSC tidak sah atau bukan hari ini'; END IF;
 IF NOT pg_try_advisory_xact_lock(692006,25001) THEN RAISE EXCEPTION USING ERRCODE='55P03',MESSAGE='Operasional sedang berjalan'; END IF;
 LOCK TABLE sirasa.queue_controls,sirasa.tickets,sirasa.visits,sirasa.queue_entries,sirasa.counter_services,sirasa.examinations,
 sirasa.tts_events,sirasa.call_events,sirasa.attendances,sirasa.duty_assignments,sirasa.operational_checkout_countdowns IN SHARE ROW EXCLUSIVE MODE NOWAIT;
 IF sirasa.hsc_reset_blocked_rev006() THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Reset ditolak: masih ada kewajiban atau suara berjalan'; END IF;
 IF p_full AND EXISTS(SELECT 1 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id WHERE d.work_date=p_day AND a.checked_out_at IS NULL AND a.checked_in_at>clock_timestamp()) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Kehadiran memiliki jam check-in masa depan'; END IF;
 -- Only stale pending announcements for closed tickets of selected day. Never touch worker-owned events.
 UPDATE sirasa.tts_events te SET state='DILEWATI',finished_at=clock_timestamp(),failure_note='HSC: tiket sudah ditutup'
 FROM sirasa.call_events ce JOIN sirasa.queue_entries q ON q.id=ce.queue_entry_id JOIN sirasa.tickets t ON t.id=q.ticket_id
 WHERE te.call_event_id=ce.id AND t.service_date=p_day AND t.final_status<>'AKTIF' AND te.state='MENUNGGU';
 UPDATE sirasa.queue_controls SET priority_streak=0 WHERE priority_streak<>0;
 DELETE FROM sirasa.operational_checkout_countdowns cd USING sirasa.attendances a,sirasa.duty_assignments d
 WHERE cd.attendance_id=a.id AND a.assignment_id=d.id AND d.work_date=p_day;
 IF p_full THEN
   -- Attendance history stays immutable; do not re-open or insert a second attendance.
   UPDATE sirasa.attendances a SET checked_out_at=clock_timestamp()
   FROM sirasa.duty_assignments d WHERE a.assignment_id=d.id AND d.work_date=p_day AND d.duty_type IN ('LOKET','POLI','DOKTER')
   AND a.checked_out_at IS NULL AND a.checked_in_at<=clock_timestamp();
 END IF;
END; $f$;
ROLLBACK;
