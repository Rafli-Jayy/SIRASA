-- SIRASA / SCHEDULE-DEMAND-001B: tambahkan penyimpanan kebutuhan operasional.
-- KANDIDAT: JANGAN DIJALANKAN sebelum metadata lokal diperiksa dan backup tersedia.
-- TIDAK ADA DROP / RESET / TRUNCATE / MODIFIKASI DATA JADWAL-PASIEN.
-- Kebutuhan: PostgreSQL dengan extension btree_gist SUDAH TERPASANG (tidak dibuat skrip ini).
-- Jalankan keseluruhan file pada database yang tepat. Semua DDL atomik.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '30s';

DO $preflight$
DECLARE
    obj text;
BEGIN
    IF current_database() IS NULL OR to_regnamespace('sirasa') IS NULL THEN
        RAISE EXCEPTION 'SIRASA-01B: schema sirasa tidak tersedia.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname='btree_gist') THEN
        RAISE EXCEPTION 'SIRASA-01B: extension btree_gist belum terpasang. Jangan lanjut; minta persetujuan khusus untuk dependensi ini.';
    END IF;
    FOREACH obj IN ARRAY ARRAY['users','shifts','counters','clinics','rooms',
                                'weekly_schedules','duty_assignments','attendances',
                                'clinic_sessions','activity_logs'] LOOP
        IF to_regclass('sirasa.'||obj) IS NULL THEN
            RAISE EXCEPTION 'SIRASA-01B: objek wajib sirasa.% tidak ada; batalkan migrasi.',obj;
        END IF;
    END LOOP;
    IF to_regclass('sirasa.operational_weekly_demands') IS NOT NULL OR
       to_regclass('sirasa.operational_day_overrides') IS NOT NULL THEN
        RAISE EXCEPTION 'SIRASA-01B: objek tujuan telah ada. Audit dulu; migrasi tidak otomatis mengubah tabel yang ada.';
    END IF;
END
$preflight$;

CREATE TABLE sirasa.operational_weekly_demands (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    weekday SMALLINT NOT NULL CHECK (weekday BETWEEN 1 AND 7),
    duty_type VARCHAR(16) NOT NULL CHECK (duty_type IN ('LOKET','POLI','DOKTER')),
    shift_id BIGINT NOT NULL REFERENCES sirasa.shifts(id) ON DELETE RESTRICT,
    counter_id BIGINT REFERENCES sirasa.counters(id) ON DELETE RESTRICT,
    clinic_id BIGINT REFERENCES sirasa.clinics(id) ON DELETE RESTRICT,
    room_id BIGINT REFERENCES sirasa.rooms(id) ON DELETE RESTRICT,
    needed SMALLINT NOT NULL CHECK (needed BETWEEN 1 AND 3),
    valid_from DATE NOT NULL,
    valid_until DATE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by BIGINT NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ck_operational_weekly_location CHECK (
        (duty_type='LOKET' AND counter_id IS NOT NULL AND clinic_id IS NULL AND room_id IS NULL AND needed=1) OR
        (duty_type='POLI' AND counter_id IS NULL AND clinic_id IS NOT NULL AND room_id IS NULL) OR
        (duty_type='DOKTER' AND counter_id IS NULL AND clinic_id IS NULL AND room_id IS NOT NULL AND needed=1)
    ),
    CONSTRAINT ck_operational_weekly_valid_dates CHECK (valid_until IS NULL OR valid_until >= valid_from),
    CONSTRAINT ex_operational_weekly_period EXCLUDE USING gist (
        weekday WITH =,
        duty_type WITH =,
        shift_id WITH =,
        (COALESCE(counter_id,0::bigint)) WITH =,
        (COALESCE(clinic_id,0::bigint)) WITH =,
        (COALESCE(room_id,0::bigint)) WITH =,
        (daterange(valid_from,valid_until,'[]')) WITH &&
    ) WHERE (is_active)
);
CREATE INDEX ix_operational_weekly_lookup
 ON sirasa.operational_weekly_demands (weekday,shift_id,valid_from) WHERE is_active;

CREATE TABLE sirasa.operational_day_overrides (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    service_date DATE NOT NULL,
    duty_type VARCHAR(16) NOT NULL CHECK (duty_type IN ('LOKET','POLI','DOKTER')),
    shift_id BIGINT NOT NULL REFERENCES sirasa.shifts(id) ON DELETE RESTRICT,
    counter_id BIGINT REFERENCES sirasa.counters(id) ON DELETE RESTRICT,
    clinic_id BIGINT REFERENCES sirasa.clinics(id) ON DELETE RESTRICT,
    room_id BIGINT REFERENCES sirasa.rooms(id) ON DELETE RESTRICT,
    needed SMALLINT NOT NULL CHECK (needed BETWEEN 0 AND 3),
    change_note VARCHAR(200) NOT NULL CHECK (char_length(btrim(change_note)) BETWEEN 3 AND 200),
    created_by BIGINT NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ck_operational_override_location CHECK (
        (duty_type='LOKET' AND counter_id IS NOT NULL AND clinic_id IS NULL AND room_id IS NULL AND needed IN (0,1)) OR
        (duty_type='POLI' AND counter_id IS NULL AND clinic_id IS NOT NULL AND room_id IS NULL) OR
        (duty_type='DOKTER' AND counter_id IS NULL AND clinic_id IS NULL AND room_id IS NOT NULL AND needed IN (0,1))
    )
);
CREATE UNIQUE INDEX uq_operational_day_slot ON sirasa.operational_day_overrides
 (service_date,duty_type,shift_id,
  (COALESCE(counter_id,0::bigint)),(COALESCE(clinic_id,0::bigint)),(COALESCE(room_id,0::bigint)));
CREATE INDEX ix_operational_override_date
 ON sirasa.operational_day_overrides (service_date,shift_id);

COMMIT;
