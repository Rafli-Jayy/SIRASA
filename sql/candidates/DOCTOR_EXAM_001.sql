-- DOCTOR-EXAM-001. Run only via guarded installer; no reset or backfill.
SET LOCAL search_path=pg_catalog;
CREATE TABLE sirasa.examination_records (
 examination_id bigint PRIMARY KEY REFERENCES sirasa.examinations(id) ON DELETE RESTRICT,
 revision integer NOT NULL DEFAULT 0 CHECK (revision>=0),
 saved_mask integer NOT NULL DEFAULT 0 CHECK (saved_mask BETWEEN 0 AND 31),
 resume_step integer NOT NULL DEFAULT 1 CHECK (resume_step BETWEEN 1 AND 6),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 finalized_at timestamptz,
 chief_complaint text,
 complaint_duration text,
 additional_complaint text,
 medical_history text,
 allergy_status text,
 allergy_note text,
 medication_history text,
 weight_kg numeric(9,2),
 height_cm numeric(9,2),
 systolic integer,
 diastolic integer,
 temperature_c numeric(9,2),
 pulse integer,
 respiratory_rate integer,
 spo2 numeric(9,2),
 general_condition text,
 physical_findings text,
 additional_findings text,
 conclusion text,
 diagnosis_note text,
 additional_note text,
 action_note text,
 follow_up_kind text,
 follow_up_note text,
 CHECK (length(chief_complaint) <= 2000),
 CHECK (length(complaint_duration) <= 2000),
 CHECK (length(additional_complaint) <= 2000),
 CHECK (length(medical_history) <= 2000),
 CHECK (length(allergy_status) <= 2000),
 CHECK (length(allergy_note) <= 2000),
 CHECK (length(medication_history) <= 2000),
 CHECK (weight_kg > 0 AND weight_kg <= 9999999),
 CHECK (height_cm > 0 AND height_cm <= 9999999),
 CHECK (systolic > 0 AND systolic <= 9999999),
 CHECK (diastolic > 0 AND diastolic <= 9999999),
 CHECK (temperature_c > 0 AND temperature_c <= 9999999),
 CHECK (pulse > 0 AND pulse <= 9999999),
 CHECK (respiratory_rate > 0 AND respiratory_rate <= 9999999),
 CHECK (spo2 > 0 AND spo2 <= 100),
 CHECK (length(general_condition) <= 2000),
 CHECK (length(physical_findings) <= 2000),
 CHECK (length(additional_findings) <= 2000),
 CHECK (length(conclusion) <= 2000),
 CHECK (length(diagnosis_note) <= 2000),
 CHECK (length(additional_note) <= 2000),
 CHECK (length(action_note) <= 2000),
 CHECK (length(follow_up_kind) <= 2000),
 CHECK (length(follow_up_note) <= 2000),
 CHECK (allergy_status IN ('UNKNOWN','NONE_KNOWN','KNOWN')),
 CHECK (follow_up_kind IN ('COMPLETE','CONTROL','REFERRAL')),
 CHECK (finalized_at IS NULL OR (saved_mask=31 AND resume_step=6
    AND nullif(btrim(chief_complaint),'') IS NOT NULL
    AND nullif(btrim(conclusion),'') IS NOT NULL AND follow_up_kind IS NOT NULL
    AND (allergy_status IS DISTINCT FROM 'KNOWN' OR nullif(btrim(allergy_note),'') IS NOT NULL)
    AND ((systolic IS NULL)=(diastolic IS NULL))))
);
CREATE FUNCTION sirasa.exam_record_create_001() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 INSERT INTO sirasa.examination_records(examination_id) VALUES (NEW.id);
 RETURN NEW;
END; $f$;
CREATE TRIGGER exam_record_create_001 AFTER INSERT ON sirasa.examinations
 FOR EACH ROW EXECUTE FUNCTION sirasa.exam_record_create_001();
CREATE FUNCTION sirasa.exam_record_guard_001() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Catatan pemeriksaan tidak boleh dihapus'; END IF;
 IF TG_OP='UPDATE' THEN
   IF OLD.finalized_at IS NOT NULL OR NEW.examination_id<>OLD.examination_id OR NEW.revision<>OLD.revision+1 THEN
     RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Catatan final atau versi pemeriksaan tidak valid'; END IF;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM sirasa.examinations e WHERE e.id=NEW.examination_id AND e.ended_at IS NULL) THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Pemeriksaan tidak aktif'; END IF;
 RETURN NEW;
END; $f$;
CREATE TRIGGER exam_record_guard_001 BEFORE INSERT OR UPDATE OR DELETE ON sirasa.examination_records
 FOR EACH ROW EXECUTE FUNCTION sirasa.exam_record_guard_001();
CREATE FUNCTION sirasa.exam_record_close_guard_001() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF EXISTS (SELECT 1 FROM sirasa.examination_records r WHERE r.examination_id=OLD.id) THEN
   IF OLD.ended_at IS NOT NULL THEN
     IF NEW IS DISTINCT FROM OLD THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Pemeriksaan final tidak dapat diubah'; END IF;
   ELSIF NEW.id IS DISTINCT FROM OLD.id OR NEW.visit_id IS DISTINCT FROM OLD.visit_id OR NEW.room_id IS DISTINCT FROM OLD.room_id
     OR NEW.doctor_attendance_id IS DISTINCT FROM OLD.doctor_attendance_id OR NEW.started_at IS DISTINCT FROM OLD.started_at THEN
     RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Identitas pemeriksaan tidak dapat diubah';
   ELSIF NEW.ended_at IS NOT NULL AND (NEW.outcome IS DISTINCT FROM 'SELESAI' OR NOT EXISTS
     (SELECT 1 FROM sirasa.examination_records r WHERE r.examination_id=OLD.id AND r.finalized_at IS NOT NULL)) THEN
     RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Finalisasi catatan wajib sebelum menutup pemeriksaan';
   END IF;
 END IF;
 RETURN NEW;
END; $f$;
CREATE TRIGGER exam_record_close_guard_001 BEFORE UPDATE ON sirasa.examinations
 FOR EACH ROW EXECUTE FUNCTION sirasa.exam_record_close_guard_001();
CREATE FUNCTION sirasa.exam_record_final_guard_001() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,sirasa AS $f$
BEGIN
 IF NEW.finalized_at IS NOT NULL AND NOT EXISTS (
   SELECT 1 FROM sirasa.examinations e JOIN sirasa.visits v ON v.id=e.visit_id
   JOIN sirasa.tickets t ON t.id=v.ticket_id JOIN sirasa.queue_entries q ON q.ticket_id=t.id AND q.stage='POLI'
   WHERE e.id=NEW.examination_id AND e.ended_at IS NOT NULL AND e.outcome='SELESAI'
   AND v.status='SELESAI' AND v.ended_at IS NOT NULL AND t.final_status='SELESAI' AND t.closed_at IS NOT NULL
   AND q.status='SELESAI' AND q.closed_at IS NOT NULL AND q.claimed_room_id IS NULL
 ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Finalisasi harus menutup pemeriksaan, kunjungan, antrean dan tiket dalam transaksi yang sama'; END IF;
 RETURN NEW;
END; $f$;
CREATE CONSTRAINT TRIGGER exam_record_final_guard_001 AFTER INSERT OR UPDATE ON sirasa.examination_records
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sirasa.exam_record_final_guard_001();
