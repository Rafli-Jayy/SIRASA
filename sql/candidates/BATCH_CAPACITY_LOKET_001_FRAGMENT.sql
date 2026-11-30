-- BATCH-CAPACITY-LOKET-001: candidate fragment; preflight only; requires REV006 + Holiday Replan.
BEGIN;
SET LOCAL lock_timeout='3s';
-- The migration deliberately refuses to guess destinations of in-flight legacy tickets.
LOCK TABLE sirasa.tickets, sirasa.visits, sirasa.clinic_sessions IN SHARE ROW EXCLUSIVE MODE;
DO $check$ BEGIN
 IF EXISTS (SELECT 1 FROM sirasa.tickets WHERE final_status='AKTIF') THEN
   RAISE EXCEPTION 'BATCH capacity: selesaikan tiket lama melalui CLI sebelum migrasi; tidak ada reset otomatis';
 END IF;
END; $check$;
CREATE TABLE sirasa.ticket_capacity_reservations (
 ticket_id bigint PRIMARY KEY REFERENCES sirasa.tickets(id) ON DELETE RESTRICT,
 clinic_session_id bigint NOT NULL REFERENCES sirasa.clinic_sessions(id) ON DELETE RESTRICT,
 reserved_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX ticket_capacity_reservations_session_idx ON sirasa.ticket_capacity_reservations(clinic_session_id);
-- Serialize every issuer across counters. A fixed namespace/key avoids midnight lock mismatch.
CREATE FUNCTION sirasa.capacity_lock_rev006() RETURNS void LANGUAGE sql VOLATILE SET search_path=pg_catalog AS $f$
 SELECT pg_advisory_xact_lock(692006,25001)
$f$;
CREATE FUNCTION sirasa.capacity_units_rev006(p_minutes numeric,p_buffer integer,p_unit integer) RETURNS integer
LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $f$
 SELECT CASE WHEN p_unit<=0 OR p_buffer<0 THEN 0 ELSE floor(greatest(0,p_minutes-p_buffer)/p_unit)::integer END
$f$;
-- Slot state is derived, never manually updated: active unregistered ticket, visit,
-- released terminal ticket/no-show, or consumed visit. A converted reservation is one obligation.
CREATE FUNCTION sirasa.capacity_quote_rev006(p_day date,p_shift bigint,p_clinic bigint,p_exclude bigint DEFAULT NULL,p_observed timestamptz DEFAULT NULL)
RETURNS TABLE(loket_free integer,poli_free integer,doctor_free integer,free_slots integer,reason text)
LANGUAGE plpgsql VOLATILE SET search_path=pg_catalog,sirasa AS $f$
DECLARE w record; c record; n timestamptz; total_min numeric; remain_min numeric;
 lp int; la int; pp int; pa int; dp int; da int;
 l_used int; l_pending int; p_used int; p_pending int; d_used int; d_pending int;
 exam_min int; buffer_min int;
BEGIN
 loket_free:=0; poli_free:=0; doctor_free:=0; free_slots:=0; reason:='Jadwal atau Poli tidak tersedia';
 n:=coalesce(p_observed,clock_timestamp());
 SELECT * INTO w FROM sirasa.effective_shift_window_004b3(p_day,p_shift);
 SELECT * INTO c FROM sirasa.clinics WHERE id=p_clinic AND is_active;
 IF c.id IS NULL OR w.id IS NULL OR NOT w.is_active OR w.daily_status='DITUTUP' THEN RETURN NEXT; RETURN; END IF;
 IF p_day IS DISTINCT FROM (n AT TIME ZONE 'Asia/Jakarta')::date OR n<w.starts_at OR n>=w.ends_at-interval '10 minutes' THEN
   reason:='Di luar shift atau cutoff H-10 menit'; RETURN NEXT; RETURN;
 END IF;
 IF EXISTS (SELECT 1 FROM sirasa.operational_holidays WHERE service_date=p_day AND cancelled_at IS NULL) THEN
   reason:='Hari libur'; RETURN NEXT; RETURN;
 END IF;
 -- Global queue: fail closed on unknown or previous-shift unregistered obligations.
 IF EXISTS (SELECT 1 FROM sirasa.tickets t LEFT JOIN sirasa.ticket_capacity_reservations r ON r.ticket_id=t.id
     LEFT JOIN sirasa.clinic_sessions s ON s.id=r.clinic_session_id
     WHERE t.service_date=p_day AND t.final_status='AKTIF' AND t.id IS DISTINCT FROM p_exclude
       AND NOT EXISTS (SELECT 1 FROM sirasa.visits v WHERE v.ticket_id=t.id)
       AND (r.ticket_id IS NULL OR s.shift_id IS DISTINCT FROM p_shift)) THEN
   reason:='Masih ada tiket tanpa reservasi atau dari shift sebelumnya'; RETURN NEXT; RETURN;
 END IF;
 SELECT coalesce(s.estimated_exam_minutes,c.estimated_exam_minutes),coalesce(s.buffer_minutes,c.buffer_minutes)
   INTO exam_min,buffer_min FROM (SELECT 1) q LEFT JOIN sirasa.clinic_sessions s
     ON s.clinic_id=p_clinic AND s.service_date=p_day AND s.shift_id=p_shift;
 total_min:=extract(epoch from (w.ends_at-w.starts_at))/60;
 remain_min:=greatest(0,extract(epoch from (w.ends_at-n))/60);
 WITH staff AS (
  SELECT d.duty_type, d.user_id,
    bool_or(a.id IS NOT NULL AND a.checked_out_at IS NULL AND a.checked_in_at<=n AND
       CASE WHEN d.duty_type='DOKTER' THEN a.availability='SIAP' ELSE a.availability='AKTIF' END) AS actual
  FROM sirasa.duty_assignments d JOIN sirasa.users u ON u.id=d.user_id AND u.is_active AND u.role=d.duty_type
  LEFT JOIN sirasa.counters co ON co.id=d.counter_id AND co.is_active
  LEFT JOIN sirasa.rooms ro ON ro.id=d.room_id AND ro.is_active AND ro.clinic_id=p_clinic
  LEFT JOIN sirasa.attendances a ON a.assignment_id=d.id
  WHERE d.work_date=p_day AND d.shift_id=p_shift AND d.status='TERJADWAL'
    AND (d.duty_type='LOKET' AND co.id IS NOT NULL OR d.duty_type='POLI' AND d.clinic_id=p_clinic
       OR d.duty_type='DOKTER' AND ro.id IS NOT NULL AND EXISTS(SELECT 1 FROM sirasa.doctor_clinic_eligibility e
         WHERE e.doctor_user_id=d.user_id AND e.clinic_id=p_clinic AND e.is_active))
    AND NOT EXISTS(SELECT 1 FROM sirasa.staff_unavailability x WHERE x.staff_user_id=d.user_id AND x.revoked_at IS NULL
       AND x.starts_at < (w.ends_at AT TIME ZONE 'Asia/Jakarta') AND x.ends_at > (n AT TIME ZONE 'Asia/Jakarta'))
  GROUP BY d.duty_type,d.user_id
 ) SELECT count(*) FILTER(WHERE duty_type='LOKET'), count(*) FILTER(WHERE duty_type='LOKET' AND actual),
          count(*) FILTER(WHERE duty_type='POLI'), count(*) FILTER(WHERE duty_type='POLI' AND actual),
          count(*) FILTER(WHERE duty_type='DOKTER'),count(*) FILTER(WHERE duty_type='DOKTER' AND actual)
   INTO lp,la,pp,pa,dp,da FROM staff;
 -- Count each ticket once. Visits consume Loket planned quota even after final closure.
 WITH obligations AS (
   SELECT t.id,t.final_status,s.clinic_id,v.id AS visit_id,v.status AS vs,v.ended_at,
      EXISTS(SELECT 1 FROM sirasa.examinations e WHERE e.visit_id=v.id) AS examined
   FROM sirasa.ticket_capacity_reservations r JOIN sirasa.tickets t ON t.id=r.ticket_id
   JOIN sirasa.clinic_sessions s ON s.id=r.clinic_session_id
   LEFT JOIN sirasa.visits v ON v.ticket_id=t.id
   WHERE s.service_date=p_day AND s.shift_id=p_shift AND t.id IS DISTINCT FROM p_exclude
 ) SELECT
   count(*) FILTER(WHERE visit_id IS NOT NULL OR final_status='AKTIF'),
   count(*) FILTER(WHERE visit_id IS NULL AND final_status='AKTIF'),
   count(*) FILTER(WHERE clinic_id=p_clinic AND (final_status='AKTIF' OR (visit_id IS NOT NULL AND ended_at IS NULL) OR vs='SELESAI' OR examined)),
   count(*) FILTER(WHERE clinic_id=p_clinic AND ((visit_id IS NULL AND final_status='AKTIF') OR (ended_at IS NULL AND vs IN ('MENUNGGU_POLI','DIPANGGIL_POLI','MENUNGGU_PENGALIHAN')))),
   count(*) FILTER(WHERE clinic_id=p_clinic AND (final_status='AKTIF' OR (visit_id IS NOT NULL AND ended_at IS NULL) OR vs='SELESAI' OR examined)),
   count(*) FILTER(WHERE clinic_id=p_clinic AND (final_status='AKTIF' OR (visit_id IS NOT NULL AND ended_at IS NULL)))
 INTO l_used,l_pending,p_used,p_pending,d_used,d_pending FROM obligations;
 -- Historical, already closed tickets without reservation from before migration
 -- are accounted for conservatively in planned quotas (not outstanding workload).
 l_used:=l_used+(SELECT count(*) FROM sirasa.visits v JOIN sirasa.clinic_sessions s ON s.id=v.clinic_session_id
    WHERE s.service_date=p_day AND s.shift_id=p_shift AND NOT EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations r WHERE r.ticket_id=v.ticket_id));
 p_used:=p_used+(SELECT count(*) FROM sirasa.visits v JOIN sirasa.clinic_sessions s ON s.id=v.clinic_session_id
    WHERE s.service_date=p_day AND s.shift_id=p_shift AND s.clinic_id=p_clinic AND NOT EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations r WHERE r.ticket_id=v.ticket_id));
 d_used:=d_used+(SELECT count(*) FROM sirasa.visits v JOIN sirasa.clinic_sessions s ON s.id=v.clinic_session_id
    WHERE s.service_date=p_day AND s.shift_id=p_shift AND s.clinic_id=p_clinic AND NOT EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations r WHERE r.ticket_id=v.ticket_id));
 loket_free:=greatest(0,least(lp*sirasa.capacity_units_rev006(total_min,15,5)-l_used,la*sirasa.capacity_units_rev006(remain_min,15,5)-l_pending));
 poli_free:=greatest(0,least(pp*sirasa.capacity_units_rev006(total_min,15,3)-p_used,pa*sirasa.capacity_units_rev006(remain_min,15,3)-p_pending));
 doctor_free:=greatest(0,least(dp*sirasa.capacity_units_rev006(total_min,15+buffer_min,exam_min)-d_used,da*sirasa.capacity_units_rev006(remain_min,15+buffer_min,exam_min)-d_pending));
 free_slots:=least(loket_free,poli_free,doctor_free);
 reason:=CASE WHEN free_slots>0 THEN 'Tersedia' WHEN loket_free=0 THEN 'Kapasitas Loket habis atau petugas belum aktif' WHEN poli_free=0 THEN 'Kapasitas Poli habis atau petugas belum aktif' ELSE 'Kapasitas Dokter habis atau dokter belum siap' END;
 RETURN NEXT;
END; $f$;
-- Shared identity/time/role guard used by both issuer and direct reservation validation.
CREATE FUNCTION sirasa.capacity_loket_context_rev006(p_attendance bigint,p_counter bigint)
RETURNS TABLE(work_date date,shift_id bigint) LANGUAGE plpgsql VOLATILE SET search_path=pg_catalog,sirasa AS $f$
DECLARE row_ record; n timestamptz;
BEGIN
 SELECT d.work_date,d.shift_id,w.starts_at,w.ends_at INTO row_
 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
 JOIN sirasa.users u ON u.id=d.user_id AND u.is_active AND u.role='LOKET'
 JOIN sirasa.counters c ON c.id=d.counter_id AND c.is_active
 JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w ON TRUE
 WHERE a.id=p_attendance AND d.counter_id=p_counter AND d.duty_type='LOKET' AND d.status='TERJADWAL'
 AND a.checked_in_at<=clock_timestamp() AND w.is_active AND w.daily_status IS DISTINCT FROM 'DITUTUP' AND a.checked_out_at IS NULL AND a.availability='AKTIF'
 FOR UPDATE OF a,d;
 IF NOT FOUND THEN RAISE EXCEPTION 'Petugas Loket belum check-in atau sedang di luar jadwal'; END IF;
 n:=clock_timestamp();
 IF row_.work_date IS DISTINCT FROM (n AT TIME ZONE 'Asia/Jakarta')::date OR n<row_.starts_at OR n>=row_.ends_at-interval '10 minutes' THEN
  RAISE EXCEPTION 'Penerbitan tiket ditutup: di luar shift atau cutoff H-10 menit';
 END IF;
 work_date:=row_.work_date;shift_id:=row_.shift_id;RETURN NEXT;
END; $f$;
CREATE FUNCTION sirasa.guard_capacity_reservation_rev006() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
DECLARE t record; s record; d record; q record;
BEGIN
 IF TG_OP<>'INSERT' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Identitas reservasi tidak boleh diubah atau dihapus'; END IF;
 PERFORM sirasa.capacity_lock_rev006();
 SELECT * INTO STRICT t FROM sirasa.tickets WHERE id=NEW.ticket_id FOR UPDATE;
 SELECT * INTO STRICT s FROM sirasa.clinic_sessions WHERE id=NEW.clinic_session_id;
 SELECT * INTO d FROM sirasa.capacity_loket_context_rev006(t.issued_by_attendance_id,t.issued_at_counter_id);
 IF t.final_status<>'AKTIF' OR t.service_date IS DISTINCT FROM d.work_date OR s.service_date IS DISTINCT FROM d.work_date OR s.shift_id IS DISTINCT FROM d.shift_id
    OR EXISTS(SELECT 1 FROM sirasa.visits WHERE ticket_id=t.id) THEN RAISE EXCEPTION 'Reservasi tidak sesuai tiket/shift'; END IF;
 SELECT * INTO q FROM sirasa.capacity_quote_rev006(d.work_date,d.shift_id,s.clinic_id,t.id);
 IF q.free_slots<1 THEN RAISE EXCEPTION 'Kapasitas tidak mencukupi: %',q.reason; END IF;
 NEW.reserved_at:=clock_timestamp(); RETURN NEW;
END; $f$;
CREATE TRIGGER check_capacity_reservation_rev006 BEFORE INSERT OR UPDATE OR DELETE ON sirasa.ticket_capacity_reservations
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_capacity_reservation_rev006();
CREATE FUNCTION sirasa.require_capacity_reservation_rev006() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations r JOIN sirasa.clinic_sessions s ON s.id=r.clinic_session_id
  WHERE r.ticket_id=NEW.id AND s.service_date=NEW.service_date) THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Tiket baru wajib memiliki reservasi kapasitas';
 END IF; RETURN NULL;
END; $f$;
CREATE CONSTRAINT TRIGGER require_capacity_reservation_rev006 AFTER INSERT ON sirasa.tickets DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION sirasa.require_capacity_reservation_rev006();
CREATE OR REPLACE FUNCTION sirasa.issue_counter_ticket(p_category varchar,p_attendance_id bigint,p_counter_id bigint)
RETURNS sirasa.tickets LANGUAGE plpgsql SET search_path TO 'sirasa','public' AS $f$
BEGIN RAISE EXCEPTION 'Penerbitan tiket wajib memilih Poli tujuan'; END; $f$;
CREATE FUNCTION sirasa.issue_counter_ticket(p_category varchar,p_attendance_id bigint,p_counter_id bigint,p_clinic_id bigint)
RETURNS sirasa.tickets LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
DECLARE d record; q record; session_id bigint; v_number integer; v_ticket sirasa.tickets%ROWTYPE;
BEGIN
 IF p_category IS NULL OR p_category NOT IN ('REGULER','PRIORITAS') OR p_clinic_id IS NULL THEN RAISE EXCEPTION 'Kategori dan Poli tujuan wajib valid'; END IF;
 PERFORM sirasa.capacity_lock_rev006();
 SELECT * INTO d FROM sirasa.capacity_loket_context_rev006(p_attendance_id,p_counter_id);
 SELECT * INTO q FROM sirasa.capacity_quote_rev006(d.work_date,d.shift_id,p_clinic_id);
 IF q.free_slots<1 THEN RAISE EXCEPTION 'Kapasitas tidak mencukupi: %',q.reason; END IF;
 -- Avoid sequence allocation on existing session; transaction rollback protects rows, not identity sequences.
 SELECT id INTO session_id FROM sirasa.clinic_sessions WHERE clinic_id=p_clinic_id AND service_date=d.work_date AND shift_id=d.shift_id;
 IF session_id IS NULL THEN
  INSERT INTO sirasa.clinic_sessions(clinic_id,service_date,shift_id,estimated_exam_minutes,buffer_minutes)
   SELECT id,d.work_date,d.shift_id,estimated_exam_minutes,buffer_minutes FROM sirasa.clinics WHERE id=p_clinic_id AND is_active
   RETURNING id INTO session_id;
 END IF;
 IF session_id IS NULL THEN RAISE EXCEPTION 'Sesi Poli tidak tersedia'; END IF;
 INSERT INTO sirasa.daily_ticket_sequences(service_date,last_number) VALUES(d.work_date,1)
 ON CONFLICT(service_date) DO UPDATE SET last_number=sirasa.daily_ticket_sequences.last_number+1 RETURNING last_number INTO v_number;
 INSERT INTO sirasa.tickets(service_date,daily_number,category,issued_by_attendance_id,station_id,issued_at_counter_id)
 VALUES(d.work_date,v_number,p_category,p_attendance_id,NULL,p_counter_id) RETURNING * INTO v_ticket;
 INSERT INTO sirasa.ticket_capacity_reservations(ticket_id,clinic_session_id) VALUES(v_ticket.id,session_id);
 RETURN v_ticket;
END; $f$;
CREATE OR REPLACE FUNCTION sirasa.available_clinic_slots(p_session_id bigint) RETURNS integer
LANGUAGE plpgsql SET search_path TO 'sirasa','public' AS $f$
DECLARE s record; q record;
BEGIN
 SELECT * INTO STRICT s FROM sirasa.clinic_sessions WHERE id=p_session_id;
 SELECT * INTO q FROM sirasa.capacity_quote_rev006(s.service_date,s.shift_id,s.clinic_id);
 RETURN q.free_slots;
END; $f$;
CREATE OR REPLACE FUNCTION sirasa.validate_new_visit() RETURNS trigger
LANGUAGE plpgsql SET search_path TO 'sirasa','public' AS $f$
DECLARE v_s sirasa.clinic_sessions%ROWTYPE; v_cs sirasa.counter_services%ROWTYPE; v_ticket sirasa.tickets%ROWTYPE;
BEGIN
 IF NEW.status<>'MENUNGGU_POLI' THEN RAISE EXCEPTION 'Kunjungan baru harus berstatus MENUNGGU_POLI'; END IF;
 SELECT * INTO STRICT v_s FROM sirasa.clinic_sessions WHERE id=NEW.clinic_session_id FOR UPDATE;
 SELECT * INTO STRICT v_cs FROM sirasa.counter_services WHERE id=NEW.counter_service_id FOR UPDATE;
 SELECT * INTO STRICT v_ticket FROM sirasa.tickets WHERE id=NEW.ticket_id FOR UPDATE;
 IF v_ticket.final_status<>'AKTIF' OR v_ticket.service_date<>v_s.service_date THEN
   RAISE EXCEPTION 'Tiket tidak aktif atau tanggal tiket berbeda dengan sesi Poli'; END IF;
 IF v_cs.ticket_id<>NEW.ticket_id OR v_cs.patient_id IS DISTINCT FROM NEW.patient_id OR v_cs.requested_clinic_id IS DISTINCT FROM v_s.clinic_id
    OR v_cs.result NOT IN ('SEDANG_PROSES','BERHASIL') THEN RAISE EXCEPTION 'Data pelayanan Loket tidak sesuai kunjungan'; END IF;
 IF NOT EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations WHERE ticket_id=NEW.ticket_id AND clinic_session_id=NEW.clinic_session_id) THEN
   RAISE EXCEPTION 'Poli dan sesi kunjungan wajib sesuai reservasi tiket'; END IF;
 -- Accepted reservations are honored even at zero remaining new-ticket quota.
 RETURN NEW;
END; $f$;
CREATE FUNCTION sirasa.guard_reserved_identity_rev006() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF TG_TABLE_NAME='tickets' THEN
   IF (NEW.service_date,NEW.daily_number,NEW.category,NEW.issued_by_attendance_id,NEW.issued_at_counter_id,NEW.station_id)
      IS DISTINCT FROM (OLD.service_date,OLD.daily_number,OLD.category,OLD.issued_by_attendance_id,OLD.issued_at_counter_id,OLD.station_id)
      AND EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations WHERE ticket_id=OLD.id) THEN
      RAISE EXCEPTION 'Identitas tiket berreservasi tidak boleh diubah'; END IF;
   IF OLD.final_status<>'AKTIF' AND NEW.final_status='AKTIF' AND EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations WHERE ticket_id=OLD.id) THEN
      RAISE EXCEPTION 'Tiket final tidak dapat diaktifkan ulang'; END IF;
 ELSIF TG_TABLE_NAME='clinic_sessions' THEN
   IF (NEW.service_date,NEW.clinic_id,NEW.shift_id,NEW.estimated_exam_minutes,NEW.buffer_minutes)
      IS DISTINCT FROM (OLD.service_date,OLD.clinic_id,OLD.shift_id,OLD.estimated_exam_minutes,OLD.buffer_minutes)
      AND EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations WHERE clinic_session_id=OLD.id) THEN
      RAISE EXCEPTION 'Identitas dan parameter sesi berreservasi tidak boleh diubah'; END IF;
 ELSIF TG_TABLE_NAME='visits' THEN
   IF TG_OP='DELETE' THEN
      IF EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations WHERE ticket_id=OLD.ticket_id) THEN RAISE EXCEPTION 'Riwayat kunjungan berreservasi tidak boleh dihapus'; END IF;
      RETURN OLD;
   END IF;
   IF (NEW.ticket_id,NEW.clinic_session_id,NEW.counter_service_id,NEW.patient_id)
      IS DISTINCT FROM (OLD.ticket_id,OLD.clinic_session_id,OLD.counter_service_id,OLD.patient_id)
      AND EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations WHERE ticket_id=OLD.ticket_id OR ticket_id=NEW.ticket_id) THEN
      RAISE EXCEPTION 'Identitas kunjungan berreservasi tidak boleh diubah'; END IF;
 END IF;
 RETURN NEW;
END; $f$;
CREATE TRIGGER guard_reserved_ticket_rev006 BEFORE UPDATE ON sirasa.tickets FOR EACH ROW EXECUTE FUNCTION sirasa.guard_reserved_identity_rev006();
CREATE TRIGGER guard_reserved_session_rev006 BEFORE UPDATE ON sirasa.clinic_sessions FOR EACH ROW EXECUTE FUNCTION sirasa.guard_reserved_identity_rev006();
CREATE TRIGGER guard_reserved_visit_rev006 BEFORE UPDATE OR DELETE ON sirasa.visits FOR EACH ROW EXECUTE FUNCTION sirasa.guard_reserved_identity_rev006();
ROLLBACK;
