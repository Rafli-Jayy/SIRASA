-- SIRASA / 01E1 — migration approved for existing sirasa_db.
-- Run as the schema owner, once, on sirasa_db; no data reset or backfill.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '30s';

DO $preflight$
DECLARE object_name text;
BEGIN
    IF current_database() <> 'sirasa_db' THEN
        RAISE EXCEPTION '01E1: pilih database sirasa_db terlebih dahulu.';
    END IF;
    FOREACH object_name IN ARRAY ARRAY['users', 'clinics', 'rooms', 'duty_assignments',
                                        'activity_logs', 'operational_weekly_demands',
                                        'operational_day_overrides', 'staff_unavailability'] LOOP
        IF to_regclass('sirasa.' || object_name) IS NULL THEN
            RAISE EXCEPTION '01E1: objek sirasa.% belum tersedia.', object_name;
        END IF;
    END LOOP;
    IF to_regclass('sirasa.doctor_clinic_eligibility') IS NOT NULL THEN
        RAISE EXCEPTION '01E1: tabel tujuan sudah ada; jalankan verifikasi, jangan ulang migrasi.';
    END IF;
END;
$preflight$;

CREATE TABLE sirasa.doctor_clinic_eligibility (
    doctor_user_id BIGINT NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    clinic_id BIGINT NOT NULL REFERENCES sirasa.clinics(id) ON DELETE RESTRICT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by BIGINT NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_doctor_clinic_eligibility PRIMARY KEY (doctor_user_id, clinic_id),
    CONSTRAINT ck_doctor_eligibility_timestamps CHECK (updated_at >= created_at)
);

CREATE INDEX ix_doctor_clinic_eligibility_active_clinic
    ON sirasa.doctor_clinic_eligibility (clinic_id, doctor_user_id)
    WHERE is_active;

CREATE FUNCTION sirasa.validate_doctor_clinic_eligibility() RETURNS trigger
LANGUAGE plpgsql
SET search_path TO pg_catalog, sirasa
AS $body$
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
$body$;

CREATE TRIGGER check_doctor_clinic_eligibility
BEFORE INSERT OR UPDATE ON sirasa.doctor_clinic_eligibility
FOR EACH ROW EXECUTE FUNCTION sirasa.validate_doctor_clinic_eligibility();

COMMENT ON TABLE sirasa.doctor_clinic_eligibility IS
    'Kualifikasi operasional dokter terhadap Poli; tidak otomatis menjadi penugasan. '
    'Service harus memeriksa akun dan Poli aktif serta otorisasi Admin saat digunakan.';
COMMIT;
