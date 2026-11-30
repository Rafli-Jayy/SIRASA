-- Installer only: baseline guard, backup and transaction are handled by tools/install_hybrid_capacity_002.py.
CREATE OR REPLACE FUNCTION sirasa.capacity_quote_rev006(p_day date,p_shift bigint,p_clinic bigint,p_exclude bigint DEFAULT NULL,p_observed timestamptz DEFAULT NULL)
RETURNS TABLE(loket_free integer,poli_free integer,doctor_free integer,free_slots integer,reason text)
LANGUAGE plpgsql VOLATILE SET search_path=pg_catalog,sirasa AS $f$
DECLARE w record; c record; n timestamptz; total_min numeric; remain_min numeric;
 lp int; la int; pp int; pa int; dp int; da int; active_exam_credit int;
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
     WHERE t.service_date<=p_day AND t.final_status='AKTIF' AND t.id IS DISTINCT FROM p_exclude
       AND NOT EXISTS (SELECT 1 FROM sirasa.visits v WHERE v.ticket_id=t.id)
       AND (r.ticket_id IS NULL OR s.service_date IS DISTINCT FROM p_day OR s.shift_id IS DISTINCT FROM p_shift)) THEN
   reason:='Masih ada tiket tanpa reservasi atau dari shift sebelumnya'; RETURN NEXT; RETURN;
 END IF;
 -- HC002: current clinic policy for NEW quota; immutable reserved-session snapshots remain intact.
 exam_min:=c.estimated_exam_minutes; buffer_min:=c.buffer_minutes;
 total_min:=extract(epoch from (w.ends_at-w.starts_at))/60;
 remain_min:=greatest(0,extract(epoch from (w.ends_at-n))/60);
 WITH staff_raw AS (
  SELECT d.duty_type, d.user_id, a.id AS attendance_id,
    (a.id IS NOT NULL AND a.checked_out_at IS NULL AND a.checked_in_at<=n AND
      (CASE WHEN d.duty_type='DOKTER' THEN sirasa.clinical_availability_rev006(a.id,a.availability,d.duty_type,n)='SIAP'
        ELSE sirasa.clinical_availability_rev006(a.id,a.availability,d.duty_type,n)='AKTIF' END
       OR (a.availability='ISTIRAHAT' AND latest.event_kind='REST' AND latest.rest_until>n))) AS actual,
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
  SELECT duty_type,user_id,
    CASE WHEN bool_or(actual) THEN sirasa.capacity_units_rev006(
       greatest(0,remain_min-(max(rest_left) FILTER(WHERE actual))-(sum(exam_work) FILTER(WHERE actual))),
       CASE WHEN duty_type='DOKTER' THEN buffer_min ELSE 0 END,
       CASE duty_type WHEN 'LOKET' THEN 3 WHEN 'POLI' THEN 2 ELSE exam_min END) ELSE 0 END AS units,
    coalesce(sum(active_count) FILTER(WHERE actual),0) AS active_count
  FROM staff_raw GROUP BY duty_type,user_id
 ) SELECT count(*) FILTER(WHERE duty_type='LOKET'),coalesce(sum(units) FILTER(WHERE duty_type='LOKET'),0),
          count(*) FILTER(WHERE duty_type='POLI'),coalesce(sum(units) FILTER(WHERE duty_type='POLI'),0),
          count(*) FILTER(WHERE duty_type='DOKTER'),coalesce(sum(units) FILTER(WHERE duty_type='DOKTER'),0),
          coalesce(sum(active_count) FILTER(WHERE duty_type='DOKTER'),0)
   INTO lp,la,pp,pa,dp,da,active_exam_credit FROM staff;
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
 loket_free:=greatest(0,least(lp*sirasa.capacity_units_rev006(total_min,15,3)-l_used,la-l_pending));
 poli_free:=greatest(0,least(pp*sirasa.capacity_units_rev006(total_min,15,2)-p_used,pa-p_pending));
 doctor_free:=greatest(0,least(dp*sirasa.capacity_units_rev006(total_min,15+buffer_min,exam_min)-d_used,da-greatest(0,d_pending-active_exam_credit)));
 free_slots:=least(loket_free,poli_free,doctor_free);
 reason:=CASE WHEN free_slots>0 THEN 'Tersedia' WHEN loket_free=0 THEN 'Kapasitas Loket habis atau petugas belum aktif' WHEN poli_free=0 THEN 'Kapasitas Poli habis atau petugas belum aktif' ELSE 'Kapasitas Dokter habis atau dokter belum siap' END;
 RETURN NEXT;
END; $f$;
