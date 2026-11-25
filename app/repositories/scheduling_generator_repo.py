"""Tambahan snapshot generator 01C; semua query read-only."""
from .scheduling_inputs_repo import _rows


def database_now(conn):
    with conn.cursor() as cur:
        cur.execute('SELECT clock_timestamp()')
        return cur.fetchone()[0]


def existing_assignments(conn, begin, end):
    return _rows(conn, """
        SELECT da.id, da.user_id, da.work_date, da.shift_id, da.duty_type,
               da.counter_id, da.clinic_id, da.room_id, da.station_id,
               sh.start_time, sh.end_time
        FROM sirasa.duty_assignments da
        JOIN sirasa.shifts sh ON sh.id=da.shift_id
        WHERE da.status='TERJADWAL' AND da.work_date BETWEEN %s AND %s
        ORDER BY da.work_date, sh.start_time, da.id
    """, (begin, end))
