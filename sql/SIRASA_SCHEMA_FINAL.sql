--
-- PostgreSQL database dump
--

\restrict D2ycDMN9G261Axih9zp8cwBjeaT6jKNaYgLYdFSfla0hkgUI2R59FClOa5pHv6i

-- Dumped from database version 18.6
-- Dumped by pg_dump version 18.6

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: sirasa; Type: SCHEMA; Schema: -; Owner: -
--

-- SIRASA checkpoint dependencies (PostgreSQL 18, reviewed inventory).
-- Install the matching extension binaries on the target server first.
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public VERSION '1.4';
CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public VERSION '1.8';
DO $sirasa_extension_check$
BEGIN
    IF (SELECT count(*) FROM pg_catalog.pg_extension e
        JOIN pg_catalog.pg_namespace n ON n.oid = e.extnamespace
        WHERE (e.extname, e.extversion, n.nspname) IN
        (('plpgsql', '1.0', 'pg_catalog'), ('pgcrypto', '1.4', 'public'),
         ('btree_gist', '1.8', 'public'))) <> 3 THEN
        RAISE EXCEPTION 'SIRASA: extension version or schema mismatch';
    END IF;
END;
$sirasa_extension_check$;

CREATE SCHEMA sirasa;


--
-- Name: SCHEMA sirasa; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON SCHEMA sirasa IS 'SIRASA: sistem antrean rawat jalan proyek kuliah, satu nomor tiket global per tanggal.';


--
-- Name: add_loket_queue_entry(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.add_loket_queue_entry() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
DECLARE v_queue BIGINT;
BEGIN
  SELECT id INTO v_queue FROM queue_controls WHERE queue_kind='LOKET';
  INSERT INTO queue_entries(ticket_id,queue_control_id,stage)
  VALUES (NEW.id,v_queue,'LOKET');
  RETURN NEW;
END;
$$;


--
-- Name: add_tts_job(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.add_tts_job() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
BEGIN
  INSERT INTO tts_events(call_event_id) VALUES (NEW.id);
  RETURN NEW;
END;
$$;


--
-- Name: allocate_queue_order(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.allocate_queue_order() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
DECLARE v_type TEXT; v_cat TEXT;
BEGIN
  SELECT queue_kind INTO v_type FROM queue_controls WHERE id=NEW.queue_control_id FOR UPDATE;
  IF v_type IS DISTINCT FROM NEW.stage THEN
     RAISE EXCEPTION 'Tahap antrean % tidak sesuai jenis queue %',NEW.stage,v_type;
  END IF;
  IF NEW.queue_order IS NULL THEN
    SELECT category INTO v_cat FROM tickets WHERE id=NEW.ticket_id;
    SELECT COALESCE(MAX(qe.queue_order),0)+1024 INTO NEW.queue_order
      FROM queue_entries qe JOIN tickets t ON t.id=qe.ticket_id
     WHERE qe.queue_control_id=NEW.queue_control_id AND t.category=v_cat;
  END IF;
  RETURN NEW;
END;
$$;


--
-- Name: available_clinic_slots(bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.available_clinic_slots(p_session_id bigint) RETURNS integer
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
DECLARE s record; q record;
BEGIN
 SELECT * INTO STRICT s FROM sirasa.clinic_sessions WHERE id=p_session_id;
 SELECT * INTO q FROM sirasa.capacity_quote_rev006(s.service_date,s.shift_id,s.clinic_id);
 RETURN q.free_slots;
END; $$;


--
-- Name: FUNCTION available_clinic_slots(p_session_id bigint); Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON FUNCTION sirasa.available_clinic_slots(p_session_id bigint) IS 'Estimasi slot tersisa. Hanya dokter check-in yang tidak istirahat, reservasi pasien dan waktu pemeriksaan aktif dihitung.';


--
-- Name: block_holiday_schedule_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.block_holiday_schedule_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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


--
-- Name: capacity_lock_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.capacity_lock_rev006() RETURNS void
    LANGUAGE sql
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT pg_advisory_xact_lock(692006,25001)
$$;


--
-- Name: capacity_loket_context_rev006(bigint, bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.capacity_loket_context_rev006(p_attendance bigint, p_counter bigint) RETURNS TABLE(work_date date, shift_id bigint)
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
DECLARE row_ record; n timestamptz;
BEGIN
 SELECT d.work_date,d.shift_id,w.starts_at,w.ends_at INTO row_
 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
 JOIN sirasa.users u ON u.id=d.user_id AND u.is_active AND u.role='LOKET'
 JOIN sirasa.counters c ON c.id=d.counter_id AND c.is_active
 JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w ON TRUE
 WHERE a.id=p_attendance AND d.counter_id=p_counter AND sirasa.operational_clear_rev006(d.id,clock_timestamp()) AND d.duty_type='LOKET' AND d.status='TERJADWAL'
 AND a.checked_in_at<=clock_timestamp() AND w.is_active AND w.daily_status IS DISTINCT FROM 'DITUTUP' AND a.checked_out_at IS NULL AND a.availability='AKTIF'
 FOR UPDATE OF a,d;
 IF NOT FOUND THEN RAISE EXCEPTION 'Petugas Loket belum check-in atau sedang di luar jadwal'; END IF;
 n:=clock_timestamp();
 IF row_.work_date IS DISTINCT FROM (n AT TIME ZONE 'Asia/Jakarta')::date OR n<row_.starts_at OR n>=row_.ends_at-interval '10 minutes' THEN
  RAISE EXCEPTION 'Penerbitan tiket ditutup: di luar shift atau cutoff H-10 menit';
 END IF;
 work_date:=row_.work_date;shift_id:=row_.shift_id;RETURN NEXT;
END; $$;


--
-- Name: capacity_quote_rev006(date, bigint, bigint, bigint, timestamp with time zone); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.capacity_quote_rev006(p_day date, p_shift bigint, p_clinic bigint, p_exclude bigint DEFAULT NULL::bigint, p_observed timestamp with time zone DEFAULT NULL::timestamp with time zone) RETURNS TABLE(loket_free integer, poli_free integer, doctor_free integer, free_slots integer, reason text)
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
END; $$;


--
-- Name: capacity_units_rev006(numeric, integer, integer); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.capacity_units_rev006(p_minutes numeric, p_buffer integer, p_unit integer) RETURNS integer
    LANGUAGE sql IMMUTABLE STRICT
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT CASE WHEN p_unit<=0 OR p_buffer<0 THEN 0 ELSE floor(greatest(0,p_minutes-p_buffer)/p_unit)::integer END
$$;


--
-- Name: capture_holiday_detail_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.capture_holiday_detail_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    SET "TimeZone" TO 'UTC'
    AS $$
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


--
-- Name: capture_readiness_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.capture_readiness_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF NEW.checked_out_at IS NULL AND EXISTS(SELECT 1 FROM sirasa.duty_assignments WHERE id=NEW.assignment_id AND duty_type IN ('LOKET','POLI','DOKTER')) THEN
  IF TG_OP='INSERT' THEN PERFORM sirasa.record_readiness_rev006(NEW.id,'STATE');
  ELSIF NEW.availability IS DISTINCT FROM OLD.availability THEN PERFORM sirasa.record_readiness_rev006(NEW.id,'STATE'); END IF;
 END IF;
 RETURN NEW;
END; $$;


--
-- Name: check_staff_role(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.check_staff_role() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
DECLARE
    v_role VARCHAR(16);
    v_required_role VARCHAR(16);
BEGIN
    SELECT role INTO v_role FROM users WHERE id = NEW.user_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Pengguna % tidak ditemukan', NEW.user_id;
    END IF;

    v_required_role := CASE NEW.duty_type
        WHEN 'DOKTER' THEN 'DOKTER'
        WHEN 'POLI' THEN 'POLI'
        ELSE 'LOKET'
    END;

    IF v_role IS DISTINCT FROM v_required_role THEN
        RAISE EXCEPTION 'Role pengguna tidak sesuai penugasan %', NEW.duty_type;
    END IF;
    RETURN NEW;
END;
$$;


--
-- Name: clear_operational_countdown_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.clear_operational_countdown_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF NEW.checked_out_at IS NOT NULL THEN DELETE FROM sirasa.operational_checkout_countdowns WHERE attendance_id=NEW.id; END IF;
 RETURN NEW;
END; $$;


--
-- Name: clinical_availability_rev006(bigint, character varying, character varying, timestamp with time zone); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.clinical_availability_rev006(p_att bigint, p_raw character varying, p_role character varying, p_at timestamp with time zone) RETURNS character varying
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
 SELECT CASE WHEN p_raw='ISTIRAHAT' AND coalesce((SELECT h.event_kind='REST' AND h.rest_until<=p_at
   FROM sirasa.staff_readiness_history h WHERE h.attendance_id=p_att AND h.event_kind IN ('STATE','REST') ORDER BY h.event_no DESC LIMIT 1),false)
 THEN CASE WHEN p_role='DOKTER' THEN 'SIAP' ELSE 'AKTIF' END ELSE p_raw END
$$;


--
-- Name: clinical_ready_since_rev006(bigint, character varying, timestamp with time zone, timestamp with time zone); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.clinical_ready_since_rev006(p_att bigint, p_raw character varying, p_checked_in timestamp with time zone, p_at timestamp with time zone) RETURNS timestamp with time zone
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
 SELECT CASE WHEN p_raw='ISTIRAHAT' THEN coalesce((SELECT rest_until FROM sirasa.staff_readiness_history WHERE attendance_id=p_att AND event_kind IN ('STATE','REST') ORDER BY event_no DESC LIMIT 1),p_at)
 ELSE coalesce((SELECT greatest(observed_at,p_checked_in) FROM sirasa.staff_readiness_history WHERE attendance_id=p_att AND availability='SIAP' AND event_kind IN ('STATE','AVAILABLE') ORDER BY event_no DESC LIMIT 1),p_checked_in) END
$$;


--
-- Name: create_clinic_queue(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.create_clinic_queue() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
BEGIN
  INSERT INTO queue_controls(queue_kind,clinic_id) VALUES ('POLI',NEW.id);
  RETURN NEW;
END;
$$;


--
-- Name: effective_shift_window_004b3(date, bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.effective_shift_window_004b3(p_day date, p_shift_id bigint) RETURNS TABLE(id bigint, name character varying, start_time time without time zone, end_time time without time zone, is_active boolean, daily_shift_id bigint, daily_status character varying, starts_at timestamp with time zone, ends_at timestamp with time zone)
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT x.id,x.name,x.st,x.en,x.is_active,x.did,x.status,
 (p_day+x.st) AT TIME ZONE 'Asia/Jakarta',
 (p_day+x.en) AT TIME ZONE 'Asia/Jakarta'
 FROM (SELECT s.id,s.name,coalesce(d.start_time,s.start_time) st,coalesce(d.end_time,s.end_time) en,
 s.is_active,d.id did,d.status FROM sirasa.shifts s LEFT JOIN sirasa.daily_shifts d ON d.shift_id=s.id AND d.work_date=p_day WHERE s.id=p_shift_id) x
$$;


--
-- Name: exam_record_close_guard_001(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.exam_record_close_guard_001() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF EXISTS (SELECT 1 FROM sirasa.examination_records r WHERE r.examination_id=OLD.id) THEN
   IF OLD.ended_at IS NOT NULL THEN
     IF NEW IS DISTINCT FROM OLD THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Pemeriksaan final tidak dapat diubah'; END IF;
   ELSIF NEW.id IS DISTINCT FROM OLD.id OR NEW.visit_id IS DISTINCT FROM OLD.visit_id OR NEW.room_id IS DISTINCT FROM OLD.room_id
     OR NEW.doctor_attendance_id IS DISTINCT FROM OLD.doctor_attendance_id OR NEW.started_at IS DISTINCT FROM OLD.started_at THEN
     RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Identitas pemeriksaan tidak dapat diubah';
   ELSIF NEW.ended_at IS NOT NULL AND (NEW.outcome IS DISTINCT FROM 'SELESAI' OR NOT EXISTS
     (SELECT 1 FROM sirasa.examination_records r WHERE r.examination_id=OLD.id AND r.finalized_at IS NOT NULL)) THEN
     RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Finalisasi catatan wajib sebelum menutup pemeriksaan';
   END IF;
 END IF;
 RETURN NEW;
END; $$;


--
-- Name: exam_record_create_001(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.exam_record_create_001() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 INSERT INTO sirasa.examination_records(examination_id) VALUES (NEW.id);
 RETURN NEW;
END; $$;


--
-- Name: exam_record_final_guard_001(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.exam_record_final_guard_001() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF NEW.finalized_at IS NOT NULL AND NOT EXISTS (
   SELECT 1 FROM sirasa.examinations e JOIN sirasa.visits v ON v.id=e.visit_id
   JOIN sirasa.tickets t ON t.id=v.ticket_id JOIN sirasa.queue_entries q ON q.ticket_id=t.id AND q.stage='POLI'
   WHERE e.id=NEW.examination_id AND e.ended_at IS NOT NULL AND e.outcome='SELESAI'
   AND v.status='SELESAI' AND v.ended_at IS NOT NULL AND t.final_status='SELESAI' AND t.closed_at IS NOT NULL
   AND q.status='SELESAI' AND q.closed_at IS NOT NULL AND q.claimed_room_id IS NULL
 ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Finalisasi harus menutup pemeriksaan, kunjungan, antrean dan tiket dalam transaksi yang sama'; END IF;
 RETURN NEW;
END; $$;


--
-- Name: exam_record_guard_001(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.exam_record_guard_001() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Catatan pemeriksaan tidak boleh dihapus'; END IF;
 IF TG_OP='UPDATE' THEN
   IF OLD.finalized_at IS NOT NULL OR NEW.examination_id<>OLD.examination_id OR NEW.revision<>OLD.revision+1 THEN
     RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Catatan final atau versi pemeriksaan tidak valid'; END IF;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM sirasa.examinations e WHERE e.id=NEW.examination_id AND e.ended_at IS NULL) THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Pemeriksaan tidak aktif'; END IF;
 RETURN NEW;
END; $$;


--
-- Name: finish_loket_and_enter_poli(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.finish_loket_and_enter_poli() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
DECLARE v_clinic BIGINT; v_queue BIGINT;
BEGIN
  SELECT clinic_id INTO v_clinic FROM clinic_sessions WHERE id=NEW.clinic_session_id;
  SELECT id INTO v_queue FROM queue_controls WHERE queue_kind='POLI' AND clinic_id=v_clinic;
  IF v_queue IS NULL THEN RAISE EXCEPTION 'Antrean Poli belum ada'; END IF;
  INSERT INTO queue_entries(ticket_id,queue_control_id,stage)
    VALUES (NEW.ticket_id,v_queue,'POLI');
  UPDATE queue_entries SET status='SELESAI',closed_at=now(),claimed_counter_id=NULL
    WHERE ticket_id=NEW.ticket_id AND stage='LOKET'
      AND status NOT IN ('SELESAI','DIBATALKAN','TIDAK_HADIR');
  UPDATE counter_services SET result='BERHASIL',finished_at=now()
    WHERE id=NEW.counter_service_id;
  RETURN NEW;
END;
$$;


--
-- Name: guard_active_work_on_checkout(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_active_work_on_checkout() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
BEGIN
  IF OLD.checked_out_at IS NULL AND NEW.checked_out_at IS NOT NULL THEN
    IF EXISTS (SELECT 1 FROM examinations e
               WHERE e.doctor_attendance_id=OLD.id AND e.ended_at IS NULL)
       OR EXISTS (SELECT 1 FROM counter_services cs
                  WHERE cs.staff_attendance_id=OLD.id AND cs.result='SEDANG_PROSES') THEN
       RAISE EXCEPTION 'Tidak bisa check-out: masih ada pekerjaan aktif';
    END IF;
  END IF;
  RETURN NEW;
END;
$$;


--
-- Name: guard_capacity_reservation_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_capacity_reservation_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
END; $$;


--
-- Name: guard_clinical_busy_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_clinical_busy_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
END; $$;


--
-- Name: guard_clinical_exam_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_clinical_exam_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
    AND w.is_active AND w.daily_status IS DISTINCT FROM 'DITUTUP' AND w.starts_at<=clock_timestamp() AND (clock_timestamp()<w.ends_at OR sirasa.operational_pending_rev006(a.id)>0) AND sirasa.operational_clear_rev006(d.id,clock_timestamp())
    AND NOT EXISTS(SELECT 1 FROM sirasa.staff_unavailability x WHERE x.staff_user_id=d.user_id AND x.revoked_at IS NULL AND x.starts_at<=(clock_timestamp() AT TIME ZONE 'Asia/Jakarta') AND x.ends_at>(clock_timestamp() AT TIME ZONE 'Asia/Jakarta'))) THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Pemeriksaan harus sesuai serah terima, kesiapan dan shift Dokter'; END IF;
 RETURN NEW;
END; $$;


--
-- Name: guard_daily_shift_01g2a(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_daily_shift_01g2a() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
            -- App service must still authenticate Admin, confirm preview and write audit.
            -- DB connection identity is not the SIRASA application user.
            IF OLD.status <> 'TERBUKA' OR NEW.status IS DISTINCT FROM OLD.status
               OR NEW.shift_index IS DISTINCT FROM OLD.shift_index THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: edit hanya jam shift terbuka.';
            END IF;
            IF NEW.start_time >= NEW.end_time OR (NEW.start_time=time '00:00' AND NEW.end_time=time '24:00') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: jam Same-Day tidak valid.';
            END IF;
            IF current_setting('transaction_isolation') <> 'read committed' THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: edit wajib READ COMMITTED.';
            END IF;
            -- Existing service takes stronger locks first; direct SQL fails closed if busy.
            LOCK TABLE sirasa.shifts, sirasa.users, sirasa.counters, sirasa.clinics,
              sirasa.rooms, sirasa.doctor_clinic_eligibility, sirasa.staff_unavailability,
              sirasa.duty_assignments, sirasa.attendances, sirasa.clinic_sessions,
              sirasa.tickets IN SHARE MODE NOWAIT;
            IF (clock_timestamp() AT TIME ZONE 'Asia/Jakarta') >
              NEW.work_date + LEAST(OLD.start_time,NEW.start_time) - interval '3 hours'
              AND NOT (sirasa.hsc_force_rev006('FORCE_SHIFT',NEW.work_date,NEW.id) AND
                (clock_timestamp() AT TIME ZONE 'Asia/Jakarta') < NEW.work_date+LEAST(OLD.start_time,NEW.start_time)) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: batas H-3 terlewati.';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM sirasa.shifts WHERE id=NEW.shift_id AND is_active)
              OR NOT EXISTS (SELECT 1 FROM sirasa.duty_assignments a WHERE a.work_date=NEW.work_date AND a.shift_id=NEW.shift_id AND a.status='TERJADWAL') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: master atau penugasan aktif tidak tersedia.';
            END IF;
            IF EXISTS (SELECT 1 FROM sirasa.attendances t JOIN sirasa.duty_assignments a ON a.id=t.assignment_id
                  WHERE a.work_date=NEW.work_date AND a.shift_id=NEW.shift_id)
              OR EXISTS (SELECT 1 FROM sirasa.clinic_sessions WHERE service_date=NEW.work_date AND shift_id=NEW.shift_id)
              OR EXISTS (SELECT 1 FROM sirasa.tickets WHERE service_date=NEW.work_date) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: ada riwayat check-in, sesi atau tiket.';
            END IF;
            IF EXISTS (SELECT 1 FROM sirasa.duty_assignments a
                  LEFT JOIN sirasa.users u ON u.id=a.user_id
                  LEFT JOIN sirasa.counters c ON c.id=a.counter_id
                  LEFT JOIN sirasa.clinics cl ON cl.id=a.clinic_id
                  LEFT JOIN sirasa.rooms r ON r.id=a.room_id
                  LEFT JOIN sirasa.clinics rc ON rc.id=r.clinic_id
                  WHERE a.work_date=NEW.work_date AND a.shift_id=NEW.shift_id AND a.status='TERJADWAL'
                    AND (u.is_active IS DISTINCT FROM TRUE OR u.role IS DISTINCT FROM a.duty_type
                         OR CASE a.duty_type WHEN 'LOKET' THEN c.is_active IS DISTINCT FROM TRUE
                           WHEN 'POLI' THEN cl.is_active IS DISTINCT FROM TRUE
                           WHEN 'DOKTER' THEN r.is_active IS DISTINCT FROM TRUE OR rc.is_active IS DISTINCT FROM TRUE
                             OR NOT EXISTS (SELECT 1 FROM sirasa.doctor_clinic_eligibility e
                                 WHERE e.doctor_user_id=a.user_id AND e.clinic_id=r.clinic_id AND e.is_active)
                           ELSE TRUE END)) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: akun, fasilitas atau kualifikasi tidak valid.';
            END IF;
            IF EXISTS (SELECT 1 FROM sirasa.duty_assignments a JOIN sirasa.staff_unavailability l ON l.staff_user_id=a.user_id
                  WHERE a.work_date=NEW.work_date AND a.shift_id=NEW.shift_id AND a.status='TERJADWAL'
                    AND l.revoked_at IS NULL AND l.starts_at < NEW.work_date+NEW.end_time
                    AND l.ends_at > NEW.work_date+NEW.start_time) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: konflik izin petugas.';
            END IF;
            IF EXISTS (SELECT 1 FROM sirasa.duty_assignments a JOIN sirasa.duty_assignments b
                    ON b.user_id=a.user_id AND b.id<>a.id AND b.work_date=a.work_date AND b.status='TERJADWAL'
                  WHERE a.work_date=NEW.work_date AND a.shift_id=NEW.shift_id AND a.status='TERJADWAL') THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: ada shift tambahan pada tanggal sama.';
            END IF;
            -- Open daily snapshots use the existing cross-date exclusion constraint.
            -- Missing/closed legacy snapshots with active duties must never be ignored.
            IF EXISTS (SELECT 1 FROM sirasa.duty_assignments a
                  LEFT JOIN sirasa.daily_shifts d ON d.work_date=a.work_date AND d.shift_id=a.shift_id
                  WHERE a.status='TERJADWAL' AND a.work_date BETWEEN NEW.work_date-2 AND NEW.work_date+2
                    AND (d.id IS NULL OR d.status='DITUTUP')) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='REV006: snapshot tetangga belum lengkap atau tertutup.';
            END IF;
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
$$;


--
-- Name: FUNCTION guard_daily_shift_01g2a(); Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON FUNCTION sirasa.guard_daily_shift_01g2a() IS 'SIRASA daily time edit 001';


--
-- Name: guard_holiday_completion_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_holiday_completion_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF (clock_timestamp()>NEW.declaration_deadline AND NOT (sirasa.hsc_force_rev006('FORCE_HOLIDAY',NEW.service_date,0,NEW.created_by) AND clock_timestamp()<NEW.declaration_deadline+interval '1 hour'))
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


--
-- Name: guard_holiday_detail_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_holiday_detail_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF TG_OP <> 'INSERT' OR pg_trigger_depth() <> 2 THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Detail libur hanya dibuat oleh trigger dan tidak dapat diubah';
 END IF;
 RETURN NEW;
END;
$$;


--
-- Name: guard_holiday_record_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_holiday_record_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
   IF (clock_timestamp()>cutoff AND NOT (sirasa.hsc_force_rev006('FORCE_HOLIDAY',NEW.service_date,0,NEW.created_by) AND clock_timestamp()<cutoff+interval '1 hour'))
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
   IF clock_timestamp()>cutoff AND NOT (sirasa.hsc_force_rev006('FORCE_CANCEL',NEW.service_date,NEW.id,NEW.cancelled_by) AND clock_timestamp()<cutoff+interval '3 hours') THEN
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


--
-- Name: guard_holiday_replan_completion_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_holiday_replan_completion_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 -- Empty-date cancellation retains its original guard. Replan detail has stored shifts.
 IF OLD.cancelled_at IS NULL AND NEW.cancelled_at IS NOT NULL AND EXISTS(
   SELECT 1 FROM sirasa.operational_holiday_replan_details r WHERE r.holiday_id=NEW.id AND jsonb_array_length(r.snapshot->'shifts')>0) THEN
   PERFORM sirasa.validate_holiday_replan_rev006(NEW.id,true);
 END IF;
 RETURN NULL;
END;
$$;


--
-- Name: guard_hsc_action_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_hsc_action_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
END; $$;


--
-- Name: guard_hsc_complete_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_hsc_complete_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM sirasa.hsc_action_log x WHERE x.transaction_id=NEW.transaction_id AND x.completed_at IS NOT NULL) THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='HSC tidak lengkap'; END IF;
 RETURN NULL;
END; $$;


--
-- Name: guard_operational_call_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_operational_call_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
END; $$;


--
-- Name: guard_operational_checkout_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_operational_checkout_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF OLD.checked_out_at IS NULL AND NEW.checked_out_at IS NOT NULL THEN
  IF NOT pg_try_advisory_xact_lock(692006,25001) THEN RAISE EXCEPTION USING ERRCODE='55P03',MESSAGE='Operasional sedang berubah, coba lagi'; END IF;
  IF sirasa.operational_pending_rev006(OLD.id)>0 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Masih ada kewajiban pelayanan shift'; END IF;
 END IF;
 RETURN NEW;
END; $$;


--
-- Name: guard_readiness_history_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_readiness_history_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF TG_OP<>'INSERT' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Riwayat kesiapan tidak dapat diubah'; END IF;
 RETURN NEW;
END; $$;


--
-- Name: guard_reserved_identity_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_reserved_identity_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
END; $$;


--
-- Name: guard_routine_policy_002(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_routine_policy_002() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Versi pengaturan rutin tidak boleh dihapus.';
    ELSIF TG_OP = 'INSERT' THEN
        PERFORM sirasa.require_schedule_admin_01g2a(NEW.created_by);
        IF NEW.effective_from <= (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
            OR NEW.sealed_at IS NOT NULL THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Versi baru harus berlaku pada tanggal mendatang dan belum disegel.';
        END IF;
        NEW.created_at := clock_timestamp();
    ELSE
        IF OLD.sealed_at IS NOT NULL OR NEW.sealed_at IS NULL
            OR NEW.id IS DISTINCT FROM OLD.id OR NEW.effective_from IS DISTINCT FROM OLD.effective_from
            OR NEW.created_by IS DISTINCT FROM OLD.created_by OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Versi rutin hanya dapat disegel sekali; buat versi baru untuk perubahan.';
        END IF;
        PERFORM sirasa.require_schedule_admin_01g2a(NEW.created_by);
        IF NEW.effective_from <= (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Tanggal berlaku sudah tidak mendatang.';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM sirasa.routine_service_policy_shifts WHERE policy_id=OLD.id) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Pilih minimal satu shift rutin.';
        END IF;
        -- Lock selected masters and reject changes made while preparing this version.
        PERFORM m.id FROM sirasa.shifts m WHERE EXISTS (
            SELECT 1 FROM sirasa.routine_service_policy_shifts r WHERE r.policy_id=OLD.id AND r.shift_id=m.id
        ) ORDER BY m.id FOR SHARE OF m;
        IF EXISTS (SELECT 1 FROM sirasa.routine_service_policy_shifts r JOIN sirasa.shifts m ON m.id=r.shift_id
            WHERE r.policy_id=OLD.id AND (m.is_active IS DISTINCT FROM TRUE
                OR r.start_time IS DISTINCT FROM m.start_time OR r.end_time IS DISTINCT FROM m.end_time)) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Master shift berubah atau nonaktif; buat ulang preview.';
        END IF;
        NEW.sealed_at := GREATEST(clock_timestamp(), OLD.created_at);
    END IF;
    RETURN NEW;
END $$;


--
-- Name: guard_routine_policy_shift_002(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_routine_policy_shift_002() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
DECLARE p sirasa.routine_service_policies%ROWTYPE;
        m sirasa.shifts%ROWTYPE;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Pilihan shift tidak dapat ditimpa/dihapus; batalkan transaksi atau buat versi baru.';
    END IF;
    SELECT * INTO p FROM sirasa.routine_service_policies WHERE id=NEW.policy_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23503', MESSAGE='Versi rutin tidak ditemukan.';
    END IF;
    IF p.sealed_at IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Versi rutin sudah disegel.';
    END IF;
    SELECT * INTO m FROM sirasa.shifts WHERE id=NEW.shift_id FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23503', MESSAGE='Master shift tidak ditemukan.';
    END IF;
    IF m.is_active IS DISTINCT FROM TRUE OR NEW.start_time IS DISTINCT FROM m.start_time
        OR NEW.end_time IS DISTINCT FROM m.end_time THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Snapshot harus cocok dengan master aktif.';
    END IF;
    RETURN NEW;
END $$;


--
-- Name: guard_scheduling_period_01g2a(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.guard_scheduling_period_01g2a() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status = 'PUBLISHED' THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: periode terbit tidak boleh dihapus.';
        END IF;
        RETURN OLD;
    ELSIF TG_OP = 'INSERT' THEN
        IF NEW.status IS DISTINCT FROM 'DRAFT' THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: periode baru harus DRAFT.';
        END IF;
        PERFORM sirasa.require_schedule_admin_01g2a(NEW.created_by);
        NEW.created_at := clock_timestamp();
    ELSE
        IF NEW.id IS DISTINCT FROM OLD.id OR NEW.week_start IS DISTINCT FROM OLD.week_start
           OR NEW.week_end IS DISTINCT FROM OLD.week_end OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: identitas periode dan metadata penciptaan tidak boleh berubah.';
        END IF;
        IF OLD.status = 'PUBLISHED' THEN
            IF NEW.status IS DISTINCT FROM OLD.status OR NEW.published_from IS DISTINCT FROM OLD.published_from
               OR NEW.published_by IS DISTINCT FROM OLD.published_by OR NEW.published_at IS DISTINCT FROM OLD.published_at THEN
                RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: metadata publikasi bersifat permanen.';
            END IF;
        ELSIF NEW.status = 'PUBLISHED' THEN
            PERFORM sirasa.require_schedule_admin_01g2a(NEW.published_by);
            NEW.published_at := GREATEST(clock_timestamp(), OLD.created_at);
            -- Draft shifts may stage their index within the future publication transaction.
            IF EXISTS (SELECT 1 FROM sirasa.daily_shifts d WHERE d.period_id = OLD.id
                        AND (d.shift_index IS NULL OR d.work_date < NEW.published_from)) THEN
                RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: seluruh shift periode terbit harus berada dalam cakupan dan memiliki indeks.';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;


--
-- Name: holiday_cancel_clear_rev006(date); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.holiday_cancel_clear_rev006(p_day date) RETURNS boolean
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
 SELECT NOT (EXISTS(SELECT 1 FROM sirasa.daily_shifts WHERE work_date=p_day)
   OR EXISTS(SELECT 1 FROM sirasa.duty_assignments WHERE work_date=p_day)
   OR EXISTS(SELECT 1 FROM sirasa.operational_day_overrides WHERE service_date=p_day)
   OR EXISTS(SELECT 1 FROM sirasa.clinic_sessions WHERE service_date=p_day)
   OR EXISTS(SELECT 1 FROM sirasa.tickets WHERE service_date=p_day)
   OR EXISTS(SELECT 1 FROM sirasa.scheduling_periods WHERE status='PUBLISHED' AND p_day BETWEEN week_start AND week_end));
$$;


--
-- Name: holiday_opening_rev006(date); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.holiday_opening_rev006(p_day date) RETURNS time without time zone
    LANGUAGE plpgsql STABLE
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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


--
-- Name: holiday_replan_candidates_rev006(bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.holiday_replan_candidates_rev006(p_id bigint) RETURNS TABLE(override_id bigint, user_id bigint, full_name text, load_seconds bigint, facility_name text)
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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


--
-- Name: hsc_force_rev006(text, date, bigint, bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.hsc_force_rev006(p_action text, p_day date, p_target bigint, p_actor bigint DEFAULT NULL::bigint) RETURNS boolean
    LANGUAGE sql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
 SELECT EXISTS(SELECT 1 FROM sirasa.hsc_action_log x JOIN sirasa.users u ON u.id=x.actor_user_id AND u.role='ADMIN' AND u.is_active
 WHERE x.transaction_id=pg_current_xact_id_if_assigned()::text AND x.completed_at IS NULL AND x.action=p_action AND x.service_date=p_day
 AND x.target_id=p_target AND (p_actor IS NULL OR x.actor_user_id=p_actor)
 AND p_day>=(clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date)
$$;


--
-- Name: hsc_reset_blocked_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.hsc_reset_blocked_rev006() RETURNS boolean
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
 SELECT EXISTS(SELECT 1 FROM sirasa.tickets WHERE final_status='AKTIF')
 OR EXISTS(SELECT 1 FROM sirasa.visits WHERE ended_at IS NULL)
 OR EXISTS(SELECT 1 FROM sirasa.queue_entries WHERE status IN ('MENUNGGU','DIPANGGIL','DILAYANI','DITANGGUHKAN'))
 OR EXISTS(SELECT 1 FROM sirasa.counter_services WHERE result='SEDANG_PROSES')
 OR EXISTS(SELECT 1 FROM sirasa.examinations WHERE ended_at IS NULL)
 OR EXISTS(SELECT 1 FROM sirasa.tts_events WHERE state='DIPROSES')
$$;


--
-- Name: hsc_reset_rev006(date, boolean, bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.hsc_reset_rev006(p_day date, p_full boolean, p_actor bigint) RETURNS void
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
END; $$;


--
-- Name: hsc_snapshot_rev006(date); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.hsc_snapshot_rev006(p_day date) RETURNS jsonb
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'sirasa'
    SET "TimeZone" TO 'UTC'
    AS $$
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
$$;


SET default_table_access_method = heap;

--
-- Name: tickets; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.tickets (
    id bigint NOT NULL,
    service_date date NOT NULL,
    daily_number integer NOT NULL,
    category character varying(12) NOT NULL,
    issued_at timestamp with time zone DEFAULT now() NOT NULL,
    issued_by_attendance_id bigint NOT NULL,
    station_id bigint,
    final_status character varying(18) DEFAULT 'AKTIF'::character varying NOT NULL,
    closed_at timestamp with time zone,
    issued_at_counter_id bigint,
    CONSTRAINT ck_tickets_issuer_location CHECK ((num_nonnulls(station_id, issued_at_counter_id) = 1)),
    CONSTRAINT tickets_category_check CHECK (((category)::text = ANY ((ARRAY['PRIORITAS'::character varying, 'REGULER'::character varying])::text[]))),
    CONSTRAINT tickets_check CHECK (((((final_status)::text = 'AKTIF'::text) AND (closed_at IS NULL)) OR (((final_status)::text <> 'AKTIF'::text) AND (closed_at IS NOT NULL)))),
    CONSTRAINT tickets_daily_number_check CHECK ((daily_number > 0)),
    CONSTRAINT tickets_final_status_check CHECK (((final_status)::text = ANY ((ARRAY['AKTIF'::character varying, 'SELESAI'::character varying, 'DIBATALKAN'::character varying, 'TIDAK_HADIR'::character varying, 'GAGAL_DAFTAR'::character varying])::text[])))
);


--
-- Name: COLUMN tickets.daily_number; Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON COLUMN sirasa.tickets.daily_number IS 'Nomor tampilan antrean: direset per hari, tanpa awalan L atau Poli.';


--
-- Name: COLUMN tickets.issued_at_counter_id; Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON COLUMN sirasa.tickets.issued_at_counter_id IS 'Loket yang menerbitkan nomor; station_id dipertahankan hanya untuk riwayat Kios lama.';


--
-- Name: issue_counter_ticket(character varying, bigint, bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.issue_counter_ticket(p_category character varying, p_attendance_id bigint, p_counter_id bigint) RETURNS sirasa.tickets
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
BEGIN RAISE EXCEPTION 'Penerbitan tiket wajib memilih Poli tujuan'; END; $$;


--
-- Name: issue_counter_ticket(character varying, bigint, bigint, bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.issue_counter_ticket(p_category character varying, p_attendance_id bigint, p_counter_id bigint, p_clinic_id bigint) RETURNS sirasa.tickets
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
END; $$;


--
-- Name: issue_ticket(character varying, bigint, bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.issue_ticket(p_category character varying, p_attendance_id bigint, p_station_id bigint) RETURNS sirasa.tickets
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
BEGIN
 RAISE EXCEPTION 'Penerbitan tiket baru hanya melalui Loket';
END;
$$;


--
-- Name: keep_activity_logs_immutable(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.keep_activity_logs_immutable() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
BEGIN
  RAISE EXCEPTION 'Log aktivitas bersifat append-only';
END;
$$;


--
-- Name: lock_holiday_day_rev006(date); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.lock_holiday_day_rev006(p_day date) RETURNS void
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF p_day IS NULL OR NOT isfinite(p_day) THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Tanggal libur tidak valid'; END IF;
 IF current_setting('transaction_isolation') <> 'read committed' THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Mutasi jadwal/libur memerlukan READ COMMITTED';
 END IF;
 PERFORM pg_advisory_xact_lock(904006, p_day-date '2000-01-01');
END;
$$;


--
-- Name: operational_clear_rev006(bigint, timestamp with time zone); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.operational_clear_rev006(p_duty bigint, p_at timestamp with time zone) RETURNS boolean
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
 SELECT NOT EXISTS(SELECT 1 FROM sirasa.duty_assignments d
  CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w
  JOIN sirasa.duty_assignments prior ON prior.id<>d.id AND (prior.user_id=d.user_id
     OR (d.counter_id IS NOT NULL AND prior.counter_id=d.counter_id)
     OR (d.room_id IS NOT NULL AND prior.room_id=d.room_id))
  JOIN sirasa.attendances a ON a.assignment_id=prior.id AND a.checked_out_at IS NULL AND a.checked_in_at<=p_at
  CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(prior.work_date,prior.shift_id) pw
  WHERE d.id=p_duty AND pw.starts_at<w.starts_at)
$$;


--
-- Name: operational_countdown_step_rev006(timestamp with time zone, timestamp with time zone, timestamp with time zone, boolean); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.operational_countdown_step_rev006(p_start timestamp with time zone, p_last timestamp with time zone, p_now timestamp with time zone, p_eligible boolean) RETURNS text
    LANGUAGE sql IMMUTABLE
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT CASE WHEN p_eligible IS DISTINCT FROM true THEN 'CANCEL'
 WHEN p_start IS NULL OR p_last IS NULL OR p_last<p_now-interval '10 seconds' OR p_last>p_now THEN 'START'
 WHEN p_now>=p_start+interval '60 seconds' THEN 'CHECKOUT' ELSE 'WAIT' END
$$;


--
-- Name: operational_pending_rev006(bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.operational_pending_rev006(p_att bigint) RETURNS integer
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
$$;


--
-- Name: operational_status_rev006(bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.operational_status_rev006(p_att bigint) RETURNS TABLE(ended boolean, pending integer, seconds_left integer, worker_fresh boolean)
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
 SELECT coalesce(w.ends_at<=statement_timestamp(),false),sirasa.operational_pending_rev006(a.id),
 CASE WHEN w.ends_at<=statement_timestamp() AND sirasa.operational_pending_rev006(a.id)=0 AND cd.last_seen_at>=statement_timestamp()-interval '10 seconds' THEN
 greatest(0,ceil(extract(epoch FROM cd.started_at+interval '60 seconds'-statement_timestamp()))::integer) END,
 coalesce(cd.last_seen_at>=statement_timestamp()-interval '10 seconds',false)
 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
 LEFT JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w ON true
 LEFT JOIN sirasa.operational_checkout_countdowns cd ON cd.attendance_id=a.id
 WHERE a.id=p_att AND a.checked_out_at IS NULL
$$;


--
-- Name: operational_tick_rev006(bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.operational_tick_rev006(p_att bigint) RETURNS text
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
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
END; $$;


--
-- Name: record_readiness_rev006(bigint, character varying, bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.record_readiness_rev006(p_att bigint, p_kind character varying, p_queue bigint DEFAULT NULL::bigint) RETURNS void
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
DECLARE a record; n timestamptz;
BEGIN
 SELECT x.availability,x.checked_out_at,d.duty_type INTO STRICT a FROM sirasa.attendances x
 JOIN sirasa.duty_assignments d ON d.id=x.assignment_id WHERE x.id=p_att FOR UPDATE OF x;
 IF a.duty_type NOT IN ('LOKET','POLI','DOKTER') OR a.checked_out_at IS NOT NULL THEN RAISE EXCEPTION 'Kehadiran tidak aktif'; END IF;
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
END; $$;


--
-- Name: require_capacity_reservation_rev006(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.require_capacity_reservation_rev006() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations r JOIN sirasa.clinic_sessions s ON s.id=r.clinic_session_id
  WHERE r.ticket_id=NEW.id AND s.service_date=NEW.service_date) THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Tiket baru wajib memiliki reservasi kapasitas';
 END IF; RETURN NULL;
END; $$;


--
-- Name: require_loket_ticket_024h(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.require_loket_ticket_024h() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog'
    AS $$
BEGIN
 IF NEW.station_id IS NOT NULL OR NEW.issued_at_counter_id IS NULL THEN
  RAISE EXCEPTION 'Tiket baru wajib diterbitkan Loket';
 END IF;
 RETURN NEW;
END;
$$;


--
-- Name: require_schedule_admin_01g2a(bigint); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.require_schedule_admin_01g2a(p_user_id bigint) RETURNS void
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
    PERFORM 1 FROM sirasa.users WHERE id = p_user_id AND role = 'ADMIN' AND is_active FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: metadata pelaku harus merujuk ADMIN aktif.';
    END IF;
END;
$$;


--
-- Name: require_sealed_routine_002(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.require_sealed_routine_002() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sirasa.routine_service_policies p WHERE p.id=NEW.id AND p.sealed_at IS NOT NULL) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Versi pengaturan rutin wajib disegel sebelum commit.';
    END IF;
    RETURN NULL;
END $$;


--
-- Name: schedule_week_gap_rev006(smallint, time without time zone, time without time zone); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.schedule_week_gap_rev006(p_weekday smallint, p_start time without time zone, p_end time without time zone) RETURNS tsmultirange
    LANGUAGE sql IMMUTABLE STRICT
    SET search_path TO 'pg_catalog'
    AS $$
 WITH bounds AS (SELECT date '2000-01-03' + (p_weekday::integer-1) + p_start AS lo,
 date '2000-01-03' + (p_weekday::integer-1) + p_end + interval '30 minutes' AS hi),
 edge AS (SELECT timestamp '2000-01-10' AS stop, interval '7 days' AS week)
 SELECT CASE WHEN hi>stop THEN tsmultirange(tsrange(lo,stop,'[)'),tsrange(timestamp '2000-01-03',hi-week,'[)'))
 ELSE tsmultirange(tsrange(lo,hi,'[)')) END FROM bounds CROSS JOIN edge
$$;


--
-- Name: validate_attendance(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.validate_attendance() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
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
$$;


--
-- Name: validate_doctor_clinic_eligibility(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.validate_doctor_clinic_eligibility() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    AS $$
DECLARE
    doctor_role text;
    doctor_active boolean;
    clinic_active boolean;
    creator_role text;
    creator_active boolean;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.doctor_user_id IS DISTINCT FROM OLD.doctor_user_id
           OR NEW.clinic_id IS DISTINCT FROM OLD.clinic_id
           OR NEW.created_by IS DISTINCT FROM OLD.created_by
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION USING ERRCODE = '23514',
                MESSAGE = '01E1: identitas relasi dan metadata pembuatan tidak boleh diubah.';
        END IF;
    END IF;

    -- New mappings must refer to a doctor. Existing mappings may be disabled
    -- even if their doctor/clinic is no longer active, to allow cleanup.
    IF TG_OP = 'INSERT' OR NEW.is_active THEN
        SELECT role, is_active INTO doctor_role, doctor_active
        FROM sirasa.users WHERE id = NEW.doctor_user_id FOR SHARE;
        IF doctor_role IS DISTINCT FROM 'DOKTER' THEN
            RAISE EXCEPTION USING ERRCODE = '23514',
                MESSAGE = '01E1: pemetaan hanya untuk akun DOKTER.';
        END IF;
        SELECT is_active INTO clinic_active
        FROM sirasa.clinics WHERE id = NEW.clinic_id FOR SHARE;
        IF NEW.is_active AND (doctor_active IS DISTINCT FROM TRUE
                              OR clinic_active IS DISTINCT FROM TRUE) THEN
            RAISE EXCEPTION USING ERRCODE = '23514',
                MESSAGE = '01E1: pemetaan aktif membutuhkan dokter dan Poli aktif.';
        END IF;
    END IF;

    IF TG_OP = 'INSERT' THEN
        SELECT role, is_active INTO creator_role, creator_active
        FROM sirasa.users WHERE id = NEW.created_by FOR SHARE;
        IF creator_role IS DISTINCT FROM 'ADMIN' OR creator_active IS DISTINCT FROM TRUE THEN
            RAISE EXCEPTION USING ERRCODE = '23514',
                MESSAGE = '01E1: created_by harus akun ADMIN aktif.';
        END IF;
        NEW.created_at := clock_timestamp();
    END IF;
    NEW.updated_at := GREATEST(clock_timestamp(), NEW.created_at);
    RETURN NEW;
END;
$$;


--
-- Name: validate_holiday_replan_rev006(bigint, boolean); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.validate_holiday_replan_rev006(p_id bigint, p_final boolean) RETURNS void
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'sirasa'
    SET "TimeZone" TO 'UTC'
    AS $$
DECLARE h sirasa.operational_holidays%ROWTYPE; r sirasa.operational_holiday_replan_details%ROWTYPE;
 d date; expected jsonb; actual jsonb;
BEGIN
 SELECT * INTO h FROM sirasa.operational_holidays WHERE id=p_id;
 SELECT * INTO r FROM sirasa.operational_holiday_replan_details WHERE holiday_id=p_id;
 IF h.id IS NULL OR r.holiday_id IS NULL OR NOT r.supported OR p_final IS NULL OR (h.cancelled_at IS NOT NULL) IS DISTINCT FROM p_final THEN
   RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Replan memerlukan snapshot kebutuhan harian lengkap';
 END IF;
 d:=h.service_date;
 IF (clock_timestamp()>h.declaration_deadline-interval '2 hours' AND NOT
   (sirasa.hsc_force_rev006('FORCE_CANCEL',d,h.id,CASE WHEN p_final THEN h.cancelled_by ELSE NULL END) AND clock_timestamp()<h.declaration_deadline+interval '1 hour')) OR d<(clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date THEN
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


--
-- Name: validate_new_visit(); Type: FUNCTION; Schema: sirasa; Owner: -
--

CREATE FUNCTION sirasa.validate_new_visit() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'sirasa', 'public'
    AS $$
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
END; $$;


--
-- Name: activity_logs; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.activity_logs (
    id bigint NOT NULL,
    actor_user_id bigint,
    action character varying(80) NOT NULL,
    entity_name character varying(80) NOT NULL,
    entity_id bigint,
    old_data jsonb,
    new_data jsonb,
    reason text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: activity_logs_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.activity_logs ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.activity_logs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: attendances; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.attendances (
    id bigint NOT NULL,
    assignment_id bigint NOT NULL,
    checked_in_at timestamp with time zone DEFAULT now() NOT NULL,
    checked_out_at timestamp with time zone,
    availability character varying(16) DEFAULT 'AKTIF'::character varying NOT NULL,
    corrected_by bigint,
    correction_reason text,
    CONSTRAINT attendances_availability_check CHECK (((availability)::text = ANY ((ARRAY['AKTIF'::character varying, 'ISTIRAHAT'::character varying, 'BELUM_SIAP'::character varying, 'SIAP'::character varying])::text[]))),
    CONSTRAINT attendances_check CHECK (((checked_out_at IS NULL) OR (checked_out_at >= checked_in_at)))
);


--
-- Name: attendances_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.attendances ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.attendances_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: call_events; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.call_events (
    id bigint NOT NULL,
    queue_entry_id bigint NOT NULL,
    cycle_number smallint NOT NULL,
    attempt_number smallint NOT NULL,
    call_type character varying(8) NOT NULL,
    caller_attendance_id bigint NOT NULL,
    counter_id bigint,
    room_id bigint,
    called_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT call_events_attempt_number_check CHECK (((attempt_number >= 1) AND (attempt_number <= 3))),
    CONSTRAINT call_events_call_type_check CHECK (((call_type)::text = ANY ((ARRAY['AWAL'::character varying, 'ULANG'::character varying])::text[]))),
    CONSTRAINT call_events_check CHECK ((((attempt_number = 1) AND ((call_type)::text = 'AWAL'::text)) OR ((attempt_number > 1) AND ((call_type)::text = 'ULANG'::text)))),
    CONSTRAINT call_events_check1 CHECK ((((counter_id IS NOT NULL) AND (room_id IS NULL)) OR ((counter_id IS NULL) AND (room_id IS NOT NULL)))),
    CONSTRAINT call_events_cycle_number_check CHECK (((cycle_number >= 1) AND (cycle_number <= 3)))
);


--
-- Name: call_events_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.call_events ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.call_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: clinic_sessions; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.clinic_sessions (
    id bigint NOT NULL,
    clinic_id bigint NOT NULL,
    service_date date NOT NULL,
    shift_id bigint NOT NULL,
    estimated_exam_minutes integer NOT NULL,
    buffer_minutes integer NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT clinic_sessions_buffer_minutes_check CHECK ((buffer_minutes >= 0)),
    CONSTRAINT clinic_sessions_estimated_exam_minutes_check CHECK ((estimated_exam_minutes > 0))
);


--
-- Name: clinic_sessions_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.clinic_sessions ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.clinic_sessions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: clinics; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.clinics (
    id bigint NOT NULL,
    code character varying(12) NOT NULL,
    name character varying(100) NOT NULL,
    estimated_exam_minutes integer DEFAULT 15 NOT NULL,
    buffer_minutes integer DEFAULT 15 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    CONSTRAINT clinics_buffer_minutes_check CHECK ((buffer_minutes >= 0)),
    CONSTRAINT clinics_estimated_exam_minutes_check CHECK ((estimated_exam_minutes > 0))
);


--
-- Name: clinics_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.clinics ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.clinics_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: counter_services; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.counter_services (
    id bigint NOT NULL,
    ticket_id bigint NOT NULL,
    queue_entry_id bigint NOT NULL,
    counter_id bigint NOT NULL,
    staff_attendance_id bigint NOT NULL,
    patient_id bigint,
    requested_clinic_id bigint,
    result character varying(26) DEFAULT 'SEDANG_PROSES'::character varying NOT NULL,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    finished_at timestamp with time zone,
    result_note text,
    CONSTRAINT counter_services_check CHECK (((((result)::text = 'SEDANG_PROSES'::text) AND (finished_at IS NULL)) OR (((result)::text <> 'SEDANG_PROSES'::text) AND (finished_at IS NOT NULL)))),
    CONSTRAINT counter_services_check1 CHECK ((((result)::text <> 'BERHASIL'::text) OR ((patient_id IS NOT NULL) AND (requested_clinic_id IS NOT NULL)))),
    CONSTRAINT counter_services_result_check CHECK (((result)::text = ANY ((ARRAY['SEDANG_PROSES'::character varying, 'BERHASIL'::character varying, 'KAPASITAS_TIDAK_CUKUP'::character varying, 'KUNJUNGAN_SUDAH_AKTIF'::character varying, 'DIBATALKAN'::character varying])::text[])))
);


--
-- Name: counter_services_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.counter_services ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.counter_services_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: counters; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.counters (
    id bigint NOT NULL,
    code character varying(20) NOT NULL,
    name character varying(100) NOT NULL,
    is_active boolean DEFAULT true NOT NULL
);


--
-- Name: counters_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.counters ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.counters_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: daily_shifts; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.daily_shifts (
    id bigint NOT NULL,
    period_id bigint NOT NULL,
    shift_id bigint NOT NULL,
    work_date date NOT NULL,
    shift_index integer,
    start_time time without time zone NOT NULL,
    end_time time without time zone NOT NULL,
    status character varying(16) DEFAULT 'TERBUKA'::character varying NOT NULL,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT ck_daily_shift_date CHECK (isfinite(work_date)),
    CONSTRAINT ck_daily_shift_hours CHECK (((start_time < end_time) AND (NOT ((start_time = '00:00:00'::time without time zone) AND (end_time = '24:00:00'::time without time zone))))),
    CONSTRAINT ck_daily_shift_index CHECK (((shift_index IS NULL) OR (shift_index > 0))),
    CONSTRAINT ck_daily_shift_status CHECK (((status)::text = ANY ((ARRAY['TERBUKA'::character varying, 'DITUTUP'::character varying])::text[])))
);


--
-- Name: TABLE daily_shifts; Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON TABLE sirasa.daily_shifts IS '01G2A snapshot; legacy date/shift_id relations unchanged. TERBUKA is plan status, not patient service readiness.';


--
-- Name: COLUMN daily_shifts.shift_index; Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON COLUMN sirasa.daily_shifts.shift_index IS 'NULL in unindexed draft; staged at publication; immutable once set. Initial ordering and append allocation implemented in 01G2B.';


--
-- Name: daily_shifts_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.daily_shifts ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.daily_shifts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: daily_ticket_sequences; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.daily_ticket_sequences (
    service_date date NOT NULL,
    last_number integer NOT NULL,
    CONSTRAINT daily_ticket_sequences_last_number_check CHECK ((last_number > 0))
);


--
-- Name: display_terminals; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.display_terminals (
    id bigint NOT NULL,
    code character varying(40) NOT NULL,
    name character varying(100) NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    is_tts_controller boolean DEFAULT false NOT NULL,
    last_heartbeat_at timestamp with time zone,
    voice_runtime jsonb
);


--
-- Name: display_terminals_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.display_terminals ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.display_terminals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: doctor_clinic_eligibility; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.doctor_clinic_eligibility (
    doctor_user_id bigint NOT NULL,
    clinic_id bigint NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT ck_doctor_eligibility_timestamps CHECK ((updated_at >= created_at))
);


--
-- Name: TABLE doctor_clinic_eligibility; Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON TABLE sirasa.doctor_clinic_eligibility IS 'Kualifikasi operasional dokter terhadap Poli; tidak otomatis menjadi penugasan. Service harus memeriksa akun dan Poli aktif serta otorisasi Admin saat digunakan.';


--
-- Name: duty_assignments; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.duty_assignments (
    id bigint NOT NULL,
    user_id bigint NOT NULL,
    work_date date NOT NULL,
    shift_id bigint NOT NULL,
    duty_type character varying(20) NOT NULL,
    station_id bigint,
    counter_id bigint,
    clinic_id bigint,
    room_id bigint,
    weekly_schedule_id bigint,
    replaces_assignment_id bigint,
    status character varying(16) DEFAULT 'TERJADWAL'::character varying NOT NULL,
    change_reason text,
    created_by bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_duty_location CHECK (((((duty_type)::text = 'PENERBIT_TIKET'::text) AND (station_id IS NOT NULL) AND (counter_id IS NULL) AND (clinic_id IS NULL) AND (room_id IS NULL)) OR (((duty_type)::text = 'LOKET'::text) AND (station_id IS NULL) AND (counter_id IS NOT NULL) AND (clinic_id IS NULL) AND (room_id IS NULL)) OR (((duty_type)::text = 'POLI'::text) AND (station_id IS NULL) AND (counter_id IS NULL) AND (clinic_id IS NOT NULL) AND (room_id IS NULL)) OR (((duty_type)::text = 'DOKTER'::text) AND (station_id IS NULL) AND (counter_id IS NULL) AND (clinic_id IS NULL) AND (room_id IS NOT NULL)))),
    CONSTRAINT duty_assignments_check CHECK (((replaces_assignment_id IS NULL) OR (replaces_assignment_id <> id))),
    CONSTRAINT duty_assignments_duty_type_check CHECK (((duty_type)::text = ANY ((ARRAY['PENERBIT_TIKET'::character varying, 'LOKET'::character varying, 'POLI'::character varying, 'DOKTER'::character varying])::text[]))),
    CONSTRAINT duty_assignments_status_check CHECK (((status)::text = ANY ((ARRAY['TERJADWAL'::character varying, 'DIGANTIKAN'::character varying, 'DIBATALKAN'::character varying])::text[])))
);


--
-- Name: duty_assignments_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.duty_assignments ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.duty_assignments_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: exam_transfers; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.exam_transfers (
    id bigint NOT NULL,
    visit_id bigint NOT NULL,
    from_examination_id bigint NOT NULL,
    to_room_id bigint NOT NULL,
    to_doctor_attendance_id bigint NOT NULL,
    initiated_by_user_id bigint NOT NULL,
    confirmed_by_poli_attendance_id bigint,
    accepted_by_doctor_attendance_id bigint,
    reason text NOT NULL,
    status character varying(18) DEFAULT 'DIAJUKAN'::character varying NOT NULL,
    initiated_at timestamp with time zone DEFAULT now() NOT NULL,
    poli_confirmed_at timestamp with time zone,
    accepted_at timestamp with time zone,
    CONSTRAINT exam_transfers_check CHECK ((((status)::text <> 'DIKONFIRMASI_POLI'::text) OR ((confirmed_by_poli_attendance_id IS NOT NULL) AND (poli_confirmed_at IS NOT NULL)))),
    CONSTRAINT exam_transfers_check1 CHECK ((((status)::text <> 'DITERIMA'::text) OR ((confirmed_by_poli_attendance_id IS NOT NULL) AND (poli_confirmed_at IS NOT NULL) AND (accepted_by_doctor_attendance_id IS NOT NULL) AND (accepted_at IS NOT NULL) AND (accepted_at >= poli_confirmed_at)))),
    CONSTRAINT exam_transfers_reason_check CHECK ((length(btrim(reason)) > 0)),
    CONSTRAINT exam_transfers_status_check CHECK (((status)::text = ANY ((ARRAY['DIAJUKAN'::character varying, 'DIKONFIRMASI_POLI'::character varying, 'DITERIMA'::character varying, 'DIBATALKAN'::character varying])::text[])))
);


--
-- Name: exam_transfers_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.exam_transfers ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.exam_transfers_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: examination_records; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.examination_records (
    examination_id bigint NOT NULL,
    revision integer DEFAULT 0 NOT NULL,
    saved_mask integer DEFAULT 0 NOT NULL,
    resume_step integer DEFAULT 1 NOT NULL,
    updated_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    finalized_at timestamp with time zone,
    chief_complaint text,
    complaint_duration text,
    additional_complaint text,
    medical_history text,
    allergy_status text,
    allergy_note text,
    medication_history text,
    weight_kg numeric(9,2),
    height_cm numeric(9,2),
    systolic integer,
    diastolic integer,
    temperature_c numeric(9,2),
    pulse integer,
    respiratory_rate integer,
    spo2 numeric(9,2),
    general_condition text,
    physical_findings text,
    additional_findings text,
    conclusion text,
    diagnosis_note text,
    additional_note text,
    action_note text,
    follow_up_kind text,
    follow_up_note text,
    CONSTRAINT examination_records_action_note_check CHECK ((length(action_note) <= 2000)),
    CONSTRAINT examination_records_additional_complaint_check CHECK ((length(additional_complaint) <= 2000)),
    CONSTRAINT examination_records_additional_findings_check CHECK ((length(additional_findings) <= 2000)),
    CONSTRAINT examination_records_additional_note_check CHECK ((length(additional_note) <= 2000)),
    CONSTRAINT examination_records_allergy_note_check CHECK ((length(allergy_note) <= 2000)),
    CONSTRAINT examination_records_allergy_status_check CHECK ((length(allergy_status) <= 2000)),
    CONSTRAINT examination_records_allergy_status_check1 CHECK ((allergy_status = ANY (ARRAY['UNKNOWN'::text, 'NONE_KNOWN'::text, 'KNOWN'::text]))),
    CONSTRAINT examination_records_check CHECK (((finalized_at IS NULL) OR ((saved_mask = 31) AND (resume_step = 6) AND (NULLIF(btrim(chief_complaint), ''::text) IS NOT NULL) AND (NULLIF(btrim(conclusion), ''::text) IS NOT NULL) AND (follow_up_kind IS NOT NULL) AND ((allergy_status IS DISTINCT FROM 'KNOWN'::text) OR (NULLIF(btrim(allergy_note), ''::text) IS NOT NULL)) AND ((systolic IS NULL) = (diastolic IS NULL))))),
    CONSTRAINT examination_records_chief_complaint_check CHECK ((length(chief_complaint) <= 2000)),
    CONSTRAINT examination_records_complaint_duration_check CHECK ((length(complaint_duration) <= 2000)),
    CONSTRAINT examination_records_conclusion_check CHECK ((length(conclusion) <= 2000)),
    CONSTRAINT examination_records_diagnosis_note_check CHECK ((length(diagnosis_note) <= 2000)),
    CONSTRAINT examination_records_diastolic_check CHECK (((diastolic > 0) AND (diastolic <= 9999999))),
    CONSTRAINT examination_records_follow_up_kind_check CHECK ((length(follow_up_kind) <= 2000)),
    CONSTRAINT examination_records_follow_up_kind_check1 CHECK ((follow_up_kind = ANY (ARRAY['COMPLETE'::text, 'CONTROL'::text, 'REFERRAL'::text]))),
    CONSTRAINT examination_records_follow_up_note_check CHECK ((length(follow_up_note) <= 2000)),
    CONSTRAINT examination_records_general_condition_check CHECK ((length(general_condition) <= 2000)),
    CONSTRAINT examination_records_height_cm_check CHECK (((height_cm > (0)::numeric) AND (height_cm <= (9999999)::numeric))),
    CONSTRAINT examination_records_medical_history_check CHECK ((length(medical_history) <= 2000)),
    CONSTRAINT examination_records_medication_history_check CHECK ((length(medication_history) <= 2000)),
    CONSTRAINT examination_records_physical_findings_check CHECK ((length(physical_findings) <= 2000)),
    CONSTRAINT examination_records_pulse_check CHECK (((pulse > 0) AND (pulse <= 9999999))),
    CONSTRAINT examination_records_respiratory_rate_check CHECK (((respiratory_rate > 0) AND (respiratory_rate <= 9999999))),
    CONSTRAINT examination_records_resume_step_check CHECK (((resume_step >= 1) AND (resume_step <= 6))),
    CONSTRAINT examination_records_revision_check CHECK ((revision >= 0)),
    CONSTRAINT examination_records_saved_mask_check CHECK (((saved_mask >= 0) AND (saved_mask <= 31))),
    CONSTRAINT examination_records_spo2_check CHECK (((spo2 > (0)::numeric) AND (spo2 <= (100)::numeric))),
    CONSTRAINT examination_records_systolic_check CHECK (((systolic > 0) AND (systolic <= 9999999))),
    CONSTRAINT examination_records_temperature_c_check CHECK (((temperature_c > (0)::numeric) AND (temperature_c <= (9999999)::numeric))),
    CONSTRAINT examination_records_weight_kg_check CHECK (((weight_kg > (0)::numeric) AND (weight_kg <= (9999999)::numeric)))
);


--
-- Name: examinations; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.examinations (
    id bigint NOT NULL,
    visit_id bigint NOT NULL,
    room_id bigint NOT NULL,
    doctor_attendance_id bigint NOT NULL,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    ended_at timestamp with time zone,
    outcome character varying(16),
    CONSTRAINT examinations_check CHECK ((((ended_at IS NULL) AND (outcome IS NULL)) OR ((ended_at IS NOT NULL) AND (outcome IS NOT NULL) AND (ended_at >= started_at)))),
    CONSTRAINT examinations_outcome_check CHECK (((outcome)::text = ANY ((ARRAY['SELESAI'::character varying, 'DIALIHKAN'::character varying, 'TERHENTI'::character varying])::text[])))
);


--
-- Name: examinations_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.examinations ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.examinations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: hsc_action_log; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.hsc_action_log (
    transaction_id text DEFAULT (pg_current_xact_id())::text NOT NULL,
    actor_user_id bigint NOT NULL,
    action character varying(24) NOT NULL,
    service_date date NOT NULL,
    target_id bigint NOT NULL,
    reason text NOT NULL,
    before_data jsonb NOT NULL,
    after_data jsonb,
    started_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    completed_at timestamp with time zone,
    CONSTRAINT hsc_action_log_action_check CHECK (((action)::text = ANY ((ARRAY['FORCE_SHIFT'::character varying, 'FORCE_HOLIDAY'::character varying, 'FORCE_CANCEL'::character varying, 'SOFT_RESET'::character varying, 'FULL_RESET'::character varying])::text[]))),
    CONSTRAINT hsc_action_log_after_data_check CHECK ((jsonb_typeof(after_data) = 'object'::text)),
    CONSTRAINT hsc_action_log_before_data_check CHECK ((jsonb_typeof(before_data) = 'object'::text)),
    CONSTRAINT hsc_action_log_check CHECK (((after_data IS NULL) = (completed_at IS NULL))),
    CONSTRAINT hsc_action_log_check1 CHECK (((completed_at IS NULL) OR (completed_at >= started_at))),
    CONSTRAINT hsc_action_log_check2 CHECK (((((action)::text = ANY ((ARRAY['FORCE_SHIFT'::character varying, 'FORCE_CANCEL'::character varying])::text[])) AND (target_id > 0)) OR (((action)::text = ANY ((ARRAY['FORCE_HOLIDAY'::character varying, 'SOFT_RESET'::character varying, 'FULL_RESET'::character varying])::text[])) AND (target_id = 0)))),
    CONSTRAINT hsc_action_log_reason_check CHECK (((char_length(btrim(reason)) >= 3) AND (char_length(btrim(reason)) <= 150))),
    CONSTRAINT hsc_action_log_target_id_check CHECK ((target_id >= 0))
);


--
-- Name: operational_checkout_countdowns; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.operational_checkout_countdowns (
    attendance_id bigint NOT NULL,
    started_at timestamp with time zone NOT NULL,
    last_seen_at timestamp with time zone NOT NULL,
    CONSTRAINT operational_checkout_countdowns_check CHECK ((last_seen_at >= started_at))
);


--
-- Name: operational_day_overrides; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.operational_day_overrides (
    id bigint NOT NULL,
    service_date date NOT NULL,
    duty_type character varying(16) NOT NULL,
    shift_id bigint NOT NULL,
    counter_id bigint,
    clinic_id bigint,
    room_id bigint,
    needed smallint NOT NULL,
    change_note character varying(200) NOT NULL,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT ck_operational_override_location CHECK (((((duty_type)::text = 'LOKET'::text) AND (counter_id IS NOT NULL) AND (clinic_id IS NULL) AND (room_id IS NULL) AND (needed = ANY (ARRAY[0, 1]))) OR (((duty_type)::text = 'POLI'::text) AND (counter_id IS NULL) AND (clinic_id IS NOT NULL) AND (room_id IS NULL)) OR (((duty_type)::text = 'DOKTER'::text) AND (counter_id IS NULL) AND (clinic_id IS NULL) AND (room_id IS NOT NULL) AND (needed = ANY (ARRAY[0, 1]))))),
    CONSTRAINT operational_day_overrides_change_note_check CHECK (((char_length(btrim((change_note)::text)) >= 3) AND (char_length(btrim((change_note)::text)) <= 200))),
    CONSTRAINT operational_day_overrides_duty_type_check CHECK (((duty_type)::text = ANY ((ARRAY['LOKET'::character varying, 'POLI'::character varying, 'DOKTER'::character varying])::text[]))),
    CONSTRAINT operational_day_overrides_needed_check CHECK (((needed >= 0) AND (needed <= 3)))
);


--
-- Name: operational_day_overrides_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.operational_day_overrides ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.operational_day_overrides_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: operational_holiday_replan_details; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.operational_holiday_replan_details (
    holiday_id bigint NOT NULL,
    snapshot jsonb NOT NULL,
    supported boolean NOT NULL,
    CONSTRAINT operational_holiday_replan_details_snapshot_check CHECK ((jsonb_typeof(snapshot) = 'object'::text))
);


--
-- Name: operational_holidays; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.operational_holidays (
    id bigint NOT NULL,
    service_date date NOT NULL,
    reason character varying(150) NOT NULL,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    cancelled_by bigint,
    cancelled_at timestamp with time zone,
    cancellation_reason character varying(150),
    declaration_deadline timestamp with time zone NOT NULL,
    CONSTRAINT operational_holidays_check CHECK ((((cancelled_at IS NULL) AND (cancelled_by IS NULL) AND (cancellation_reason IS NULL)) OR ((cancelled_at IS NOT NULL) AND (cancelled_by IS NOT NULL) AND (cancellation_reason IS NOT NULL) AND ((char_length(btrim((cancellation_reason)::text)) >= 3) AND (char_length(btrim((cancellation_reason)::text)) <= 150)) AND (cancelled_at >= created_at)))),
    CONSTRAINT operational_holidays_reason_check CHECK (((char_length(btrim((reason)::text)) >= 3) AND (char_length(btrim((reason)::text)) <= 150))),
    CONSTRAINT operational_holidays_service_date_check CHECK (isfinite(service_date))
);


--
-- Name: operational_holidays_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.operational_holidays ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.operational_holidays_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: operational_weekly_demands; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.operational_weekly_demands (
    id bigint NOT NULL,
    weekday smallint NOT NULL,
    duty_type character varying(16) NOT NULL,
    shift_id bigint NOT NULL,
    counter_id bigint,
    clinic_id bigint,
    room_id bigint,
    needed smallint NOT NULL,
    valid_from date NOT NULL,
    valid_until date,
    is_active boolean DEFAULT true NOT NULL,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT ck_operational_weekly_location CHECK (((((duty_type)::text = 'LOKET'::text) AND (counter_id IS NOT NULL) AND (clinic_id IS NULL) AND (room_id IS NULL) AND (needed = 1)) OR (((duty_type)::text = 'POLI'::text) AND (counter_id IS NULL) AND (clinic_id IS NOT NULL) AND (room_id IS NULL)) OR (((duty_type)::text = 'DOKTER'::text) AND (counter_id IS NULL) AND (clinic_id IS NULL) AND (room_id IS NOT NULL) AND (needed = 1)))),
    CONSTRAINT ck_operational_weekly_valid_dates CHECK (((valid_until IS NULL) OR (valid_until >= valid_from))),
    CONSTRAINT operational_weekly_demands_duty_type_check CHECK (((duty_type)::text = ANY ((ARRAY['LOKET'::character varying, 'POLI'::character varying, 'DOKTER'::character varying])::text[]))),
    CONSTRAINT operational_weekly_demands_needed_check CHECK (((needed >= 1) AND (needed <= 3))),
    CONSTRAINT operational_weekly_demands_weekday_check CHECK (((weekday >= 1) AND (weekday <= 7)))
);


--
-- Name: operational_weekly_demands_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.operational_weekly_demands ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.operational_weekly_demands_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: patients; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.patients (
    id bigint NOT NULL,
    simulated_nik character varying(6) NOT NULL,
    full_name character varying(120) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT patients_full_name_check CHECK ((length(btrim((full_name)::text)) > 0)),
    CONSTRAINT patients_simulated_nik_check CHECK (((simulated_nik)::text ~ '^[0-9]{6}$'::text))
);


--
-- Name: COLUMN patients.simulated_nik; Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON COLUMN sirasa.patients.simulated_nik IS 'Nomor identifikasi fiktif 6 digit untuk pengujian; bukan NIK penduduk resmi.';


--
-- Name: patients_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.patients ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.patients_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: queue_controls; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.queue_controls (
    id bigint NOT NULL,
    queue_kind character varying(8) NOT NULL,
    clinic_id bigint,
    priority_streak smallint DEFAULT 0 NOT NULL,
    CONSTRAINT ck_queue_kind_location CHECK (((((queue_kind)::text = 'LOKET'::text) AND (clinic_id IS NULL)) OR (((queue_kind)::text = 'POLI'::text) AND (clinic_id IS NOT NULL)))),
    CONSTRAINT queue_controls_priority_streak_check CHECK (((priority_streak >= 0) AND (priority_streak <= 2))),
    CONSTRAINT queue_controls_queue_kind_check CHECK (((queue_kind)::text = ANY ((ARRAY['LOKET'::character varying, 'POLI'::character varying])::text[])))
);


--
-- Name: queue_controls_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.queue_controls ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.queue_controls_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: queue_entries; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.queue_entries (
    id bigint NOT NULL,
    ticket_id bigint NOT NULL,
    queue_control_id bigint NOT NULL,
    stage character varying(8) NOT NULL,
    queue_order numeric(30,10) NOT NULL,
    status character varying(20) DEFAULT 'MENUNGGU'::character varying NOT NULL,
    call_cycles smallint DEFAULT 0 NOT NULL,
    claimed_counter_id bigint,
    claimed_room_id bigint,
    entered_at timestamp with time zone DEFAULT now() NOT NULL,
    closed_at timestamp with time zone,
    CONSTRAINT ck_claimed_location CHECK (((((stage)::text = 'LOKET'::text) AND (claimed_room_id IS NULL)) OR (((stage)::text = 'POLI'::text) AND (claimed_counter_id IS NULL)))),
    CONSTRAINT queue_entries_call_cycles_check CHECK (((call_cycles >= 0) AND (call_cycles <= 3))),
    CONSTRAINT queue_entries_check CHECK (((((status)::text = ANY ((ARRAY['SELESAI'::character varying, 'DIBATALKAN'::character varying, 'TIDAK_HADIR'::character varying])::text[])) AND (closed_at IS NOT NULL)) OR (((status)::text <> ALL ((ARRAY['SELESAI'::character varying, 'DIBATALKAN'::character varying, 'TIDAK_HADIR'::character varying])::text[])) AND (closed_at IS NULL)))),
    CONSTRAINT queue_entries_stage_check CHECK (((stage)::text = ANY ((ARRAY['LOKET'::character varying, 'POLI'::character varying])::text[]))),
    CONSTRAINT queue_entries_status_check CHECK (((status)::text = ANY ((ARRAY['MENUNGGU'::character varying, 'DIPANGGIL'::character varying, 'DILAYANI'::character varying, 'DITANGGUHKAN'::character varying, 'SELESAI'::character varying, 'DIBATALKAN'::character varying, 'TIDAK_HADIR'::character varying])::text[])))
);


--
-- Name: COLUMN queue_entries.queue_order; Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON COLUMN sirasa.queue_entries.queue_order IS 'Urutan logis di dalam kategori antrean; petugas memundurkan setelah 5 pasien sejenis dengan transaksi yang terkunci.';


--
-- Name: queue_entries_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.queue_entries ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.queue_entries_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: rooms; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.rooms (
    id bigint NOT NULL,
    clinic_id bigint NOT NULL,
    code character varying(20) NOT NULL,
    name character varying(100) NOT NULL,
    is_active boolean DEFAULT true NOT NULL
);


--
-- Name: rooms_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.rooms ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.rooms_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: routine_service_policies; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.routine_service_policies (
    id bigint NOT NULL,
    effective_from date NOT NULL,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    sealed_at timestamp with time zone,
    CONSTRAINT routine_service_policies_check CHECK (((sealed_at IS NULL) OR (sealed_at >= created_at))),
    CONSTRAINT routine_service_policies_effective_from_check CHECK (isfinite(effective_from))
);


--
-- Name: TABLE routine_service_policies; Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON TABLE sirasa.routine_service_policies IS 'ROUTINE-002A: immutable versions. Effective version is latest sealed effective_from <= target date. Not a schedule publication.';


--
-- Name: routine_service_policies_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.routine_service_policies ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.routine_service_policies_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: routine_service_policy_shifts; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.routine_service_policy_shifts (
    policy_id bigint NOT NULL,
    weekday smallint NOT NULL,
    shift_id bigint NOT NULL,
    start_time time without time zone NOT NULL,
    end_time time without time zone NOT NULL,
    CONSTRAINT routine_service_policy_shifts_check CHECK (((start_time < end_time) AND (NOT ((start_time = '00:00:00'::time without time zone) AND (end_time = '24:00:00'::time without time zone))))),
    CONSTRAINT routine_service_policy_shifts_weekday_check CHECK (((weekday >= 1) AND (weekday <= 7)))
);


--
-- Name: TABLE routine_service_policy_shifts; Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON TABLE sirasa.routine_service_policy_shifts IS 'ISO weekdays 1..7; absence means no routine shift, not a global holiday. Snapshot must match active master at creation; generator must revalidate later.';


--
-- Name: scheduling_periods; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.scheduling_periods (
    id bigint NOT NULL,
    week_start date NOT NULL,
    week_end date NOT NULL,
    published_from date,
    status character varying(16) DEFAULT 'DRAFT'::character varying NOT NULL,
    created_by bigint NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    published_by bigint,
    published_at timestamp with time zone,
    CONSTRAINT ck_sched_period_publication CHECK (((((status)::text = 'DRAFT'::text) AND (published_from IS NULL) AND (published_by IS NULL) AND (published_at IS NULL)) OR (((status)::text = 'PUBLISHED'::text) AND (published_from IS NOT NULL) AND ((published_from >= week_start) AND (published_from <= week_end)) AND (published_by IS NOT NULL) AND (published_at IS NOT NULL) AND (published_at >= created_at)))),
    CONSTRAINT ck_sched_period_status CHECK (((status)::text = ANY ((ARRAY['DRAFT'::character varying, 'PUBLISHED'::character varying])::text[]))),
    CONSTRAINT ck_sched_period_week CHECK ((isfinite(week_start) AND isfinite(week_end) AND (EXTRACT(isodow FROM week_start) = (1)::numeric) AND (week_end = (week_start + 6))))
);


--
-- Name: TABLE scheduling_periods; Type: COMMENT; Schema: sirasa; Owner: -
--

COMMENT ON TABLE sirasa.scheduling_periods IS '01G2A foundation only. Publishing assignments and checking completeness require later service integration.';


--
-- Name: scheduling_periods_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.scheduling_periods ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.scheduling_periods_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: shifts; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.shifts (
    id bigint NOT NULL,
    name character varying(40) NOT NULL,
    start_time time without time zone NOT NULL,
    end_time time without time zone NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    CONSTRAINT shifts_check CHECK (((start_time < end_time) AND (NOT ((start_time = '00:00:00'::time without time zone) AND (end_time = '24:00:00'::time without time zone)))))
);


--
-- Name: shifts_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.shifts ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.shifts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: staff_readiness_history; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.staff_readiness_history (
    attendance_id bigint NOT NULL,
    event_no integer NOT NULL,
    event_kind character varying(16) NOT NULL,
    availability character varying(16) NOT NULL,
    observed_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    rest_until timestamp with time zone,
    queue_entry_id bigint,
    CONSTRAINT staff_readiness_history_availability_check CHECK (((availability)::text = ANY ((ARRAY['AKTIF'::character varying, 'BELUM_SIAP'::character varying, 'SIAP'::character varying, 'ISTIRAHAT'::character varying])::text[]))),
    CONSTRAINT staff_readiness_history_check CHECK ((((event_kind)::text = 'REST'::text) = (rest_until IS NOT NULL))),
    CONSTRAINT staff_readiness_history_check1 CHECK (((rest_until IS NULL) OR (((availability)::text = 'ISTIRAHAT'::text) AND (rest_until = (observed_at + '00:15:00'::interval))))),
    CONSTRAINT staff_readiness_history_check2 CHECK ((((event_kind)::text = 'ACCEPT'::text) = (queue_entry_id IS NOT NULL))),
    CONSTRAINT staff_readiness_history_event_kind_check CHECK (((event_kind)::text = ANY ((ARRAY['STATE'::character varying, 'REST'::character varying, 'AVAILABLE'::character varying, 'ACCEPT'::character varying])::text[]))),
    CONSTRAINT staff_readiness_history_event_no_check CHECK ((event_no > 0))
);


--
-- Name: staff_unavailability; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.staff_unavailability (
    id bigint NOT NULL,
    staff_user_id bigint NOT NULL,
    starts_at timestamp without time zone NOT NULL,
    ends_at timestamp without time zone NOT NULL,
    recorded_by bigint NOT NULL,
    recorded_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    revoked_at timestamp with time zone,
    revoked_by bigint,
    CONSTRAINT ck_staff_unavailability_period CHECK (((starts_at < ends_at) AND (ends_at <= (starts_at + '31 days'::interval)))),
    CONSTRAINT ck_staff_unavailability_revocation CHECK ((((revoked_at IS NULL) AND (revoked_by IS NULL)) OR ((revoked_at IS NOT NULL) AND (revoked_by IS NOT NULL))))
);


--
-- Name: staff_unavailability_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.staff_unavailability ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.staff_unavailability_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: ticket_capacity_reservations; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.ticket_capacity_reservations (
    ticket_id bigint NOT NULL,
    clinic_session_id bigint NOT NULL,
    reserved_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL
);


--
-- Name: ticket_stations; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.ticket_stations (
    id bigint NOT NULL,
    code character varying(20) NOT NULL,
    name character varying(100) NOT NULL,
    is_active boolean DEFAULT true NOT NULL
);


--
-- Name: ticket_stations_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.ticket_stations ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.ticket_stations_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: tickets_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.tickets ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.tickets_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: tts_events; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.tts_events (
    id bigint NOT NULL,
    call_event_id bigint NOT NULL,
    state character varying(14) DEFAULT 'MENUNGGU'::character varying NOT NULL,
    display_terminal_id bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    claimed_at timestamp with time zone,
    finished_at timestamp with time zone,
    failure_note text,
    CONSTRAINT tts_events_check CHECK (((finished_at IS NULL) OR (finished_at >= created_at))),
    CONSTRAINT tts_events_state_check CHECK (((state)::text = ANY ((ARRAY['MENUNGGU'::character varying, 'DIPROSES'::character varying, 'DIPUTAR'::character varying, 'DILEWATI'::character varying, 'GAGAL'::character varying])::text[])))
);


--
-- Name: tts_events_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.tts_events ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.tts_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: users; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.users (
    id bigint NOT NULL,
    username character varying(50) NOT NULL,
    password_hash text NOT NULL,
    full_name character varying(120) NOT NULL,
    role character varying(16) NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT users_full_name_check CHECK ((length(btrim((full_name)::text)) > 0)),
    CONSTRAINT users_role_check CHECK (((role)::text = ANY ((ARRAY['ADMIN'::character varying, 'LOKET'::character varying, 'POLI'::character varying, 'DOKTER'::character varying])::text[]))),
    CONSTRAINT users_username_check CHECK ((length(btrim((username)::text)) > 0))
);


--
-- Name: users_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.users ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.users_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: v_public_active_calls; Type: VIEW; Schema: sirasa; Owner: -
--

CREATE VIEW sirasa.v_public_active_calls AS
 SELECT qe.stage,
    t.service_date,
    lpad((t.daily_number)::text, 3, '0'::text) AS ticket_number,
    t.category,
    c.code AS counter_code,
    r.name AS room_name,
    cl.name AS clinic_name,
    ce.called_at,
    ce.id AS call_event_id
   FROM (((((sirasa.queue_entries qe
     JOIN sirasa.tickets t ON ((t.id = qe.ticket_id)))
     JOIN LATERAL ( SELECT ce0.id,
            ce0.queue_entry_id,
            ce0.cycle_number,
            ce0.attempt_number,
            ce0.call_type,
            ce0.caller_attendance_id,
            ce0.counter_id,
            ce0.room_id,
            ce0.called_at
           FROM sirasa.call_events ce0
          WHERE (ce0.queue_entry_id = qe.id)
          ORDER BY ce0.called_at DESC, ce0.id DESC
         LIMIT 1) ce ON (true))
     LEFT JOIN sirasa.counters c ON ((c.id = ce.counter_id)))
     LEFT JOIN sirasa.rooms r ON ((r.id = ce.room_id)))
     LEFT JOIN sirasa.clinics cl ON ((cl.id = r.clinic_id)))
  WHERE ((qe.status)::text = 'DIPANGGIL'::text);


--
-- Name: v_queue_monitor; Type: VIEW; Schema: sirasa; Owner: -
--

CREATE VIEW sirasa.v_queue_monitor AS
 SELECT qc.id AS queue_id,
    qc.queue_kind,
    cl.name AS clinic_name,
    t.service_date,
    lpad((t.daily_number)::text, 3, '0'::text) AS ticket_number,
    t.category,
    qe.status,
    qe.call_cycles,
    qe.queue_order,
    qe.entered_at,
    qe.claimed_counter_id,
    qe.claimed_room_id
   FROM (((sirasa.queue_entries qe
     JOIN sirasa.queue_controls qc ON ((qc.id = qe.queue_control_id)))
     JOIN sirasa.tickets t ON ((t.id = qe.ticket_id)))
     LEFT JOIN sirasa.clinics cl ON ((cl.id = qc.clinic_id)));


--
-- Name: v_staff_attendance; Type: VIEW; Schema: sirasa; Owner: -
--

CREATE VIEW sirasa.v_staff_attendance AS
 SELECT da.work_date,
    s.name AS shift_name,
    u.full_name,
    u.role,
    da.duty_type,
    da.status AS assignment_status,
    a.checked_in_at,
    a.checked_out_at,
    a.availability,
    c.name AS clinic_name,
    r.name AS room_name,
    ct.name AS counter_name,
    ts.name AS station_name
   FROM (((((((sirasa.duty_assignments da
     JOIN sirasa.users u ON ((u.id = da.user_id)))
     JOIN sirasa.shifts s ON ((s.id = da.shift_id)))
     LEFT JOIN sirasa.attendances a ON ((a.assignment_id = da.id)))
     LEFT JOIN sirasa.clinics c ON ((c.id = da.clinic_id)))
     LEFT JOIN sirasa.rooms r ON ((r.id = da.room_id)))
     LEFT JOIN sirasa.counters ct ON ((ct.id = da.counter_id)))
     LEFT JOIN sirasa.ticket_stations ts ON ((ts.id = da.station_id)));


--
-- Name: v_tts_pending_relevant; Type: VIEW; Schema: sirasa; Owner: -
--

CREATE VIEW sirasa.v_tts_pending_relevant AS
 SELECT te.id AS tts_event_id,
    ce.id AS call_event_id,
    t.service_date,
    lpad((t.daily_number)::text, 3, '0'::text) AS ticket_number,
    qe.stage,
    ce.counter_id,
    ce.room_id,
    ce.called_at
   FROM (((sirasa.tts_events te
     JOIN sirasa.call_events ce ON ((ce.id = te.call_event_id)))
     JOIN sirasa.queue_entries qe ON ((qe.id = ce.queue_entry_id)))
     JOIN sirasa.tickets t ON ((t.id = qe.ticket_id)))
  WHERE (((te.state)::text = 'MENUNGGU'::text) AND ((qe.status)::text = 'DIPANGGIL'::text) AND (ce.cycle_number = qe.call_cycles) AND (ce.id = ( SELECT max(ce2.id) AS max
           FROM sirasa.call_events ce2
          WHERE (ce2.queue_entry_id = qe.id))));


--
-- Name: visits; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.visits (
    id bigint NOT NULL,
    ticket_id bigint NOT NULL,
    patient_id bigint NOT NULL,
    clinic_session_id bigint NOT NULL,
    counter_service_id bigint NOT NULL,
    status character varying(24) DEFAULT 'MENUNGGU_POLI'::character varying NOT NULL,
    registered_at timestamp with time zone DEFAULT now() NOT NULL,
    ended_at timestamp with time zone,
    CONSTRAINT visits_check CHECK (((((status)::text = ANY ((ARRAY['SELESAI'::character varying, 'DIBATALKAN'::character varying, 'TIDAK_HADIR'::character varying])::text[])) AND (ended_at IS NOT NULL)) OR (((status)::text <> ALL ((ARRAY['SELESAI'::character varying, 'DIBATALKAN'::character varying, 'TIDAK_HADIR'::character varying])::text[])) AND (ended_at IS NULL)))),
    CONSTRAINT visits_status_check CHECK (((status)::text = ANY ((ARRAY['MENUNGGU_POLI'::character varying, 'DIPANGGIL_POLI'::character varying, 'SEDANG_DIPERIKSA'::character varying, 'MENUNGGU_PENGALIHAN'::character varying, 'SELESAI'::character varying, 'DIBATALKAN'::character varying, 'TIDAK_HADIR'::character varying])::text[])))
);


--
-- Name: visits_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.visits ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.visits_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: voice_settings; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.voice_settings (
    id smallint NOT NULL,
    model_name character varying(180) NOT NULL,
    length_scale numeric(5,3) NOT NULL,
    volume smallint NOT NULL,
    version bigint DEFAULT 1 NOT NULL,
    updated_by bigint,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    engine_name character varying(12) DEFAULT 'piper'::character varying NOT NULL,
    engine_options jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT voice_settings_engine_023e_check CHECK (((engine_name)::text = ANY ((ARRAY['piper'::character varying, 'pocket'::character varying, 'sherpa'::character varying])::text[]))),
    CONSTRAINT voice_settings_engine_options_check CHECK ((jsonb_typeof(engine_options) = 'object'::text)),
    CONSTRAINT voice_settings_id_check CHECK ((id = 1)),
    CONSTRAINT voice_settings_length_scale_check CHECK (((length_scale >= 0.5) AND (length_scale <= 2.0))),
    CONSTRAINT voice_settings_version_check CHECK ((version > 0)),
    CONSTRAINT voice_settings_volume_check CHECK (((volume >= 0) AND (volume <= 100)))
);


--
-- Name: voice_test_requests; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.voice_test_requests (
    id bigint NOT NULL,
    requested_by bigint NOT NULL,
    model_name character varying(180) NOT NULL,
    length_scale numeric(5,3) NOT NULL,
    volume smallint NOT NULL,
    state character varying(14) DEFAULT 'MENUNGGU'::character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    finished_at timestamp with time zone,
    failure_note text,
    engine_name character varying(12) DEFAULT 'piper'::character varying NOT NULL,
    engine_options jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT voice_test_requests_engine_023e_check CHECK (((engine_name)::text = ANY ((ARRAY['piper'::character varying, 'pocket'::character varying, 'sherpa'::character varying])::text[]))),
    CONSTRAINT voice_test_requests_engine_options_check CHECK ((jsonb_typeof(engine_options) = 'object'::text)),
    CONSTRAINT voice_test_requests_length_scale_check CHECK (((length_scale >= 0.5) AND (length_scale <= 2.0))),
    CONSTRAINT voice_test_requests_state_check CHECK (((state)::text = ANY ((ARRAY['MENUNGGU'::character varying, 'DIPROSES'::character varying, 'DIPUTAR'::character varying, 'GAGAL'::character varying, 'DILEWATI'::character varying])::text[]))),
    CONSTRAINT voice_test_requests_volume_check CHECK (((volume >= 0) AND (volume <= 100)))
);


--
-- Name: voice_test_requests_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.voice_test_requests ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.voice_test_requests_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: weekly_schedules; Type: TABLE; Schema: sirasa; Owner: -
--

CREATE TABLE sirasa.weekly_schedules (
    id bigint NOT NULL,
    user_id bigint NOT NULL,
    weekday smallint NOT NULL,
    shift_id bigint NOT NULL,
    duty_type character varying(20) NOT NULL,
    station_id bigint,
    counter_id bigint,
    clinic_id bigint,
    room_id bigint,
    valid_from date DEFAULT CURRENT_DATE NOT NULL,
    valid_until date,
    is_active boolean DEFAULT true NOT NULL,
    created_by bigint,
    CONSTRAINT ck_weekly_location CHECK (((((duty_type)::text = 'PENERBIT_TIKET'::text) AND (station_id IS NOT NULL) AND (counter_id IS NULL) AND (clinic_id IS NULL) AND (room_id IS NULL)) OR (((duty_type)::text = 'LOKET'::text) AND (station_id IS NULL) AND (counter_id IS NOT NULL) AND (clinic_id IS NULL) AND (room_id IS NULL)) OR (((duty_type)::text = 'POLI'::text) AND (station_id IS NULL) AND (counter_id IS NULL) AND (clinic_id IS NOT NULL) AND (room_id IS NULL)) OR (((duty_type)::text = 'DOKTER'::text) AND (station_id IS NULL) AND (counter_id IS NULL) AND (clinic_id IS NULL) AND (room_id IS NOT NULL)))),
    CONSTRAINT weekly_schedules_check CHECK (((valid_until IS NULL) OR (valid_until >= valid_from))),
    CONSTRAINT weekly_schedules_duty_type_check CHECK (((duty_type)::text = ANY ((ARRAY['PENERBIT_TIKET'::character varying, 'LOKET'::character varying, 'POLI'::character varying, 'DOKTER'::character varying])::text[]))),
    CONSTRAINT weekly_schedules_weekday_check CHECK (((weekday >= 1) AND (weekday <= 7)))
);


--
-- Name: weekly_schedules_id_seq; Type: SEQUENCE; Schema: sirasa; Owner: -
--

ALTER TABLE sirasa.weekly_schedules ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME sirasa.weekly_schedules_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: activity_logs activity_logs_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.activity_logs
    ADD CONSTRAINT activity_logs_pkey PRIMARY KEY (id);


--
-- Name: attendances attendances_assignment_id_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.attendances
    ADD CONSTRAINT attendances_assignment_id_key UNIQUE (assignment_id);


--
-- Name: attendances attendances_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.attendances
    ADD CONSTRAINT attendances_pkey PRIMARY KEY (id);


--
-- Name: call_events call_events_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.call_events
    ADD CONSTRAINT call_events_pkey PRIMARY KEY (id);


--
-- Name: call_events call_events_queue_entry_id_cycle_number_attempt_number_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.call_events
    ADD CONSTRAINT call_events_queue_entry_id_cycle_number_attempt_number_key UNIQUE (queue_entry_id, cycle_number, attempt_number);


--
-- Name: clinic_sessions clinic_sessions_clinic_id_service_date_shift_id_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.clinic_sessions
    ADD CONSTRAINT clinic_sessions_clinic_id_service_date_shift_id_key UNIQUE (clinic_id, service_date, shift_id);


--
-- Name: clinic_sessions clinic_sessions_id_clinic_id_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.clinic_sessions
    ADD CONSTRAINT clinic_sessions_id_clinic_id_key UNIQUE (id, clinic_id);


--
-- Name: clinic_sessions clinic_sessions_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.clinic_sessions
    ADD CONSTRAINT clinic_sessions_pkey PRIMARY KEY (id);


--
-- Name: clinics clinics_code_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.clinics
    ADD CONSTRAINT clinics_code_key UNIQUE (code);


--
-- Name: clinics clinics_name_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.clinics
    ADD CONSTRAINT clinics_name_key UNIQUE (name);


--
-- Name: clinics clinics_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.clinics
    ADD CONSTRAINT clinics_pkey PRIMARY KEY (id);


--
-- Name: counter_services counter_services_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.counter_services
    ADD CONSTRAINT counter_services_pkey PRIMARY KEY (id);


--
-- Name: counter_services counter_services_queue_entry_id_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.counter_services
    ADD CONSTRAINT counter_services_queue_entry_id_key UNIQUE (queue_entry_id);


--
-- Name: counter_services counter_services_ticket_id_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.counter_services
    ADD CONSTRAINT counter_services_ticket_id_key UNIQUE (ticket_id);


--
-- Name: counters counters_code_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.counters
    ADD CONSTRAINT counters_code_key UNIQUE (code);


--
-- Name: counters counters_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.counters
    ADD CONSTRAINT counters_pkey PRIMARY KEY (id);


--
-- Name: daily_shifts daily_shifts_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.daily_shifts
    ADD CONSTRAINT daily_shifts_pkey PRIMARY KEY (id);


--
-- Name: daily_ticket_sequences daily_ticket_sequences_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.daily_ticket_sequences
    ADD CONSTRAINT daily_ticket_sequences_pkey PRIMARY KEY (service_date);


--
-- Name: display_terminals display_terminals_code_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.display_terminals
    ADD CONSTRAINT display_terminals_code_key UNIQUE (code);


--
-- Name: display_terminals display_terminals_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.display_terminals
    ADD CONSTRAINT display_terminals_pkey PRIMARY KEY (id);


--
-- Name: duty_assignments duty_assignments_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.duty_assignments
    ADD CONSTRAINT duty_assignments_pkey PRIMARY KEY (id);


--
-- Name: daily_shifts ex_daily_shift_open_gap; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.daily_shifts
    ADD CONSTRAINT ex_daily_shift_open_gap EXCLUDE USING gist (tsrange((work_date + start_time), ((work_date + end_time) + '00:30:00'::interval), '[)'::text) WITH &&) WHERE (((status)::text = 'TERBUKA'::text));


--
-- Name: operational_weekly_demands ex_operational_weekly_period; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_weekly_demands
    ADD CONSTRAINT ex_operational_weekly_period EXCLUDE USING gist (weekday WITH =, duty_type WITH =, shift_id WITH =, COALESCE(counter_id, (0)::bigint) WITH =, COALESCE(clinic_id, (0)::bigint) WITH =, COALESCE(room_id, (0)::bigint) WITH =, daterange(valid_from, valid_until, '[]'::text) WITH &&) WHERE (is_active);


--
-- Name: routine_service_policy_shifts ex_routine_shift_gap_002; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.routine_service_policy_shifts
    ADD CONSTRAINT ex_routine_shift_gap_002 EXCLUDE USING gist (policy_id WITH =, sirasa.schedule_week_gap_rev006(weekday, start_time, end_time) WITH &&);


--
-- Name: staff_unavailability ex_staff_unavailability_active_period; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.staff_unavailability
    ADD CONSTRAINT ex_staff_unavailability_active_period EXCLUDE USING gist (staff_user_id WITH =, tsrange(starts_at, ends_at, '[)'::text) WITH &&) WHERE ((revoked_at IS NULL));


--
-- Name: exam_transfers exam_transfers_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.exam_transfers
    ADD CONSTRAINT exam_transfers_pkey PRIMARY KEY (id);


--
-- Name: examination_records examination_records_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.examination_records
    ADD CONSTRAINT examination_records_pkey PRIMARY KEY (examination_id);


--
-- Name: examinations examinations_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.examinations
    ADD CONSTRAINT examinations_pkey PRIMARY KEY (id);


--
-- Name: hsc_action_log hsc_action_log_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.hsc_action_log
    ADD CONSTRAINT hsc_action_log_pkey PRIMARY KEY (transaction_id);


--
-- Name: operational_checkout_countdowns operational_checkout_countdowns_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_checkout_countdowns
    ADD CONSTRAINT operational_checkout_countdowns_pkey PRIMARY KEY (attendance_id);


--
-- Name: operational_day_overrides operational_day_overrides_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_day_overrides
    ADD CONSTRAINT operational_day_overrides_pkey PRIMARY KEY (id);


--
-- Name: operational_holiday_replan_details operational_holiday_replan_details_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_holiday_replan_details
    ADD CONSTRAINT operational_holiday_replan_details_pkey PRIMARY KEY (holiday_id);


--
-- Name: operational_holidays operational_holidays_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_holidays
    ADD CONSTRAINT operational_holidays_pkey PRIMARY KEY (id);


--
-- Name: operational_weekly_demands operational_weekly_demands_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_weekly_demands
    ADD CONSTRAINT operational_weekly_demands_pkey PRIMARY KEY (id);


--
-- Name: patients patients_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.patients
    ADD CONSTRAINT patients_pkey PRIMARY KEY (id);


--
-- Name: patients patients_simulated_nik_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.patients
    ADD CONSTRAINT patients_simulated_nik_key UNIQUE (simulated_nik);


--
-- Name: doctor_clinic_eligibility pk_doctor_clinic_eligibility; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.doctor_clinic_eligibility
    ADD CONSTRAINT pk_doctor_clinic_eligibility PRIMARY KEY (doctor_user_id, clinic_id);


--
-- Name: queue_controls queue_controls_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.queue_controls
    ADD CONSTRAINT queue_controls_pkey PRIMARY KEY (id);


--
-- Name: queue_entries queue_entries_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.queue_entries
    ADD CONSTRAINT queue_entries_pkey PRIMARY KEY (id);


--
-- Name: queue_entries queue_entries_ticket_id_stage_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.queue_entries
    ADD CONSTRAINT queue_entries_ticket_id_stage_key UNIQUE (ticket_id, stage);


--
-- Name: rooms rooms_clinic_id_code_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.rooms
    ADD CONSTRAINT rooms_clinic_id_code_key UNIQUE (clinic_id, code);


--
-- Name: rooms rooms_id_clinic_id_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.rooms
    ADD CONSTRAINT rooms_id_clinic_id_key UNIQUE (id, clinic_id);


--
-- Name: rooms rooms_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.rooms
    ADD CONSTRAINT rooms_pkey PRIMARY KEY (id);


--
-- Name: routine_service_policies routine_service_policies_effective_from_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.routine_service_policies
    ADD CONSTRAINT routine_service_policies_effective_from_key UNIQUE (effective_from);


--
-- Name: routine_service_policies routine_service_policies_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.routine_service_policies
    ADD CONSTRAINT routine_service_policies_pkey PRIMARY KEY (id);


--
-- Name: routine_service_policy_shifts routine_service_policy_shifts_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.routine_service_policy_shifts
    ADD CONSTRAINT routine_service_policy_shifts_pkey PRIMARY KEY (policy_id, weekday, shift_id);


--
-- Name: scheduling_periods scheduling_periods_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.scheduling_periods
    ADD CONSTRAINT scheduling_periods_pkey PRIMARY KEY (id);


--
-- Name: scheduling_periods scheduling_periods_week_start_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.scheduling_periods
    ADD CONSTRAINT scheduling_periods_week_start_key UNIQUE (week_start);


--
-- Name: shifts shifts_name_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.shifts
    ADD CONSTRAINT shifts_name_key UNIQUE (name);


--
-- Name: shifts shifts_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.shifts
    ADD CONSTRAINT shifts_pkey PRIMARY KEY (id);


--
-- Name: staff_readiness_history staff_readiness_history_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.staff_readiness_history
    ADD CONSTRAINT staff_readiness_history_pkey PRIMARY KEY (attendance_id, event_no);


--
-- Name: staff_unavailability staff_unavailability_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.staff_unavailability
    ADD CONSTRAINT staff_unavailability_pkey PRIMARY KEY (id);


--
-- Name: ticket_capacity_reservations ticket_capacity_reservations_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.ticket_capacity_reservations
    ADD CONSTRAINT ticket_capacity_reservations_pkey PRIMARY KEY (ticket_id);


--
-- Name: ticket_stations ticket_stations_code_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.ticket_stations
    ADD CONSTRAINT ticket_stations_code_key UNIQUE (code);


--
-- Name: ticket_stations ticket_stations_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.ticket_stations
    ADD CONSTRAINT ticket_stations_pkey PRIMARY KEY (id);


--
-- Name: tickets tickets_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.tickets
    ADD CONSTRAINT tickets_pkey PRIMARY KEY (id);


--
-- Name: tickets tickets_service_date_daily_number_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.tickets
    ADD CONSTRAINT tickets_service_date_daily_number_key UNIQUE (service_date, daily_number);


--
-- Name: tts_events tts_events_call_event_id_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.tts_events
    ADD CONSTRAINT tts_events_call_event_id_key UNIQUE (call_event_id);


--
-- Name: tts_events tts_events_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.tts_events
    ADD CONSTRAINT tts_events_pkey PRIMARY KEY (id);


--
-- Name: daily_shifts uq_daily_shift_index; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.daily_shifts
    ADD CONSTRAINT uq_daily_shift_index UNIQUE (work_date, shift_index);


--
-- Name: daily_shifts uq_daily_shift_master; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.daily_shifts
    ADD CONSTRAINT uq_daily_shift_master UNIQUE (work_date, shift_id);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: visits visits_counter_service_id_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.visits
    ADD CONSTRAINT visits_counter_service_id_key UNIQUE (counter_service_id);


--
-- Name: visits visits_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.visits
    ADD CONSTRAINT visits_pkey PRIMARY KEY (id);


--
-- Name: visits visits_ticket_id_key; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.visits
    ADD CONSTRAINT visits_ticket_id_key UNIQUE (ticket_id);


--
-- Name: voice_settings voice_settings_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.voice_settings
    ADD CONSTRAINT voice_settings_pkey PRIMARY KEY (id);


--
-- Name: voice_test_requests voice_test_requests_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.voice_test_requests
    ADD CONSTRAINT voice_test_requests_pkey PRIMARY KEY (id);


--
-- Name: weekly_schedules weekly_schedules_pkey; Type: CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.weekly_schedules
    ADD CONSTRAINT weekly_schedules_pkey PRIMARY KEY (id);


--
-- Name: ix_attendances_active; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_attendances_active ON sirasa.attendances USING btree (assignment_id) WHERE (checked_out_at IS NULL);


--
-- Name: ix_calls_recent; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_calls_recent ON sirasa.call_events USING btree (called_at DESC, id DESC);


--
-- Name: ix_clinic_sessions_date; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_clinic_sessions_date ON sirasa.clinic_sessions USING btree (service_date, shift_id);


--
-- Name: ix_counter_services_staff; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_counter_services_staff ON sirasa.counter_services USING btree (staff_attendance_id, started_at);


--
-- Name: ix_daily_shift_period_date; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_daily_shift_period_date ON sirasa.daily_shifts USING btree (period_id, work_date, start_time);


--
-- Name: ix_doctor_clinic_eligibility_active_clinic; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_doctor_clinic_eligibility_active_clinic ON sirasa.doctor_clinic_eligibility USING btree (clinic_id, doctor_user_id) WHERE is_active;


--
-- Name: ix_duty_schedule_date; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_duty_schedule_date ON sirasa.duty_assignments USING btree (work_date, shift_id, status);


--
-- Name: ix_logs_entity; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_logs_entity ON sirasa.activity_logs USING btree (entity_name, entity_id, created_at DESC);


--
-- Name: ix_logs_when; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_logs_when ON sirasa.activity_logs USING btree (created_at DESC);


--
-- Name: ix_operational_override_date; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_operational_override_date ON sirasa.operational_day_overrides USING btree (service_date, shift_id);


--
-- Name: ix_operational_weekly_lookup; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_operational_weekly_lookup ON sirasa.operational_weekly_demands USING btree (weekday, shift_id, valid_from) WHERE is_active;


--
-- Name: ix_queue_active; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_queue_active ON sirasa.queue_entries USING btree (queue_control_id, status);


--
-- Name: ix_queue_waiting; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_queue_waiting ON sirasa.queue_entries USING btree (queue_control_id, queue_order, id) WHERE ((status)::text = 'MENUNGGU'::text);


--
-- Name: ix_routine_shift_master_002; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_routine_shift_master_002 ON sirasa.routine_service_policy_shifts USING btree (shift_id);


--
-- Name: ix_staff_unavailability_active_lookup; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_staff_unavailability_active_lookup ON sirasa.staff_unavailability USING btree (starts_at, ends_at) WHERE (revoked_at IS NULL);


--
-- Name: ix_staff_unavailability_staff; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_staff_unavailability_staff ON sirasa.staff_unavailability USING btree (staff_user_id, starts_at) WHERE (revoked_at IS NULL);


--
-- Name: ix_tickets_active; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_tickets_active ON sirasa.tickets USING btree (service_date, category, issued_at) WHERE ((final_status)::text = 'AKTIF'::text);


--
-- Name: ix_tts_pending; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_tts_pending ON sirasa.tts_events USING btree (state, created_at, id) WHERE ((state)::text = ANY ((ARRAY['MENUNGGU'::character varying, 'GAGAL'::character varying])::text[]));


--
-- Name: ix_visits_session_status; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_visits_session_status ON sirasa.visits USING btree (clinic_session_id, status);


--
-- Name: ix_weekly_schedules_lookup; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ix_weekly_schedules_lookup ON sirasa.weekly_schedules USING btree (weekday, shift_id) WHERE is_active;


--
-- Name: readiness_accept_once_rev006; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX readiness_accept_once_rev006 ON sirasa.staff_readiness_history USING btree (queue_entry_id) WHERE ((event_kind)::text = 'ACCEPT'::text);


--
-- Name: readiness_rest_once_rev006; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX readiness_rest_once_rev006 ON sirasa.staff_readiness_history USING btree (attendance_id) WHERE ((event_kind)::text = 'REST'::text);


--
-- Name: ticket_capacity_reservations_session_idx; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE INDEX ticket_capacity_reservations_session_idx ON sirasa.ticket_capacity_reservations USING btree (clinic_session_id);


--
-- Name: uq_counter_busy; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_counter_busy ON sirasa.queue_entries USING btree (claimed_counter_id) WHERE (((stage)::text = 'LOKET'::text) AND ((status)::text = ANY ((ARRAY['DIPANGGIL'::character varying, 'DILAYANI'::character varying])::text[])) AND (claimed_counter_id IS NOT NULL));


--
-- Name: uq_duty_counter_shift; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_duty_counter_shift ON sirasa.duty_assignments USING btree (work_date, shift_id, counter_id) WHERE (((status)::text = 'TERJADWAL'::text) AND ((duty_type)::text = 'LOKET'::text));


--
-- Name: uq_duty_room_shift; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_duty_room_shift ON sirasa.duty_assignments USING btree (work_date, shift_id, room_id) WHERE (((status)::text = 'TERJADWAL'::text) AND ((duty_type)::text = 'DOKTER'::text));


--
-- Name: uq_duty_station_shift; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_duty_station_shift ON sirasa.duty_assignments USING btree (work_date, shift_id, station_id) WHERE (((status)::text = 'TERJADWAL'::text) AND ((duty_type)::text = 'PENERBIT_TIKET'::text));


--
-- Name: uq_duty_user_shift; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_duty_user_shift ON sirasa.duty_assignments USING btree (user_id, work_date, shift_id) WHERE ((status)::text = 'TERJADWAL'::text);


--
-- Name: uq_exam_active_doctor; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_exam_active_doctor ON sirasa.examinations USING btree (doctor_attendance_id) WHERE (ended_at IS NULL);


--
-- Name: uq_exam_active_room; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_exam_active_room ON sirasa.examinations USING btree (room_id) WHERE (ended_at IS NULL);


--
-- Name: uq_exam_active_visit; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_exam_active_visit ON sirasa.examinations USING btree (visit_id) WHERE (ended_at IS NULL);


--
-- Name: uq_one_active_tts_controller; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_one_active_tts_controller ON sirasa.display_terminals USING btree (is_tts_controller) WHERE (is_active AND is_tts_controller);


--
-- Name: uq_operational_day_slot; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_operational_day_slot ON sirasa.operational_day_overrides USING btree (service_date, duty_type, shift_id, COALESCE(counter_id, (0)::bigint), COALESCE(clinic_id, (0)::bigint), COALESCE(room_id, (0)::bigint));


--
-- Name: uq_operational_holiday_active_rev006; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_operational_holiday_active_rev006 ON sirasa.operational_holidays USING btree (service_date) WHERE (cancelled_at IS NULL);


--
-- Name: uq_patient_active_visit; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_patient_active_visit ON sirasa.visits USING btree (patient_id) WHERE ((status)::text = ANY ((ARRAY['MENUNGGU_POLI'::character varying, 'DIPANGGIL_POLI'::character varying, 'SEDANG_DIPERIKSA'::character varying, 'MENUNGGU_PENGALIHAN'::character varying])::text[]));


--
-- Name: uq_queue_clinic; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_queue_clinic ON sirasa.queue_controls USING btree (clinic_id) WHERE ((queue_kind)::text = 'POLI'::text);


--
-- Name: uq_queue_loket; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_queue_loket ON sirasa.queue_controls USING btree (queue_kind) WHERE ((queue_kind)::text = 'LOKET'::text);


--
-- Name: uq_room_called; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_room_called ON sirasa.queue_entries USING btree (claimed_room_id) WHERE (((stage)::text = 'POLI'::text) AND ((status)::text = ANY ((ARRAY['DIPANGGIL'::character varying, 'DILAYANI'::character varying])::text[])) AND (claimed_room_id IS NOT NULL));


--
-- Name: uq_transfer_in_progress; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_transfer_in_progress ON sirasa.exam_transfers USING btree (visit_id) WHERE ((status)::text = ANY ((ARRAY['DIAJUKAN'::character varying, 'DIKONFIRMASI_POLI'::character varying])::text[]));


--
-- Name: uq_users_username_ci; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_users_username_ci ON sirasa.users USING btree (lower((username)::text));


--
-- Name: uq_voice_one_test; Type: INDEX; Schema: sirasa; Owner: -
--

CREATE UNIQUE INDEX uq_voice_one_test ON sirasa.voice_test_requests USING btree ((1)) WHERE ((state)::text = ANY ((ARRAY['MENUNGGU'::character varying, 'DIPROSES'::character varying])::text[]));


--
-- Name: queue_entries allocate_queue_order_before_insert; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER allocate_queue_order_before_insert BEFORE INSERT ON sirasa.queue_entries FOR EACH ROW EXECUTE FUNCTION sirasa.allocate_queue_order();


--
-- Name: visits auto_enter_clinic_queue; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER auto_enter_clinic_queue AFTER INSERT ON sirasa.visits FOR EACH ROW EXECUTE FUNCTION sirasa.finish_loket_and_enter_poli();


--
-- Name: call_events auto_tts_job; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER auto_tts_job AFTER INSERT ON sirasa.call_events FOR EACH ROW EXECUTE FUNCTION sirasa.add_tts_job();


--
-- Name: attendances block_holiday_attendance_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER block_holiday_attendance_rev006 BEFORE INSERT OR UPDATE ON sirasa.attendances FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();


--
-- Name: daily_shifts block_holiday_daily_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER block_holiday_daily_rev006 BEFORE INSERT OR UPDATE ON sirasa.daily_shifts FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();


--
-- Name: duty_assignments block_holiday_duty_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER block_holiday_duty_rev006 BEFORE INSERT OR UPDATE ON sirasa.duty_assignments FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();


--
-- Name: operational_day_overrides block_holiday_override_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER block_holiday_override_rev006 BEFORE INSERT OR UPDATE ON sirasa.operational_day_overrides FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();


--
-- Name: clinic_sessions block_holiday_session_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER block_holiday_session_rev006 BEFORE INSERT OR UPDATE ON sirasa.clinic_sessions FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();


--
-- Name: tickets block_holiday_ticket_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER block_holiday_ticket_rev006 BEFORE INSERT OR UPDATE ON sirasa.tickets FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_rev006();


--
-- Name: operational_holidays capture_holiday_detail_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER capture_holiday_detail_rev006 AFTER INSERT ON sirasa.operational_holidays FOR EACH ROW EXECUTE FUNCTION sirasa.capture_holiday_detail_rev006();


--
-- Name: attendances capture_readiness_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER capture_readiness_rev006 AFTER INSERT OR UPDATE OF availability ON sirasa.attendances FOR EACH ROW EXECUTE FUNCTION sirasa.capture_readiness_rev006();


--
-- Name: duty_assignments check_assignment_role; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_assignment_role BEFORE INSERT OR UPDATE OF user_id, duty_type ON sirasa.duty_assignments FOR EACH ROW EXECUTE FUNCTION sirasa.check_staff_role();


--
-- Name: attendances check_attendance; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_attendance BEFORE INSERT OR UPDATE OF availability, assignment_id ON sirasa.attendances FOR EACH ROW EXECUTE FUNCTION sirasa.validate_attendance();


--
-- Name: ticket_capacity_reservations check_capacity_reservation_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_capacity_reservation_rev006 BEFORE INSERT OR DELETE OR UPDATE ON sirasa.ticket_capacity_reservations FOR EACH ROW EXECUTE FUNCTION sirasa.guard_capacity_reservation_rev006();


--
-- Name: attendances check_clinical_busy_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_clinical_busy_rev006 BEFORE UPDATE OF availability, checked_out_at ON sirasa.attendances FOR EACH ROW EXECUTE FUNCTION sirasa.guard_clinical_busy_rev006();


--
-- Name: examinations check_clinical_exam_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_clinical_exam_rev006 BEFORE INSERT ON sirasa.examinations FOR EACH ROW EXECUTE FUNCTION sirasa.guard_clinical_exam_rev006();


--
-- Name: daily_shifts check_daily_shift_01g2a; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_daily_shift_01g2a BEFORE INSERT OR DELETE OR UPDATE ON sirasa.daily_shifts FOR EACH ROW EXECUTE FUNCTION sirasa.guard_daily_shift_01g2a();


--
-- Name: doctor_clinic_eligibility check_doctor_clinic_eligibility; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_doctor_clinic_eligibility BEFORE INSERT OR UPDATE ON sirasa.doctor_clinic_eligibility FOR EACH ROW EXECUTE FUNCTION sirasa.validate_doctor_clinic_eligibility();


--
-- Name: operational_holidays check_holiday_completion_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE CONSTRAINT TRIGGER check_holiday_completion_rev006 AFTER INSERT ON sirasa.operational_holidays DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sirasa.guard_holiday_completion_rev006();


--
-- Name: operational_holiday_replan_details check_holiday_detail_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_holiday_detail_rev006 BEFORE INSERT OR DELETE OR UPDATE ON sirasa.operational_holiday_replan_details FOR EACH ROW EXECUTE FUNCTION sirasa.guard_holiday_detail_rev006();


--
-- Name: operational_holidays check_holiday_record_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_holiday_record_rev006 BEFORE INSERT OR DELETE OR UPDATE ON sirasa.operational_holidays FOR EACH ROW EXECUTE FUNCTION sirasa.guard_holiday_record_rev006();


--
-- Name: operational_holidays check_holiday_replan_completion_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE CONSTRAINT TRIGGER check_holiday_replan_completion_rev006 AFTER UPDATE ON sirasa.operational_holidays DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sirasa.guard_holiday_replan_completion_rev006();


--
-- Name: hsc_action_log check_hsc_action_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_hsc_action_rev006 BEFORE INSERT OR DELETE OR UPDATE ON sirasa.hsc_action_log FOR EACH ROW EXECUTE FUNCTION sirasa.guard_hsc_action_rev006();


--
-- Name: hsc_action_log check_hsc_complete_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE CONSTRAINT TRIGGER check_hsc_complete_rev006 AFTER INSERT ON sirasa.hsc_action_log DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sirasa.guard_hsc_complete_rev006();


--
-- Name: call_events check_operational_call_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_operational_call_rev006 BEFORE INSERT ON sirasa.call_events FOR EACH ROW EXECUTE FUNCTION sirasa.guard_operational_call_rev006();


--
-- Name: attendances check_operational_checkout_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_operational_checkout_rev006 BEFORE UPDATE OF checked_out_at ON sirasa.attendances FOR EACH ROW EXECUTE FUNCTION sirasa.guard_operational_checkout_rev006();


--
-- Name: staff_readiness_history check_readiness_history_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_readiness_history_rev006 BEFORE DELETE OR UPDATE ON sirasa.staff_readiness_history FOR EACH ROW EXECUTE FUNCTION sirasa.guard_readiness_history_rev006();


--
-- Name: scheduling_periods check_scheduling_period_01g2a; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_scheduling_period_01g2a BEFORE INSERT OR DELETE OR UPDATE ON sirasa.scheduling_periods FOR EACH ROW EXECUTE FUNCTION sirasa.guard_scheduling_period_01g2a();


--
-- Name: weekly_schedules check_weekly_role; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER check_weekly_role BEFORE INSERT OR UPDATE OF user_id, duty_type ON sirasa.weekly_schedules FOR EACH ROW EXECUTE FUNCTION sirasa.check_staff_role();


--
-- Name: attendances clear_operational_countdown_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER clear_operational_countdown_rev006 AFTER UPDATE OF checked_out_at ON sirasa.attendances FOR EACH ROW EXECUTE FUNCTION sirasa.clear_operational_countdown_rev006();


--
-- Name: clinics create_queue_on_clinic; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER create_queue_on_clinic AFTER INSERT ON sirasa.clinics FOR EACH ROW EXECUTE FUNCTION sirasa.create_clinic_queue();


--
-- Name: examinations exam_record_close_guard_001; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER exam_record_close_guard_001 BEFORE UPDATE ON sirasa.examinations FOR EACH ROW EXECUTE FUNCTION sirasa.exam_record_close_guard_001();


--
-- Name: examinations exam_record_create_001; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER exam_record_create_001 AFTER INSERT ON sirasa.examinations FOR EACH ROW EXECUTE FUNCTION sirasa.exam_record_create_001();


--
-- Name: examination_records exam_record_final_guard_001; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE CONSTRAINT TRIGGER exam_record_final_guard_001 AFTER INSERT OR UPDATE ON sirasa.examination_records DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sirasa.exam_record_final_guard_001();


--
-- Name: examination_records exam_record_guard_001; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER exam_record_guard_001 BEFORE INSERT OR DELETE OR UPDATE ON sirasa.examination_records FOR EACH ROW EXECUTE FUNCTION sirasa.exam_record_guard_001();


--
-- Name: attendances guard_checkout; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER guard_checkout BEFORE UPDATE OF checked_out_at ON sirasa.attendances FOR EACH ROW EXECUTE FUNCTION sirasa.guard_active_work_on_checkout();


--
-- Name: clinic_sessions guard_reserved_session_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER guard_reserved_session_rev006 BEFORE UPDATE ON sirasa.clinic_sessions FOR EACH ROW EXECUTE FUNCTION sirasa.guard_reserved_identity_rev006();


--
-- Name: tickets guard_reserved_ticket_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER guard_reserved_ticket_rev006 BEFORE UPDATE ON sirasa.tickets FOR EACH ROW EXECUTE FUNCTION sirasa.guard_reserved_identity_rev006();


--
-- Name: visits guard_reserved_visit_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER guard_reserved_visit_rev006 BEFORE DELETE OR UPDATE ON sirasa.visits FOR EACH ROW EXECUTE FUNCTION sirasa.guard_reserved_identity_rev006();


--
-- Name: routine_service_policies guard_routine_policy_002; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER guard_routine_policy_002 BEFORE INSERT OR DELETE OR UPDATE ON sirasa.routine_service_policies FOR EACH ROW EXECUTE FUNCTION sirasa.guard_routine_policy_002();


--
-- Name: routine_service_policy_shifts guard_routine_policy_shift_002; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER guard_routine_policy_shift_002 BEFORE INSERT OR DELETE OR UPDATE ON sirasa.routine_service_policy_shifts FOR EACH ROW EXECUTE FUNCTION sirasa.guard_routine_policy_shift_002();


--
-- Name: activity_logs no_edit_activity_log; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER no_edit_activity_log BEFORE DELETE OR UPDATE ON sirasa.activity_logs FOR EACH ROW EXECUTE FUNCTION sirasa.keep_activity_logs_immutable();


--
-- Name: tickets require_capacity_reservation_rev006; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE CONSTRAINT TRIGGER require_capacity_reservation_rev006 AFTER INSERT ON sirasa.tickets DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sirasa.require_capacity_reservation_rev006();


--
-- Name: tickets require_loket_ticket_024h; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER require_loket_ticket_024h BEFORE INSERT ON sirasa.tickets FOR EACH ROW EXECUTE FUNCTION sirasa.require_loket_ticket_024h();


--
-- Name: routine_service_policies require_sealed_routine_002; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE CONSTRAINT TRIGGER require_sealed_routine_002 AFTER INSERT ON sirasa.routine_service_policies DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sirasa.require_sealed_routine_002();


--
-- Name: tickets ticket_to_loket; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER ticket_to_loket AFTER INSERT ON sirasa.tickets FOR EACH ROW EXECUTE FUNCTION sirasa.add_loket_queue_entry();


--
-- Name: visits validate_visit_before_insert; Type: TRIGGER; Schema: sirasa; Owner: -
--

CREATE TRIGGER validate_visit_before_insert BEFORE INSERT ON sirasa.visits FOR EACH ROW EXECUTE FUNCTION sirasa.validate_new_visit();


--
-- Name: activity_logs activity_logs_actor_user_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.activity_logs
    ADD CONSTRAINT activity_logs_actor_user_id_fkey FOREIGN KEY (actor_user_id) REFERENCES sirasa.users(id) ON DELETE SET NULL;


--
-- Name: attendances attendances_assignment_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.attendances
    ADD CONSTRAINT attendances_assignment_id_fkey FOREIGN KEY (assignment_id) REFERENCES sirasa.duty_assignments(id) ON DELETE RESTRICT;


--
-- Name: attendances attendances_corrected_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.attendances
    ADD CONSTRAINT attendances_corrected_by_fkey FOREIGN KEY (corrected_by) REFERENCES sirasa.users(id) ON DELETE SET NULL;


--
-- Name: call_events call_events_caller_attendance_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.call_events
    ADD CONSTRAINT call_events_caller_attendance_id_fkey FOREIGN KEY (caller_attendance_id) REFERENCES sirasa.attendances(id) ON DELETE RESTRICT;


--
-- Name: call_events call_events_counter_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.call_events
    ADD CONSTRAINT call_events_counter_id_fkey FOREIGN KEY (counter_id) REFERENCES sirasa.counters(id) ON DELETE RESTRICT;


--
-- Name: call_events call_events_queue_entry_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.call_events
    ADD CONSTRAINT call_events_queue_entry_id_fkey FOREIGN KEY (queue_entry_id) REFERENCES sirasa.queue_entries(id) ON DELETE RESTRICT;


--
-- Name: call_events call_events_room_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.call_events
    ADD CONSTRAINT call_events_room_id_fkey FOREIGN KEY (room_id) REFERENCES sirasa.rooms(id) ON DELETE RESTRICT;


--
-- Name: clinic_sessions clinic_sessions_clinic_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.clinic_sessions
    ADD CONSTRAINT clinic_sessions_clinic_id_fkey FOREIGN KEY (clinic_id) REFERENCES sirasa.clinics(id) ON DELETE RESTRICT;


--
-- Name: clinic_sessions clinic_sessions_shift_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.clinic_sessions
    ADD CONSTRAINT clinic_sessions_shift_id_fkey FOREIGN KEY (shift_id) REFERENCES sirasa.shifts(id) ON DELETE RESTRICT;


--
-- Name: counter_services counter_services_counter_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.counter_services
    ADD CONSTRAINT counter_services_counter_id_fkey FOREIGN KEY (counter_id) REFERENCES sirasa.counters(id) ON DELETE RESTRICT;


--
-- Name: counter_services counter_services_patient_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.counter_services
    ADD CONSTRAINT counter_services_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES sirasa.patients(id) ON DELETE RESTRICT;


--
-- Name: counter_services counter_services_queue_entry_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.counter_services
    ADD CONSTRAINT counter_services_queue_entry_id_fkey FOREIGN KEY (queue_entry_id) REFERENCES sirasa.queue_entries(id) ON DELETE RESTRICT;


--
-- Name: counter_services counter_services_requested_clinic_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.counter_services
    ADD CONSTRAINT counter_services_requested_clinic_id_fkey FOREIGN KEY (requested_clinic_id) REFERENCES sirasa.clinics(id) ON DELETE RESTRICT;


--
-- Name: counter_services counter_services_staff_attendance_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.counter_services
    ADD CONSTRAINT counter_services_staff_attendance_id_fkey FOREIGN KEY (staff_attendance_id) REFERENCES sirasa.attendances(id) ON DELETE RESTRICT;


--
-- Name: counter_services counter_services_ticket_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.counter_services
    ADD CONSTRAINT counter_services_ticket_id_fkey FOREIGN KEY (ticket_id) REFERENCES sirasa.tickets(id) ON DELETE RESTRICT;


--
-- Name: daily_shifts daily_shifts_created_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.daily_shifts
    ADD CONSTRAINT daily_shifts_created_by_fkey FOREIGN KEY (created_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: daily_shifts daily_shifts_period_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.daily_shifts
    ADD CONSTRAINT daily_shifts_period_id_fkey FOREIGN KEY (period_id) REFERENCES sirasa.scheduling_periods(id) ON DELETE RESTRICT;


--
-- Name: daily_shifts daily_shifts_shift_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.daily_shifts
    ADD CONSTRAINT daily_shifts_shift_id_fkey FOREIGN KEY (shift_id) REFERENCES sirasa.shifts(id) ON DELETE RESTRICT;


--
-- Name: doctor_clinic_eligibility doctor_clinic_eligibility_clinic_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.doctor_clinic_eligibility
    ADD CONSTRAINT doctor_clinic_eligibility_clinic_id_fkey FOREIGN KEY (clinic_id) REFERENCES sirasa.clinics(id) ON DELETE RESTRICT;


--
-- Name: doctor_clinic_eligibility doctor_clinic_eligibility_created_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.doctor_clinic_eligibility
    ADD CONSTRAINT doctor_clinic_eligibility_created_by_fkey FOREIGN KEY (created_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: doctor_clinic_eligibility doctor_clinic_eligibility_doctor_user_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.doctor_clinic_eligibility
    ADD CONSTRAINT doctor_clinic_eligibility_doctor_user_id_fkey FOREIGN KEY (doctor_user_id) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: duty_assignments duty_assignments_clinic_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.duty_assignments
    ADD CONSTRAINT duty_assignments_clinic_id_fkey FOREIGN KEY (clinic_id) REFERENCES sirasa.clinics(id) ON DELETE RESTRICT;


--
-- Name: duty_assignments duty_assignments_counter_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.duty_assignments
    ADD CONSTRAINT duty_assignments_counter_id_fkey FOREIGN KEY (counter_id) REFERENCES sirasa.counters(id) ON DELETE RESTRICT;


--
-- Name: duty_assignments duty_assignments_created_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.duty_assignments
    ADD CONSTRAINT duty_assignments_created_by_fkey FOREIGN KEY (created_by) REFERENCES sirasa.users(id) ON DELETE SET NULL;


--
-- Name: duty_assignments duty_assignments_replaces_assignment_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.duty_assignments
    ADD CONSTRAINT duty_assignments_replaces_assignment_id_fkey FOREIGN KEY (replaces_assignment_id) REFERENCES sirasa.duty_assignments(id) ON DELETE RESTRICT;


--
-- Name: duty_assignments duty_assignments_room_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.duty_assignments
    ADD CONSTRAINT duty_assignments_room_id_fkey FOREIGN KEY (room_id) REFERENCES sirasa.rooms(id) ON DELETE RESTRICT;


--
-- Name: duty_assignments duty_assignments_shift_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.duty_assignments
    ADD CONSTRAINT duty_assignments_shift_id_fkey FOREIGN KEY (shift_id) REFERENCES sirasa.shifts(id) ON DELETE RESTRICT;


--
-- Name: duty_assignments duty_assignments_station_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.duty_assignments
    ADD CONSTRAINT duty_assignments_station_id_fkey FOREIGN KEY (station_id) REFERENCES sirasa.ticket_stations(id) ON DELETE RESTRICT;


--
-- Name: duty_assignments duty_assignments_user_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.duty_assignments
    ADD CONSTRAINT duty_assignments_user_id_fkey FOREIGN KEY (user_id) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: duty_assignments duty_assignments_weekly_schedule_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.duty_assignments
    ADD CONSTRAINT duty_assignments_weekly_schedule_id_fkey FOREIGN KEY (weekly_schedule_id) REFERENCES sirasa.weekly_schedules(id) ON DELETE SET NULL;


--
-- Name: exam_transfers exam_transfers_accepted_by_doctor_attendance_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.exam_transfers
    ADD CONSTRAINT exam_transfers_accepted_by_doctor_attendance_id_fkey FOREIGN KEY (accepted_by_doctor_attendance_id) REFERENCES sirasa.attendances(id) ON DELETE RESTRICT;


--
-- Name: exam_transfers exam_transfers_confirmed_by_poli_attendance_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.exam_transfers
    ADD CONSTRAINT exam_transfers_confirmed_by_poli_attendance_id_fkey FOREIGN KEY (confirmed_by_poli_attendance_id) REFERENCES sirasa.attendances(id) ON DELETE RESTRICT;


--
-- Name: exam_transfers exam_transfers_from_examination_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.exam_transfers
    ADD CONSTRAINT exam_transfers_from_examination_id_fkey FOREIGN KEY (from_examination_id) REFERENCES sirasa.examinations(id) ON DELETE RESTRICT;


--
-- Name: exam_transfers exam_transfers_initiated_by_user_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.exam_transfers
    ADD CONSTRAINT exam_transfers_initiated_by_user_id_fkey FOREIGN KEY (initiated_by_user_id) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: exam_transfers exam_transfers_to_doctor_attendance_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.exam_transfers
    ADD CONSTRAINT exam_transfers_to_doctor_attendance_id_fkey FOREIGN KEY (to_doctor_attendance_id) REFERENCES sirasa.attendances(id) ON DELETE RESTRICT;


--
-- Name: exam_transfers exam_transfers_to_room_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.exam_transfers
    ADD CONSTRAINT exam_transfers_to_room_id_fkey FOREIGN KEY (to_room_id) REFERENCES sirasa.rooms(id) ON DELETE RESTRICT;


--
-- Name: exam_transfers exam_transfers_visit_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.exam_transfers
    ADD CONSTRAINT exam_transfers_visit_id_fkey FOREIGN KEY (visit_id) REFERENCES sirasa.visits(id) ON DELETE RESTRICT;


--
-- Name: examination_records examination_records_examination_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.examination_records
    ADD CONSTRAINT examination_records_examination_id_fkey FOREIGN KEY (examination_id) REFERENCES sirasa.examinations(id) ON DELETE RESTRICT;


--
-- Name: examinations examinations_doctor_attendance_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.examinations
    ADD CONSTRAINT examinations_doctor_attendance_id_fkey FOREIGN KEY (doctor_attendance_id) REFERENCES sirasa.attendances(id) ON DELETE RESTRICT;


--
-- Name: examinations examinations_room_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.examinations
    ADD CONSTRAINT examinations_room_id_fkey FOREIGN KEY (room_id) REFERENCES sirasa.rooms(id) ON DELETE RESTRICT;


--
-- Name: examinations examinations_visit_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.examinations
    ADD CONSTRAINT examinations_visit_id_fkey FOREIGN KEY (visit_id) REFERENCES sirasa.visits(id) ON DELETE RESTRICT;


--
-- Name: tickets fk_tickets_issued_counter; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.tickets
    ADD CONSTRAINT fk_tickets_issued_counter FOREIGN KEY (issued_at_counter_id) REFERENCES sirasa.counters(id) ON DELETE RESTRICT;


--
-- Name: hsc_action_log hsc_action_log_actor_user_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.hsc_action_log
    ADD CONSTRAINT hsc_action_log_actor_user_id_fkey FOREIGN KEY (actor_user_id) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: operational_checkout_countdowns operational_checkout_countdowns_attendance_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_checkout_countdowns
    ADD CONSTRAINT operational_checkout_countdowns_attendance_id_fkey FOREIGN KEY (attendance_id) REFERENCES sirasa.attendances(id) ON DELETE RESTRICT;


--
-- Name: operational_day_overrides operational_day_overrides_clinic_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_day_overrides
    ADD CONSTRAINT operational_day_overrides_clinic_id_fkey FOREIGN KEY (clinic_id) REFERENCES sirasa.clinics(id) ON DELETE RESTRICT;


--
-- Name: operational_day_overrides operational_day_overrides_counter_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_day_overrides
    ADD CONSTRAINT operational_day_overrides_counter_id_fkey FOREIGN KEY (counter_id) REFERENCES sirasa.counters(id) ON DELETE RESTRICT;


--
-- Name: operational_day_overrides operational_day_overrides_created_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_day_overrides
    ADD CONSTRAINT operational_day_overrides_created_by_fkey FOREIGN KEY (created_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: operational_day_overrides operational_day_overrides_room_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_day_overrides
    ADD CONSTRAINT operational_day_overrides_room_id_fkey FOREIGN KEY (room_id) REFERENCES sirasa.rooms(id) ON DELETE RESTRICT;


--
-- Name: operational_day_overrides operational_day_overrides_shift_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_day_overrides
    ADD CONSTRAINT operational_day_overrides_shift_id_fkey FOREIGN KEY (shift_id) REFERENCES sirasa.shifts(id) ON DELETE RESTRICT;


--
-- Name: operational_holiday_replan_details operational_holiday_replan_details_holiday_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_holiday_replan_details
    ADD CONSTRAINT operational_holiday_replan_details_holiday_id_fkey FOREIGN KEY (holiday_id) REFERENCES sirasa.operational_holidays(id) ON DELETE RESTRICT;


--
-- Name: operational_holidays operational_holidays_cancelled_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_holidays
    ADD CONSTRAINT operational_holidays_cancelled_by_fkey FOREIGN KEY (cancelled_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: operational_holidays operational_holidays_created_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_holidays
    ADD CONSTRAINT operational_holidays_created_by_fkey FOREIGN KEY (created_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: operational_weekly_demands operational_weekly_demands_clinic_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_weekly_demands
    ADD CONSTRAINT operational_weekly_demands_clinic_id_fkey FOREIGN KEY (clinic_id) REFERENCES sirasa.clinics(id) ON DELETE RESTRICT;


--
-- Name: operational_weekly_demands operational_weekly_demands_counter_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_weekly_demands
    ADD CONSTRAINT operational_weekly_demands_counter_id_fkey FOREIGN KEY (counter_id) REFERENCES sirasa.counters(id) ON DELETE RESTRICT;


--
-- Name: operational_weekly_demands operational_weekly_demands_created_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_weekly_demands
    ADD CONSTRAINT operational_weekly_demands_created_by_fkey FOREIGN KEY (created_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: operational_weekly_demands operational_weekly_demands_room_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_weekly_demands
    ADD CONSTRAINT operational_weekly_demands_room_id_fkey FOREIGN KEY (room_id) REFERENCES sirasa.rooms(id) ON DELETE RESTRICT;


--
-- Name: operational_weekly_demands operational_weekly_demands_shift_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.operational_weekly_demands
    ADD CONSTRAINT operational_weekly_demands_shift_id_fkey FOREIGN KEY (shift_id) REFERENCES sirasa.shifts(id) ON DELETE RESTRICT;


--
-- Name: queue_controls queue_controls_clinic_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.queue_controls
    ADD CONSTRAINT queue_controls_clinic_id_fkey FOREIGN KEY (clinic_id) REFERENCES sirasa.clinics(id) ON DELETE RESTRICT;


--
-- Name: queue_entries queue_entries_claimed_counter_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.queue_entries
    ADD CONSTRAINT queue_entries_claimed_counter_id_fkey FOREIGN KEY (claimed_counter_id) REFERENCES sirasa.counters(id) ON DELETE RESTRICT;


--
-- Name: queue_entries queue_entries_claimed_room_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.queue_entries
    ADD CONSTRAINT queue_entries_claimed_room_id_fkey FOREIGN KEY (claimed_room_id) REFERENCES sirasa.rooms(id) ON DELETE RESTRICT;


--
-- Name: queue_entries queue_entries_queue_control_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.queue_entries
    ADD CONSTRAINT queue_entries_queue_control_id_fkey FOREIGN KEY (queue_control_id) REFERENCES sirasa.queue_controls(id) ON DELETE RESTRICT;


--
-- Name: queue_entries queue_entries_ticket_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.queue_entries
    ADD CONSTRAINT queue_entries_ticket_id_fkey FOREIGN KEY (ticket_id) REFERENCES sirasa.tickets(id) ON DELETE RESTRICT;


--
-- Name: rooms rooms_clinic_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.rooms
    ADD CONSTRAINT rooms_clinic_id_fkey FOREIGN KEY (clinic_id) REFERENCES sirasa.clinics(id) ON DELETE RESTRICT;


--
-- Name: routine_service_policies routine_service_policies_created_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.routine_service_policies
    ADD CONSTRAINT routine_service_policies_created_by_fkey FOREIGN KEY (created_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: routine_service_policy_shifts routine_service_policy_shifts_policy_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.routine_service_policy_shifts
    ADD CONSTRAINT routine_service_policy_shifts_policy_id_fkey FOREIGN KEY (policy_id) REFERENCES sirasa.routine_service_policies(id) ON DELETE RESTRICT;


--
-- Name: routine_service_policy_shifts routine_service_policy_shifts_shift_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.routine_service_policy_shifts
    ADD CONSTRAINT routine_service_policy_shifts_shift_id_fkey FOREIGN KEY (shift_id) REFERENCES sirasa.shifts(id) ON DELETE RESTRICT;


--
-- Name: scheduling_periods scheduling_periods_created_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.scheduling_periods
    ADD CONSTRAINT scheduling_periods_created_by_fkey FOREIGN KEY (created_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: scheduling_periods scheduling_periods_published_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.scheduling_periods
    ADD CONSTRAINT scheduling_periods_published_by_fkey FOREIGN KEY (published_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: staff_readiness_history staff_readiness_history_attendance_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.staff_readiness_history
    ADD CONSTRAINT staff_readiness_history_attendance_id_fkey FOREIGN KEY (attendance_id) REFERENCES sirasa.attendances(id) ON DELETE RESTRICT;


--
-- Name: staff_readiness_history staff_readiness_history_queue_entry_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.staff_readiness_history
    ADD CONSTRAINT staff_readiness_history_queue_entry_id_fkey FOREIGN KEY (queue_entry_id) REFERENCES sirasa.queue_entries(id) ON DELETE RESTRICT;


--
-- Name: staff_unavailability staff_unavailability_recorded_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.staff_unavailability
    ADD CONSTRAINT staff_unavailability_recorded_by_fkey FOREIGN KEY (recorded_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: staff_unavailability staff_unavailability_revoked_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.staff_unavailability
    ADD CONSTRAINT staff_unavailability_revoked_by_fkey FOREIGN KEY (revoked_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: staff_unavailability staff_unavailability_staff_user_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.staff_unavailability
    ADD CONSTRAINT staff_unavailability_staff_user_id_fkey FOREIGN KEY (staff_user_id) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: ticket_capacity_reservations ticket_capacity_reservations_clinic_session_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.ticket_capacity_reservations
    ADD CONSTRAINT ticket_capacity_reservations_clinic_session_id_fkey FOREIGN KEY (clinic_session_id) REFERENCES sirasa.clinic_sessions(id) ON DELETE RESTRICT;


--
-- Name: ticket_capacity_reservations ticket_capacity_reservations_ticket_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.ticket_capacity_reservations
    ADD CONSTRAINT ticket_capacity_reservations_ticket_id_fkey FOREIGN KEY (ticket_id) REFERENCES sirasa.tickets(id) ON DELETE RESTRICT;


--
-- Name: tickets tickets_issued_by_attendance_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.tickets
    ADD CONSTRAINT tickets_issued_by_attendance_id_fkey FOREIGN KEY (issued_by_attendance_id) REFERENCES sirasa.attendances(id) ON DELETE RESTRICT;


--
-- Name: tickets tickets_station_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.tickets
    ADD CONSTRAINT tickets_station_id_fkey FOREIGN KEY (station_id) REFERENCES sirasa.ticket_stations(id) ON DELETE RESTRICT;


--
-- Name: tts_events tts_events_call_event_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.tts_events
    ADD CONSTRAINT tts_events_call_event_id_fkey FOREIGN KEY (call_event_id) REFERENCES sirasa.call_events(id) ON DELETE RESTRICT;


--
-- Name: tts_events tts_events_display_terminal_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.tts_events
    ADD CONSTRAINT tts_events_display_terminal_id_fkey FOREIGN KEY (display_terminal_id) REFERENCES sirasa.display_terminals(id) ON DELETE SET NULL;


--
-- Name: visits visits_clinic_session_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.visits
    ADD CONSTRAINT visits_clinic_session_id_fkey FOREIGN KEY (clinic_session_id) REFERENCES sirasa.clinic_sessions(id) ON DELETE RESTRICT;


--
-- Name: visits visits_counter_service_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.visits
    ADD CONSTRAINT visits_counter_service_id_fkey FOREIGN KEY (counter_service_id) REFERENCES sirasa.counter_services(id) ON DELETE RESTRICT;


--
-- Name: visits visits_patient_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.visits
    ADD CONSTRAINT visits_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES sirasa.patients(id) ON DELETE RESTRICT;


--
-- Name: visits visits_ticket_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.visits
    ADD CONSTRAINT visits_ticket_id_fkey FOREIGN KEY (ticket_id) REFERENCES sirasa.tickets(id) ON DELETE RESTRICT;


--
-- Name: voice_settings voice_settings_updated_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.voice_settings
    ADD CONSTRAINT voice_settings_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES sirasa.users(id) ON DELETE SET NULL;


--
-- Name: voice_test_requests voice_test_requests_requested_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.voice_test_requests
    ADD CONSTRAINT voice_test_requests_requested_by_fkey FOREIGN KEY (requested_by) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- Name: weekly_schedules weekly_schedules_clinic_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.weekly_schedules
    ADD CONSTRAINT weekly_schedules_clinic_id_fkey FOREIGN KEY (clinic_id) REFERENCES sirasa.clinics(id) ON DELETE RESTRICT;


--
-- Name: weekly_schedules weekly_schedules_counter_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.weekly_schedules
    ADD CONSTRAINT weekly_schedules_counter_id_fkey FOREIGN KEY (counter_id) REFERENCES sirasa.counters(id) ON DELETE RESTRICT;


--
-- Name: weekly_schedules weekly_schedules_created_by_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.weekly_schedules
    ADD CONSTRAINT weekly_schedules_created_by_fkey FOREIGN KEY (created_by) REFERENCES sirasa.users(id) ON DELETE SET NULL;


--
-- Name: weekly_schedules weekly_schedules_room_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.weekly_schedules
    ADD CONSTRAINT weekly_schedules_room_id_fkey FOREIGN KEY (room_id) REFERENCES sirasa.rooms(id) ON DELETE RESTRICT;


--
-- Name: weekly_schedules weekly_schedules_shift_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.weekly_schedules
    ADD CONSTRAINT weekly_schedules_shift_id_fkey FOREIGN KEY (shift_id) REFERENCES sirasa.shifts(id) ON DELETE RESTRICT;


--
-- Name: weekly_schedules weekly_schedules_station_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.weekly_schedules
    ADD CONSTRAINT weekly_schedules_station_id_fkey FOREIGN KEY (station_id) REFERENCES sirasa.ticket_stations(id) ON DELETE RESTRICT;


--
-- Name: weekly_schedules weekly_schedules_user_id_fkey; Type: FK CONSTRAINT; Schema: sirasa; Owner: -
--

ALTER TABLE ONLY sirasa.weekly_schedules
    ADD CONSTRAINT weekly_schedules_user_id_fkey FOREIGN KEY (user_id) REFERENCES sirasa.users(id) ON DELETE RESTRICT;


--
-- PostgreSQL database dump complete
--

\unrestrict D2ycDMN9G261Axih9zp8cwBjeaT6jKNaYgLYdFSfla0hkgUI2R59FClOa5pHv6i

