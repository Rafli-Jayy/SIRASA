"""01D1 — transaksi insert penugasan, tanpa perubahan schema."""
from __future__ import annotations


def lock_publication(conn):
    """Lock input dan penugasan, termasuk penulis lama yang tidak memakai service ini.

    READ COMMITTED membaca data terbaru setelah lock diperoleh. Lock bersifat
    transaksi; jangan memanggil fungsi ini ketika menunggu konfirmasi manusia.
    Timeout/deadlock diteruskan agar context manager membatalkan transaksi.
    """
    with conn.cursor() as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE')
        cur.execute("SET LOCAL lock_timeout = '3s'")
        cur.execute('LOCK TABLE sirasa.duty_assignments IN SHARE ROW EXCLUSIVE MODE')
        cur.execute('''LOCK TABLE sirasa.users, sirasa.shifts, sirasa.counters,
            sirasa.clinics, sirasa.rooms, sirasa.operational_weekly_demands,
            sirasa.operational_day_overrides, sirasa.staff_unavailability,
            sirasa.doctor_clinic_eligibility, sirasa.daily_shifts IN SHARE MODE''')


def insert_assignment(conn, *, user_id, day, shift_id, role, location_id, actor_id):
    if role not in ('LOKET', 'POLI', 'DOKTER'):
        raise ValueError('Role penugasan tidak didukung.')
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.duty_assignments
            (user_id, work_date, shift_id, duty_type, counter_id, clinic_id, room_id,
             created_by, status)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'TERJADWAL') RETURNING id''',
            (user_id, day, shift_id, role, location_id if role == 'LOKET' else None,
             location_id if role == 'POLI' else None,
             location_id if role == 'DOKTER' else None, actor_id))
        return int(cur.fetchone()[0])


def log_assignment(conn, actor_id, assignment_id):
    with conn.cursor() as cur:
        cur.execute('''INSERT INTO sirasa.activity_logs
            (actor_user_id, action, entity_name, entity_id, reason)
            VALUES (%s,%s,%s,%s,%s)''',
            (actor_id, 'CREATE', 'duty_assignments', assignment_id,
             'SCHED-01E3: penugasan disetujui ADMIN dari preview tervalidasi'))


def notify_admin(conn):
    # Kanal dan scope yang sama dengan app.realtime.publish_change.
    with conn.cursor() as cur:
        cur.execute('SELECT pg_notify(%s,%s)', ('sirasa_ui_v1','ADMIN'))
