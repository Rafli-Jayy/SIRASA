-- READ ONLY: inspect actual replacement, closed slots and leave history.
BEGIN READ ONLY;
SELECT da.id, da.work_date, da.duty_type, u.full_name, sh.name AS shift,
       da.status, da.replaces_assignment_id, da.change_reason,
       COALESCE(ctr.name,cl.name,r.name) AS lokasi
FROM sirasa.duty_assignments da
JOIN sirasa.users u ON u.id=da.user_id
JOIN sirasa.shifts sh ON sh.id=da.shift_id
LEFT JOIN sirasa.counters ctr ON ctr.id=da.counter_id
LEFT JOIN sirasa.clinics cl ON cl.id=da.clinic_id
LEFT JOIN sirasa.rooms r ON r.id=da.room_id
WHERE da.id IN (62,68) OR da.replaces_assignment_id IN (62,68)
ORDER BY da.id;
SELECT id, service_date,duty_type,shift_id,counter_id,clinic_id,room_id,needed,change_note
FROM sirasa.operational_day_overrides
WHERE service_date IN (DATE '2026-12-01',DATE '2026-12-07')
ORDER BY service_date,id;
SELECT p.id,u.full_name,p.starts_at,p.ends_at,p.revoked_at,p.revoked_by
FROM sirasa.staff_unavailability p JOIN sirasa.users u ON u.id=p.staff_user_id
ORDER BY p.id;
SELECT count(*) AS jumlah_akun FROM sirasa.users;
COMMIT;
