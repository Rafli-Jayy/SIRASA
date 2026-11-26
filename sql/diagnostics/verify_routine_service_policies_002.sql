-- Read-only. No patient data or credentials.
SELECT COUNT(*) AS jumlah_tabel FROM information_schema.tables
WHERE table_schema='sirasa' AND table_type='BASE TABLE';
SELECT (SELECT COUNT(*) FROM sirasa.routine_service_policies) AS versi_rutin,
       (SELECT COUNT(*) FROM sirasa.routine_service_policy_shifts) AS pilihan_shift,
       (SELECT COUNT(*) FROM sirasa.scheduling_periods) AS periode,
       (SELECT COUNT(*) FROM sirasa.daily_shifts) AS shift_harian,
       (SELECT COUNT(*) FROM sirasa.duty_assignments) AS penugasan;
SELECT p.id, p.effective_from, p.sealed_at, r.weekday, r.shift_id, r.start_time, r.end_time
FROM sirasa.routine_service_policies p LEFT JOIN sirasa.routine_service_policy_shifts r ON r.policy_id=p.id
ORDER BY p.effective_from,r.weekday,r.start_time;
SELECT id,name,start_time,end_time,is_active FROM sirasa.shifts ORDER BY id;
