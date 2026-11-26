"""Operational reads and executor writes; SQL uses server clock, no UI clock writes."""
from .scheduling_inputs_repo import _rows


def lock(conn):
    conn.execute("SET LOCAL lock_timeout='3s'")
    conn.execute('SELECT sirasa.capacity_lock_rev006()')


def candidates(conn):
    return [r[0] for r in conn.execute('''SELECT a.id FROM sirasa.attendances a
      JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
      CROSS JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w
      LEFT JOIN sirasa.operational_checkout_countdowns cd ON cd.attendance_id=a.id
      WHERE a.checked_out_at IS NULL AND a.checked_in_at<=statement_timestamp()
      AND d.status='TERJADWAL' AND d.duty_type IN ('LOKET','POLI','DOKTER')
      AND (w.ends_at<=statement_timestamp() OR cd.attendance_id IS NOT NULL)
      ORDER BY cd.last_seen_at NULLS FIRST,a.id''').fetchall()]


def tick(conn,aid):
    conn.execute("SET LOCAL lock_timeout='2s'")
    return conn.execute('SELECT sirasa.operational_tick_rev006(%s)',(aid,)).fetchone()[0]


def schema_ready(conn):
    return conn.execute("SELECT to_regprocedure('sirasa.operational_tick_rev006(bigint)') IS NOT NULL").fetchone()[0]


def monitor(conn):
    return _rows(conn,'''SELECT d.id AS assignment_id,u.full_name,d.duty_type AS role,d.work_date,w.name AS shift_name,
      a.checked_out_at,s.ended,s.pending,s.seconds_left,s.worker_fresh,
      sirasa.clinical_availability_rev006(a.id,a.availability,d.duty_type,statement_timestamp()) AS availability
      FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
      JOIN sirasa.users u ON u.id=d.user_id
      LEFT JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date,d.shift_id) w ON true
      LEFT JOIN LATERAL sirasa.operational_status_rev006(a.id) s ON true
      WHERE d.duty_type IN ('LOKET','POLI','DOKTER') AND (a.checked_out_at IS NULL OR d.work_date=(statement_timestamp() AT TIME ZONE 'Asia/Jakarta')::date)
      ORDER BY a.checked_out_at NULLS FIRST,d.work_date DESC,d.id''',())


def rest_loket(conn,aid):
    # Caller has capacity lock and validated duty/attendance. Never abandon a claimed patient.
    busy=conn.execute('''SELECT EXISTS(SELECT 1 FROM sirasa.attendances a
      JOIN sirasa.duty_assignments d ON d.id=a.assignment_id JOIN sirasa.queue_entries q ON q.claimed_counter_id=d.counter_id
      WHERE a.id=%s AND q.stage='LOKET' AND q.status IN ('DIPANGGIL','DILAYANI'))
      OR EXISTS(SELECT 1 FROM sirasa.counter_services WHERE staff_attendance_id=%s AND result='SEDANG_PROSES')''',(aid,aid)).fetchone()[0]
    if busy:raise ValueError('Selesaikan nomor aktif sebelum istirahat.')
    if not conn.execute("UPDATE sirasa.attendances SET availability='ISTIRAHAT' WHERE id=%s AND availability='AKTIF' AND checked_out_at IS NULL RETURNING id",(aid,)).fetchone():
        raise ValueError('Kehadiran berubah.')
    conn.execute("SELECT sirasa.record_readiness_rev006(%s,'REST',NULL)",(aid,))


def normalize_loket(conn,aid):
    conn.execute("""UPDATE sirasa.attendances SET availability='AKTIF' WHERE id=%s AND checked_out_at IS NULL AND availability='ISTIRAHAT'
      AND sirasa.clinical_availability_rev006(id,availability,'LOKET',clock_timestamp())='AKTIF'""",(aid,))
