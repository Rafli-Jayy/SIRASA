-- DRAFT: do not execute until schema change is explicitly approved.
-- Requires 01G2A and ROUTINE-002A migrations; no data reset.
BEGIN;
SET LOCAL lock_timeout = '3s';
CREATE TABLE sirasa.operational_holidays (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    service_date date NOT NULL UNIQUE CHECK (isfinite(service_date)),
    reason varchar(150) NOT NULL CHECK (char_length(btrim(reason)) BETWEEN 3 AND 150),
    created_by bigint NOT NULL REFERENCES sirasa.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE FUNCTION sirasa.guard_holiday_record_001() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog, sirasa AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Hari libur tidak boleh diubah/dihapus pada versi ini.';
    END IF;
    PERFORM sirasa.require_schedule_admin_01g2a(NEW.created_by);
    IF NEW.service_date < (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
       OR EXISTS (SELECT 1 FROM sirasa.daily_shifts WHERE work_date=NEW.service_date AND status='TERBUKA')
       OR EXISTS (SELECT 1 FROM sirasa.duty_assignments WHERE work_date=NEW.service_date AND status='TERJADWAL')
       OR EXISTS (SELECT 1 FROM sirasa.operational_day_overrides WHERE service_date=NEW.service_date AND needed>0)
       OR EXISTS (SELECT 1 FROM sirasa.clinic_sessions WHERE service_date=NEW.service_date)
       OR EXISTS (SELECT 1 FROM sirasa.tickets WHERE service_date=NEW.service_date)
       OR EXISTS (SELECT 1 FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id WHERE d.work_date=NEW.service_date) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Tanggal libur memiliki jadwal/kewajiban atau telah berlalu.';
    END IF;
    NEW.created_at := clock_timestamp();
    RETURN NEW;
END;
$$;
CREATE TRIGGER check_holiday_record_001 BEFORE INSERT OR UPDATE OR DELETE ON sirasa.operational_holidays
FOR EACH ROW EXECUTE FUNCTION sirasa.guard_holiday_record_001();
-- Last line of defense for other schedule writers. Application service owns the
-- transaction and acquires existing scheduling/patient locks before setting holiday.
CREATE FUNCTION sirasa.block_holiday_schedule_001() RETURNS trigger
LANGUAGE plpgsql SET search_path TO pg_catalog, sirasa AS $$
DECLARE d date;
BEGIN
    IF TG_TABLE_NAME='daily_shifts' THEN
        IF NEW.status <> 'TERBUKA' THEN RETURN NEW; END IF;
        d := NEW.work_date;
    ELSIF TG_TABLE_NAME='duty_assignments' THEN
        IF NEW.status <> 'TERJADWAL' THEN RETURN NEW; END IF;
        d := NEW.work_date;
    ELSIF TG_TABLE_NAME='operational_day_overrides' THEN
        IF NEW.needed=0 THEN RETURN NEW; END IF;
        d := NEW.service_date;
    ELSE
        d := NEW.service_date;
    END IF;
    IF EXISTS (SELECT 1 FROM sirasa.operational_holidays WHERE service_date=d) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Tanggal sudah ditetapkan sebagai hari libur.';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER block_holiday_daily_001 BEFORE INSERT OR UPDATE ON sirasa.daily_shifts
FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_001();
CREATE TRIGGER block_holiday_duty_001 BEFORE INSERT OR UPDATE ON sirasa.duty_assignments
FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_001();
CREATE TRIGGER block_holiday_override_001 BEFORE INSERT OR UPDATE ON sirasa.operational_day_overrides
FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_001();
CREATE TRIGGER block_holiday_session_001 BEFORE INSERT OR UPDATE ON sirasa.clinic_sessions
FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_001();
CREATE TRIGGER block_holiday_ticket_001 BEFORE INSERT OR UPDATE ON sirasa.tickets
FOR EACH ROW EXECUTE FUNCTION sirasa.block_holiday_schedule_001();
COMMIT;
