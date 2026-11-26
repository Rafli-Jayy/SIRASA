-- SIRASA 01G2A. Approved additive schema foundation; no backfill.
-- Run once as schema owner on sirasa_db. No existing table is modified.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
DO $preflight$
DECLARE n text;
BEGIN
    IF current_database() <> 'sirasa_db' THEN
        RAISE EXCEPTION '01G2A: pilih database sirasa_db.';
    END IF;
    FOREACH n IN ARRAY ARRAY['users','shifts','duty_assignments','clinic_sessions',
        'operational_weekly_demands','operational_day_overrides','staff_unavailability',
        'doctor_clinic_eligibility','activity_logs'] LOOP
        IF to_regclass('sirasa.' || n) IS NULL THEN
            RAISE EXCEPTION '01G2A: prasyarat sirasa.% belum ada.', n;
        END IF;
    END LOOP;
    IF to_regclass('sirasa.scheduling_periods') IS NOT NULL OR
       to_regclass('sirasa.daily_shifts') IS NOT NULL THEN
        RAISE EXCEPTION '01G2A: objek tujuan sudah ada; verifikasi dahulu, jangan ulang migrasi.';
    END IF;
END;
$preflight$;

CREATE TABLE sirasa.scheduling_periods (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    week_start DATE NOT NULL UNIQUE,
    week_end DATE NOT NULL,
    published_from DATE,
    status VARCHAR(16) NOT NULL DEFAULT 'DRAFT',
    created_by BIGINT NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    published_by BIGINT REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    published_at TIMESTAMPTZ,
    CONSTRAINT ck_sched_period_week CHECK (
        isfinite(week_start) AND isfinite(week_end)
        AND EXTRACT(ISODOW FROM week_start) = 1 AND week_end = week_start + 6),
    CONSTRAINT ck_sched_period_status CHECK (status IN ('DRAFT','PUBLISHED')),
    CONSTRAINT ck_sched_period_publication CHECK (
        (status = 'DRAFT' AND published_from IS NULL AND published_by IS NULL AND published_at IS NULL)
        OR (status = 'PUBLISHED' AND published_from IS NOT NULL
            AND published_from BETWEEN week_start AND week_end
            AND published_by IS NOT NULL AND published_at IS NOT NULL
            AND published_at >= created_at))
);

CREATE TABLE sirasa.daily_shifts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    period_id BIGINT NOT NULL REFERENCES sirasa.scheduling_periods(id) ON DELETE RESTRICT,
    shift_id BIGINT NOT NULL REFERENCES sirasa.shifts(id) ON DELETE RESTRICT,
    work_date DATE NOT NULL,
    shift_index INTEGER,
    start_time TIME WITHOUT TIME ZONE NOT NULL,
    end_time TIME WITHOUT TIME ZONE NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'TERBUKA',
    created_by BIGINT NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT uq_daily_shift_master UNIQUE (work_date, shift_id),
    CONSTRAINT uq_daily_shift_index UNIQUE (work_date, shift_index),
    CONSTRAINT ck_daily_shift_date CHECK (isfinite(work_date)),
    CONSTRAINT ck_daily_shift_index CHECK (shift_index IS NULL OR shift_index > 0),
    CONSTRAINT ck_daily_shift_hours CHECK (start_time >= TIME '07:00' AND end_time <= TIME '21:30' AND start_time < end_time),
    CONSTRAINT ck_daily_shift_status CHECK (status IN ('TERBUKA','DITUTUP')),
    -- [start, end + 30 min) => exactly 30 minutes is allowed; closed rows retained.
    CONSTRAINT ex_daily_shift_open_gap EXCLUDE USING gist (
        (tsrange(work_date + start_time, work_date + end_time + INTERVAL '30 minutes', '[)')) WITH &&
    ) WHERE (status = 'TERBUKA')
);
CREATE INDEX ix_daily_shift_period_date ON sirasa.daily_shifts (period_id, work_date, start_time);

CREATE FUNCTION sirasa.require_schedule_admin_01g2a(p_user_id BIGINT) RETURNS void
LANGUAGE plpgsql SET search_path TO pg_catalog, sirasa AS $body$
BEGIN
    PERFORM 1 FROM sirasa.users WHERE id = p_user_id AND role = 'ADMIN' AND is_active FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: metadata pelaku harus merujuk ADMIN aktif.';
    END IF;
END;
$body$;

CREATE FUNCTION sirasa.guard_scheduling_period_01g2a() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog, sirasa AS $body$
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
$body$;

CREATE FUNCTION sirasa.guard_daily_shift_01g2a() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog, sirasa AS $body$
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
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: perubahan jam harian belum dibuka pada tahap fondasi.';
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
$body$;

CREATE TRIGGER check_scheduling_period_01g2a BEFORE INSERT OR UPDATE OR DELETE ON sirasa.scheduling_periods
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_scheduling_period_01g2a();
CREATE TRIGGER check_daily_shift_01g2a BEFORE INSERT OR UPDATE OR DELETE ON sirasa.daily_shifts
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_daily_shift_01g2a();

COMMENT ON TABLE sirasa.scheduling_periods IS '01G2A foundation only. Publishing assignments and checking completeness require later service integration.';
COMMENT ON TABLE sirasa.daily_shifts IS '01G2A snapshot; legacy date/shift_id relations unchanged. TERBUKA is plan status, not patient service readiness.';
COMMENT ON COLUMN sirasa.daily_shifts.shift_index IS 'NULL in unindexed draft; staged at publication; immutable once set. Initial ordering and append allocation implemented in 01G2B.';
COMMIT;
