"""UI-FLOW-004A: read exact date dependencies; insert one shift only."""
from .scheduling_inputs_repo import _rows
from ..services.scheduling_rules import shift_clock_sql


def dependencies(conn, day):
    return _rows(conn, '''SELECT shift_id, 'Penugasan' AS source FROM sirasa.duty_assignments WHERE work_date=%s
        UNION SELECT shift_id, 'Kebutuhan fasilitas' FROM sirasa.operational_day_overrides WHERE service_date=%s
        UNION SELECT shift_id, 'Sesi Poli' FROM sirasa.clinic_sessions WHERE service_date=%s
        ORDER BY 1,2''', (day,day,day))


def period(conn, begin):
    rows = _rows(conn, '''SELECT id,status,published_from FROM sirasa.scheduling_periods
        WHERE week_start=%s''', (begin,))
    return rows[0] if rows else None


def insert_daily(conn, period_id, day, shift, index, actor):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.daily_shifts
            (period_id,work_date,shift_id,start_time,end_time,shift_index,created_by)
            VALUES (%s,%s,%s,%s::time,%s::time,%s,%s) RETURNING id''',
            (period_id,day,shift.shift_id,shift_clock_sql(shift.start),shift_clock_sql(shift.end, end=True),index,actor))
        return int(cur.fetchone()[0])
