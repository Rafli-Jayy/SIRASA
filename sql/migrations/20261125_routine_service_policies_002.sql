-- ROUTINE-002A: additive foundation only. Approved ROUTINE-002 schema.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
DO $$
BEGIN
    IF current_database() <> 'sirasa_db' THEN
        RAISE EXCEPTION 'Pilih database sirasa_db.';
    END IF;
    IF to_regclass('sirasa.daily_shifts') IS NULL OR to_regclass('sirasa.scheduling_periods') IS NULL
        OR to_regprocedure('sirasa.require_schedule_admin_01g2a(bigint)') IS NULL
        OR NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'btree_gist') THEN
        RAISE EXCEPTION 'Prasyarat 01G2A/btree_gist belum tersedia.';
    END IF;
    IF to_regclass('sirasa.routine_service_policies') IS NOT NULL OR
        to_regclass('sirasa.routine_service_policy_shifts') IS NOT NULL THEN
        RAISE EXCEPTION 'Objek ROUTINE-002 sudah ada. Verifikasi sebelum melanjutkan.';
    END IF;
END $$;

CREATE TABLE sirasa.routine_service_policies (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    effective_from DATE NOT NULL UNIQUE CHECK (isfinite(effective_from)),
    created_by BIGINT NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    sealed_at TIMESTAMPTZ,
    CHECK (sealed_at IS NULL OR sealed_at >= created_at)
);

CREATE TABLE sirasa.routine_service_policy_shifts (
    policy_id BIGINT NOT NULL REFERENCES sirasa.routine_service_policies(id) ON DELETE RESTRICT,
    weekday SMALLINT NOT NULL CHECK (weekday BETWEEN 1 AND 7),
    shift_id BIGINT NOT NULL REFERENCES sirasa.shifts(id) ON DELETE RESTRICT,
    start_time TIME WITHOUT TIME ZONE NOT NULL,
    end_time TIME WITHOUT TIME ZONE NOT NULL,
    PRIMARY KEY (policy_id, weekday, shift_id),
    CHECK (start_time >= TIME '07:00' AND end_time <= TIME '21:30' AND start_time < end_time),
    CONSTRAINT ex_routine_shift_gap_002 EXCLUDE USING gist (
        policy_id WITH =, weekday WITH =,
        (tsrange(DATE '2000-01-03' + start_time,
                 DATE '2000-01-03' + end_time + INTERVAL '30 minutes', '[)')) WITH &&
    )
);
CREATE INDEX ix_routine_shift_master_002 ON sirasa.routine_service_policy_shifts(shift_id);

CREATE FUNCTION sirasa.guard_routine_policy_002() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog, sirasa AS $$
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

CREATE FUNCTION sirasa.guard_routine_policy_shift_002() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog, sirasa AS $$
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

-- A policy and all of its selections must be sealed in the SAME transaction.
-- Deferred trigger reads current state, not INSERT event's stale NEW snapshot.
CREATE FUNCTION sirasa.require_sealed_routine_002() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog, sirasa AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM sirasa.routine_service_policies p WHERE p.id=NEW.id AND p.sealed_at IS NOT NULL) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Versi pengaturan rutin wajib disegel sebelum commit.';
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER guard_routine_policy_002 BEFORE INSERT OR UPDATE OR DELETE ON sirasa.routine_service_policies
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_routine_policy_002();
CREATE TRIGGER guard_routine_policy_shift_002 BEFORE INSERT OR UPDATE OR DELETE ON sirasa.routine_service_policy_shifts
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_routine_policy_shift_002();
CREATE CONSTRAINT TRIGGER require_sealed_routine_002 AFTER INSERT ON sirasa.routine_service_policies
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sirasa.require_sealed_routine_002();
COMMENT ON TABLE sirasa.routine_service_policies IS 'ROUTINE-002A: immutable versions. Effective version is latest sealed effective_from <= target date. Not a schedule publication.';
COMMENT ON TABLE sirasa.routine_service_policy_shifts IS 'ISO weekdays 1..7; absence means no routine shift, not a global holiday. Snapshot must match active master at creation; generator must revalidate later.';
COMMIT;
