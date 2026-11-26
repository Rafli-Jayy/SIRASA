"""Read-only inputs for proposed daily shift time changes (004B1)."""
from .scheduling_inputs_repo import _rows


def duties(conn, day):
    return _rows(conn, '''SELECT a.id, a.shift_id, a.user_id, a.duty_type, a.status,
        a.counter_id, a.clinic_id, a.room_id, u.role, u.is_active,
        EXISTS (SELECT 1 FROM sirasa.attendances t WHERE t.assignment_id=a.id) AS has_attendance
        FROM sirasa.duty_assignments a JOIN sirasa.users u ON u.id=a.user_id
        WHERE a.work_date=%s ORDER BY a.id''', (day,))


def sessions(conn, day):
    return _rows(conn, '''SELECT id, shift_id FROM sirasa.clinic_sessions
        WHERE service_date=%s ORDER BY id''', (day,))
