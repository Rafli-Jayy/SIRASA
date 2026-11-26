-- DRAF: hanya DB UJI setelah persetujuan dan uji seluruh reader. Jangan jalankan di DB demo.
BEGIN;
SET LOCAL lock_timeout='5s';
LOCK TABLE sirasa.daily_shifts IN ACCESS EXCLUSIVE MODE;
DO $check$
BEGIN
    IF current_database() <> 'sirasa_db' THEN RAISE EXCEPTION 'Pilih sirasa_db'; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.guard_daily_shift_01g2a()') AND md5(btrim(regexp_replace(prosrc,'[[:space:]]+',' ','g')))='6afec6d94830176635527fb3a7c34e06') THEN RAISE EXCEPTION 'Trigger 01G2A berbeda'; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') AND md5(btrim(regexp_replace(prosrc,'[[:space:]]+',' ','g')))='64e09bce34eda17b76e596e8af8ceac3') THEN RAISE EXCEPTION '004B3 effective_shift_window_004b3 belum sesuai baseline'; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.available_clinic_slots(bigint)') AND md5(btrim(regexp_replace(prosrc,'[[:space:]]+',' ','g')))='aa2aa047091567dc1a199f690b94be6e') THEN RAISE EXCEPTION '004B3 available_clinic_slots belum sesuai baseline'; END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE oid=to_regprocedure('sirasa.issue_counter_ticket(character varying,bigint,bigint)') AND md5(btrim(regexp_replace(prosrc,'[[:space:]]+',' ','g')))='e457fce42d089c5045d58e1540c56714') THEN RAISE EXCEPTION '004B3 issue_counter_ticket belum sesuai baseline'; END IF;
END;
$check$;
CREATE OR REPLACE FUNCTION sirasa.guard_daily_shift_01g2a() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog, sirasa AS $body$
DECLARE p sirasa.scheduling_periods%ROWTYPE;
        m sirasa.shifts%ROWTYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        SELECT * INTO p FROM sirasa.scheduling_periods WHERE id = OLD.period_id FOR UPDATE;
        IF OLD.shift_index IS NOT NULL OR p.status = 'PUBLISHED' THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: shift berindeks atau terbit tidak boleh dihapus.';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.id IS DISTINCT FROM OLD.id OR NEW.period_id IS DISTINCT FROM OLD.period_id
           OR NEW.shift_id IS DISTINCT FROM OLD.shift_id OR NEW.work_date IS DISTINCT FROM OLD.work_date
           OR NEW.created_by IS DISTINCT FROM OLD.created_by OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: identitas shift dan metadata penciptaan tidak boleh berubah.';
        END IF;
        IF OLD.shift_index IS NOT NULL AND NEW.shift_index IS DISTINCT FROM OLD.shift_index THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: indeks yang sudah ditetapkan tidak boleh berubah.';
        END IF;
        IF NEW.start_time IS DISTINCT FROM OLD.start_time OR NEW.end_time IS DISTINCT FROM OLD.end_time THEN
            IF OLD.status <> 'TERBUKA' OR NEW.status <> 'TERBUKA'
               OR NEW.shift_index IS DISTINCT FROM OLD.shift_index
               OR (clock_timestamp() AT TIME ZONE 'Asia/Jakarta') > OLD.work_date + LEAST(OLD.start_time,NEW.start_time) - INTERVAL '3 hours'
               OR EXISTS (SELECT 1 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
                   WHERE d.work_date=OLD.work_date AND d.shift_id=OLD.shift_id)
               OR EXISTS (SELECT 1 FROM sirasa.clinic_sessions c WHERE c.service_date=OLD.work_date AND c.shift_id=OLD.shift_id)
               OR EXISTS (SELECT 1 FROM sirasa.tickets t WHERE t.service_date=OLD.work_date) THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Edit jam tidak diizinkan: status, indeks, cutoff atau aktivitas pelayanan.';
            END IF;
        END IF;
    END IF;
    -- Serialize child validation with changes to publication state of the parent.
    SELECT * INTO p FROM sirasa.scheduling_periods WHERE id = NEW.period_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '23503', MESSAGE = '01G2A: periode tidak ditemukan.';
    END IF;
    IF NEW.work_date NOT BETWEEN p.week_start AND p.week_end THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: tanggal shift di luar periode.';
    END IF;
    IF p.status = 'PUBLISHED' AND (NEW.shift_index IS NULL OR NEW.work_date < p.published_from) THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: shift terbit memerlukan indeks dan tanggal dalam cakupan publikasi.';
    END IF;
    IF TG_OP = 'INSERT' THEN
        PERFORM sirasa.require_schedule_admin_01g2a(NEW.created_by);
        SELECT * INTO m FROM sirasa.shifts WHERE id = NEW.shift_id FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION USING ERRCODE = '23503', MESSAGE = '01G2A: master shift tidak ditemukan.';
        END IF;
        IF NOT m.is_active OR NEW.start_time IS DISTINCT FROM m.start_time OR NEW.end_time IS DISTINCT FROM m.end_time THEN
            RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = '01G2A: snapshot awal harus sama dengan master shift aktif.';
        END IF;
        NEW.created_at := clock_timestamp();
    END IF;
    RETURN NEW;
END;
$body$;
COMMENT ON FUNCTION sirasa.guard_daily_shift_01g2a() IS 'SIRASA daily time edit 001';
COMMIT;
