-- Integration smoke test. Uses unused real master IDs without editing master data.
-- Run the ENTIRE file, after successful migration, in pgAdmin. Never commit it.
BEGIN;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='30s';
DO $test$
DECLARE
    d bigint; a bigint; c bigint; c2 bigint; non_doctor bigint;
    stamp timestamptz;
BEGIN
    IF current_database() <> 'sirasa_db' THEN
        RAISE EXCEPTION '01E1 test: pilih sirasa_db.';
    END IF;
    SELECT id INTO a FROM sirasa.users WHERE role='ADMIN' AND is_active ORDER BY id LIMIT 1;
    SELECT id INTO non_doctor FROM sirasa.users WHERE role='LOKET' AND is_active ORDER BY id LIMIT 1;
    SELECT u.id INTO d FROM sirasa.users u
    WHERE u.role='DOKTER' AND u.is_active AND 2 <= (
        SELECT count(*) FROM sirasa.clinics cl WHERE cl.is_active
        AND NOT EXISTS (SELECT 1 FROM sirasa.doctor_clinic_eligibility e
                        WHERE e.doctor_user_id=u.id AND e.clinic_id=cl.id)
    ) ORDER BY u.id LIMIT 1;
    SELECT cl.id INTO c FROM sirasa.clinics cl WHERE cl.is_active AND NOT EXISTS (
        SELECT 1 FROM sirasa.doctor_clinic_eligibility e WHERE e.doctor_user_id=d AND e.clinic_id=cl.id
    ) ORDER BY cl.id LIMIT 1;
    SELECT cl.id INTO c2 FROM sirasa.clinics cl WHERE cl.is_active AND cl.id<>c AND NOT EXISTS (
        SELECT 1 FROM sirasa.doctor_clinic_eligibility e WHERE e.doctor_user_id=d AND e.clinic_id=cl.id
    ) ORDER BY cl.id LIMIT 1;
    IF a IS NULL OR d IS NULL OR c IS NULL OR c2 IS NULL OR non_doctor IS NULL THEN
        RAISE EXCEPTION '01E1 test: butuh Admin, Loket, dokter aktif dan dua Poli aktif dengan pasangan belum terpetakan.';
    END IF;
    INSERT INTO sirasa.doctor_clinic_eligibility (doctor_user_id, clinic_id, created_by)
    VALUES (d,c,a),(d,c2,a);
    RAISE NOTICE 'PASS 1: dokter dapat memiliki dua Poli.';

    BEGIN
        INSERT INTO sirasa.doctor_clinic_eligibility (doctor_user_id,clinic_id,created_by) VALUES (d,c,a);
        RAISE EXCEPTION 'FAIL: pasangan duplikat diterima.';
    EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'PASS 2: pasangan duplikat ditolak.';
    END;

    BEGIN
        INSERT INTO sirasa.doctor_clinic_eligibility (doctor_user_id,clinic_id,created_by) VALUES (non_doctor,c,a);
        RAISE EXCEPTION 'FAIL: role LOKET diterima.';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 3: role selain DOKTER ditolak.';
    END;

    BEGIN
        INSERT INTO sirasa.doctor_clinic_eligibility (doctor_user_id,clinic_id,created_by) VALUES (d,c,non_doctor);
        RAISE EXCEPTION 'FAIL: created_by bukan Admin diterima.';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 4: created_by non-Admin ditolak.';
    END;

    SELECT created_at INTO stamp FROM sirasa.doctor_clinic_eligibility WHERE doctor_user_id=d AND clinic_id=c;
    UPDATE sirasa.doctor_clinic_eligibility SET is_active=FALSE WHERE doctor_user_id=d AND clinic_id=c;
    IF NOT EXISTS (SELECT 1 FROM sirasa.doctor_clinic_eligibility WHERE doctor_user_id=d AND clinic_id=c
                    AND NOT is_active AND created_at=stamp AND updated_at>=stamp) THEN
        RAISE EXCEPTION 'FAIL: status nonaktif atau metadata salah.';
    END IF;
    RAISE NOTICE 'PASS 5: nonaktif tanpa menghapus relasi.';
    UPDATE sirasa.doctor_clinic_eligibility SET is_active=TRUE WHERE doctor_user_id=d AND clinic_id=c;
    IF NOT EXISTS (SELECT 1 FROM sirasa.doctor_clinic_eligibility WHERE doctor_user_id=d AND clinic_id=c AND is_active) THEN
        RAISE EXCEPTION 'FAIL: aktivasi ulang tidak tersimpan.';
    END IF;
    RAISE NOTICE 'PASS 6: aktivasi ulang.';
    BEGIN
        UPDATE sirasa.doctor_clinic_eligibility SET created_at=stamp - interval '1 day'
        WHERE doctor_user_id=d AND clinic_id=c;
        RAISE EXCEPTION 'FAIL: metadata pembuatan dapat diubah.';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 7: metadata pembuatan dilindungi.';
    END;
    RAISE NOTICE '01E1: 7 pemeriksaan lulus; ROLLBACK berikutnya membatalkan seluruh data uji.';
END;
$test$;
ROLLBACK;
