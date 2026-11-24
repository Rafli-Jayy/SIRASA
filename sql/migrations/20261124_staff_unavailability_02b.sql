-- SIRASA / STAFF-AVAIL-02B / KANDIDAT MIGRASI
-- HANYA buat tabel pengecualian ketersediaan. Tidak mengubah jadwal, antrean, pasien.
-- MANUAL: periksa metadata, backup, dapatkan persetujuan skema, lalu jalankan SEKALI.
-- PostgreSQL membutuhkan btree_gist yang SUDAH terpasang. Tidak membuat extension.
-- Waktu mulai/akhir bertipe TIMESTAMP TANPA TIME ZONE, ditafsirkan sebagai WIB.

BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '30s';

DO $preflight$
DECLARE required_name text;
BEGIN
    IF current_database() IS NULL OR to_regnamespace('sirasa') IS NULL THEN
        RAISE EXCEPTION 'SIRASA-02B: schema sirasa tidak ditemukan.';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname='btree_gist') THEN
        RAISE EXCEPTION 'SIRASA-02B: extension btree_gist belum aktif.';
    END IF;
    FOREACH required_name IN ARRAY ARRAY[
      'users', 'shifts', 'duty_assignments', 'attendances', 'activity_logs',
      'operational_weekly_demands', 'operational_day_overrides'] LOOP
        IF to_regclass('sirasa.' || required_name) IS NULL THEN
            RAISE EXCEPTION 'SIRASA-02B: objek wajib sirasa.% belum ada.', required_name;
        END IF;
    END LOOP;
    IF to_regclass('sirasa.staff_unavailability') IS NOT NULL THEN
        RAISE EXCEPTION 'SIRASA-02B: tabel tujuan sudah ada; audit sebelum mengulang migrasi.';
    END IF;
END
$preflight$;

CREATE TABLE sirasa.staff_unavailability (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    staff_user_id BIGINT NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    starts_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    ends_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    recorded_by BIGINT NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    revoked_at TIMESTAMPTZ,
    revoked_by BIGINT REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    CONSTRAINT ck_staff_unavailability_period CHECK (
        starts_at < ends_at AND ends_at <= starts_at + INTERVAL '31 days'
    ),
    CONSTRAINT ck_staff_unavailability_revocation CHECK (
        (revoked_at IS NULL AND revoked_by IS NULL) OR
        (revoked_at IS NOT NULL AND revoked_by IS NOT NULL)
    ),
    -- Setengah-terbuka [mulai, akhir): 07:00-12:00 tidak bentrok 12:00-16:00.
    -- Cegah pengecualian aktif yang tumpang tindih untuk petugas sama.
    CONSTRAINT ex_staff_unavailability_active_period EXCLUDE USING gist (
        staff_user_id WITH =,
        tsrange(starts_at, ends_at, '[)') WITH &&
    ) WHERE (revoked_at IS NULL)
);

CREATE INDEX ix_staff_unavailability_active_lookup
    ON sirasa.staff_unavailability (starts_at, ends_at)
    WHERE revoked_at IS NULL;

CREATE INDEX ix_staff_unavailability_staff
    ON sirasa.staff_unavailability (staff_user_id, starts_at)
    WHERE revoked_at IS NULL;

COMMIT;
