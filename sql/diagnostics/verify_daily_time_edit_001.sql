-- Read-only diagnostic. A true flag is not a substitute for actual integration tests.
SELECT to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NOT NULL AS reader_exists,
       obj_description(to_regprocedure('sirasa.guard_daily_shift_01g2a()'), 'pg_proc') = 'SIRASA daily time edit 001' AS edit_guard_present;
SELECT d.id,d.work_date,d.shift_id,d.shift_index,d.start_time,d.end_time,
       s.start_time AS master_start,s.end_time AS master_end,d.status
FROM sirasa.daily_shifts d JOIN sirasa.shifts s ON s.id=d.shift_id
WHERE (d.start_time,d.end_time) IS DISTINCT FROM (s.start_time,s.end_time)
ORDER BY d.work_date,d.id;
