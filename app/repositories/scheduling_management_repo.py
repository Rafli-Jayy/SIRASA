"""01D2 — konfigurasi jadwal, SQL berparameter, transaksi milik service."""
from .scheduling_inputs_repo import _rows
from ..services.scheduling_rules import shift_clock_sql


def lock_configuration(conn):
    # Same first lock as publication. Short, no human interaction inside transaction.
    with conn.cursor() as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE')
        cur.execute("SET LOCAL lock_timeout = '3s'")
        cur.execute('LOCK TABLE sirasa.duty_assignments IN SHARE ROW EXCLUSIVE MODE')
        cur.execute('''LOCK TABLE sirasa.users, sirasa.counters, sirasa.clinics,
            sirasa.rooms, sirasa.operational_day_overrides, sirasa.staff_unavailability IN SHARE MODE''')
        cur.execute('LOCK TABLE sirasa.shifts, sirasa.operational_weekly_demands IN SHARE ROW EXCLUSIVE MODE')


def future_patterns(conn, today):
    return _rows(conn, '''SELECT id, weekday, duty_type, shift_id, counter_id, clinic_id,
        room_id, needed, valid_from, valid_until FROM sirasa.operational_weekly_demands
        WHERE is_active AND valid_from > %s ORDER BY shift_id, weekday, id''', (today,))


def relevant_patterns(conn, today):
    return _rows(conn, '''SELECT id, weekday, duty_type, shift_id, counter_id, clinic_id,
        room_id, needed, valid_from, valid_until FROM sirasa.operational_weekly_demands
        WHERE is_active AND (valid_until IS NULL OR valid_until >= %s)
        ORDER BY shift_id, weekday, id''', (today,))


def has_dependencies(conn, shift_id, start, end):
    # Conservative: any assignment or override on affected shift/date range.
    with conn.cursor() as cur:
        cur.execute('''SELECT EXISTS (SELECT 1 FROM sirasa.duty_assignments
            WHERE shift_id=%s AND work_date >= %s AND (%s::date IS NULL OR work_date <= %s)
            AND status='TERJADWAL') OR EXISTS (SELECT 1 FROM sirasa.operational_day_overrides
            WHERE shift_id=%s AND service_date >= %s AND (%s::date IS NULL OR service_date <= %s))''',
            (shift_id,start,end,end,shift_id,start,end,end))
        return cur.fetchone()[0]


def insert_shift(conn, name, start, end):
    with conn.cursor() as cur:
        cur.execute('INSERT INTO sirasa.shifts (name,start_time,end_time) VALUES (%s,%s::time,%s::time) RETURNING id',
                    (name,shift_clock_sql(start),shift_clock_sql(end,end=True)))
        return int(cur.fetchone()[0])


def insert_pattern(conn, row, actor):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.operational_weekly_demands
            (weekday,duty_type,shift_id,counter_id,clinic_id,room_id,needed,valid_from,valid_until,created_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id''',
            tuple(row[k] for k in ('weekday','duty_type','shift_id','counter_id','clinic_id','room_id','needed','valid_from','valid_until'))+(actor,))
        return int(cur.fetchone()[0])


def retire_pattern(conn, pattern_id):
    with conn.cursor() as cur:
        cur.execute('UPDATE sirasa.operational_weekly_demands SET is_active=false WHERE id=%s AND is_active RETURNING id', (pattern_id,))
        if cur.fetchone() is None:
            raise ValueError('Pola lama berubah; muat ulang.')


def audit(conn, actor, action, entity, entity_id, reason):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.activity_logs
            (actor_user_id,action,entity_name,entity_id,reason) VALUES (%s,%s,%s,%s,%s)''',
            (actor,action,entity,entity_id,reason))
