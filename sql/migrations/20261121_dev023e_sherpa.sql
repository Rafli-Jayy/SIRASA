-- DEV-023E, setelah DEV-023B-02. Backup; hentikan semua terminal dan worker.
BEGIN;
ALTER TABLE sirasa.voice_settings
    DROP CONSTRAINT IF EXISTS voice_settings_engine_name_check,
    DROP CONSTRAINT IF EXISTS voice_settings_engine_023e_check,
    ADD CONSTRAINT voice_settings_engine_023e_check CHECK (engine_name IN ('piper','pocket','sherpa'));
ALTER TABLE sirasa.voice_test_requests
    DROP CONSTRAINT IF EXISTS voice_test_requests_engine_name_check,
    DROP CONSTRAINT IF EXISTS voice_test_requests_engine_023e_check,
    ADD CONSTRAINT voice_test_requests_engine_023e_check CHECK (engine_name IN ('piper','pocket','sherpa'));
COMMIT;
