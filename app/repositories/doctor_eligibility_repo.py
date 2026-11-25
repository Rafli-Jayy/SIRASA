"""01E2 — query kualifikasi. Semua mutasi dalam transaksi milik service."""
from __future__ import annotations
import json
from .scheduling_inputs_repo import _rows


def lock_changes(conn):
    # Same first lock as 01D1/01D2; serializes changes with assignment writers.
    with conn.cursor() as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE')
        cur.execute("SET LOCAL lock_timeout = '3s'")
        cur.execute('LOCK TABLE sirasa.duty_assignments IN SHARE ROW EXCLUSIVE MODE')
        cur.execute('LOCK TABLE sirasa.users, sirasa.clinics, sirasa.rooms IN SHARE MODE')
        cur.execute('LOCK TABLE sirasa.attendances IN SHARE MODE')
        cur.execute('LOCK TABLE sirasa.doctor_clinic_eligibility IN SHARE ROW EXCLUSIVE MODE')


def doctors(conn):
    return _rows(conn, """SELECT id, full_name, is_active FROM sirasa.users
        WHERE role='DOKTER' ORDER BY full_name,id""")


def clinics(conn):
    return _rows(conn, 'SELECT id,name,is_active FROM sirasa.clinics ORDER BY name,id')


def mappings(conn):
    return _rows(conn, '''SELECT e.doctor_user_id,e.clinic_id,e.is_active,e.updated_at,
        u.full_name AS doctor_name,c.name AS clinic_name,
        u.is_active AS doctor_active,c.is_active AS clinic_active,u.role AS doctor_role
        FROM sirasa.doctor_clinic_eligibility e
        JOIN sirasa.users u ON u.id=e.doctor_user_id
        JOIN sirasa.clinics c ON c.id=e.clinic_id
        ORDER BY u.full_name,c.name,e.doctor_user_id,e.clinic_id''')


def protected_assignments(conn, doctor_id, clinic_id, today):
    # Block current/future published duties and open attendance from any date.
    return _rows(conn, '''SELECT d.id,d.work_date FROM sirasa.duty_assignments d
        JOIN sirasa.rooms r ON r.id=d.room_id
        WHERE d.user_id=%s AND d.duty_type='DOKTER' AND r.clinic_id=%s
        AND ((d.status='TERJADWAL' AND d.work_date >= %s) OR EXISTS (
          SELECT 1 FROM sirasa.attendances a WHERE a.assignment_id=d.id
            AND a.checked_out_at IS NULL)) ORDER BY d.work_date,d.id''',
        (doctor_id,clinic_id,today))


def insert_mapping(conn, doctor_id, clinic_id, actor_id):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.doctor_clinic_eligibility
            (doctor_user_id,clinic_id,created_by) VALUES (%s,%s,%s)''',
            (doctor_id,clinic_id,actor_id))


def set_active(conn, doctor_id, clinic_id, active):
    with conn.cursor() as cur:
        cur.execute('''UPDATE sirasa.doctor_clinic_eligibility SET is_active=%s
            WHERE doctor_user_id=%s AND clinic_id=%s RETURNING doctor_user_id''',
            (active,doctor_id,clinic_id))
        if cur.fetchone() is None:
            raise ValueError('Relasi tidak ditemukan; muat ulang.')


def audit(conn, actor, doctor_id, clinic_id, old, new):
    def payload(value):
        return None if value is None else json.dumps({'doctor_user_id':doctor_id,
                                                      'clinic_id':clinic_id,'is_active':value})
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.activity_logs
            (actor_user_id,action,entity_name,entity_id,old_data,new_data,reason)
            VALUES (%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s)''',
            (actor,'CREATE' if old is None else 'UPDATE','doctor_clinic_eligibility',
             doctor_id,payload(old),payload(new),'01E2: perubahan kualifikasi disetujui Admin'))


def notify(conn):
    with conn.cursor() as cur:
        cur.execute('SELECT pg_notify(%s,%s)', ('sirasa_ui_v1','ADMIN'))
