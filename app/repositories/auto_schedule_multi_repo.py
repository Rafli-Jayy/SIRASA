"""Snapshot/persistensi untuk AUTO-SCHEDULE-003. Tidak mengubah skema SQL."""
from __future__ import annotations

from datetime import datetime, time, timedelta

from . import admin_repo, schedule_repo
from .auto_schedule_repo import _rooms
from . import staff_availability_repo_02b as availability_repo


def snapshot(connection, begin, end):
    """Semua role memakai satu snapshot yang sama (DB transaction pemanggil)."""
    return {
        'today': schedule_repo.today(connection),
        'users': admin_repo.list_records(connection, 'users'),
        'shifts': admin_repo.list_records(connection, 'shifts'),
        'counters': admin_repo.list_records(connection, 'counters'),
        'clinics': admin_repo.list_records(connection, 'clinics'),
        'rooms': _rooms(connection),
        'daily': schedule_repo.daily(connection, begin - timedelta(days=7), end),
        'unavailability': availability_repo.active_in_period(
            connection, datetime.combine(begin, time.min),
            datetime.combine(end + timedelta(days=1), time.min)),
        'weekly': schedule_repo.weekly(connection, begin, end),
        'sessions': schedule_repo.sessions(connection, begin, end),
    }


def lock_for_generate(connection):
    schedule_repo.lock_generation(connection)
    with connection.cursor() as cur:
        cur.execute('LOCK TABLE sirasa.staff_unavailability IN SHARE MODE')


def save_assignment(connection, item, actor_id):
    """Pakai fungsi INSERT dan audit yang sama dengan generator 001."""
    loc = {'station_id': None, 'counter_id': None,
           'clinic_id': None, 'room_id': None}
    field = {'LOKET': 'counter_id', 'POLI': 'clinic_id',
             'DOKTER': 'room_id'}[item.role]
    loc[field] = item.location_id
    assignment_id = admin_repo.create_daily_assignment(
        connection, user_id=item.user_id, work_date=item.day,
        shift_id=item.shift_id, duty_type=item.role,
        location=loc, created_by=actor_id,
    )
    admin_repo.log_action(connection, actor_id, 'CREATE', 'duty_assignments',
                          assignment_id,
                          'AUTO-SCHEDULE-003: jadwal tiga role disetujui ADMIN')
    return assignment_id


def save_session(connection, key, actor_id):
    return schedule_repo.insert_session(connection, key, actor_id)
