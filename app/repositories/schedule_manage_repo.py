"""AUTO-SCHEDULE-002: query peninjauan dan perubahan penugasan oleh Admin.

Semua SQL tetap berada di repository. Pengubahan status dan pembuatan
pengganti harus dipanggil dari satu transaksi service yang terkunci.
"""
from __future__ import annotations

from datetime import timedelta

from . import admin_repo, schedule_repo


_LOCATION_SQL = """
    COALESCE(ctr.name, cl.name, rm.name, 'Lokasi tidak diketahui') AS location,
    CASE a.duty_type WHEN 'LOKET' THEN COALESCE(ctr.is_active,false)
    WHEN 'POLI' THEN COALESCE(cl.is_active,false)
    WHEN 'DOKTER' THEN COALESCE(rm.is_active AND rc.is_active,false)
    ELSE false END AS location_active
"""
_JOINS = """
    JOIN sirasa.users u ON u.id=a.user_id
    JOIN sirasa.shifts s ON s.id=a.shift_id
    LEFT JOIN sirasa.counters ctr ON ctr.id=a.counter_id
    LEFT JOIN sirasa.clinics cl ON cl.id=a.clinic_id
    LEFT JOIN sirasa.rooms rm ON rm.id=a.room_id
    LEFT JOIN sirasa.clinics rc ON rc.id=rm.clinic_id
"""


def list_assignments(conn, begin, end):
    return schedule_repo.fetch(conn, """
        SELECT a.id, a.work_date, a.duty_type, a.status, a.shift_id,
               a.user_id, a.counter_id, a.clinic_id, a.room_id,
               u.full_name AS staff, s.name AS shift,
    """ + _LOCATION_SQL + """
        FROM sirasa.duty_assignments a
    """ + _JOINS + """
        WHERE a.work_date BETWEEN %s AND %s AND a.status='TERJADWAL'
        ORDER BY a.work_date, s.start_time, a.id
    """, (begin, end))


def get_assignment(conn, assignment_id, *, lock=False):
    sql = """
        SELECT a.id, a.work_date, a.user_id, a.shift_id, a.duty_type,
               a.counter_id, a.clinic_id, a.room_id, a.station_id,
               a.status, a.weekly_schedule_id, a.replaces_assignment_id,
               u.full_name AS staff, u.role AS account_role,
               u.is_active AS account_active,
               s.name AS shift, s.start_time, s.end_time,
               s.is_active AS shift_active,
    """ + _LOCATION_SQL + """,
               EXISTS (SELECT 1 FROM sirasa.attendances att
                       WHERE att.assignment_id=a.id) AS has_attendance,
               EXISTS (SELECT 1 FROM sirasa.duty_assignments child
                       WHERE child.replaces_assignment_id=a.id) AS has_replacement,
               EXISTS (
                   SELECT 1 FROM sirasa.visits v
                   JOIN sirasa.clinic_sessions cs ON cs.id=v.clinic_session_id
                   JOIN sirasa.rooms room ON room.clinic_id=cs.clinic_id
                   WHERE a.duty_type='DOKTER' AND room.id=a.room_id
                     AND cs.service_date=a.work_date AND cs.shift_id=a.shift_id
               ) AS doctor_session_has_visits
        FROM sirasa.duty_assignments a
    """ + _JOINS + """
        WHERE a.id=%s
    """
    if lock:
        sql += ' FOR UPDATE OF a'
    rows = schedule_repo.fetch(conn, sql, (assignment_id,))
    return rows[0] if rows else None


def snapshot(conn, assignment_id, *, lock=False):
    source = get_assignment(conn, assignment_id, lock=lock)
    if source is None:
        return None
    day = source['work_date']
    role = source['duty_type']
    if role == 'DOKTER':
        from .auto_schedule_repo import _rooms
        locations = _rooms(conn)
    else:
        kind = {'LOKET': 'counters', 'POLI': 'clinics'}.get(role)
        locations = admin_repo.list_records(conn, kind) if kind else []
    return {
        'today': schedule_repo.today(conn),
        'target': source,
        'users': admin_repo.list_records(conn, 'users'),
        'shifts': admin_repo.list_records(conn, 'shifts'),
        'locations': locations,
        'daily': schedule_repo.daily(conn, day - timedelta(days=7), day + timedelta(days=7)),
        'weekly': schedule_repo.weekly(conn, day - timedelta(days=7), day + timedelta(days=7)),
    }


def lock_for_change(conn):
    """Serialisasi dengan kedua generator serta cegah check-in bersamaan."""
    schedule_repo.lock_generation(conn)
    with conn.cursor() as cur:
        cur.execute('LOCK TABLE sirasa.attendances IN SHARE ROW EXCLUSIVE MODE')
        # Tabel ini hanya di-read dalam get_assignment, tapi penguncian sederhana
        # mencegah perubahan kunjungan bersamaan saat membatalkan Dokter.
        cur.execute('LOCK TABLE sirasa.clinic_sessions, sirasa.visits IN SHARE MODE')


def apply_cancel(conn, source_id, admin_id, reason):
    with conn.cursor() as cur:
        cur.execute("""UPDATE sirasa.duty_assignments
            SET status='DIBATALKAN', change_reason=%s
            WHERE id=%s AND status='TERJADWAL' RETURNING id""", (reason, source_id))
        changed = cur.fetchone()
    if not changed:
        raise RuntimeError('Penugasan berubah ketika pembatalan diproses.')
    admin_repo.log_action(conn, admin_id, 'UPDATE', 'duty_assignments', source_id,
                          'AUTO-SCHEDULE-002: BATALKAN · ' + reason)
    return source_id


def apply_replace(conn, *, source_id, admin_id, user_id, work_date,
                  shift_id, role, location_id, reason, action):
    with conn.cursor() as cur:
        cur.execute("""UPDATE sirasa.duty_assignments
            SET status='DIGANTIKAN', change_reason=%s
            WHERE id=%s AND status='TERJADWAL' RETURNING id""", (reason, source_id))
        if not cur.fetchone():
            raise RuntimeError('Penugasan berubah ketika penggantian diproses.')
        location = {'counter_id': None, 'clinic_id': None, 'room_id': None}
        field = {'LOKET': 'counter_id', 'POLI': 'clinic_id', 'DOKTER': 'room_id'}[role]
        location[field] = location_id
        cur.execute("""INSERT INTO sirasa.duty_assignments
            (user_id, work_date, shift_id, duty_type, station_id, counter_id,
             clinic_id, room_id, replaces_assignment_id, created_by)
            VALUES (%s,%s,%s,%s,NULL,%s,%s,%s,%s,%s) RETURNING id""",
            (user_id, work_date, shift_id, role, location['counter_id'],
             location['clinic_id'], location['room_id'], source_id, admin_id))
        new_id = int(cur.fetchone()[0])
    admin_repo.log_action(conn, admin_id, 'UPDATE', 'duty_assignments', source_id,
                          f'AUTO-SCHEDULE-002: {action} → penugasan #{new_id} · {reason}')
    admin_repo.log_action(conn, admin_id, 'CREATE', 'duty_assignments', new_id,
                          f'AUTO-SCHEDULE-002: pengganti penugasan #{source_id} · {reason}')
    return new_id


def change_history(conn, limit=100):
    return schedule_repo.fetch(conn, """
        SELECT al.created_at, al.action, al.entity_id, al.reason,
               COALESCE(u.full_name, 'Akun tidak tersedia') AS actor
        FROM sirasa.activity_logs al
        LEFT JOIN sirasa.users u ON u.id=al.actor_user_id
        WHERE al.entity_name='duty_assignments'
          AND al.reason LIKE 'AUTO-SCHEDULE-002:%'
        ORDER BY al.created_at DESC, al.id DESC
        LIMIT %s
    """, (limit,))
