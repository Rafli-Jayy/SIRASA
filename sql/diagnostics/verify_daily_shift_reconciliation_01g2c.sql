-- Read-only. Run each SELECT separately in pgAdmin to see every result.
-- The two weeks below are the actual planned test scope; change dates only
-- for another explicitly selected scope.
SELECT id, week_start, week_end, status, published_from, published_at
FROM sirasa.scheduling_periods
WHERE week_start IN (DATE '2026-11-30', DATE '2026-12-07')
ORDER BY week_start;

SELECT d.id, d.work_date, s.name AS master_shift, d.shift_index,
       d.start_time, d.end_time, d.status,
       count(a.id) FILTER (WHERE a.status = 'TERJADWAL') AS penugasan_aktif,
       count(a.id) FILTER (WHERE a.status IN ('DIGANTIKAN','DIBATALKAN')) AS riwayat
FROM sirasa.daily_shifts d
JOIN sirasa.shifts s ON s.id=d.shift_id
LEFT JOIN sirasa.duty_assignments a
  ON a.work_date=d.work_date AND a.shift_id=d.shift_id
WHERE d.work_date BETWEEN DATE '2026-11-30' AND DATE '2026-12-13'
GROUP BY d.id, s.name
ORDER BY d.work_date, d.start_time, d.id;

SELECT (SELECT count(*) FROM sirasa.scheduling_periods) AS periode,
       (SELECT count(*) FROM sirasa.daily_shifts) AS shift_harian,
       (SELECT count(*) FROM sirasa.duty_assignments) AS penugasan,
       (SELECT count(*) FROM sirasa.users) AS akun_petugas,
       (SELECT count(*) FROM sirasa.staff_unavailability) AS izin,
       (SELECT count(*) FROM sirasa.operational_day_overrides) AS override_harian;
