"""Query Kios: penugasan, check-in, dan penerbitan tiket atomik.

Tidak menentukan hak akses/UI. Semua parameter pengguna memakai placeholder psycopg.
"""
from __future__ import annotations

from typing import Any


_DUTIES_SQL = """
    SELECT da.id AS assignment_id, da.station_id,
           st.code AS station_code, st.name AS station_name,
           sh.name AS shift_name, sh.start_time, sh.end_time,
           u.role AS user_role, u.is_active AS user_active,
           st.is_active AS station_active, sh.is_active AS shift_active,
           (da.work_date = (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
            AND (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::time >= sh.start_time
            AND (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::time < sh.end_time
           ) AS in_shift,
           a.id AS attendance_id, a.checked_out_at, a.availability
      FROM sirasa.duty_assignments da
      JOIN sirasa.users u ON u.id = da.user_id
      JOIN sirasa.shifts sh ON sh.id = da.shift_id
      JOIN sirasa.ticket_stations st ON st.id = da.station_id
      LEFT JOIN sirasa.attendances a ON a.assignment_id = da.id
     WHERE da.user_id = %s AND da.duty_type = 'PENERBIT_TIKET'
       AND da.status = 'TERJADWAL'
       AND da.work_date = (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
"""


def _fetch_dicts(cursor) -> list[dict[str, Any]]:
    columns = [col.name for col in cursor.description]
    return [dict(zip(columns, values)) for values in cursor.fetchall()]


def get_account_status(connection, user_id: int) -> tuple[str, bool] | None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT role, is_active FROM sirasa.users WHERE id=%s",
            (user_id,),
        )
        return cursor.fetchone()


def list_duties(connection, user_id: int) -> list[dict[str, Any]]:
    with connection.cursor() as cursor:
        cursor.execute(_DUTIES_SQL + " ORDER BY sh.start_time, st.code, da.id", (user_id,))
        return _fetch_dicts(cursor)


def lock_duty(connection, user_id: int, assignment_id: int) -> dict[str, Any] | None:
    """Kunci penugasan saat check-in atau penerbitan, bukan seluruh antrean."""
    with connection.cursor() as cursor:
        cursor.execute(
            _DUTIES_SQL + " AND da.id=%s FOR UPDATE OF da",
            (user_id, assignment_id),
        )
        rows = _fetch_dicts(cursor)
    return rows[0] if rows else None


def lock_attendance(connection, attendance_id: int) -> tuple[str, Any] | None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT availability, checked_out_at FROM sirasa.attendances WHERE id=%s FOR UPDATE",
            (attendance_id,),
        )
        return cursor.fetchone()


def insert_checkin(connection, assignment_id: int) -> int:
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO sirasa.attendances (assignment_id, availability) "
            "VALUES (%s, 'AKTIF') RETURNING id",
            (assignment_id,),
        )
        return int(cursor.fetchone()[0])


def issue_ticket(connection, category: str, attendance_id: int,
                 station_id: int) -> dict[str, Any]:
    """Satu pemanggilan fungsi SQL = satu tiket; jangan ekspansi record `(fn()).*`."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id, service_date, daily_number, category "
            "FROM sirasa.issue_ticket(%s, %s, %s)",
            (category, attendance_id, station_id),
        )
        values = cursor.fetchone()
        if values is None:
            raise RuntimeError("Database tidak mengembalikan tiket baru.")
        return dict(zip(("id", "service_date", "daily_number", "category"), values))


def log_kiosk_action(connection, actor_user_id: int, action: str,
                     entity_name: str, entity_id: int, reason: str) -> None:
    """Log dan mutasi berada dalam satu transaksi koneksi."""
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO sirasa.activity_logs "
            "(actor_user_id, action, entity_name, entity_id, reason) "
            "VALUES (%s, %s, %s, %s, %s)",
            (actor_user_id, action, entity_name, entity_id, reason),
        )
