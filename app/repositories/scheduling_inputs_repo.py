"""SCHED-INPUTS-01B: baca input jadwal, tanpa mutasi database."""
from __future__ import annotations

from ..services.scheduling_rules import parse_shift_clock


def _rows(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        names = [col.name for col in cur.description]
        return [dict(zip(names, row)) for row in cur.fetchall()]


def _decode_shift_ends(rows):
    """Decode explicit end_time::text projections only; never coerce 24:00 to 00:00."""
    for row in rows:
        if 'end_time' in row:
            row['end_time'] = parse_shift_clock(row['end_time'], end=True)
    return rows


def _shift_rows(conn, sql, params=()):
    """Decode only explicit shift end-time text projections, not all SQL times."""
    rows = _rows(conn, sql, params)
    for row in rows:
        row['end_time'] = parse_shift_clock(row['end_time'], end=True)
    return rows


def begin_read_only(conn):
    """Harus statement pertama pada koneksi baru; satu snapshot konsisten."""
    with conn.cursor() as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')


def account_status(conn, user_id):
    with conn.cursor() as cur:
        cur.execute('SELECT role, is_active FROM sirasa.users WHERE id=%s', (user_id,))
        return cur.fetchone()


def weekly_demands(conn, begin, end):
    return _rows(conn, """
        SELECT id, weekday, duty_type, shift_id, counter_id, clinic_id, room_id,
               needed, valid_from, valid_until
        FROM sirasa.operational_weekly_demands
        WHERE is_active AND valid_from <= %s
          AND (valid_until IS NULL OR valid_until >= %s)
        ORDER BY id
    """, (end, begin))


def day_overrides(conn, begin, end):
    return _rows(conn, """
        SELECT id, service_date, duty_type, shift_id, counter_id, clinic_id, room_id,
               needed, change_note
        FROM sirasa.operational_day_overrides
        WHERE service_date BETWEEN %s AND %s
        ORDER BY service_date, id
    """, (begin, end))


def shifts(conn):
    return _shift_rows(conn, """
        SELECT id, name, start_time, end_time::text AS end_time, is_active
        FROM sirasa.shifts ORDER BY id
    """)


def locations(conn):
    # Room only operational if both room and parent clinic are active.
    return _rows(conn, """
        SELECT 'LOKET' AS duty_type, id, name, is_active FROM sirasa.counters
        UNION ALL
        SELECT 'POLI', id, name, is_active FROM sirasa.clinics
        UNION ALL
        SELECT 'DOKTER', r.id, r.name, (r.is_active AND c.is_active)
        FROM sirasa.rooms r JOIN sirasa.clinics c ON c.id=r.clinic_id
        ORDER BY duty_type, id
    """)


def active_staff(conn):
    return _rows(conn, """
        SELECT id, role FROM sirasa.users
        WHERE is_active AND role IN ('LOKET','POLI','DOKTER')
        ORDER BY id
    """)


def unavailability(conn, start, end):
    # Columns timestamp WITHOUT time zone store WIB wall clock. Half-open interval.
    return _rows(conn, """
        SELECT id, staff_user_id, starts_at, ends_at
        FROM sirasa.staff_unavailability
        WHERE revoked_at IS NULL AND starts_at < %s AND ends_at > %s
        ORDER BY staff_user_id, starts_at, id
    """, (end, start))
