"""Atomic additive scheduling, using existing schema only."""
from .scheduling_management_repo import lock_configuration
from .scheduling_inputs_repo import _rows
from ..services.scheduling_rules import shift_clock_sql


def lock_publish(conn):
    # Same first lock as all existing scheduling writers. Upgrade overrides
    # before reading; lock sessions and metadata to prevent stale protection.
    lock_configuration(conn)
    with conn.cursor() as cur:
        cur.execute('LOCK TABLE sirasa.operational_day_overrides IN SHARE ROW EXCLUSIVE MODE')
        cur.execute('''LOCK TABLE sirasa.doctor_clinic_eligibility, sirasa.clinic_sessions IN SHARE MODE''')
        cur.execute('LOCK TABLE sirasa.routine_service_policies, sirasa.routine_service_policy_shifts IN SHARE ROW EXCLUSIVE MODE')
        cur.execute('LOCK TABLE sirasa.scheduling_periods, sirasa.daily_shifts IN SHARE ROW EXCLUSIVE MODE')


def periods(conn, begin, end):
    return _rows(conn, '''SELECT id,week_start,status FROM sirasa.scheduling_periods
        WHERE week_start BETWEEN %s AND %s ORDER BY week_start''', (begin,end))


def insert_period(conn, begin, end, actor):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.scheduling_periods (week_start,week_end,created_by)
            VALUES (%s,%s,%s) RETURNING id''', (begin,end,actor))
        return int(cur.fetchone()[0])


def insert_daily(conn, period_id, day, shift, actor):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.daily_shifts
          (period_id,work_date,shift_id,start_time,end_time,created_by)
          VALUES (%s,%s,%s,%s::time,%s::time,%s) RETURNING id''',
          (period_id,day,shift.shift_id,shift_clock_sql(shift.start),shift_clock_sql(shift.end, end=True),actor))
        return int(cur.fetchone()[0])


def insert_need(conn, day, shift_id, role, location_id, actor):
    if role not in ('LOKET','POLI','DOKTER'):
        raise ValueError('Role fasilitas tidak valid.')
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.operational_day_overrides
          (service_date,shift_id,duty_type,counter_id,clinic_id,room_id,needed,change_note,created_by)
          VALUES (%s,%s,%s,%s,%s,%s,1,%s,%s) RETURNING id''',
          (day,shift_id,role,location_id if role=='LOKET' else None,
           location_id if role=='POLI' else None,location_id if role=='DOKTER' else None,
           'FLOW-004: kebutuhan otomatis untuk satu tanggal',actor))
        return int(cur.fetchone()[0])
