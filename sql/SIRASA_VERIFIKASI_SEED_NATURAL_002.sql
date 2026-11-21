-- Jalankan sesudah reset berhasil, SEBELUM melakukan check-in atau membuat tiket. Hanya baca.
BEGIN READ ONLY;
SET LOCAL TIME ZONE 'Asia/Jakarta';
SELECT 'users' AS tabel, count(*) AS aktual, 13 AS target_awal, count(*) = 13 AS sesuai FROM sirasa.users
UNION ALL
SELECT 'clinics' AS tabel, count(*) AS aktual, 3 AS target_awal, count(*) = 3 AS sesuai FROM sirasa.clinics
UNION ALL
SELECT 'rooms' AS tabel, count(*) AS aktual, 4 AS target_awal, count(*) = 4 AS sesuai FROM sirasa.rooms
UNION ALL
SELECT 'counters' AS tabel, count(*) AS aktual, 3 AS target_awal, count(*) = 3 AS sesuai FROM sirasa.counters
UNION ALL
SELECT 'ticket_stations' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.ticket_stations
UNION ALL
SELECT 'shifts' AS tabel, count(*) AS aktual, 3 AS target_awal, count(*) = 3 AS sesuai FROM sirasa.shifts
UNION ALL
SELECT 'weekly_schedules' AS tabel, count(*) AS aktual, 20 AS target_awal, count(*) = 20 AS sesuai FROM sirasa.weekly_schedules
UNION ALL
SELECT 'duty_assignments' AS tabel, count(*) AS aktual, 20 AS target_awal, count(*) = 20 AS sesuai FROM sirasa.duty_assignments
UNION ALL
SELECT 'attendances' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.attendances
UNION ALL
SELECT 'patients' AS tabel, count(*) AS aktual, 24 AS target_awal, count(*) = 24 AS sesuai FROM sirasa.patients
UNION ALL
SELECT 'clinic_sessions' AS tabel, count(*) AS aktual, 6 AS target_awal, count(*) = 6 AS sesuai FROM sirasa.clinic_sessions
UNION ALL
SELECT 'daily_ticket_sequences' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.daily_ticket_sequences
UNION ALL
SELECT 'tickets' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.tickets
UNION ALL
SELECT 'queue_controls' AS tabel, count(*) AS aktual, 4 AS target_awal, count(*) = 4 AS sesuai FROM sirasa.queue_controls
UNION ALL
SELECT 'queue_entries' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.queue_entries
UNION ALL
SELECT 'counter_services' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.counter_services
UNION ALL
SELECT 'visits' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.visits
UNION ALL
SELECT 'call_events' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.call_events
UNION ALL
SELECT 'display_terminals' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.display_terminals
UNION ALL
SELECT 'tts_events' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.tts_events
UNION ALL
SELECT 'examinations' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.examinations
UNION ALL
SELECT 'exam_transfers' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.exam_transfers
UNION ALL
SELECT 'activity_logs' AS tabel, count(*) AS aktual, 0 AS target_awal, count(*) = 0 AS sesuai FROM sirasa.activity_logs;

SELECT u.username,u.full_name,u.role,da.work_date,s.name AS shift,s.start_time,s.end_time,coalesce(co.name,cl.name,r.name) AS lokasi FROM sirasa.duty_assignments da JOIN sirasa.users u ON u.id=da.user_id JOIN sirasa.shifts s ON s.id=da.shift_id LEFT JOIN sirasa.counters co ON co.id=da.counter_id LEFT JOIN sirasa.clinics cl ON cl.id=da.clinic_id LEFT JOIN sirasa.rooms r ON r.id=da.room_id ORDER BY da.work_date,u.role,u.username;
COMMIT;
