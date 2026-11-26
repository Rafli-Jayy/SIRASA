"""01F3B1: snapshot dampak darurat. Seluruh query hanya membaca data."""
from .scheduling_inputs_repo import _rows, _shift_rows


def duties(conn, local_now):
    # Tugas hari ini yang sudah mulai, tugas dengan riwayat hari ini,
    # serta kehadiran hari sebelumnya yang masih terbuka.
    return _shift_rows(conn, """
        SELECT d.id, d.work_date, d.shift_id, d.duty_type, d.status,
               u.full_name, u.is_active AS staff_active,
               sh.name AS shift_name, sh.start_time, sh.end_time::text AS end_time,
               COALESCE(c.name, r.name, cl.name, '-') AS location,
               d.counter_id, COALESCE(d.clinic_id,r.clinic_id) AS clinic_id,
               d.room_id, a.id AS attendance_id,
               a.checked_in_at, a.checked_out_at, a.availability
        FROM sirasa.duty_assignments d
        JOIN sirasa.users u ON u.id=d.user_id
        JOIN LATERAL sirasa.effective_shift_window_004b3(d.work_date, d.shift_id) sh ON TRUE
        LEFT JOIN sirasa.counters c ON c.id=d.counter_id
        LEFT JOIN sirasa.rooms r ON r.id=d.room_id
        LEFT JOIN sirasa.clinics cl ON cl.id=COALESCE(d.clinic_id,r.clinic_id)
        LEFT JOIN sirasa.attendances a ON a.assignment_id=d.id
        WHERE d.duty_type IN ('LOKET','POLI','DOKTER')
          AND d.work_date <= %s
          AND ((d.work_date=%s AND d.status='TERJADWAL'
                AND (sh.start_time <= %s OR a.id IS NOT NULL))
               OR (a.id IS NOT NULL AND a.checked_out_at IS NULL))
        ORDER BY d.work_date, sh.start_time, d.id
    """, (local_now.date(), local_now.date(), local_now.time()))


def obligations(conn, duty):
    # Counts of unfinished records; do not expose patient identities.
    # Queue claims are facility-level indicators, not proof of ownership.
    rows = _rows(conn, """
        SELECT
          (SELECT count(*) FROM sirasa.counter_services cs
             WHERE cs.staff_attendance_id=%s AND cs.result='SEDANG_PROSES') AS counter_active,
          (SELECT count(*) FROM sirasa.examinations e
             WHERE e.doctor_attendance_id=%s AND e.ended_at IS NULL) AS exam_active,
          (SELECT count(*) FROM sirasa.queue_entries q
             WHERE q.status IN ('DIPANGGIL','DILAYANI')
               AND (SELECT ce.caller_attendance_id FROM sirasa.call_events ce
                    WHERE ce.queue_entry_id=q.id
                    ORDER BY ce.cycle_number DESC,ce.attempt_number DESC,ce.id DESC
                    LIMIT 1)=%s) AS own_calls,
          (SELECT count(*) FROM sirasa.queue_entries q
             WHERE q.status IN ('MENUNGGU','DIPANGGIL','DILAYANI','DITANGGUHKAN')
               AND ((q.stage='LOKET' AND q.claimed_counter_id=%s)
                 OR (q.stage='POLI' AND q.claimed_room_id=%s))) AS facility_claims,
          (SELECT count(*) FROM sirasa.visits v
             JOIN sirasa.clinic_sessions cs ON cs.id=v.clinic_session_id
             WHERE cs.clinic_id=%s AND cs.shift_id=%s AND cs.service_date=%s
               AND v.ended_at IS NULL) AS clinic_visits,
          (SELECT count(*) FROM sirasa.clinic_sessions cs
             WHERE cs.clinic_id=%s AND cs.shift_id=%s AND cs.service_date=%s) AS sessions
    """, (duty['attendance_id'], duty['attendance_id'], duty['attendance_id'],
          duty['counter_id'], duty['room_id'], duty['clinic_id'], duty['shift_id'],
          duty['work_date'], duty['clinic_id'], duty['shift_id'], duty['work_date']))
    return rows[0]
