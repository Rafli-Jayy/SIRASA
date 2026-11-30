-- BATCH-POLI-DOKTER-001. Candidate only: never commit this file directly.
BEGIN;
SET LOCAL lock_timeout='3s';
CREATE TABLE sirasa.staff_readiness_history (
 attendance_id bigint NOT NULL REFERENCES sirasa.attendances(id) ON DELETE RESTRICT,
 event_no integer NOT NULL CHECK(event_no>0),
 event_kind varchar(16) NOT NULL CHECK(event_kind IN ('STATE','REST','AVAILABLE','ACCEPT')),
 availability varchar(16) NOT NULL CHECK(availability IN ('AKTIF','BELUM_SIAP','SIAP','ISTIRAHAT')),
 observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 rest_until timestamptz,
 queue_entry_id bigint REFERENCES sirasa.queue_entries(id) ON DELETE RESTRICT,
 PRIMARY KEY(attendance_id,event_no),
 CHECK ((event_kind='REST')=(rest_until IS NOT NULL)),
 CHECK (rest_until IS NULL OR (availability='ISTIRAHAT' AND rest_until=observed_at+interval '15 minutes')),
 CHECK ((event_kind='ACCEPT')=(queue_entry_id IS NOT NULL))
);
CREATE UNIQUE INDEX readiness_rest_once_rev006 ON sirasa.staff_readiness_history(attendance_id) WHERE event_kind='REST';
CREATE UNIQUE INDEX readiness_accept_once_rev006 ON sirasa.staff_readiness_history(queue_entry_id) WHERE event_kind='ACCEPT';
CREATE FUNCTION sirasa.guard_readiness_history_rev006() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF TG_OP<>'INSERT' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Riwayat kesiapan tidak dapat diubah'; END IF;
 RETURN NEW;
END; $f$;
CREATE TRIGGER check_readiness_history_rev006 BEFORE UPDATE OR DELETE ON sirasa.staff_readiness_history
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_readiness_history_rev006();
CREATE FUNCTION sirasa.record_readiness_rev006(p_att bigint,p_kind varchar,p_queue bigint DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
DECLARE a record; n timestamptz;
BEGIN
 SELECT x.availability,x.checked_out_at,d.duty_type INTO STRICT a FROM sirasa.attendances x
 JOIN sirasa.duty_assignments d ON d.id=x.assignment_id WHERE x.id=p_att FOR UPDATE OF x;
 IF a.duty_type NOT IN ('POLI','DOKTER') OR a.checked_out_at IS NOT NULL THEN RAISE EXCEPTION 'Kehadiran tidak aktif'; END IF;
 IF p_kind='REST' AND a.availability<>'ISTIRAHAT' OR p_kind='AVAILABLE' AND a.availability NOT IN ('SIAP','AKTIF') OR p_kind='ACCEPT' AND (a.duty_type<>'DOKTER' OR a.availability<>'SIAP') THEN
  RAISE EXCEPTION 'Status kesiapan tidak sesuai event'; END IF;
 IF p_kind='ACCEPT' AND NOT EXISTS(SELECT 1 FROM sirasa.attendances x JOIN sirasa.duty_assignments d ON d.id=x.assignment_id
    JOIN sirasa.clinic_sessions s ON s.service_date=d.work_date AND s.shift_id=d.shift_id
    JOIN sirasa.visits v ON v.clinic_session_id=s.id JOIN sirasa.queue_entries q ON q.ticket_id=v.ticket_id
    JOIN sirasa.rooms r ON r.id=d.room_id AND r.clinic_id=s.clinic_id
    WHERE x.id=p_att AND d.status='TERJADWAL' AND q.id=p_queue AND q.stage='POLI' AND q.claimed_room_id=d.room_id
      AND q.status='DILAYANI' AND v.status='DIPANGGIL_POLI') THEN RAISE EXCEPTION 'Serah terima pasien tidak sesuai Dokter'; END IF;
 n:=clock_timestamp();
 INSERT INTO sirasa.staff_readiness_history(attendance_id,event_no,event_kind,availability,observed_at,rest_until,queue_entry_id)
 SELECT p_att,coalesce(max(event_no),0)+1,p_kind,a.availability,n,CASE WHEN p_kind='REST' THEN n+interval '15 minutes' END,p_queue
 FROM sirasa.staff_readiness_history WHERE attendance_id=p_att;
END; $f$;
CREATE FUNCTION sirasa.capture_readiness_rev006() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF NEW.checked_out_at IS NULL AND EXISTS(SELECT 1 FROM sirasa.duty_assignments WHERE id=NEW.assignment_id AND duty_type IN ('POLI','DOKTER')) THEN
  IF TG_OP='INSERT' THEN PERFORM sirasa.record_readiness_rev006(NEW.id,'STATE');
  ELSIF NEW.availability IS DISTINCT FROM OLD.availability THEN PERFORM sirasa.record_readiness_rev006(NEW.id,'STATE'); END IF;
 END IF;
 RETURN NEW;
END; $f$;
CREATE TRIGGER capture_readiness_rev006 AFTER INSERT OR UPDATE OF availability ON sirasa.attendances
FOR EACH ROW EXECUTE FUNCTION sirasa.capture_readiness_rev006();
-- A timed rest expires logically without mutating data on refresh. Untimed legacy
-- ISTIRAHAT remains blocked; only explicit REST events have a timer.
CREATE FUNCTION sirasa.clinical_availability_rev006(p_att bigint,p_raw varchar,p_role varchar,p_at timestamptz) RETURNS varchar
LANGUAGE sql STABLE SET search_path=pg_catalog,sirasa AS $f$
 SELECT CASE WHEN p_raw='ISTIRAHAT' AND coalesce((SELECT h.event_kind='REST' AND h.rest_until<=p_at
   FROM sirasa.staff_readiness_history h WHERE h.attendance_id=p_att AND h.event_kind IN ('STATE','REST') ORDER BY h.event_no DESC LIMIT 1),false)
 THEN CASE WHEN p_role='DOKTER' THEN 'SIAP' ELSE 'AKTIF' END ELSE p_raw END
$f$;
CREATE FUNCTION sirasa.clinical_ready_since_rev006(p_att bigint,p_raw varchar,p_checked_in timestamptz,p_at timestamptz) RETURNS timestamptz
LANGUAGE sql STABLE SET search_path=pg_catalog,sirasa AS $f$
 SELECT CASE WHEN p_raw='ISTIRAHAT' THEN coalesce((SELECT rest_until FROM sirasa.staff_readiness_history WHERE attendance_id=p_att AND event_kind IN ('STATE','REST') ORDER BY event_no DESC LIMIT 1),p_at)
 ELSE coalesce((SELECT greatest(observed_at,p_checked_in) FROM sirasa.staff_readiness_history WHERE attendance_id=p_att AND availability='SIAP' AND event_kind IN ('STATE','AVAILABLE') ORDER BY event_no DESC LIMIT 1),p_checked_in) END
$f$;
-- Checkout/leave cannot abandon a doctor with a claimed or accepted patient.
CREATE FUNCTION sirasa.guard_clinical_busy_rev006() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF (NEW.checked_out_at IS DISTINCT FROM OLD.checked_out_at AND NEW.checked_out_at IS NOT NULL)
    OR (NEW.availability IS DISTINCT FROM OLD.availability AND NEW.availability IN ('ISTIRAHAT','BELUM_SIAP')) THEN
  IF EXISTS(SELECT 1 FROM sirasa.duty_assignments d JOIN sirasa.clinic_sessions s ON s.service_date=d.work_date AND s.shift_id=d.shift_id
    JOIN sirasa.visits v ON v.clinic_session_id=s.id JOIN sirasa.queue_entries q ON q.ticket_id=v.ticket_id AND q.stage='POLI'
    WHERE d.id=OLD.assignment_id AND d.duty_type='DOKTER' AND q.claimed_room_id=d.room_id AND q.status IN ('DIPANGGIL','DILAYANI'))
    OR EXISTS(SELECT 1 FROM sirasa.examinations WHERE doctor_attendance_id=OLD.id AND ended_at IS NULL) THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Dokter masih memiliki pasien aktif';
  END IF;
 END IF;
 RETURN NEW;
END; $f$;
CREATE TRIGGER check_clinical_busy_rev006 BEFORE UPDATE OF availability,checked_out_at ON sirasa.attendances
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_clinical_busy_rev006();
CREATE FUNCTION sirasa.guard_clinical_exam_rev006() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
  JOIN sirasa.users u ON u.id=d.user_id AND u.role='DOKTER' AND u.is_active
  JOIN sirasa.rooms r ON r.id=d.room_id AND r.is_active JOIN sirasa.clinics c ON c.id=r.clinic_id AND c.is_active
  JOIN sirasa.doctor_clinic_eligibility e ON e.doctor_user_id=d.user_id AND e.clinic_id=c.id AND e.is_active
  JOIN sirasa.clinic_sessions s ON s.service_date=d.work_date AND s.shift_id=d.shift_id AND s.clinic_id=c.id
  JOIN sirasa.visits v ON v.clinic_session_id=s.id AND v.id=NEW.visit_id
  JOIN sirasa.tickets t ON t.id=v.ticket_id AND t.final_status='AKTIF'
  JOIN sirasa.queue_entries q ON q.ticket_id=t.id AND q.stage='POLI' AND q.claimed_room_id=r.id AND q.status='DILAYANI'
  JOIN sirasa.staff_readiness_history h ON h.attendance_id=a.id AND h.queue_entry_id=q.id AND h.event_kind='ACCEPT'
  CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w
  WHERE a.id=NEW.doctor_attendance_id AND a.checked_out_at IS NULL AND a.availability='SIAP' AND a.checked_in_at<=clock_timestamp()
    AND d.status='TERJADWAL' AND d.duty_type='DOKTER' AND r.id=NEW.room_id AND v.status='DIPANGGIL_POLI'
    AND w.is_active AND w.daily_status IS DISTINCT FROM 'DITUTUP' AND w.starts_at<=clock_timestamp() AND clock_timestamp()<w.ends_at
    AND NOT EXISTS(SELECT 1 FROM sirasa.staff_unavailability x WHERE x.staff_user_id=d.user_id AND x.revoked_at IS NULL AND x.starts_at<=(clock_timestamp() AT TIME ZONE 'Asia/Jakarta') AND x.ends_at>(clock_timestamp() AT TIME ZONE 'Asia/Jakarta'))) THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Pemeriksaan harus sesuai serah terima, kesiapan dan shift Dokter'; END IF;
 RETURN NEW;
END; $f$;
CREATE TRIGGER check_clinical_exam_rev006 BEFORE INSERT ON sirasa.examinations
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_clinical_exam_rev006();
-- Reuse approved capacity formula; only resolve timer expiry, do not add quota.
DO $patch$
DECLARE src text; old text; new text;
BEGIN
 SELECT pg_get_functiondef('sirasa.capacity_quote_rev006(date,bigint,bigint,bigint,timestamptz)'::regprocedure) INTO src;
 old:=$old$CASE WHEN d.duty_type='DOKTER' THEN a.availability='SIAP' ELSE a.availability='AKTIF' END$old$;
 new:=$new$CASE WHEN d.duty_type='DOKTER' THEN sirasa.clinical_availability_rev006(a.id,a.availability,d.duty_type,n)='SIAP' ELSE sirasa.clinical_availability_rev006(a.id,a.availability,d.duty_type,n)='AKTIF' END$new$;
 IF length(src)-length(replace(src,old,''))<>length(old) THEN RAISE EXCEPTION 'Capacity quote source drift'; END IF;
 EXECUTE replace(src,old,new);
END; $patch$;
ROLLBACK;
