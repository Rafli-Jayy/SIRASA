"""Official holidays. All writes belong to the service transaction."""
from .scheduling_inputs_repo import _rows


def dates(conn, begin, end):
    return {r['service_date']: r['reason'] for r in _rows(conn, '''
        SELECT service_date, reason FROM sirasa.operational_holidays
        WHERE service_date BETWEEN %s AND %s AND cancelled_at IS NULL ORDER BY service_date''', (begin, end))}


def day_blocked(conn, day):
    # Conservative: even historical patient encounters/check-ins are not
    # reclassified as holidays. No patient record is ever changed here.
    with conn.cursor() as cur:
        cur.execute('''SELECT EXISTS (SELECT 1 FROM sirasa.tickets WHERE service_date=%s)
            OR EXISTS (SELECT 1 FROM sirasa.clinic_sessions WHERE service_date=%s)
            OR EXISTS (SELECT 1 FROM sirasa.attendances a JOIN sirasa.duty_assignments d
                ON d.id=a.assignment_id WHERE d.work_date=%s)''', (day, day, day))
        return bool(cur.fetchone()[0])


def insert(conn, day, reason, actor):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.operational_holidays (service_date, reason, created_by)
            VALUES (%s,%s,%s) RETURNING id''', (day,reason,actor))
        return int(cur.fetchone()[0])


def cancel_context(conn, day):
    rows = _rows(conn, """SELECT id,reason,created_at,
        sirasa.holiday_opening_rev006(service_date) AS opening,
        sirasa.holiday_cancel_clear_rev006(service_date) AS clear
        FROM sirasa.operational_holidays WHERE service_date=%s AND cancelled_at IS NULL""", (day,))
    if len(rows)>1:
        raise ValueError('Riwayat libur aktif ganda.')
    return rows[0] if rows else None


def cancel(conn, holiday_id, day, actor, reason):
    with conn.cursor() as cur:
        cur.execute("""UPDATE sirasa.operational_holidays
            SET cancelled_by=%s,cancelled_at=clock_timestamp(),cancellation_reason=%s
            WHERE id=%s AND service_date=%s AND cancelled_at IS NULL RETURNING id""",
            (actor,reason,holiday_id,day))
        row=cur.fetchone()
        if row is None:raise ValueError('Status libur berubah. Periksa ulang.')
        return int(row[0])
