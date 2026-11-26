"""Tambahan snapshot generator 01C; semua query read-only."""
from .scheduling_inputs_repo import _rows, _shift_rows


def database_now(conn):
    with conn.cursor() as cur:
        cur.execute('SELECT clock_timestamp()')
        return cur.fetchone()[0]


def existing_assignments(conn, begin, end):
    return _shift_rows(conn, """
        SELECT da.id, da.user_id, da.work_date, da.shift_id, da.duty_type,
               da.counter_id, da.clinic_id, da.room_id, da.station_id,
               sh.start_time, sh.end_time::text AS end_time
        FROM sirasa.duty_assignments da
        JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date, da.shift_id) sh ON TRUE
        WHERE da.status='TERJADWAL' AND da.work_date BETWEEN %s AND %s
        ORDER BY da.work_date, sh.start_time, da.id
    """, (begin, end))


def stored_windows(conn, begin, end):
    """Include open daily snapshots even when no assignment has been made."""
    return _shift_rows(conn, """SELECT work_date, shift_id, start_time, end_time::text AS end_time
        FROM sirasa.daily_shifts
        WHERE status='TERBUKA' AND work_date BETWEEN %s AND %s
        ORDER BY work_date,start_time,shift_id""", (begin, end))


def doctor_room_eligibility(conn):
    """Effective mapping from active rooms and clinics to active, qualified doctors.

    Keep active rooms with zero qualified doctors in the result. Never infer
    specialty from name, assignment history or role alone.
    """
    rows = _rows(conn, """
        SELECT r.id AS room_id, q.doctor_user_id
        FROM sirasa.rooms r
        JOIN sirasa.clinics c ON c.id=r.clinic_id AND c.is_active
        LEFT JOIN (
            SELECT e.clinic_id, e.doctor_user_id
            FROM sirasa.doctor_clinic_eligibility e
            JOIN sirasa.users u ON u.id=e.doctor_user_id
            WHERE e.is_active AND u.is_active AND u.role='DOKTER'
        ) q ON q.clinic_id=c.id
        WHERE r.is_active
        ORDER BY r.id, q.doctor_user_id
    """)
    mapping = {}
    for row in rows:
        ids = mapping.setdefault(row['room_id'], set())
        if row['doctor_user_id'] is not None:
            ids.add(row['doctor_user_id'])
    return {rid: frozenset(ids) for rid, ids in mapping.items()}
