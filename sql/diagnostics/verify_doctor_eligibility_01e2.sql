-- Read-only check after UI configuration. No account secrets are selected.
BEGIN TRANSACTION READ ONLY;
SELECT u.id AS doctor_id,u.full_name,c.name AS clinic,e.is_active,
       (e.is_active AND u.is_active AND c.is_active AND u.role='DOKTER') AS effective,
       e.updated_at
FROM sirasa.doctor_clinic_eligibility e
JOIN sirasa.users u ON u.id=e.doctor_user_id
JOIN sirasa.clinics c ON c.id=e.clinic_id
ORDER BY u.id,c.id;
SELECT action,actor_user_id,entity_id,old_data,new_data,created_at
FROM sirasa.activity_logs WHERE entity_name='doctor_clinic_eligibility'
ORDER BY id DESC LIMIT 20;
SELECT count(*) AS accounts FROM sirasa.users;
SELECT count(*) AS preserved_loket_assignments FROM sirasa.duty_assignments
WHERE id BETWEEN 61 AND 65;
COMMIT;
