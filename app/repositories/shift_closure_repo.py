"""Normal closure of a single stored shift. Transaction belongs to service."""
from .scheduling_inputs_repo import _rows
from .routine_publish_repo import lock_publish


def lock(conn):
    lock_publish(conn)
    # Prevent check-ins, session/queue changes, and ticket issuance between
    # the safety check and commit. Existing lock_timeout applies; no UI wait.
    with conn.cursor() as cur:
        cur.execute('''LOCK TABLE sirasa.attendances, sirasa.tickets,
            sirasa.visits, sirasa.queue_entries IN SHARE MODE''')


def duties(conn, day, shift_id):
    return _rows(conn, '''SELECT d.id, d.shift_id, d.user_id, d.duty_type, d.status,
        d.counter_id, d.clinic_id, d.room_id,
        EXISTS (SELECT 1 FROM sirasa.attendances a WHERE a.assignment_id=d.id) AS has_attendance
        FROM sirasa.duty_assignments d WHERE d.work_date=%s AND d.shift_id=%s
        ORDER BY d.id''', (day, shift_id))


def patient_blockers(conn, day, shift_id):
    # An unregistered active ticket has no reliable destination shift yet.
    # Fail closed if ANY patient obligation remains on this service date.
    with conn.cursor() as cur:
        cur.execute('''SELECT
            EXISTS (SELECT 1 FROM sirasa.clinic_sessions WHERE service_date=%s AND shift_id=%s),
            EXISTS (SELECT 1 FROM sirasa.tickets t WHERE t.service_date=%s AND
               (t.final_status='AKTIF' OR EXISTS (SELECT 1 FROM sirasa.queue_entries q
                   WHERE q.ticket_id=t.id AND q.closed_at IS NULL)
                OR EXISTS (SELECT 1 FROM sirasa.visits v WHERE v.ticket_id=t.id AND v.ended_at IS NULL)))''',
            (day, shift_id, day))
        return tuple(cur.fetchone())


def zero_need(conn, day, shift_id, role, location_id, existing_id, old_needed, actor, reason):
    """Preserve existing override id; log old count in the same transaction."""
    if role not in ('LOKET','POLI','DOKTER'):
        raise ValueError('Role fasilitas tidak valid.')
    with conn.cursor() as cur:
        if existing_id is None:
            cur.execute('''INSERT INTO sirasa.operational_day_overrides
                (service_date,shift_id,duty_type,counter_id,clinic_id,room_id,needed,change_note,created_by)
                VALUES (%s,%s,%s,%s,%s,%s,0,%s,%s) RETURNING id''',
                (day, shift_id, role, location_id if role=='LOKET' else None,
                 location_id if role=='POLI' else None, location_id if role=='DOKTER' else None,
                 reason, actor))
        else:
            cur.execute('''UPDATE sirasa.operational_day_overrides SET needed=0,change_note=%s
                WHERE id=%s AND service_date=%s AND shift_id=%s AND needed=%s RETURNING id''',
                (reason,existing_id,day,shift_id,old_needed))
        row=cur.fetchone()
        if row is None:
            raise ValueError('Kebutuhan sudah berubah. Buka ulang rancangan.')
        return int(row[0])


def cancel_duty(conn, day, shift_id, duty_id, reason):
    with conn.cursor() as cur:
        cur.execute('''UPDATE sirasa.duty_assignments SET status='DIBATALKAN', change_reason=%s
            WHERE id=%s AND work_date=%s AND shift_id=%s AND status='TERJADWAL'
            RETURNING id''',(reason,duty_id,day,shift_id))
        if cur.fetchone() is None:
            raise ValueError('Penugasan berubah. Buka ulang rancangan.')


def close_daily(conn, day, daily_id, shift_id):
    with conn.cursor() as cur:
        cur.execute('''UPDATE sirasa.daily_shifts SET status='DITUTUP'
            WHERE id=%s AND work_date=%s AND shift_id=%s AND status='TERBUKA' RETURNING id''',
            (daily_id,day,shift_id))
        if cur.fetchone() is None:
            raise ValueError('Shift berubah. Buka ulang rancangan.')
