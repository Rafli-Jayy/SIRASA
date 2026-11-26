-- Read-only; no patient records, no fixture writes. Run on sirasa_db after migration.
BEGIN READ ONLY;
DO $check$
DECLARE n bigint;
BEGIN
    IF current_database() <> 'sirasa_db' THEN RAISE EXCEPTION 'Pilih sirasa_db'; END IF;
    IF to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NULL THEN
        RAISE EXCEPTION 'Migrasi 004B3 belum terpasang';
    END IF;
    SELECT count(*) INTO n FROM sirasa.daily_shifts d
        LEFT JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w ON TRUE
        WHERE w.id IS NULL OR (w.daily_shift_id,w.start_time,w.end_time,w.daily_status)
              IS DISTINCT FROM (d.id,d.start_time,d.end_time,d.status)
              OR w.starts_at IS DISTINCT FROM ((d.work_date + d.start_time) AT TIME ZONE 'Asia/Jakarta')
              OR w.ends_at IS DISTINCT FROM ((d.work_date + d.end_time) AT TIME ZONE 'Asia/Jakarta');
    IF n <> 0 THEN RAISE EXCEPTION 'FAIL: % snapshot berbeda', n; END IF;
    SELECT count(*) INTO n FROM sirasa.daily_shifts;
    RAISE NOTICE 'PASS: % snapshot harian cocok (0 berarti belum ada fixture)', n;
    SELECT count(*) INTO n FROM sirasa.duty_assignments a
      JOIN sirasa.shifts s ON s.id=a.shift_id
      LEFT JOIN sirasa.daily_shifts d ON d.work_date=a.work_date AND d.shift_id=a.shift_id
      LEFT JOIN LATERAL sirasa.effective_shift_window_004b3(a.work_date,a.shift_id) w ON TRUE
      WHERE d.id IS NULL AND (w.id,w.name,w.start_time,w.end_time,w.is_active)
             IS DISTINCT FROM (s.id,s.name,s.start_time,s.end_time,s.is_active);
    IF n <> 0 THEN RAISE EXCEPTION 'FAIL: % pembacaan legacy berbeda', n; END IF;
    SELECT count(*) INTO n FROM sirasa.duty_assignments a
        WHERE NOT EXISTS(SELECT 1 FROM sirasa.daily_shifts d WHERE d.work_date=a.work_date AND d.shift_id=a.shift_id);
    RAISE NOTICE 'PASS: % penugasan legacy cocok (0 berarti belum ada fixture)', n;
    IF EXISTS(SELECT 1 FROM sirasa.effective_shift_window_004b3(NULL::date,1::bigint)) THEN
        RAISE EXCEPTION 'FAIL: input NULL menghasilkan baris'; END IF;
    IF EXISTS(SELECT 1 FROM sirasa.effective_shift_window_004b3(current_date,NULL::bigint)) THEN
        RAISE EXCEPTION 'FAIL: input NULL menghasilkan baris'; END IF;
    IF (SELECT count(*) FROM pg_proc WHERE oid IN (to_regprocedure('sirasa.available_clinic_slots(bigint)'),to_regprocedure('sirasa.issue_counter_ticket(character varying,bigint,bigint)')) AND position('effective_shift_window_004b3' IN prosrc)>0) <> 2 THEN
        RAISE EXCEPTION 'FAIL: fungsi operasional belum menggunakan pembaca baru'; END IF;
    RAISE NOTICE 'PASS: pembaca SQL terhubung. Ini bukan uji penerbitan tiket atau transaksi pasien.';
END;
$check$;
ROLLBACK;
