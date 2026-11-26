"""01F1: operasi periode ketidaktersediaan; transaksi dikelola service."""
from .scheduling_inputs_repo import _rows, _shift_rows
import json


def lock_changes(conn):
    with conn.cursor() as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE')
        cur.execute("SET LOCAL lock_timeout = '3s'")
        cur.execute('LOCK TABLE sirasa.duty_assignments IN SHARE ROW EXCLUSIVE MODE')
        cur.execute('LOCK TABLE sirasa.users, sirasa.shifts, sirasa.attendances, sirasa.daily_shifts IN SHARE MODE')
        cur.execute('LOCK TABLE sirasa.staff_unavailability IN SHARE ROW EXCLUSIVE MODE')


def staff(conn):
    return _rows(conn, """SELECT id,full_name,role,is_active FROM sirasa.users
        WHERE role IN ('LOKET','POLI','DOKTER') ORDER BY role,full_name,id""")


def periods(conn, today):
    return _rows(conn, '''SELECT p.id,p.staff_user_id,p.starts_at,p.ends_at,
        p.revoked_at,p.recorded_at,u.full_name,u.role
        FROM sirasa.staff_unavailability p JOIN sirasa.users u ON u.id=p.staff_user_id
        WHERE p.ends_at > %s ORDER BY p.starts_at,p.id''', (today,))


def overlaps(conn, staff_id, start, end):
    return _rows(conn, '''SELECT id FROM sirasa.staff_unavailability
        WHERE staff_user_id=%s AND revoked_at IS NULL AND starts_at < %s AND ends_at > %s
        ORDER BY id''', (staff_id,end,start))


def affected(conn, staff_id, start, end):
    return _shift_rows(conn, '''SELECT d.id,d.work_date,d.shift_id,d.duty_type,s.name AS shift_name,
        s.start_time,s.end_time::text AS end_time FROM sirasa.duty_assignments d
        JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date, d.shift_id) s ON TRUE
        WHERE d.user_id=%s AND (d.status='TERJADWAL' OR EXISTS (
          SELECT 1 FROM sirasa.attendances a WHERE a.assignment_id=d.id AND a.checked_out_at IS NULL))
        AND (s.starts_at AT TIME ZONE 'Asia/Jakarta') < %s
        AND (s.ends_at AT TIME ZONE 'Asia/Jakarta') > %s
        ORDER BY d.work_date,s.start_time,d.id''', (staff_id,end,start))


def insert_period(conn, staff_id, start, end, actor):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.staff_unavailability
            (staff_user_id,starts_at,ends_at,recorded_by) VALUES (%s,%s,%s,%s) RETURNING id''',
            (staff_id,start,end,actor))
        return int(cur.fetchone()[0])


def revoke_period(conn, period_id, actor):
    with conn.cursor() as cur:
        cur.execute('''UPDATE sirasa.staff_unavailability SET revoked_at=clock_timestamp(),revoked_by=%s
            WHERE id=%s AND revoked_at IS NULL RETURNING id''',(actor,period_id))
        if cur.fetchone() is None:
            raise ValueError('Izin sudah berubah; muat ulang.')


def audit(conn, actor, action, period_id, reason, old, new):
    def payload(value):
        return None if value is None else json.dumps(value,default=str)
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.activity_logs
            (actor_user_id,action,entity_name,entity_id,old_data,new_data,reason)
            VALUES (%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s)''',
            (actor,action,'staff_unavailability',period_id,payload(old),payload(new),reason))
