-- DEV-023. Jalankan sebagai pemilik schema sirasa setelah backup, saat aplikasi berhenti.
BEGIN;
CREATE TABLE IF NOT EXISTS sirasa.voice_settings (
    id smallint PRIMARY KEY CHECK (id = 1),
    model_name varchar(180) NOT NULL,
    length_scale numeric(5,3) NOT NULL CHECK (length_scale BETWEEN 0.5 AND 2.0),
    volume smallint NOT NULL CHECK (volume BETWEEN 0 AND 100),
    version bigint NOT NULL DEFAULT 1 CHECK (version > 0),
    updated_by bigint REFERENCES sirasa.users(id) ON DELETE SET NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS sirasa.voice_test_requests (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    requested_by bigint NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    model_name varchar(180) NOT NULL,
    length_scale numeric(5,3) NOT NULL CHECK (length_scale BETWEEN 0.5 AND 2.0),
    volume smallint NOT NULL CHECK (volume BETWEEN 0 AND 100),
    state varchar(14) NOT NULL DEFAULT 'MENUNGGU' CHECK (state IN ('MENUNGGU','DIPROSES','DIPUTAR','GAGAL','DILEWATI')),
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    failure_note text
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_voice_one_test ON sirasa.voice_test_requests ((1))
    WHERE state IN ('MENUNGGU','DIPROSES');
ALTER TABLE sirasa.display_terminals ADD COLUMN IF NOT EXISTS voice_runtime jsonb;
COMMIT;
