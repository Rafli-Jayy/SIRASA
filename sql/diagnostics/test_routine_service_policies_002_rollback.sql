-- Test in explicit transaction. No operational assignments are made.
BEGIN;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='60s';
DO $$
DECLARE a BIGINT; b BIGINT; p BIGINT; p2 BIGINT; s1 BIGINT; s2 BIGINT; s3 BIGINT;
        d DATE := (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date + 100;
        suffix TEXT := txid_current()::text;
BEGIN
    SELECT id INTO STRICT a FROM sirasa.users WHERE role='ADMIN' AND is_active ORDER BY id LIMIT 1;
    SELECT id INTO STRICT b FROM sirasa.users WHERE role<>'ADMIN' AND is_active ORDER BY id LIMIT 1;
    WHILE EXISTS (SELECT 1 FROM sirasa.routine_service_policies WHERE effective_from IN (d,d+1,d+2)) LOOP d:=d+3; END LOOP;
    INSERT INTO sirasa.shifts(name,start_time,end_time,is_active) VALUES ('QA002 A '||suffix,'07:00','12:00',TRUE) RETURNING id INTO s1;
    INSERT INTO sirasa.shifts(name,start_time,end_time,is_active) VALUES ('QA002 B '||suffix,'12:00','17:00',TRUE) RETURNING id INTO s2;
    INSERT INTO sirasa.shifts(name,start_time,end_time,is_active) VALUES ('QA002 C '||suffix,'12:30','17:00',TRUE) RETURNING id INTO s3;
    BEGIN
        INSERT INTO sirasa.routine_service_policies(effective_from,created_by) VALUES(d,b);
        RAISE EXCEPTION 'FAIL 01: non-admin accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 01: non-ADMIN ditolak'; END;
    BEGIN
        INSERT INTO sirasa.routine_service_policies(effective_from,created_by) VALUES((clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date,a);
        RAISE EXCEPTION 'FAIL 02: current date accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 02: tanggal berlaku harus mendatang'; END;
    INSERT INTO sirasa.routine_service_policies(effective_from,created_by) VALUES(d,a) RETURNING id INTO p;
    BEGIN
        UPDATE sirasa.routine_service_policies SET sealed_at=clock_timestamp() WHERE id=p;
        RAISE EXCEPTION 'FAIL 03: empty policy sealed';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 03: versi kosong ditolak'; END;
    INSERT INTO sirasa.routine_service_policy_shifts VALUES(p,1,s1,'07:00','12:00');
    BEGIN
        INSERT INTO sirasa.routine_service_policy_shifts VALUES(p,1,s2,'12:00','17:00');
        RAISE EXCEPTION 'FAIL 04: zero gap accepted';
    EXCEPTION WHEN exclusion_violation THEN RAISE NOTICE 'PASS 04: jeda nol ditolak'; END;
    INSERT INTO sirasa.routine_service_policy_shifts VALUES(p,1,s3,'12:30','17:00');
    RAISE NOTICE 'PASS 05: jeda tepat 30 menit diterima';
    INSERT INTO sirasa.routine_service_policy_shifts VALUES(p,6,s1,'07:00','12:00');
    RAISE NOTICE 'PASS 06: pilihan Sabtu berbeda diterima';
    BEGIN
        INSERT INTO sirasa.routine_service_policy_shifts VALUES(p,2,s1,'07:30','12:00');
        RAISE EXCEPTION 'FAIL 07: wrong snapshot accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 07: snapshot berbeda ditolak'; END;
    UPDATE sirasa.routine_service_policies SET sealed_at=clock_timestamp() WHERE id=p;
    BEGIN
        INSERT INTO sirasa.routine_service_policy_shifts VALUES(p,2,s1,'07:00','12:00');
        RAISE EXCEPTION 'FAIL 08: sealed child insert accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 08: versi tersegel tidak bisa ditambah'; END;
    BEGIN
        UPDATE sirasa.routine_service_policies SET effective_from=d+2 WHERE id=p;
        RAISE EXCEPTION 'FAIL 09: sealed policy changed';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 09: versi tersegel tidak bisa diubah'; END;
    BEGIN
        INSERT INTO sirasa.routine_service_policies(effective_from,created_by) VALUES(d,a);
        RAISE EXCEPTION 'FAIL 10: duplicate date accepted';
    EXCEPTION WHEN unique_violation THEN RAISE NOTICE 'PASS 10: tanggal versi duplikat ditolak'; END;
    BEGIN
        INSERT INTO sirasa.routine_service_policies(effective_from,created_by) VALUES(d+1,a) RETURNING id INTO p2;
        SET CONSTRAINTS sirasa.require_sealed_routine_002 IMMEDIATE;
        RAISE EXCEPTION 'FAIL 11: unsealed version accepted';
    EXCEPTION WHEN check_violation THEN RAISE NOTICE 'PASS 11: versi belum tersegel tidak boleh commit'; END;
    RAISE NOTICE 'ROUTINE-002A: 11 kasus lulus; fixture dibatalkan oleh ROLLBACK.';
END $$;
SET CONSTRAINTS ALL IMMEDIATE;
ROLLBACK;
