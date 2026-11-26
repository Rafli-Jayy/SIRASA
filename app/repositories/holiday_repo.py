"""Official holidays. All writes belong to the service transaction."""
from .scheduling_inputs_repo import _rows


def dates(conn, begin, end):
    return {r['service_date']: r['reason'] for r in _rows(conn, '''
        SELECT service_date, reason FROM sirasa.operational_holidays
        WHERE service_date BETWEEN %s AND %s ORDER BY service_date''', (begin, end))}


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
