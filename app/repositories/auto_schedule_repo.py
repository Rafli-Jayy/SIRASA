"""Pembacaan dan penyimpanan generator otomatis; SQL hanya di repository."""
from __future__ import annotations

from datetime import datetime, time, timedelta

from . import admin_repo, schedule_repo
from . import staff_availability_repo_02b as availability_repo


def snapshot(connection, begin, end, role):
    """Sumber data untuk preview. Tidak melakukan perubahan database."""
    locations = {
        'LOKET': admin_repo.list_records(connection, 'counters'),
        'POLI': admin_repo.list_records(connection, 'clinics'),
        'DOKTER': _rooms(connection),
    }[role]
    return {
        'today': schedule_repo.today(connection),
        'users': admin_repo.list_records(connection, 'users'),
        'shifts': admin_repo.list_records(connection, 'shifts'),
        'locations': locations,
        # Baca 7 hari sebelumnya: batas hari kerja dan jeda shift tidak buta di awal periode.
        'daily': schedule_repo.daily(connection, begin - timedelta(days=7), end),
        'unavailability': availability_repo.active_in_period(
            connection, datetime.combine(begin, time.min),
            datetime.combine(end + timedelta(days=1), time.min)),
        'weekly': schedule_repo.weekly(connection, begin, end),
        'sessions': schedule_repo.sessions(connection, begin, end) if role == 'DOKTER' else [],
    }


def _rooms(connection):
    """Dokter hanya boleh mendapat ruang yang Poli induknya aktif."""
    return schedule_repo.fetch(connection, """
        SELECT r.id, r.name, (r.is_active AND c.is_active) AS is_active,
               r.clinic_id, c.name AS clinic_name
        FROM sirasa.rooms r JOIN sirasa.clinics c ON c.id=r.clinic_id
        ORDER BY c.name, r.name, r.id
    """)


def lock_for_generate(connection):
    """Gunakan kunci yang sama dengan generator mingguan lama."""
    schedule_repo.lock_generation(connection)
    # Mencegah perubahan pengecualian saat recheck -> INSERT penugasan.
    with connection.cursor() as cur:
        cur.execute('LOCK TABLE sirasa.staff_unavailability IN SHARE MODE')


def save_assignment(connection, item, admin_id):
    location = {
        'station_id': None, 'counter_id': None, 'clinic_id': None, 'room_id': None,
    }
    field = {'LOKET': 'counter_id', 'POLI': 'clinic_id', 'DOKTER': 'room_id'}[item.role]
    location[field] = item.location_id
    new_id = admin_repo.create_daily_assignment(
        connection, user_id=item.user_id, work_date=item.day,
        shift_id=item.shift_id, duty_type=item.role,
        location=location, created_by=admin_id,
    )
    admin_repo.log_action(connection, admin_id, 'CREATE', 'duty_assignments',
                          new_id, 'AUTO-SCHEDULE-001: jadwal otomatis disetujui ADMIN')
    return new_id


def save_doctor_session(connection, key, admin_id):
    return schedule_repo.insert_session(connection, key, admin_id)
