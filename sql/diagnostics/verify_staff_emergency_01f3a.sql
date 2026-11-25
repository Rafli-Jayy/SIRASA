-- Read-only; no time manipulation. Run in pgAdmin.
BEGIN READ ONLY;
-- 1. Real database-local time and today's not-started assignments.
SELECT clock_timestamp() AT TIME ZONE 'Asia/Jakarta' AS now_wib;
SELECT d.id, u.full_name, d.duty_type, d.work_date, s.name AS shift,
       s.start_time, s.end_time,
       EXISTS(SELECT 1 FROM sirasa.attendances a WHERE a.assignment_id=d.id) AS has_attendance,
       EXISTS(SELECT 1 FROM sirasa.clinic_sessions cs WHERE cs.service_date=d.work_date
         AND cs.shift_id=d.shift_id AND cs.clinic_id=COALESCE(d.clinic_id,r.clinic_id)) AS has_session
FROM sirasa.duty_assignments d
JOIN sirasa.users u ON u.id=d.user_id AND u.is_active
JOIN sirasa.shifts s ON s.id=d.shift_id
LEFT JOIN sirasa.rooms r ON r.id=d.room_id
WHERE d.status='TERJADWAL' AND d.duty_type IN ('LOKET','POLI','DOKTER')
  AND d.work_date=(clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
  AND d.work_date+s.start_time > clock_timestamp() AT TIME ZONE 'Asia/Jakarta'
ORDER BY s.start_time,d.id;
-- 2. Audit of emergency actions recorded by 01F3A and related persisted rows.
SELECT l.id AS audit_id, l.created_at, l.actor_user_id,
       p.id AS izin_id,p.staff_user_id,p.starts_at,p.ends_at,
       old.id AS penugasan_lama,old.status AS status_lama,
       new.id AS penugasan_baru,new.status AS status_baru,new.replaces_assignment_id,
       o.id AS override_id,o.needed,l.reason
FROM sirasa.activity_logs l
JOIN sirasa.staff_unavailability p ON p.id=l.entity_id
LEFT JOIN sirasa.duty_assignments old ON old.id=(l.new_data->>'old_assignment_id')::bigint
LEFT JOIN sirasa.duty_assignments new ON new.id=(l.new_data->>'replacement_id')::bigint
LEFT JOIN sirasa.operational_day_overrides o ON o.id=(l.new_data->>'override_id')::bigint
WHERE l.entity_name='staff_unavailability' AND l.action='CREATE'
  AND l.new_data->>'mode'='DARURAT_SEBELUM_SHIFT'
ORDER BY l.id;
COMMIT;
