"""Query generator jadwal. Tidak mengubah schema atau record yang sudah ada."""
from .admin_repo import log_action


def fetch(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return [dict(zip([c.name for c in cur.description], row)) for row in cur.fetchall()]


def today(conn):
    return fetch(conn, "SELECT (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date AS day")[0]['day']


def lock_generation(conn):
    # Cegah generator paralel DAN INSERT manual, termasuk terminal versi lama.
    # Batas tunggu mencegah UI menggantung; semua kunci lepas saat commit/rollback.
    with conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout = '3s'")
        cur.execute("LOCK TABLE sirasa.users, sirasa.shifts, sirasa.clinics, sirasa.rooms, sirasa.counters, sirasa.weekly_schedules IN SHARE MODE")
        cur.execute("LOCK TABLE sirasa.duty_assignments IN SHARE ROW EXCLUSIVE MODE")


# Semua identifier berikut konstan internal, bukan input pengguna.
_FIELDS = """a.id, a.user_id, a.shift_id, a.duty_type, a.counter_id, a.clinic_id,
 a.room_id, a.station_id, u.full_name AS staff, u.role, u.is_active AS account_active,
 s.name AS shift, s.start_time, s.end_time, s.is_active AS shift_active,
 COALESCE(ctr.name, cl.name, rm.name, 'Lokasi legacy') AS location,
 CASE a.duty_type WHEN 'LOKET' THEN COALESCE(ctr.is_active,false)
 WHEN 'POLI' THEN COALESCE(cl.is_active,false)
 WHEN 'DOKTER' THEN COALESCE(rm.is_active AND rc.is_active,false)
 ELSE false END AS location_active,
 CASE WHEN a.duty_type='DOKTER' THEN rm.clinic_id ELSE a.clinic_id END AS target_clinic,
 COALESCE(rc.name, cl.name) AS clinic_name"""
_JOINS = """ JOIN sirasa.users u ON u.id=a.user_id
 JOIN sirasa.shifts s ON s.id=a.shift_id
 LEFT JOIN sirasa.counters ctr ON ctr.id=a.counter_id
 LEFT JOIN sirasa.clinics cl ON cl.id=a.clinic_id
 LEFT JOIN sirasa.rooms rm ON rm.id=a.room_id
 LEFT JOIN sirasa.clinics rc ON rc.id=rm.clinic_id"""


def weekly(conn, begin, end):
    return fetch(conn, "SELECT "+_FIELDS+", a.weekday, a.valid_from, a.valid_until FROM sirasa.weekly_schedules a"+_JOINS+" WHERE a.is_active AND a.valid_from<=%s AND (a.valid_until IS NULL OR a.valid_until>=%s) ORDER BY a.id", (end, begin))


def daily(conn, begin, end):
    return fetch(conn, "SELECT "+_FIELDS+", a.work_date, a.status, a.weekly_schedule_id FROM sirasa.duty_assignments a"+_JOINS+" WHERE a.work_date BETWEEN %s AND %s ORDER BY a.id", (begin, end))


def sessions(conn, begin, end):
    return fetch(conn, """SELECT cs.id, cs.service_date, cs.clinic_id, cs.shift_id,
        c.name AS clinic_name, s.name AS shift, s.start_time, s.end_time,
        c.is_active AND s.is_active AS active
        FROM sirasa.clinic_sessions cs JOIN sirasa.clinics c ON c.id=cs.clinic_id
        JOIN sirasa.shifts s ON s.id=cs.shift_id
        WHERE cs.service_date BETWEEN %s AND %s ORDER BY cs.service_date,c.name,s.start_time,cs.id""", (begin,end))


def insert_assignment(conn, row, actor):
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO sirasa.duty_assignments
            (user_id,work_date,shift_id,duty_type,counter_id,clinic_id,room_id,station_id,weekly_schedule_id,created_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (row['user_id'],row['work_date'],row['shift_id'],row['duty_type'],row['counter_id'],row['clinic_id'],row['room_id'],row['station_id'],row['id'],actor))
        id = cur.fetchone()[0]
    log_action(conn,actor,'CREATE','duty_assignments',id,'Generate jadwal mingguan')
    return id


def insert_session(conn, key, actor):
    day, clinic, shift = key
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO sirasa.clinic_sessions
            (service_date,clinic_id,shift_id,estimated_exam_minutes,buffer_minutes)
            SELECT %s,c.id,%s,c.estimated_exam_minutes,c.buffer_minutes
            FROM sirasa.clinics c WHERE c.id=%s AND c.is_active
            ON CONFLICT (clinic_id,service_date,shift_id) DO NOTHING RETURNING id""", (day,shift,clinic))
        found=cur.fetchone()
    if found:
        log_action(conn,actor,'CREATE','clinic_sessions',found[0],'Generate sesi dari penugasan Dokter')
    return bool(found)
