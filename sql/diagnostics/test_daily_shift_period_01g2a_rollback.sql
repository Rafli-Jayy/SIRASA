-- Run after migration in sirasa_db. All fixtures are in the NEW tables only.
-- Explicit negative fixture IDs avoid advancing identity sequences; rollback at end.
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
DO $test$
DECLARE
    a BIGINT; non_admin BIGINT; w DATE; s sirasa.shifts%ROWTYPE; s2 sirasa.shifts%ROWTYPE;
    p CONSTANT BIGINT := -902001; d CONSTANT BIGINT := -902011;
BEGIN
    IF current_database() <> 'sirasa_db' THEN RAISE EXCEPTION 'Pilih sirasa_db'; END IF;
    SELECT id INTO a FROM sirasa.users WHERE role='ADMIN' AND is_active ORDER BY id LIMIT 1;
    SELECT id INTO non_admin FROM sirasa.users WHERE role <> 'ADMIN' AND is_active ORDER BY id LIMIT 1;
    SELECT * INTO s FROM sirasa.shifts WHERE is_active AND start_time >= TIME '07:00'
        AND end_time <= TIME '21:30' AND start_time < end_time ORDER BY start_time, id LIMIT 1;
    IF a IS NULL OR s.id IS NULL OR non_admin IS NULL THEN
        RAISE EXCEPTION 'Fixture perlu ADMIN aktif, non-ADMIN aktif, dan master shift aktif yang valid.';
    END IF;
    SELECT g::date INTO w FROM generate_series(
        date_trunc('week', clock_timestamp() AT TIME ZONE 'Asia/Jakarta') + INTERVAL '7 days',
        date_trunc('week', clock_timestamp() AT TIME ZONE 'Asia/Jakarta') + INTERVAL '364 days', INTERVAL '7 days') g
    WHERE NOT EXISTS (SELECT 1 FROM sirasa.scheduling_periods x WHERE x.week_start=g::date)
    ORDER BY g LIMIT 1;
    IF w IS NULL THEN RAISE EXCEPTION 'Tidak ada minggu fixture kosong.'; END IF;
    IF EXISTS (SELECT 1 FROM sirasa.scheduling_periods WHERE id IN (p,p-1)) OR
       EXISTS (SELECT 1 FROM sirasa.daily_shifts WHERE id IN (d,d-1,d-2,d-3)) THEN
        RAISE EXCEPTION 'ID fixture sudah digunakan; hentikan tes.';
    END IF;

    BEGIN
        INSERT INTO sirasa.scheduling_periods(id,week_start,week_end,created_by) OVERRIDING SYSTEM VALUE VALUES(p,w+1,w+7,a);
        RAISE EXCEPTION 'FAIL 01: awal bukan Senin diterima';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 01: periode harus Senin-Minggu'; END;
    BEGIN
        INSERT INTO sirasa.scheduling_periods(id,week_start,week_end,created_by) OVERRIDING SYSTEM VALUE VALUES(p,w,w+6,non_admin);
        RAISE EXCEPTION 'FAIL 02: non-ADMIN diterima';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 02: creator non-ADMIN ditolak'; END;
    INSERT INTO sirasa.scheduling_periods(id,week_start,week_end,created_by) OVERRIDING SYSTEM VALUE VALUES(p,w,w+6,a);
    BEGIN
        INSERT INTO sirasa.scheduling_periods(id,week_start,week_end,created_by) OVERRIDING SYSTEM VALUE VALUES(p-1,w,w+6,a);
        RAISE EXCEPTION 'FAIL 03: minggu duplikat diterima';
    EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'PASS 03: minggu duplikat ditolak'; END;
    BEGIN
        INSERT INTO sirasa.daily_shifts(id,period_id,shift_id,work_date,start_time,end_time,created_by)
            OVERRIDING SYSTEM VALUE VALUES(d,p,s.id,w+7,s.start_time,s.end_time,a);
        RAISE EXCEPTION 'FAIL 04: tanggal di luar periode diterima';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 04: tanggal di luar periode ditolak'; END;
    BEGIN
        INSERT INTO sirasa.daily_shifts(id,period_id,shift_id,work_date,start_time,end_time,created_by)
            OVERRIDING SYSTEM VALUE VALUES(d,p,s.id,w+1,TIME '00:00',TIME '01:00',a);
        RAISE EXCEPTION 'FAIL 05: snapshot tidak valid diterima';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 05: snapshot di luar jam/master ditolak'; END;
    INSERT INTO sirasa.daily_shifts(id,period_id,shift_id,work_date,start_time,end_time,created_by)
        OVERRIDING SYSTEM VALUE VALUES(d,p,s.id,w+1,s.start_time,s.end_time,a);
    BEGIN
        INSERT INTO sirasa.daily_shifts(id,period_id,shift_id,work_date,start_time,end_time,status,created_by)
            OVERRIDING SYSTEM VALUE VALUES(d-1,p,s.id,w+1,s.start_time,s.end_time,'DITUTUP',a);
        RAISE EXCEPTION 'FAIL 06: master harian duplikat diterima';
    EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'PASS 06: master harian duplikat ditolak'; END;
    BEGIN
        UPDATE sirasa.daily_shifts SET shift_index=0 WHERE id=d;
        RAISE EXCEPTION 'FAIL 07: indeks nol diterima';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 07: indeks nol ditolak'; END;
    BEGIN
        UPDATE sirasa.scheduling_periods SET status='PUBLISHED',published_from=w+1,published_by=a WHERE id=p;
        RAISE EXCEPTION 'FAIL 08: publikasi tanpa indeks diterima';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 08: publikasi tanpa indeks ditolak'; END;
    UPDATE sirasa.daily_shifts SET shift_index=1 WHERE id=d;
    BEGIN
        UPDATE sirasa.daily_shifts SET shift_index=2 WHERE id=d;
        RAISE EXCEPTION 'FAIL 09: indeks berubah';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 09: indeks permanen'; END;
    BEGIN
        UPDATE sirasa.scheduling_periods SET status='PUBLISHED',published_from=w+2,published_by=a WHERE id=p;
        RAISE EXCEPTION 'FAIL 10: shift di luar cakupan terbit diterima';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 10: cakupan publikasi tervalidasi'; END;
    BEGIN
        UPDATE sirasa.scheduling_periods SET status='PUBLISHED',published_from=w+1,published_by=non_admin WHERE id=p;
        RAISE EXCEPTION 'FAIL 11: publisher non-ADMIN diterima';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 11: publisher non-ADMIN ditolak'; END;
    UPDATE sirasa.scheduling_periods SET status='PUBLISHED',published_from=w+1,published_by=a WHERE id=p;
    IF NOT EXISTS (SELECT 1 FROM sirasa.scheduling_periods WHERE id=p AND status='PUBLISHED' AND published_at IS NOT NULL) THEN
        RAISE EXCEPTION 'FAIL 12: metadata terbit';
    END IF;
    RAISE NOTICE 'PASS 12: periode terbit dengan indeks';
    BEGIN
        UPDATE sirasa.scheduling_periods SET published_from=w WHERE id=p;
        RAISE EXCEPTION 'FAIL 13: metadata terbit berubah';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 13: metadata publikasi permanen'; END;
    BEGIN
        INSERT INTO sirasa.daily_shifts(id,period_id,shift_id,work_date,start_time,end_time,created_by)
            OVERRIDING SYSTEM VALUE VALUES(d-1,p,s.id,w+2,s.start_time,s.end_time,a);
        RAISE EXCEPTION 'FAIL 14: shift tambahan tanpa indeks diterima';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 14: shift pada periode terbit wajib berindeks'; END;
    UPDATE sirasa.daily_shifts SET status='DITUTUP' WHERE id=d;
    IF NOT EXISTS(SELECT 1 FROM sirasa.daily_shifts WHERE id=d AND shift_index=1 AND status='DITUTUP') THEN
        RAISE EXCEPTION 'FAIL 15: identitas tidak bertahan saat tutup';
    END IF;
    RAISE NOTICE 'PASS 15: penutupan mempertahankan ID dan indeks';
    BEGIN
        DELETE FROM sirasa.daily_shifts WHERE id=d;
        RAISE EXCEPTION 'FAIL 16: shift terbit bisa dihapus';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 16: penghapusan shift terbit ditolak'; END;
    BEGIN
        DELETE FROM sirasa.scheduling_periods WHERE id=p;
        RAISE EXCEPTION 'FAIL 17: periode terbit bisa dihapus';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 17: penghapusan periode terbit ditolak'; END;
    -- Optional existing master pair with overlap/insufficient gap, no master fixture writes.
    SELECT * INTO s2 FROM sirasa.shifts x WHERE x.id<>s.id AND x.is_active
      AND x.start_time>=TIME '07:00' AND x.end_time<=TIME '21:30' AND x.start_time<x.end_time
      AND w + x.start_time < w + s.end_time + INTERVAL '30 minutes'
      AND w + s.start_time < w + x.end_time + INTERVAL '30 minutes' ORDER BY x.id LIMIT 1;
    IF s2.id IS NULL THEN
        RAISE NOTICE 'SKIP 18-19: tidak ada pasangan master aktif dengan konflik/jeda kurang 30 menit.';
    ELSE
        BEGIN
            INSERT INTO sirasa.daily_shifts(id,period_id,shift_id,work_date,shift_index,start_time,end_time,status,created_by)
                OVERRIDING SYSTEM VALUE VALUES(d-1,p,s2.id,w+1,1,s2.start_time,s2.end_time,'DITUTUP',a);
            RAISE EXCEPTION 'FAIL 18: indeks duplikat diterima';
        EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'PASS 18: indeks duplikat ditolak walau shift ditutup'; END;
        UPDATE sirasa.daily_shifts SET status='TERBUKA' WHERE id=d;
        BEGIN
            INSERT INTO sirasa.daily_shifts(id,period_id,shift_id,work_date,shift_index,start_time,end_time,created_by)
                OVERRIDING SYSTEM VALUE VALUES(d-1,p,s2.id,w+1,2,s2.start_time,s2.end_time,a);
            RAISE EXCEPTION 'FAIL 19: konflik/jeda kurang 30 menit diterima';
        EXCEPTION WHEN exclusion_violation THEN RAISE NOTICE 'PASS 19: konflik/jeda kurang 30 menit ditolak'; END;
    END IF;
    RAISE NOTICE '01G2A: semua kasus yang dijalankan lulus; ROLLBACK berikut membatalkan fixture.';
END;
$test$;
ROLLBACK;
