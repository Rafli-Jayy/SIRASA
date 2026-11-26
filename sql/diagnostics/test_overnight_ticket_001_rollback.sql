-- EXPERIMENT ONLY: execute the WHOLE file on an isolated restored sirasa_24h_test.
-- Never apply to the operational database. All DDL/DML rolled back.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
DO $guard$
BEGIN
    IF current_database() <> 'sirasa_24h_test' THEN
        RAISE EXCEPTION 'Gunakan database uji sirasa_24h_test, bukan database operasional.';
    END IF;
    IF to_regclass('sirasa.daily_shifts') IS NULL OR to_regclass('sirasa.scheduling_periods') IS NULL THEN
        RAISE EXCEPTION 'Migrasi 01G2A belum tersedia.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_proc
      WHERE oid=to_regprocedure('sirasa.issue_counter_ticket(character varying,bigint,bigint)')
        AND md5(btrim(regexp_replace(prosrc,'[[:space:]]+',' ','g'))) IN ('b6311d81d3442a29e76a6b13040beaf8','e457fce42d089c5045d58e1540c56714')) THEN
        RAISE EXCEPTION 'Definisi penerbit tiket berbeda dari baseline/004B3.';
    END IF;
    IF to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_proc
       WHERE oid=to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)')
         AND md5(btrim(regexp_replace(prosrc,'[[:space:]]+',' ','g')))='64e09bce34eda17b76e596e8af8ceac3') THEN
        RAISE EXCEPTION 'Pembaca 004B3 berbeda dari baseline.';
    END IF;
    IF (SELECT count(*) FROM sirasa.queue_controls WHERE queue_kind='LOKET') <> 1 THEN
        RAISE EXCEPTION 'Butuh satu queue_controls LOKET pada salinan uji.';
    END IF;
    IF EXISTS (SELECT 1 FROM sirasa.daily_ticket_sequences WHERE service_date BETWEEN DATE '2099-12-31' AND DATE '2100-01-01')
      OR EXISTS (SELECT 1 FROM sirasa.tickets WHERE service_date BETWEEN DATE '2099-12-31' AND DATE '2100-01-01')
      OR EXISTS (SELECT 1 FROM sirasa.scheduling_periods WHERE week_start <= DATE '2100-01-01' AND week_end >= DATE '2099-12-31')
      OR EXISTS (SELECT 1 FROM sirasa.duty_assignments WHERE work_date BETWEEN DATE '2099-12-31' AND DATE '2100-01-01') THEN
        RAISE EXCEPTION 'Tanggal fixture sudah dipakai, jangan jalankan uji.';
    END IF;
END;
$guard$;
-- Reproduce the snapshot reader inside this rollback-only experiment.
CREATE OR REPLACE FUNCTION sirasa.effective_shift_window_004b3(p_work_date date, p_shift_id bigint)
RETURNS TABLE (
    id bigint, name varchar(40), start_time time without time zone,
    end_time time without time zone, is_active boolean,
    starts_at timestamp with time zone, ends_at timestamp with time zone,
    daily_shift_id bigint, daily_status varchar(16)
)
LANGUAGE sql STABLE STRICT
SET search_path TO pg_catalog, sirasa
AS $reader$
    SELECT m.id, m.name, COALESCE(d.start_time,m.start_time),
           COALESCE(d.end_time,m.end_time), m.is_active,
           (p_work_date + COALESCE(d.start_time,m.start_time)) AT TIME ZONE 'Asia/Jakarta',
           (p_work_date + COALESCE(d.end_time,m.end_time)
              + CASE WHEN COALESCE(d.end_time,m.end_time) < COALESCE(d.start_time,m.start_time)
                     THEN INTERVAL '1 day' ELSE INTERVAL '0 days' END) AT TIME ZONE 'Asia/Jakarta',
           d.id, d.status
    FROM sirasa.shifts m
    LEFT JOIN sirasa.daily_shifts d ON d.shift_id=m.id AND d.work_date=p_work_date
    WHERE m.id=p_shift_id;
$reader$;

-- Fixture prerequisite only: temporary change of known daily/master constraints.
-- The weekly constraints are deliberately untouched here; see 24H-SCHEMA-001.
ALTER TABLE sirasa.shifts DROP CONSTRAINT shifts_check,
  ADD CONSTRAINT shifts_check_ticket_qa CHECK (start_time<>end_time AND start_time<time '24:00' AND end_time<time '24:00');
ALTER TABLE sirasa.daily_shifts DROP CONSTRAINT ck_daily_shift_hours,
  DROP CONSTRAINT ex_daily_shift_open_gap,
  ADD CONSTRAINT ck_daily_shift_hours_ticket_qa CHECK (start_time<>end_time AND start_time<time '24:00' AND end_time<time '24:00'),
  ADD CONSTRAINT ex_daily_shift_open_gap_ticket_qa EXCLUDE USING gist (
    (tsrange(work_date+start_time,work_date+end_time+CASE WHEN end_time<start_time THEN interval '1 day' ELSE interval '0' END+interval '30 minutes','[)')) WITH &&
  ) WHERE (status='TERBUKA');

-- Candidate issuer: same public signature, no caller-controlled date or time.
CREATE OR REPLACE FUNCTION sirasa.issue_counter_ticket(p_category character varying, p_attendance_id bigint, p_counter_id bigint) RETURNS sirasa.tickets
LANGUAGE plpgsql SET search_path TO 'sirasa', 'public' AS $issuer$
DECLARE
    v_now TIMESTAMPTZ;
    v_service_date DATE;
    v_number INTEGER;
    v_ticket sirasa.tickets%ROWTYPE;
BEGIN
    IF p_category IS NULL OR p_category NOT IN ('REGULER','PRIORITAS') THEN
        RAISE EXCEPTION 'Kategori antrean harus Reguler atau Prioritas';
    END IF;

    -- Avoid blocking or reading a schedule that changes during issuance.
    -- NOWAIT aborts the transaction if schedule maintenance holds a conflicting lock.
    LOCK TABLE sirasa.shifts, sirasa.daily_shifts IN SHARE MODE NOWAIT;
    v_now := clock_timestamp();
    SELECT da.work_date INTO v_service_date
      FROM sirasa.attendances a
      JOIN sirasa.duty_assignments da ON da.id=a.assignment_id
      JOIN sirasa.users u ON u.id=da.user_id
      JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date,da.shift_id) sh ON TRUE
      JOIN sirasa.counters c ON c.id=da.counter_id
     WHERE a.id=p_attendance_id AND da.duty_type='LOKET'
       AND da.counter_id=p_counter_id AND da.status='TERJADWAL'
       AND sh.is_active AND c.is_active
       AND (sh.daily_shift_id IS NULL OR sh.daily_status='TERBUKA')
       AND sh.starts_at <= v_now AND v_now < sh.ends_at
       AND u.role='LOKET' AND u.is_active
       AND a.checked_in_at <= v_now
       AND a.checked_out_at IS NULL AND a.availability='AKTIF'
     FOR UPDATE OF a,da NOWAIT;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Petugas Loket belum check-in atau sedang di luar jadwal';
    END IF;

    INSERT INTO sirasa.daily_ticket_sequences(service_date,last_number)
        VALUES (v_service_date,1)
    ON CONFLICT (service_date) DO UPDATE
        SET last_number=sirasa.daily_ticket_sequences.last_number+1
    RETURNING last_number INTO v_number;
    INSERT INTO sirasa.tickets(service_date,daily_number,category,issued_by_attendance_id,station_id,issued_at_counter_id)
        VALUES (v_service_date,v_number,p_category,p_attendance_id,NULL,p_counter_id)
    RETURNING * INTO v_ticket;
    RETURN v_ticket;
END;
$issuer$;

-- Exact candidate body, with only the clock replaced for reproducible future-date
-- fixtures. This QA-only entry point is temporary; never deploy a clock override.
CREATE TEMP TABLE ticket_qa_init(dummy int) ON COMMIT DROP;
DO $clone$
DECLARE body text;
BEGIN
    SELECT prosrc INTO STRICT body FROM pg_catalog.pg_proc
     WHERE oid=to_regprocedure('sirasa.issue_counter_ticket(character varying,bigint,bigint)');
    IF (length(body)-length(replace(body,'v_now := clock_timestamp();','')))
       <> length('v_now := clock_timestamp();') THEN
        RAISE EXCEPTION 'Clock injection marker must occur once.';
    END IF;
    body := replace(body,'v_now := clock_timestamp();','v_now := p_test_now;');
    EXECUTE format('CREATE FUNCTION pg_temp.qa_issue_ticket(p_category varchar,p_attendance_id bigint,p_counter_id bigint,p_test_now timestamptz) RETURNS sirasa.tickets LANGUAGE plpgsql SET search_path TO sirasa, public AS %L',body);
END;
$clone$;

DO $tests$
DECLARE
    d date := DATE '2099-12-31';
    mon date := d-(extract(isodow FROM d)::integer-1);
    admin_id bigint; user_id_qa bigint; counter_id_qa bigint;
    night_id bigint; morning_id bigint; period_id_qa bigint;
    night_daily bigint; night_duty bigint; morning_duty bigint;
    night_att bigint; morning_att bigint;
    t sirasa.tickets%ROWTYPE;
    error_text constant text := 'Petugas Loket belum check-in atau sedang di luar jadwal';
BEGIN
    INSERT INTO sirasa.users(username,password_hash,full_name,role)
      VALUES ('qa_ticket_admin_'||txid_current(),'QA-NOT-LOGIN','QA Admin','ADMIN') RETURNING id INTO admin_id;
    INSERT INTO sirasa.users(username,password_hash,full_name,role)
      VALUES ('qa_ticket_loket_'||txid_current(),'QA-NOT-LOGIN','QA Loket','LOKET') RETURNING id INTO user_id_qa;
    INSERT INTO sirasa.counters(code,name) VALUES ('QAT'||substr(md5(txid_current()::text),1,16),'QA Loket') RETURNING id INTO counter_id_qa;
    INSERT INTO sirasa.shifts(name,start_time,end_time) VALUES ('QA Night '||txid_current(),'22:00','06:00') RETURNING id INTO night_id;
    INSERT INTO sirasa.shifts(name,start_time,end_time) VALUES ('QA Morning '||txid_current(),'06:30','12:00') RETURNING id INTO morning_id;
    INSERT INTO sirasa.scheduling_periods(week_start,week_end,created_by) VALUES (mon,mon+6,admin_id) RETURNING id INTO period_id_qa;
    INSERT INTO sirasa.daily_shifts(period_id,shift_id,work_date,shift_index,start_time,end_time,created_by)
      VALUES (period_id_qa,night_id,d,1,'22:00','06:00',admin_id) RETURNING id INTO night_daily;
    INSERT INTO sirasa.daily_shifts(period_id,shift_id,work_date,shift_index,start_time,end_time,created_by)
      VALUES (period_id_qa,morning_id,d+1,1,'06:30','12:00',admin_id);
    UPDATE sirasa.scheduling_periods SET status='PUBLISHED',published_from=d,published_by=admin_id WHERE id=period_id_qa;
    INSERT INTO sirasa.duty_assignments(user_id,work_date,shift_id,duty_type,counter_id,created_by)
      VALUES (user_id_qa,d,night_id,'LOKET',counter_id_qa,admin_id) RETURNING id INTO night_duty;
    INSERT INTO sirasa.duty_assignments(user_id,work_date,shift_id,duty_type,counter_id,created_by)
      VALUES (user_id_qa,d+1,morning_id,'LOKET',counter_id_qa,admin_id) RETURNING id INTO morning_duty;
    INSERT INTO sirasa.attendances(assignment_id,checked_in_at,availability)
      VALUES (night_duty,TIMESTAMPTZ '2099-12-31 21:55+07','AKTIF') RETURNING id INTO night_att;
    INSERT INTO sirasa.attendances(assignment_id,checked_in_at,availability)
      VALUES (morning_duty,TIMESTAMPTZ '2100-01-01 06:25+07','AKTIF') RETURNING id INTO morning_att;

    -- Daily snapshot, not subsequently revised master, determines the window.
    UPDATE sirasa.shifts SET start_time='21:00',end_time='23:00' WHERE id=night_id;
    BEGIN
      PERFORM sirasa.issue_counter_ticket('INVALID',night_att,counter_id_qa);
      RAISE EXCEPTION 'FAIL: invalid category accepted';
    EXCEPTION WHEN raise_exception THEN
      IF SQLERRM<>'Kategori antrean harus Reguler atau Prioritas' THEN RAISE; END IF;
    END;
    BEGIN
      PERFORM pg_temp.qa_issue_ticket('REGULER',night_att,counter_id_qa,TIMESTAMPTZ '2099-12-31 21:59:59+07');
      RAISE EXCEPTION 'FAIL: before start accepted';
    EXCEPTION WHEN raise_exception THEN IF SQLERRM<>error_text THEN RAISE; END IF;
    END;
    SELECT * INTO STRICT t FROM pg_temp.qa_issue_ticket('REGULER',night_att,counter_id_qa,TIMESTAMPTZ '2099-12-31 22:00+07');
    IF t.service_date<>d OR t.daily_number<>1 THEN RAISE EXCEPTION 'FAIL: opening number'; END IF;
    SELECT * INTO STRICT t FROM pg_temp.qa_issue_ticket('PRIORITAS',night_att,counter_id_qa,TIMESTAMPTZ '2100-01-01 00:00+07');
    IF t.service_date<>d OR t.daily_number<>2 OR t.category<>'PRIORITAS' THEN RAISE EXCEPTION 'FAIL: midnight date or sequence'; END IF;
    SELECT * INTO STRICT t FROM pg_temp.qa_issue_ticket('REGULER',night_att,counter_id_qa,TIMESTAMPTZ '2100-01-01 05:59:59+07');
    IF t.service_date<>d OR t.daily_number<>3 THEN RAISE EXCEPTION 'FAIL: pre-end sequence'; END IF;
    BEGIN
      PERFORM pg_temp.qa_issue_ticket('REGULER',night_att,counter_id_qa,TIMESTAMPTZ '2100-01-01 06:00+07');
      RAISE EXCEPTION 'FAIL: shift end accepted';
    EXCEPTION WHEN raise_exception THEN IF SQLERRM<>error_text THEN RAISE; END IF;
    END;
    BEGIN
      PERFORM pg_temp.qa_issue_ticket('REGULER',night_att,-1,TIMESTAMPTZ '2100-01-01 00:30+07');
      RAISE EXCEPTION 'FAIL: incorrect counter accepted';
    EXCEPTION WHEN raise_exception THEN IF SQLERRM<>error_text THEN RAISE; END IF;
    END;
    UPDATE sirasa.attendances SET availability='ISTIRAHAT' WHERE id=night_att;
    BEGIN
      PERFORM pg_temp.qa_issue_ticket('REGULER',night_att,counter_id_qa,TIMESTAMPTZ '2100-01-01 01:00+07');
      RAISE EXCEPTION 'FAIL: unavailable operator accepted';
    EXCEPTION WHEN raise_exception THEN IF SQLERRM<>error_text THEN RAISE; END IF;
    END;
    UPDATE sirasa.attendances SET availability='AKTIF' WHERE id=night_att;
    UPDATE sirasa.attendances SET checked_out_at=TIMESTAMPTZ '2100-01-01 01:30+07' WHERE id=night_att;
    BEGIN
      PERFORM pg_temp.qa_issue_ticket('REGULER',night_att,counter_id_qa,TIMESTAMPTZ '2100-01-01 01:45+07');
      RAISE EXCEPTION 'FAIL: checked-out operator accepted';
    EXCEPTION WHEN raise_exception THEN IF SQLERRM<>error_text THEN RAISE; END IF;
    END;
    UPDATE sirasa.attendances SET checked_out_at=NULL WHERE id=night_att;
    UPDATE sirasa.daily_shifts SET status='DITUTUP' WHERE id=night_daily;
    BEGIN
      PERFORM pg_temp.qa_issue_ticket('REGULER',night_att,counter_id_qa,TIMESTAMPTZ '2100-01-01 02:00+07');
      RAISE EXCEPTION 'FAIL: closed snapshot accepted';
    EXCEPTION WHEN raise_exception THEN IF SQLERRM<>error_text THEN RAISE; END IF;
    END;
    SELECT * INTO STRICT t FROM pg_temp.qa_issue_ticket('REGULER',morning_att,counter_id_qa,TIMESTAMPTZ '2100-01-01 06:30+07');
    IF t.service_date<>d+1 OR t.daily_number<>1 THEN RAISE EXCEPTION 'FAIL: next shift sequence'; END IF;
    IF (SELECT last_number FROM sirasa.daily_ticket_sequences WHERE service_date=d) IS DISTINCT FROM 3
      OR (SELECT last_number FROM sirasa.daily_ticket_sequences WHERE service_date=d+1) IS DISTINCT FROM 1
      OR (SELECT count(*) FROM sirasa.tickets x JOIN sirasa.queue_entries qe ON qe.ticket_id=x.id WHERE x.service_date IN (d,d+1) AND qe.stage='LOKET')<>4 THEN
       RAISE EXCEPTION 'FAIL: sequence/queue trigger inconsistent';
    END IF;
    RAISE NOTICE 'PASS: midnight and year boundary, shared sequence, next day reset, four queue entries, invalid attempts denied';
END;
$tests$;
SELECT 'QA selesai; seluruh DDL dan data fixture dibatalkan' AS result;
ROLLBACK;
