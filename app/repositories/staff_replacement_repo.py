"""01F2A: perubahan penugasan dan override; transaksi milik service."""
from .scheduling_inputs_repo import _rows, _shift_rows
import json


def lock_changes(conn):
    # Same first lock as publication, management, eligibility and availability.
    with conn.cursor() as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE')
        cur.execute("SET LOCAL lock_timeout = '3s'")
        cur.execute('LOCK TABLE sirasa.duty_assignments IN SHARE ROW EXCLUSIVE MODE')
        cur.execute('''LOCK TABLE sirasa.users, sirasa.shifts, sirasa.counters,
            sirasa.clinics, sirasa.rooms, sirasa.operational_weekly_demands,
            sirasa.doctor_clinic_eligibility, sirasa.attendances,
            sirasa.clinic_sessions, sirasa.daily_shifts IN SHARE MODE''')
        cur.execute('''LOCK TABLE sirasa.operational_day_overrides,
            sirasa.staff_unavailability IN SHARE ROW EXCLUSIVE MODE''')


def duty(conn, assignment_id):
    rows = _shift_rows(conn, '''SELECT d.id,d.user_id,d.work_date,d.shift_id,d.duty_type,
        d.counter_id,d.clinic_id,d.room_id,d.station_id,d.status,d.change_reason,
        s.start_time,s.end_time::text AS end_time,s.is_active AS shift_active,s.daily_status,
        EXISTS(SELECT 1 FROM sirasa.attendances a WHERE a.assignment_id=d.id) AS has_attendance,
        EXISTS(SELECT 1 FROM sirasa.clinic_sessions cs WHERE cs.service_date=d.work_date
          AND cs.shift_id=d.shift_id AND cs.clinic_id=COALESCE(d.clinic_id,r.clinic_id)) AS has_session
        FROM sirasa.duty_assignments d JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date, d.shift_id) s ON TRUE
        LEFT JOIN sirasa.rooms r ON r.id=d.room_id WHERE d.id=%s''', (assignment_id,))
    return rows[0] if rows else None


def override_detail(conn, override_id):
    rows = _rows(conn, """SELECT id,needed,change_note FROM sirasa.operational_day_overrides WHERE id=%s""", (override_id,))
    return rows[0] if rows else None


def open_attendance_staff(conn):
    return {r['user_id'] for r in _rows(conn, '''SELECT DISTINCT d.user_id
        FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
        WHERE a.checked_out_at IS NULL''')}


def retire(conn, assignment_id, status, reason):
    if status not in ('DIGANTIKAN','DIBATALKAN'):
        raise ValueError('Status penggantian tidak valid.')
    with conn.cursor() as cur:
        cur.execute('''UPDATE sirasa.duty_assignments SET status=%s,change_reason=%s
            WHERE id=%s AND status='TERJADWAL' RETURNING id''', (status,reason,assignment_id))
        if cur.fetchone() is None:
            raise ValueError('Penugasan berubah; ulangi preview.')


def insert_replacement(conn, old, user_id, actor, reason):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.duty_assignments
            (user_id,work_date,shift_id,duty_type,counter_id,clinic_id,room_id,
             replaces_assignment_id,created_by,status,change_reason)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'TERJADWAL',%s) RETURNING id''',
            (user_id,old['work_date'],old['shift_id'],old['duty_type'],old['counter_id'],
             old['clinic_id'],old['room_id'],old['id'],actor,reason))
        return int(cur.fetchone()[0])


def close_slot(conn, slot, old, actor, reason):
    # Preserve override identity if one already exists; audit old value separately.
    if slot.source == 'OVERRIDE':
        sql = '''UPDATE sirasa.operational_day_overrides SET needed=0,change_note=%s
            WHERE id=%s AND needed=1 RETURNING id'''
        params = (reason,slot.source_id)
    else:
        sql = '''INSERT INTO sirasa.operational_day_overrides
            (service_date,duty_type,shift_id,counter_id,clinic_id,room_id,needed,change_note,created_by)
            VALUES (%s,%s,%s,%s,%s,%s,0,%s,%s) RETURNING id'''
        params = (old['work_date'],old['duty_type'],old['shift_id'],old['counter_id'],
                  old['clinic_id'],old['room_id'],reason,actor)
    with conn.cursor() as cur:
        cur.execute(sql,params)
        row=cur.fetchone()
        if row is None: raise ValueError('Override berubah; ulangi preview.')
        return int(row[0])


def audit(conn, actor, action, entity, entity_id, reason, old, new):
    def payload(v): return None if v is None else json.dumps(v,default=str)
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.activity_logs
          (actor_user_id,action,entity_name,entity_id,old_data,new_data,reason)
          VALUES (%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s)''',
          (actor,action,entity,entity_id,payload(old),payload(new),reason))
