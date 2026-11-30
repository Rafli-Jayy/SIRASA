"""CHECKOUT-C-001: query kehadiran dan penguncian atomik; tanpa perubahan schema."""

from .scheduling_inputs_repo import _decode_shift_ends


def _rows(cur):
    keys = [c.name for c in cur.description]
    return _decode_shift_ends([dict(zip(keys, r)) for r in cur.fetchall()])


def open_duties(conn, user_id, role):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT da.id AS assignment_id, da.work_date, da.shift_id,
                   sh.name AS shift_name, sh.end_time::text AS end_time, da.counter_id, da.clinic_id,
                   a.id AS attendance_id, a.checked_in_at, a.checked_out_at,
                   (da.work_date < (statement_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
                    AND sh.ends_at <= statement_timestamp()) AS old_pending,
                   (sh.ends_at <= statement_timestamp()) AS checkout_ended,
                   sirasa.operational_pending_rev006(a.id) AS checkout_pending,
                   CASE WHEN da.duty_type='LOKET' THEN c.name ELSE cl.name END AS location
            FROM sirasa.duty_assignments da
            JOIN sirasa.attendances a ON a.assignment_id=da.id
            JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date, da.shift_id) sh ON TRUE
            LEFT JOIN sirasa.counters c ON c.id=da.counter_id
            LEFT JOIN sirasa.clinics cl ON cl.id=da.clinic_id
            WHERE da.user_id=%s AND da.duty_type=%s AND da.status='TERJADWAL'
              AND a.checked_out_at IS NULL
              AND da.work_date <= (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
            ORDER BY da.work_date DESC, sh.start_time DESC, da.id DESC
        """, (user_id, role))
        return _rows(cur)


def lock_assignment(conn, user_id, assignment_id, role):
    # Semua transaksi pelayanan sudah mendahulukan kunci duty.
    with conn.cursor() as cur:
        cur.execute("""
            SELECT da.id, da.work_date, da.shift_id, da.clinic_id,
                   da.counter_id, da.duty_type
            FROM sirasa.duty_assignments da
            WHERE da.id=%s AND da.user_id=%s AND da.duty_type=%s
              AND da.status='TERJADWAL'
              AND da.work_date <= (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
            FOR UPDATE OF da
        """, (assignment_id, user_id, role))
        r = cur.fetchone()
        return dict(zip([x.name for x in cur.description], r)) if r else None


def lock_attendance(conn, assignment_id):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT id, checked_out_at FROM sirasa.attendances
            WHERE assignment_id=%s FOR UPDATE
        """, (assignment_id,))
        return cur.fetchone()


def checkout_status(conn, attendance_id):
    """Read effective end and all shift obligations under existing locks."""
    with conn.cursor() as cur:
        cur.execute("SELECT ended, pending FROM sirasa.operational_status_rev006(%s)",
                    (attendance_id,))
        return cur.fetchone()


def lock_poli_queue(conn, clinic_id):
    # Serupa urutan poli_service: duty -> attendance -> queue_control.
    with conn.cursor() as cur:
        cur.execute("""
            SELECT id FROM sirasa.queue_controls
            WHERE queue_kind='POLI' AND clinic_id=%s FOR UPDATE
        """, (clinic_id,))
        return cur.fetchone() is not None


def ongoing_loket(conn, attendance_id):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT EXISTS(SELECT 1 FROM sirasa.counter_services
                          WHERE staff_attendance_id=%s AND result='SEDANG_PROSES')
        """, (attendance_id,))
        return bool(cur.fetchone()[0])


def ongoing_poli(conn, duty, attendance_id):
    # Kepemilikan panggilan ditentukan event paling mutakhir pada nomor aktif.
    # Kunci queue_control mencegah call/recall/arrival/mark_missed paralel.
    with conn.cursor() as cur:
        cur.execute("""
            SELECT EXISTS (
              SELECT 1 FROM sirasa.queue_entries qe
              JOIN sirasa.visits v ON v.ticket_id=qe.ticket_id
              JOIN sirasa.clinic_sessions cs ON cs.id=v.clinic_session_id
              WHERE qe.stage='POLI' AND qe.status='DIPANGGIL'
                AND cs.clinic_id=%s AND cs.shift_id=%s
                AND cs.service_date=%s
                AND (SELECT ce.caller_attendance_id FROM sirasa.call_events ce
                     WHERE ce.queue_entry_id=qe.id
                     ORDER BY ce.cycle_number DESC, ce.attempt_number DESC, ce.id DESC
                     LIMIT 1) = %s
            )
        """, (duty['clinic_id'], duty['shift_id'], duty['work_date'], attendance_id))
        return bool(cur.fetchone()[0])


def set_checkout(conn, attendance_id):
    with conn.cursor() as cur:
        cur.execute("""
            UPDATE sirasa.attendances
            SET checked_out_at=clock_timestamp()
            WHERE id=%s AND checked_out_at IS NULL
            RETURNING id
        """, (attendance_id,))
        return cur.fetchone() is not None
