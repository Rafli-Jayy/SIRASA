-- Read-only: effective room qualification and published doctor duties.
-- Run in sirasa_db after the local preview/publication test.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT r.id AS room_id, r.name AS room_name, c.name AS clinic_name,
       u.id AS doctor_id, u.full_name AS doctor_name
FROM sirasa.rooms r
JOIN sirasa.clinics c ON c.id = r.clinic_id AND c.is_active
LEFT JOIN (
    SELECT e.clinic_id, e.doctor_user_id FROM sirasa.doctor_clinic_eligibility e
    JOIN sirasa.users d ON d.id=e.doctor_user_id
    WHERE e.is_active AND d.is_active AND d.role='DOKTER'
) e ON e.clinic_id=c.id
LEFT JOIN sirasa.users u ON u.id=e.doctor_user_id
WHERE r.is_active
ORDER BY c.name, r.id, u.id;

SELECT a.id AS assignment_id, a.work_date, u.id AS doctor_id,
       u.full_name AS doctor_name, r.name AS room_name, c.name AS clinic_name,
       sh.name AS shift_name,
       (u.role='DOKTER' AND u.is_active AND r.is_active AND c.is_active
        AND COALESCE(e.is_active,FALSE)) AS qualified_now
FROM sirasa.duty_assignments a
JOIN sirasa.users u ON u.id=a.user_id
JOIN sirasa.rooms r ON r.id=a.room_id
JOIN sirasa.clinics c ON c.id=r.clinic_id
JOIN sirasa.shifts sh ON sh.id=a.shift_id
LEFT JOIN sirasa.doctor_clinic_eligibility e ON e.clinic_id=c.id AND e.doctor_user_id=u.id
WHERE a.duty_type='DOKTER' AND a.status='TERJADWAL'
ORDER BY a.work_date, a.id;

SELECT count(*) AS previous_loket_assignments_preserved
FROM sirasa.duty_assignments WHERE id IN (61,62,63,64,65) AND duty_type='LOKET' AND status='TERJADWAL';
COMMIT;
