-- EXPERIMENT ONLY. Execute whole file on isolated restored sirasa_24h_test.
-- Do not rename production. No COMMIT; all changes discarded.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
DO $guard$
BEGIN
    IF current_database() <> 'sirasa_24h_test' THEN
        RAISE EXCEPTION 'Gunakan salinan database sirasa_24h_test, bukan database operasional.';
    END IF;
    IF current_setting('server_version_num')::integer < 140000
       OR NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname='btree_gist')
       OR to_regclass('sirasa.daily_shifts') IS NULL
       OR to_regclass('sirasa.routine_service_policy_shifts') IS NULL THEN
        RAISE EXCEPTION 'Prasyarat PostgreSQL 14+, btree_gist, 01G2A dan 002A belum tersedia.';
    END IF;
END;
$guard$;
LOCK TABLE sirasa.shifts, sirasa.daily_shifts, sirasa.routine_service_policy_shifts IN ACCESS EXCLUSIVE MODE;

-- Same day if end > start, following day if end < start. End+30min enforces gap.
-- Equal endpoints are rejected by table CHECK; Python time cannot represent 24:00.
CREATE FUNCTION sirasa.daily_gap_range_24h_001(d date, s time without time zone, e time without time zone)
RETURNS tsrange LANGUAGE sql IMMUTABLE STRICT SET search_path TO pg_catalog AS $$
    SELECT tsrange(d+s, d+e+CASE WHEN e<s THEN interval '1 day' ELSE interval '0' END+interval '30 minutes', '[)');
$$;

-- Normalize each weekly shift to a fixed ISO Monday-to-Monday reference.
-- A range reaching next Monday is split at the boundary and wrapped into the
-- start of the same reference week. The multirange can overlap Sunday/Monday
-- neighbors as well as same-day ones. Half-open boundaries allow exactly 30min.
CREATE FUNCTION sirasa.weekly_gap_range_24h_001(w smallint, s time without time zone, e time without time zone)
RETURNS tsmultirange LANGUAGE sql IMMUTABLE STRICT SET search_path TO pg_catalog AS $$
    WITH limits AS (
        SELECT timestamp '2000-01-03 00:00' AS lo, timestamp '2000-01-10 00:00' AS hi,
               (date '2000-01-03'+(w::integer-1))+s AS a,
               (date '2000-01-03'+(w::integer-1))+e
                   +CASE WHEN e<s THEN interval '1 day' ELSE interval '0' END+interval '30 minutes' AS b
    )
    SELECT CASE WHEN b<=hi THEN tsmultirange(tsrange(a,b,'[)'))
                ELSE tsmultirange(tsrange(a,hi,'[)'), tsrange(lo,b-interval '7 days','[)')) END
    FROM limits;
$$;

-- Require the known constraints and find the generated routine CHECK name.
DO $constraints$
DECLARE routine_checks text[];
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='sirasa.shifts'::regclass
                   AND conname='shifts_check' AND contype='c' AND pg_get_constraintdef(oid) LIKE '%start_time < end_time%')
       OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='sirasa.daily_shifts'::regclass
                   AND conname='ck_daily_shift_hours' AND contype='c' AND pg_get_constraintdef(oid) LIKE '%07:00%' AND pg_get_constraintdef(oid) LIKE '%21:30%') THEN
        RAISE EXCEPTION 'Constraint jam berbeda dari baseline; audit schema sebelum mencoba.';
    END IF;
    SELECT array_agg(conname::text) INTO routine_checks FROM pg_constraint
    WHERE conrelid='sirasa.routine_service_policy_shifts'::regclass AND contype='c'
      AND pg_get_constraintdef(oid) LIKE '%07:00%' AND pg_get_constraintdef(oid) LIKE '%21:30%'
      AND pg_get_constraintdef(oid) LIKE '%start_time < end_time%';
    IF coalesce(cardinality(routine_checks),0) <> 1 THEN
        RAISE EXCEPTION 'Constraint jam rutin tidak cocok dengan baseline.';
    END IF;
    EXECUTE format('ALTER TABLE sirasa.routine_service_policy_shifts DROP CONSTRAINT %I',routine_checks[1]);
END;
$constraints$;
ALTER TABLE sirasa.shifts DROP CONSTRAINT shifts_check,
    ADD CONSTRAINT shifts_check_24h_001 CHECK (start_time<>end_time AND start_time<time '24:00' AND end_time<time '24:00');
ALTER TABLE sirasa.daily_shifts DROP CONSTRAINT ex_daily_shift_open_gap, DROP CONSTRAINT ck_daily_shift_hours,
    ADD CONSTRAINT ck_daily_shift_hours_24h_001 CHECK (start_time<>end_time AND start_time<time '24:00' AND end_time<time '24:00'),
    ADD CONSTRAINT ex_daily_shift_open_gap_24h_001 EXCLUDE USING gist
        ((sirasa.daily_gap_range_24h_001(work_date,start_time,end_time)) WITH &&) WHERE (status='TERBUKA');
ALTER TABLE sirasa.routine_service_policy_shifts DROP CONSTRAINT ex_routine_shift_gap_002,
    ADD CONSTRAINT ck_routine_shift_hours_24h_001 CHECK (start_time<>end_time AND start_time<time '24:00' AND end_time<time '24:00'),
    ADD CONSTRAINT ex_routine_shift_gap_24h_001 EXCLUDE USING gist
        (policy_id WITH =, (sirasa.weekly_gap_range_24h_001(weekday,start_time,end_time)) WITH &&);

-- Exercise the same constraints without inserting any real staff or schedules.
CREATE TEMP TABLE test_daily_24h (d date NOT NULL, s time NOT NULL, e time NOT NULL, active boolean NOT NULL,
    CHECK (s<>e AND s<time '24:00' AND e<time '24:00'),
    EXCLUDE USING gist ((sirasa.daily_gap_range_24h_001(d,s,e)) WITH &&) WHERE (active)) ON COMMIT DROP;
CREATE TEMP TABLE test_week_24h (policy_id bigint NOT NULL, w smallint NOT NULL CHECK (w BETWEEN 1 AND 7), s time NOT NULL, e time NOT NULL,
    CHECK (s<>e AND s<time '24:00' AND e<time '24:00'),
    EXCLUDE USING gist (policy_id WITH =, (sirasa.weekly_gap_range_24h_001(w,s,e)) WITH &&)) ON COMMIT DROP;
DO $tests$
BEGIN
    INSERT INTO test_daily_24h VALUES ('2030-12-31','22:00','06:00',true), ('2031-01-01','06:30','12:00',true);
    BEGIN
        INSERT INTO test_daily_24h VALUES ('2031-01-01','05:00','05:30',true);
        RAISE EXCEPTION 'FAIL: overlap lintas tahun diterima';
    EXCEPTION WHEN exclusion_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO test_daily_24h VALUES ('2031-01-01','06:00','06:20',true);
        RAISE EXCEPTION 'FAIL: gap kurang dari 30 menit diterima';
    EXCEPTION WHEN exclusion_violation THEN NULL;
    END;
    INSERT INTO test_daily_24h VALUES ('2031-01-01','05:00','05:30',false);
    BEGIN
        INSERT INTO test_daily_24h VALUES ('2031-01-02','07:00','07:00',true);
        RAISE EXCEPTION 'FAIL: jam sama diterima';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO test_daily_24h VALUES ('2031-01-02','22:00','24:00',true);
        RAISE EXCEPTION 'FAIL: 24:00 tidak kompatibel Python';
    EXCEPTION WHEN check_violation THEN NULL;
    END;
    INSERT INTO test_week_24h VALUES (1,7,'22:00','06:00'), (1,1,'06:30','10:00');
    BEGIN
        INSERT INTO test_week_24h VALUES (1,1,'01:00','03:00');
        RAISE EXCEPTION 'FAIL: konflik Minggu-Senin diterima';
    EXCEPTION WHEN exclusion_violation THEN NULL;
    END;
    BEGIN
        INSERT INTO test_week_24h VALUES (1,7,'21:00','21:45');
        RAISE EXCEPTION 'FAIL: gap Minggu kurang dari 30 menit diterima';
    EXCEPTION WHEN exclusion_violation THEN NULL;
    END;
    INSERT INTO test_week_24h VALUES (2,1,'00:00','23:59');
    BEGIN
        INSERT INTO test_week_24h VALUES (2,2,'00:00','04:00');
        RAISE EXCEPTION 'FAIL: gap lintas tanggal diterima';
    EXCEPTION WHEN exclusion_violation THEN NULL;
    END;
    INSERT INTO test_week_24h VALUES (3,1,'00:00','04:00');
    RAISE NOTICE 'PASS: interval lintas hari, 30 menit, Minggu-Senin, master berbeda versi, jam invalid dan shift tertutup.';
END;
$tests$;
SELECT 'Uji constraint selesai; tidak ada perubahan permanen' AS result;
ROLLBACK;
