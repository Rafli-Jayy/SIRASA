"""01G2C: scoped snapshot and additive writes only."""
from .scheduling_inputs_repo import _rows, _shift_rows, begin_read_only, account_status
from ..services.scheduling_rules import shift_clock_sql
from .scheduling_publication_repo import notify_admin


def check_database(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT current_database(), (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date")
        name, today = cur.fetchone()
    if name != 'sirasa_db':
        raise ValueError('01G2C hanya untuk database sirasa_db.')
    return today


def lock_reconciliation(conn):
    with conn.cursor() as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE')
        cur.execute("SET LOCAL lock_timeout = '3s'")
        cur.execute("SET LOCAL statement_timeout = '30s'")
        cur.execute('LOCK TABLE sirasa.duty_assignments IN SHARE ROW EXCLUSIVE MODE')
        cur.execute('LOCK TABLE sirasa.users, sirasa.shifts, sirasa.operational_day_overrides, sirasa.clinic_sessions IN SHARE MODE')
        cur.execute('LOCK TABLE sirasa.scheduling_periods, sirasa.daily_shifts IN SHARE ROW EXCLUSIVE MODE')


def snapshot(conn, begin, end):
    return dict(
        assignments=_rows(conn, '''SELECT id,user_id,work_date,shift_id,duty_type,status,
            counter_id,clinic_id,room_id,station_id,replaces_assignment_id
            FROM sirasa.duty_assignments WHERE work_date BETWEEN %s AND %s ORDER BY id''', (begin,end)),
        masters=_shift_rows(conn, '''SELECT DISTINCT s.id,s.name,s.start_time,s.end_time::text AS end_time,s.is_active
            FROM sirasa.shifts s JOIN sirasa.duty_assignments a ON a.shift_id=s.id
            WHERE a.work_date BETWEEN %s AND %s ORDER BY s.id''', (begin,end)),
        periods=_rows(conn, '''SELECT id,week_start,week_end,status,published_from
            FROM sirasa.scheduling_periods WHERE week_start=%s ORDER BY id''', (begin,)),
        daily=_shift_rows(conn, '''SELECT id,period_id,shift_id,work_date,shift_index,start_time,end_time::text AS end_time,status
            FROM sirasa.daily_shifts WHERE work_date BETWEEN %s AND %s ORDER BY id''', (begin,end)),
        overrides=_rows(conn, '''SELECT id,service_date AS work_date,shift_id,duty_type,
            counter_id,clinic_id,room_id,needed FROM sirasa.operational_day_overrides
            WHERE service_date BETWEEN %s AND %s ORDER BY id''', (begin,end)),
        sessions=_rows(conn, '''SELECT id,service_date AS work_date,shift_id,clinic_id
            FROM sirasa.clinic_sessions WHERE service_date BETWEEN %s AND %s ORDER BY id''', (begin,end)),
    )


def insert_period(conn, begin, end, actor):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.scheduling_periods (week_start,week_end,created_by)
            VALUES (%s,%s,%s) RETURNING id''', (begin,end,actor))
        return int(cur.fetchone()[0])


def insert_daily(conn, period_id, row, actor):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.daily_shifts
            (period_id,shift_id,work_date,start_time,end_time,created_by)
            VALUES (%s,%s,%s,%s::time,%s::time,%s) RETURNING id''',
            (period_id,row.shift_id,row.day,shift_clock_sql(row.start),shift_clock_sql(row.end, end=True),actor))
        return int(cur.fetchone()[0])


def audit(conn, actor, entity, entity_id):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.activity_logs
            (actor_user_id,action,entity_name,entity_id,reason) VALUES (%s,%s,%s,%s,%s)''',
            (actor,'CREATE',entity,entity_id,'01G2C: rekonsiliasi metadata draft dari penugasan lama; bukan publikasi'))
