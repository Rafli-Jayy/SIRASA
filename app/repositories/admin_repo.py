"""Repository Admin — query untuk akun, master data, jadwal, dan audit.
UI mengumpulkan input, service memvalidasi, repository menjalankan SQL.
"""

from __future__ import annotations

from typing import Any
from ..realtime import publish_change
from ..services.scheduling_rules import shift_clock_sql
from .scheduling_inputs_repo import _decode_shift_ends


_LIST_QUERIES = {
    "users": """SELECT id, username, full_name, role, is_active
                 FROM sirasa.users ORDER BY id""",
    "clinics": """SELECT id, code, name, estimated_exam_minutes,
                     buffer_minutes, is_active FROM sirasa.clinics ORDER BY code""",
    "rooms": """SELECT r.id, c.name AS clinic, r.code, r.name, r.is_active
                   FROM sirasa.rooms r JOIN sirasa.clinics c ON c.id=r.clinic_id
                   ORDER BY c.code, r.code""",
    "counters": """SELECT id, code, name, is_active FROM sirasa.counters ORDER BY code""",
    "shifts": """SELECT id, name, start_time, end_time::text AS end_time, is_active
                    FROM sirasa.shifts ORDER BY start_time""",
    "weekly": """SELECT ws.id, u.username, u.full_name AS staff_name, ws.weekday, s.name AS shift,
                     ws.duty_type, ws.valid_from, ws.valid_until, ws.is_active,
                     CASE
                       WHEN ws.station_id IS NOT NULL THEN st.name
                       WHEN ws.counter_id IS NOT NULL THEN ctr.name
                       WHEN ws.clinic_id IS NOT NULL THEN cl.name
                       WHEN ws.room_id IS NOT NULL THEN rm.name || ' (' || rcl.name || ')'
                     END AS location_name
                     FROM sirasa.weekly_schedules ws
                     JOIN sirasa.users u ON u.id=ws.user_id
                     JOIN sirasa.shifts s ON s.id=ws.shift_id
                     LEFT JOIN sirasa.ticket_stations st ON st.id=ws.station_id
                     LEFT JOIN sirasa.counters ctr ON ctr.id=ws.counter_id
                     LEFT JOIN sirasa.clinics cl ON cl.id=ws.clinic_id
                     LEFT JOIN sirasa.rooms rm ON rm.id=ws.room_id
                     LEFT JOIN sirasa.clinics rcl ON rcl.id=rm.clinic_id
                     ORDER BY ws.weekday, s.start_time, ws.id""",
    "daily": """SELECT da.id, da.work_date, u.username, u.full_name AS staff_name, s.name AS shift,
                    da.duty_type, da.status,
                    CASE
                      WHEN da.station_id IS NOT NULL THEN st.name
                      WHEN da.counter_id IS NOT NULL THEN ctr.name
                      WHEN da.clinic_id IS NOT NULL THEN cl.name
                      WHEN da.room_id IS NOT NULL THEN rm.name || ' (' || rcl.name || ')'
                    END AS location_name
                    FROM sirasa.duty_assignments da
                    JOIN sirasa.users u ON u.id=da.user_id
                    JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date, da.shift_id) s ON TRUE
                    LEFT JOIN sirasa.ticket_stations st ON st.id=da.station_id
                    LEFT JOIN sirasa.counters ctr ON ctr.id=da.counter_id
                    LEFT JOIN sirasa.clinics cl ON cl.id=da.clinic_id
                    LEFT JOIN sirasa.rooms rm ON rm.id=da.room_id
                    LEFT JOIN sirasa.clinics rcl ON rcl.id=rm.clinic_id
                    ORDER BY da.work_date DESC, s.start_time, da.id""",
}

_INSERT_MASTER = {
    "clinic": """INSERT INTO sirasa.clinics
                (code, name, estimated_exam_minutes, buffer_minutes)
                VALUES (%s, %s, %s, %s) RETURNING id""",
    "room": """INSERT INTO sirasa.rooms (clinic_id, code, name)
              VALUES (%s, %s, %s) RETURNING id""",
    "counter": """INSERT INTO sirasa.counters (code, name)
                 VALUES (%s, %s) RETURNING id""",
    "shift": """INSERT INTO sirasa.shifts (name, start_time, end_time)
               VALUES (%s, %s::time, %s::time) RETURNING id""",
}


def _one_id(connection, sql: str, params: tuple[Any, ...]) -> int:
    """Ambil ID hasil INSERT RETURNING dari cursor."""
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return int(cursor.fetchone()[0])


def _fetch_records(connection, sql: str) -> list[dict[str, Any]]:
    """Ubah hasil query menjadi daftar record dict."""
    with connection.cursor() as cursor:
        cursor.execute(sql)
        columns = [column.name for column in cursor.description]
        return _decode_shift_ends([dict(zip(columns, row)) for row in cursor.fetchall()])


def list_records(connection, kind: str) -> list[dict[str, Any]]:
    """Hanya menerima kunci dari whitelist internal."""
    return _fetch_records(connection, _LIST_QUERIES[kind])


def get_admin_status(connection, user_id: int) -> tuple[str, bool] | None:
    """Baca role dan status aktif akun Administrator."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT role, is_active FROM sirasa.users WHERE id=%s",
            (user_id,),
        )
        return cursor.fetchone()


def create_staff(connection, username: str, full_name: str,
                 password_hash: str, role: str) -> int:
    """Simpan akun petugas baru dengan password yang sudah di-hash service."""
    return _one_id(connection, """INSERT INTO sirasa.users
        (username, full_name, password_hash, role)
        VALUES (%s, %s, %s, %s) RETURNING id""",
        (username, full_name, password_hash, role))


def lock_staff_management(connection) -> None:
    """Serialisasi perubahan status akun Admin untuk menjaga Admin terakhir."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", (20261114, 3003))


def get_staff_for_update(connection, staff_id: int) -> tuple[str, bool] | None:
    """Ambil akun target dengan kunci FOR UPDATE."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT role, is_active FROM sirasa.users WHERE id=%s FOR UPDATE",
            (staff_id,),
        )
        return cursor.fetchone()


def count_active_admins(connection) -> int:
    """Hitung Admin aktif supaya tidak bisa menonaktifkan Admin terakhir."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM sirasa.users WHERE role='ADMIN' AND is_active"
        )
        return int(cursor.fetchone()[0])


def set_staff_active(connection, staff_id: int, is_active: bool) -> None:
    """Ubah status aktif akun petugas."""
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE sirasa.users SET is_active=%s, updated_at=now() WHERE id=%s",
            (is_active, staff_id),
        )


def create_master(connection, kind: str, values: tuple[Any, ...]) -> int:
    """Tambah Poli/Ruang/Loket/Shift berdasarkan query yang ditetapkan."""
    if kind == "shift":
        name, start, end = values
        values = (name, shift_clock_sql(start), shift_clock_sql(end, end=True))
    return _one_id(connection, _INSERT_MASTER[kind], values)


def create_weekly_schedule(connection, *, user_id: int, weekday: int,
    shift_id: int, duty_type: str, location: dict[str, int | None],
    valid_from, valid_until, created_by: int) -> int:
    """Simpan pola penugasan berulang untuk hari tertentu."""
    return _one_id(connection, """INSERT INTO sirasa.weekly_schedules
        (user_id, weekday, shift_id, duty_type, station_id, counter_id,
         clinic_id, room_id, valid_from, valid_until, created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (user_id, weekday, shift_id, duty_type,
         location["station_id"], location["counter_id"],
         location["clinic_id"], location["room_id"],
         valid_from, valid_until, created_by))


def create_daily_assignment(connection, *, user_id: int, work_date,
    shift_id: int, duty_type: str, location: dict[str, int | None],
    created_by: int) -> int:
    """Simpan penugasan nyata pada satu tanggal dan shift."""
    return _one_id(connection, """INSERT INTO sirasa.duty_assignments
        (user_id, work_date, shift_id, duty_type, station_id, counter_id,
         clinic_id, room_id, created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (user_id, work_date, shift_id, duty_type,
         location["station_id"], location["counter_id"],
         location["clinic_id"], location["room_id"], created_by))


def log_action(connection, user_id: int, action: str, entity_name: str,
               entity_id: int, reason: str) -> None:
    """Jejak aksi CRUD Admin, di-commit bersama perubahan data."""
    with connection.cursor() as cursor:
        cursor.execute("""INSERT INTO sirasa.activity_logs
            (actor_user_id, action, entity_name, entity_id, reason)
            VALUES (%s,%s,%s,%s,%s)""",
            (user_id, action, entity_name, entity_id, reason))
    publish_change(connection, 'ADMIN')
