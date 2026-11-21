-- DEV-023B-02. Backup lebih dahulu, hentikan semua aplikasi/worker.
BEGIN;
ALTER TABLE sirasa.voice_settings ADD COLUMN IF NOT EXISTS engine_name varchar(12) NOT NULL DEFAULT 'piper' CHECK (engine_name IN ('piper','pocket'));
ALTER TABLE sirasa.voice_settings ADD COLUMN IF NOT EXISTS engine_options jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(engine_options)='object');
ALTER TABLE sirasa.voice_test_requests ADD COLUMN IF NOT EXISTS engine_name varchar(12) NOT NULL DEFAULT 'piper' CHECK (engine_name IN ('piper','pocket'));
ALTER TABLE sirasa.voice_test_requests ADD COLUMN IF NOT EXISTS engine_options jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(engine_options)='object');
COMMIT;
