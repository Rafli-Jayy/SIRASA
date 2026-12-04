"""Read the stored daily schedules and assignment history (no generation)."""
from .scheduling_inputs_repo import _shift_rows


def read(conn, begin, end):
    daily = _shift_rows(conn, '''SELECT d.id, d.work_date, d.shift_id, d.shift_index,
        d.start_time, d.end_time::text AS end_time, d.status, s.name, p.status AS period_status
        FROM sirasa.daily_shifts d
        JOIN sirasa.shifts s ON s.id=d.shift_id
        JOIN sirasa.scheduling_periods p ON p.id=d.period_id
        WHERE d.work_date BETWEEN %s AND %s ORDER BY d.work_date,d.start_time,d.id''', (begin,end))
    assignments = _shift_rows(conn, '''SELECT a.id, a.user_id, a.work_date, a.shift_id, a.duty_type, a.status,
        u.full_name, s.name, s.start_time, s.end_time::text AS end_time,
        COALESCE(c.name, p.name, r.name, t.name, 'Lokasi tidak tercatat') AS location
        FROM sirasa.duty_assignments a
        JOIN sirasa.users u ON u.id=a.user_id
        JOIN LATERAL sirasa.effective_shift_window_004b3(a.work_date, a.shift_id) s ON TRUE
        LEFT JOIN sirasa.counters c ON c.id=a.counter_id
        LEFT JOIN sirasa.clinics p ON p.id=a.clinic_id
        LEFT JOIN sirasa.rooms r ON r.id=a.room_id
        LEFT JOIN sirasa.ticket_stations t ON t.id=a.station_id
        WHERE a.work_date BETWEEN %s AND %s ORDER BY a.work_date,a.shift_id,a.duty_type,a.id''', (begin,end))
    return daily, assignments
