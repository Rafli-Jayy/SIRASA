"""STAFF-AVAIL-02B: SQL penyimpanan pengecualian ketersediaan petugas.

Tidak menyentuh attendance, penugasan, pasien, antrean, atau sesi Dokter.
Hanya kolom dan tabel konstanta. Seluruh nilai pengguna memakai parameter psycopg.
"""
from __future__ import annotations


def _rows(connection, query, params=()):
    with connection.cursor() as cur:
        cur.execute(query, params)
        return [dict(zip([col.name for col in cur.description], row))
                for row in cur.fetchall()]


def _one(connection, query, params=()):
    values = _rows(connection, query, params)
    return values[0] if values else None


def now_wib(connection):
    row = _one(connection, "SELECT clock_timestamp() AT TIME ZONE 'Asia/Jakarta' AS now_wib")
    return row['now_wib']


def lock_staff(connection, staff_id):
    """Satu petugas dikunci untuk validasi status dan pencatatan baru."""
    return _one(connection, """
        SELECT id, role, is_active FROM sirasa.users WHERE id=%s FOR UPDATE
    """, (staff_id,))


def active_in_period(connection, starts_at, ends_at, staff_id=None):
    clause = ' AND staff_user_id=%s' if staff_id is not None else ''
    params = (ends_at, starts_at) + ((staff_id,) if staff_id is not None else ())
    return _rows(connection, """
        SELECT id, staff_user_id, starts_at, ends_at, recorded_by, recorded_at
        FROM sirasa.staff_unavailability
        WHERE revoked_at IS NULL AND starts_at < %s AND ends_at > %s
    """ + clause + " ORDER BY staff_user_id, starts_at, id", params)


def published_assignments(connection, first, last, staff_id=None):
    clause = ' AND da.user_id=%s' if staff_id is not None else ''
    params = (first, last) + ((staff_id,) if staff_id is not None else ())
    return _rows(connection, """
        SELECT da.id AS assignment_id, da.user_id AS staff_user_id,
               da.work_date, da.status, sh.start_time, sh.end_time
        FROM sirasa.duty_assignments da
        JOIN sirasa.shifts sh ON sh.id=da.shift_id
        WHERE da.work_date BETWEEN %s AND %s AND da.status='TERJADWAL'
    """ + clause + " ORDER BY da.work_date, sh.start_time, da.id", params)


def create(connection, staff_id, starts_at, ends_at, admin_id):
    with connection.cursor() as cur:
        cur.execute("""
            INSERT INTO sirasa.staff_unavailability
                (staff_user_id, starts_at, ends_at, recorded_by)
            VALUES (%s, %s, %s, %s)
            RETURNING id
        """, (staff_id, starts_at, ends_at, admin_id))
        return cur.fetchone()[0]


def lock_record(connection, record_id):
    return _one(connection, """
        SELECT id, staff_user_id, starts_at, ends_at, revoked_at
        FROM sirasa.staff_unavailability WHERE id=%s FOR UPDATE
    """, (record_id,))


def revoke(connection, record_id, admin_id):
    with connection.cursor() as cur:
        cur.execute("""
            UPDATE sirasa.staff_unavailability
            SET revoked_at=clock_timestamp(), revoked_by=%s
            WHERE id=%s AND revoked_at IS NULL
            RETURNING id
        """, (admin_id, record_id))
        row = cur.fetchone()
        return row[0] if row else None
