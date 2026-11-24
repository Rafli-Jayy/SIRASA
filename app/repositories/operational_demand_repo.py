"""SCHEDULE-DEMAND-001B: I/O pola kebutuhan; SQL hanya di repository.

Tidak membuat penugasan, tiket, pasien, kehadiran, atau sesi Dokter.
Seluruh nama tabel yang bervariasi berasal dari konstanta kode, bukan input.
"""
from __future__ import annotations

from . import admin_repo, schedule_repo

_LOCATION = {'LOKET': 'counter_id', 'POLI': 'clinic_id', 'DOKTER': 'room_id'}
_LOCATION_TABLE = {
    'LOKET': "SELECT c.is_active FROM sirasa.counters c WHERE c.id=%s",
    'POLI': "SELECT c.is_active FROM sirasa.clinics c WHERE c.id=%s",
    'DOKTER': """SELECT r.is_active AND c.is_active
                 FROM sirasa.rooms r JOIN sirasa.clinics c ON c.id=r.clinic_id
                 WHERE r.id=%s""",
}


def _rows(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        columns = [col.name for col in cur.description]
        return [dict(zip(columns, row)) for row in cur.fetchall()]


def today(conn):
    return schedule_repo.today(conn)


def lock_write(conn):
    """Serialisasi dengan generator jadwal lama dan perubahan kebutuhan lain."""
    schedule_repo.lock_generation(conn)
    with conn.cursor() as cur:
        cur.execute("LOCK TABLE sirasa.operational_weekly_demands, "
                    "sirasa.operational_day_overrides IN SHARE ROW EXCLUSIVE MODE")


def master_is_active(conn, duty_type, shift_id, location_id):
    # Panggilan dari service yang sudah memvalidasi role dan ID.
    if duty_type not in _LOCATION_TABLE:
        return False
    with conn.cursor() as cur:
        cur.execute("SELECT is_active, start_time < end_time FROM sirasa.shifts WHERE id=%s", (shift_id,))
        shift = cur.fetchone()
        if shift is None or not all(shift):
            return False
        cur.execute(_LOCATION_TABLE[duty_type], (location_id,))
        location = cur.fetchone()
        return location is not None and bool(location[0])


def weekly(conn, begin, end):
    return _rows(conn, """
      SELECT d.id,d.weekday,d.duty_type,d.shift_id,
             COALESCE(d.counter_id,d.clinic_id,d.room_id) AS location_id,
             d.needed,d.valid_from,d.valid_until,d.is_active,
             s.is_active AS shift_active,
             CASE d.duty_type
               WHEN 'LOKET' THEN ctr.is_active
               WHEN 'POLI' THEN cl.is_active
               WHEN 'DOKTER' THEN rm.is_active AND rcl.is_active
               ELSE FALSE END AS location_active
      FROM sirasa.operational_weekly_demands d
      JOIN sirasa.shifts s ON s.id=d.shift_id
      LEFT JOIN sirasa.counters ctr ON ctr.id=d.counter_id
      LEFT JOIN sirasa.clinics cl ON cl.id=d.clinic_id
      LEFT JOIN sirasa.rooms rm ON rm.id=d.room_id
      LEFT JOIN sirasa.clinics rcl ON rcl.id=rm.clinic_id
      WHERE d.is_active
        AND d.valid_from<=%s AND (d.valid_until IS NULL OR d.valid_until>=%s)
      ORDER BY d.weekday,d.shift_id,d.duty_type,d.id
    """, (end, begin))


def overrides(conn, begin, end):
    return _rows(conn, """
      SELECT d.id,d.service_date,d.duty_type,d.shift_id,
             COALESCE(d.counter_id,d.clinic_id,d.room_id) AS location_id,
             d.needed,d.change_note,
             s.is_active AS shift_active,
             CASE d.duty_type
               WHEN 'LOKET' THEN ctr.is_active
               WHEN 'POLI' THEN cl.is_active
               WHEN 'DOKTER' THEN rm.is_active AND rcl.is_active
               ELSE FALSE END AS location_active
      FROM sirasa.operational_day_overrides d
      JOIN sirasa.shifts s ON s.id=d.shift_id
      LEFT JOIN sirasa.counters ctr ON ctr.id=d.counter_id
      LEFT JOIN sirasa.clinics cl ON cl.id=d.clinic_id
      LEFT JOIN sirasa.rooms rm ON rm.id=d.room_id
      LEFT JOIN sirasa.clinics rcl ON rcl.id=rm.clinic_id
      WHERE d.service_date BETWEEN %s AND %s
      ORDER BY d.service_date,d.shift_id,d.duty_type,d.id
    """, (begin, end))


def has_published_assignment(conn, day, role, shift_id, location_id):
    field = _LOCATION.get(role)
    if field is None:
        return True
    # Nama field tidak berasal dari input: whitelist tiga konstanta.
    with conn.cursor() as cur:
        cur.execute(f"""
          SELECT EXISTS(SELECT 1 FROM sirasa.duty_assignments
            WHERE work_date=%s AND duty_type=%s AND shift_id=%s
              AND {field}=%s AND status='TERJADWAL')
        """, (day, role, shift_id, location_id))
        return bool(cur.fetchone()[0])


def create_weekly(conn, pattern, admin_id):
    counter = pattern.location_id if pattern.role == 'LOKET' else None
    clinic = pattern.location_id if pattern.role == 'POLI' else None
    room = pattern.location_id if pattern.role == 'DOKTER' else None
    with conn.cursor() as cur:
        cur.execute("""
          INSERT INTO sirasa.operational_weekly_demands
            (weekday,duty_type,shift_id,counter_id,clinic_id,room_id,
             needed,valid_from,valid_until,is_active,created_by)
          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
        """, (pattern.weekday,pattern.role,pattern.shift_id,counter,clinic,room,
              pattern.needed,pattern.valid_from,pattern.valid_until,pattern.enabled,admin_id))
        new_id = cur.fetchone()[0]
    admin_repo.log_action(conn,admin_id,'CREATE','operational_weekly_demands',new_id,
                          'Pola kebutuhan operasional dibuat ADMIN')
    return new_id


def create_override(conn, day, role, shift_id, location_id, needed, note, admin_id):
    counter = location_id if role == 'LOKET' else None
    clinic = location_id if role == 'POLI' else None
    room = location_id if role == 'DOKTER' else None
    with conn.cursor() as cur:
        cur.execute("""
          INSERT INTO sirasa.operational_day_overrides
            (service_date,duty_type,shift_id,counter_id,clinic_id,room_id,
             needed,change_note,created_by)
          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
        """, (day,role,shift_id,counter,clinic,room,needed,note,admin_id))
        new_id = cur.fetchone()[0]
    admin_repo.log_action(conn,admin_id,'CREATE','operational_day_overrides',new_id,
                          'Kebutuhan tanggal khusus: '+note)
    return new_id
