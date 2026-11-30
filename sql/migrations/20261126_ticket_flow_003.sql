-- TICKET-FLOW-003: use tools/install_ticket_flow_003.py; check/apply with backup and transaction.
CREATE OR REPLACE FUNCTION sirasa.capacity_quote_rev006(p_day date,p_shift bigint,p_clinic bigint,p_exclude bigint DEFAULT NULL,p_observed timestamptz DEFAULT NULL)
RETURNS TABLE(loket_free integer,poli_free integer,doctor_free integer,free_slots integer,reason text)
LANGUAGE plpgsql VOLATILE SET search_path=pg_catalog,sirasa AS $f$
DECLARE w record; c record; n timestamptz; remain_min numeric;
 la int; pa int; da int; active_exam_credit int;
 l_active int; p_active int; d_active int;
 l_pending int; p_pending int; d_pending int;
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
     WHERE t.service_date<=p_day AND t.final_status='AKTIF' AND t.id IS DISTINCT FROM p_exclude
       AND NOT EXISTS (SELECT 1 FROM sirasa.visits v WHERE v.ticket_id=t.id)
       AND (r.ticket_id IS NULL OR s.service_date IS DISTINCT FROM p_day OR s.shift_id IS DISTINCT FROM p_shift)) THEN
   reason:='Masih ada tiket tanpa reservasi atau dari shift sebelumnya'; RETURN NEXT; RETURN;
 END IF;
 -- HC002: current clinic policy for NEW quota; immutable reserved-session snapshots remain intact.
 exam_min:=c.estimated_exam_minutes; buffer_min:=c.buffer_minutes;
 remain_min:=greatest(0,extract(epoch from (w.ends_at-n))/60);
 WITH staff_raw AS (
  SELECT d.duty_type, d.user_id, a.id AS attendance_id,
    (a.id IS NOT NULL AND a.checked_out_at IS NULL AND a.checked_in_at<=n AND
      (CASE WHEN d.duty_type='DOKTER' THEN sirasa.clinical_availability_rev006(a.id,a.availability,d.duty_type,n)='SIAP'
        ELSE sirasa.clinical_availability_rev006(a.id,a.availability,d.duty_type,n)='AKTIF' END
       OR (a.availability='ISTIRAHAT' AND latest.event_kind='REST' AND latest.rest_until>n AND latest.rest_until<w.ends_at))) AS actual,
    CASE WHEN rest.rest_until IS NULL THEN 15::numeric
         ELSE greatest(0,extract(epoch from (rest.rest_until-n))/60) END AS rest_left,
    coalesce(exam.work_minutes,0::numeric) AS exam_work, coalesce(exam.active_count,0)::int AS active_count
  FROM sirasa.duty_assignments d JOIN sirasa.users u ON u.id=d.user_id AND u.is_active AND u.role=d.duty_type
  LEFT JOIN sirasa.counters co ON co.id=d.counter_id AND co.is_active
  LEFT JOIN sirasa.rooms ro ON ro.id=d.room_id AND ro.is_active AND ro.clinic_id=p_clinic
  LEFT JOIN sirasa.attendances a ON a.assignment_id=d.id
  LEFT JOIN LATERAL (SELECT h.event_kind,h.rest_until FROM sirasa.staff_readiness_history h
     WHERE h.attendance_id=a.id AND h.event_kind IN ('STATE','REST') AND h.observed_at<=n
     ORDER BY h.event_no DESC LIMIT 1) latest ON true
  LEFT JOIN LATERAL (SELECT h.rest_until FROM sirasa.staff_readiness_history h
     WHERE h.attendance_id=a.id AND h.event_kind='REST' AND h.observed_at<=n LIMIT 1) rest ON true
  LEFT JOIN LATERAL (
    SELECT count(*) AS active_count,
      sum(CASE WHEN n-e.started_at>=make_interval(mins=>exam_min) THEN exam_min::numeric
          ELSE greatest(1::numeric,exam_min-greatest(0,extract(epoch FROM (n-e.started_at))/60)) END) AS work_minutes
    FROM sirasa.examinations e JOIN sirasa.visits v ON v.id=e.visit_id
    JOIN sirasa.tickets t ON t.id=v.ticket_id
    JOIN sirasa.ticket_capacity_reservations r ON r.ticket_id=t.id
    JOIN sirasa.clinic_sessions s ON s.id=r.clinic_session_id
    WHERE d.duty_type='DOKTER' AND e.doctor_attendance_id=a.id AND e.ended_at IS NULL
      AND e.started_at<=n AND s.service_date=p_day AND s.shift_id=p_shift AND s.clinic_id=p_clinic
      AND t.id IS DISTINCT FROM p_exclude AND (t.final_status='AKTIF' OR v.ended_at IS NULL)
  ) exam ON true
  WHERE d.work_date=p_day AND d.shift_id=p_shift AND d.status='TERJADWAL' AND sirasa.operational_clear_rev006(d.id,n)
    AND (d.duty_type='LOKET' AND co.id IS NOT NULL OR d.duty_type='POLI' AND d.clinic_id=p_clinic
       OR d.duty_type='DOKTER' AND ro.id IS NOT NULL AND EXISTS(SELECT 1 FROM sirasa.doctor_clinic_eligibility e
         WHERE e.doctor_user_id=d.user_id AND e.clinic_id=p_clinic AND e.is_active))
    AND NOT EXISTS(SELECT 1 FROM sirasa.staff_unavailability x WHERE x.staff_user_id=d.user_id AND x.revoked_at IS NULL
       AND x.starts_at < (w.ends_at AT TIME ZONE 'Asia/Jakarta') AND x.ends_at > (n AT TIME ZONE 'Asia/Jakarta'))
 ), staff AS (
  -- One user contributes once; active exam minutes are already deducted from that doctor.
  SELECT duty_type,user_id,bool_or(actual) AS eligible,
    CASE WHEN bool_or(actual) THEN sirasa.capacity_units_rev006(
       greatest(0,remain_min-(max(rest_left) FILTER(WHERE actual))-(sum(exam_work) FILTER(WHERE actual))),
       CASE WHEN duty_type='DOKTER' THEN buffer_min ELSE 0 END,
       CASE duty_type WHEN 'LOKET' THEN 3 WHEN 'POLI' THEN 2 ELSE exam_min END) ELSE 0 END AS units,
    coalesce(sum(active_count) FILTER(WHERE actual),0) AS active_count
  FROM staff_raw GROUP BY duty_type,user_id
 ) SELECT count(*) FILTER(WHERE duty_type='LOKET' AND eligible),coalesce(sum(units) FILTER(WHERE duty_type='LOKET'),0),
          count(*) FILTER(WHERE duty_type='POLI' AND eligible),coalesce(sum(units) FILTER(WHERE duty_type='POLI'),0),
          count(*) FILTER(WHERE duty_type='DOKTER' AND eligible),coalesce(sum(units) FILTER(WHERE duty_type='DOKTER'),0),
          coalesce(sum(active_count) FILTER(WHERE duty_type='DOKTER'),0)
   INTO l_active,la,p_active,pa,d_active,da,active_exam_credit FROM staff;
 -- Reservations remain immutable. Completed visits do not consume future capacity.
 WITH obligations AS (
   SELECT t.id,t.final_status,s.clinic_id,v.id AS visit_id,v.status AS vs,v.ended_at
   FROM sirasa.ticket_capacity_reservations r JOIN sirasa.tickets t ON t.id=r.ticket_id
   JOIN sirasa.clinic_sessions s ON s.id=r.clinic_session_id
   LEFT JOIN sirasa.visits v ON v.ticket_id=t.id
   WHERE s.service_date=p_day AND s.shift_id=p_shift AND t.id IS DISTINCT FROM p_exclude
   UNION ALL
   SELECT t.id,t.final_status,s.clinic_id,v.id,v.status,v.ended_at
   FROM sirasa.visits v JOIN sirasa.tickets t ON t.id=v.ticket_id
   JOIN sirasa.clinic_sessions s ON s.id=v.clinic_session_id
   WHERE s.service_date=p_day AND s.shift_id=p_shift AND t.id IS DISTINCT FROM p_exclude
     AND NOT EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations r WHERE r.ticket_id=t.id)
 ) SELECT
   count(*) FILTER(WHERE visit_id IS NULL AND final_status='AKTIF'),
   count(*) FILTER(WHERE clinic_id=p_clinic AND ((visit_id IS NULL AND final_status='AKTIF') OR (ended_at IS NULL AND vs IN ('MENUNGGU_POLI','DIPANGGIL_POLI','MENUNGGU_PENGALIHAN')))),
   count(*) FILTER(WHERE clinic_id=p_clinic AND ((visit_id IS NULL AND final_status='AKTIF') OR (visit_id IS NOT NULL AND ended_at IS NULL)))
 INTO l_pending,p_pending,d_pending FROM obligations;
 loket_free:=greatest(0,la-l_pending);
 poli_free:=greatest(0,pa-p_pending);
 doctor_free:=greatest(0,da-greatest(0,d_pending-active_exam_credit));
 free_slots:=least(loket_free,poli_free,doctor_free);
 -- Distinguish operational eligibility from advisory workload, using existing reason field.
 IF l_active=0 THEN reason:='Loket belum aktif';
 ELSIF p_active=0 THEN reason:='Petugas Poli belum aktif';
 ELSIF d_active=0 THEN reason:='Dokter belum siap atau belum aktif';
 ELSIF free_slots>0 THEN reason:='Tersedia';
 ELSE reason:='Estimasi penuh; tiket masih dapat diterbitkan'; END IF;
 RETURN NEXT;
END; $f$;


CREATE OR REPLACE FUNCTION sirasa.guard_capacity_reservation_rev006() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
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
 IF q.reason IS DISTINCT FROM 'Tersedia' AND q.reason IS DISTINCT FROM 'Estimasi penuh; tiket masih dapat diterbitkan' THEN
   RAISE EXCEPTION 'Penerbitan tiket ditolak: %',q.reason; END IF;
 NEW.reserved_at:=clock_timestamp(); RETURN NEW;
END; $f$;

CREATE OR REPLACE FUNCTION sirasa.issue_counter_ticket(p_category varchar,p_attendance_id bigint,p_counter_id bigint,p_clinic_id bigint)
RETURNS sirasa.tickets LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
DECLARE d record; q record; session_id bigint; v_number integer; v_ticket sirasa.tickets%ROWTYPE;
BEGIN
 IF p_category IS NULL OR p_category NOT IN ('REGULER','PRIORITAS') OR p_clinic_id IS NULL THEN RAISE EXCEPTION 'Kategori dan Poli tujuan wajib valid'; END IF;
 PERFORM sirasa.capacity_lock_rev006();
 SELECT * INTO d FROM sirasa.capacity_loket_context_rev006(p_attendance_id,p_counter_id);
 SELECT * INTO q FROM sirasa.capacity_quote_rev006(d.work_date,d.shift_id,p_clinic_id);
 IF q.reason IS DISTINCT FROM 'Tersedia' AND q.reason IS DISTINCT FROM 'Estimasi penuh; tiket masih dapat diterbitkan' THEN
   RAISE EXCEPTION 'Penerbitan tiket ditolak: %',q.reason; END IF;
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
