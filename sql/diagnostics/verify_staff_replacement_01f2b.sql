-- READ ONLY. Jalankan tiap SELECT secara terpisah bila pgAdmin hanya menampilkan hasil terakhir.
-- A. Calon skenario multi: jadwal Senin dan Jumat yang dipublikasikan pada 01D.
SELECT da.id, u.full_name, da.work_date, sh.start_time, sh.end_time, da.status
FROM sirasa.duty_assignments da
JOIN sirasa.users u ON u.id=da.user_id
JOIN sirasa.shifts sh ON sh.id=da.shift_id
WHERE da.id IN (61,65) ORDER BY da.work_date;

-- B. Riwayat penggantian/penutupan sebelumnya (01F2A), sebelum pengujian baru.
SELECT da.id, u.full_name, da.work_date, da.status, da.replaces_assignment_id
FROM sirasa.duty_assignments da JOIN sirasa.users u ON u.id=da.user_id
WHERE da.id IN (62,68,75) ORDER BY da.id;
SELECT p.id, u.full_name, p.starts_at, p.ends_at, p.revoked_at
FROM sirasa.staff_unavailability p JOIN sirasa.users u ON u.id=p.staff_user_id
WHERE p.id IN (3,4) ORDER BY p.id;
SELECT id,service_date,duty_type,shift_id,room_id,needed FROM sirasa.operational_day_overrides WHERE id=1;

-- C. Hasil multi: one leave ID, N actions, old/new statuses and overrides.
-- Current statuses can differ if later legitimately changed; audit preserves the IDs.
SELECT l.entity_id AS izin_id,u.full_name,p.starts_at,p.ends_at,p.revoked_at,
       prior_da.id AS penugasan_lama,prior_da.status AS status_lama,
       next_da.id AS penugasan_pengganti,next_da.status AS status_pengganti,
       next_da.replaces_assignment_id,nu.full_name AS pengganti,
       o.id AS override_id,o.needed,l.created_at AS audit_at
FROM sirasa.activity_logs l
JOIN sirasa.staff_unavailability p ON l.entity_name='staff_unavailability'
  AND l.action='CREATE' AND l.entity_id=p.id
JOIN sirasa.users u ON u.id=p.staff_user_id
CROSS JOIN LATERAL jsonb_array_elements(CASE
  WHEN jsonb_typeof(l.new_data->'resolutions')='array' THEN l.new_data->'resolutions'
  ELSE '[]'::jsonb END) AS item(value)
LEFT JOIN sirasa.duty_assignments prior_da ON prior_da.id=(item.value->>'old_assignment_id')::bigint
LEFT JOIN sirasa.duty_assignments next_da ON next_da.id=(item.value->>'replacement_id')::bigint
LEFT JOIN sirasa.users nu ON nu.id=next_da.user_id
LEFT JOIN sirasa.operational_day_overrides o ON o.id=(item.value->>'override_id')::bigint
ORDER BY l.id,prior_da.work_date,prior_da.id;

-- D. No account changes by this patch. Compare with actual prior count (13 in baseline).
SELECT count(*) AS jumlah_akun FROM sirasa.users;
