"""Query read-only untuk rincian operasional satu Loket pada monitoring Admin.

Tidak mengambil identitas pasien atau mengubah status antrean.
"""

from .admin_monitor_repo import fetch


def counter_snapshot(connection, counter_id: int) -> dict | None:
    """Klaim aktif terbaru, panggilan terkait, dan awal pendaftaran jika ada."""
    rows = fetch(connection, """
        SELECT c.id, c.code, c.name, c.is_active,
               q.status, t.daily_number, t.category, t.service_date,
               ce.called_at AT TIME ZONE 'Asia/Jakarta' AS last_called_at,
               ce.call_type AS last_call_type,
               te.state AS voice_state,
               cs.started_at AT TIME ZONE 'Asia/Jakarta' AS registration_started_at
          FROM sirasa.counters c
          LEFT JOIN LATERAL (
              SELECT q1.id, q1.ticket_id, q1.status
                FROM sirasa.queue_entries q1
               WHERE q1.claimed_counter_id = c.id
                 AND q1.stage = 'LOKET'
                 AND q1.status IN ('DIPANGGIL', 'DILAYANI')
               ORDER BY q1.id DESC LIMIT 1
          ) q ON TRUE
          LEFT JOIN sirasa.tickets t ON t.id = q.ticket_id
          LEFT JOIN LATERAL (
              SELECT ce1.id, ce1.called_at, ce1.call_type
                FROM sirasa.call_events ce1
               WHERE ce1.queue_entry_id = q.id AND ce1.counter_id = c.id
               ORDER BY ce1.called_at DESC, ce1.id DESC LIMIT 1
          ) ce ON TRUE
          LEFT JOIN LATERAL (
              SELECT te1.state
                FROM sirasa.tts_events te1
               WHERE te1.call_event_id = ce.id
               ORDER BY te1.id DESC LIMIT 1
          ) te ON TRUE
          LEFT JOIN LATERAL (
              SELECT cs1.started_at
                FROM sirasa.counter_services cs1
               WHERE cs1.ticket_id = t.id AND cs1.counter_id = c.id
               ORDER BY cs1.id DESC LIMIT 1
          ) cs ON TRUE
         WHERE c.id = %s
    """, (counter_id,))
    return rows[0] if rows else None


def recent_events(connection, counter_id: int, day) -> list[dict]:
    """Lima event terbaru yang terbukti tercatat untuk Loket dan tanggal tiket.

    Bukan log klik/ketikan UI. Urutannya timestamp event, bukan asumsi tahap.
    """
    return fetch(connection, """
        SELECT event_type, at, daily_number, category, detail, staff
          FROM (
              SELECT 'PANGGILAN'::text AS event_type,
                     ce.called_at AT TIME ZONE 'Asia/Jakarta' AS at,
                     t.daily_number, t.category,
                     ce.call_type::text AS detail,
                     COALESCE(u.full_name, 'Petugas tidak diketahui') AS staff
                FROM sirasa.call_events ce
                JOIN sirasa.queue_entries qe ON qe.id = ce.queue_entry_id
                JOIN sirasa.tickets t ON t.id = qe.ticket_id
                LEFT JOIN sirasa.attendances a ON a.id = ce.caller_attendance_id
                LEFT JOIN sirasa.duty_assignments da ON da.id = a.assignment_id
                LEFT JOIN sirasa.users u ON u.id = da.user_id
               WHERE ce.counter_id = %s AND t.service_date = %s
              UNION ALL
              SELECT 'PENDAFTARAN DIMULAI'::text AS event_type,
                     cs.started_at AT TIME ZONE 'Asia/Jakarta' AS at,
                     t.daily_number, t.category,
                     '—'::text AS detail,
                     COALESCE(u.full_name, 'Petugas tidak diketahui') AS staff
                FROM sirasa.counter_services cs
                JOIN sirasa.tickets t ON t.id = cs.ticket_id
                LEFT JOIN sirasa.attendances a ON a.id = cs.staff_attendance_id
                LEFT JOIN sirasa.duty_assignments da ON da.id = a.assignment_id
                LEFT JOIN sirasa.users u ON u.id = da.user_id
               WHERE cs.counter_id = %s AND t.service_date = %s
                     AND cs.started_at IS NOT NULL
              UNION ALL
              SELECT 'PENDAFTARAN DITUTUP'::text AS event_type,
                     cs.finished_at AT TIME ZONE 'Asia/Jakarta' AS at,
                     t.daily_number, t.category,
                     COALESCE(cs.result::text, '—') AS detail,
                     COALESCE(u.full_name, 'Petugas tidak diketahui') AS staff
                FROM sirasa.counter_services cs
                JOIN sirasa.tickets t ON t.id = cs.ticket_id
                LEFT JOIN sirasa.attendances a ON a.id = cs.staff_attendance_id
                LEFT JOIN sirasa.duty_assignments da ON da.id = a.assignment_id
                LEFT JOIN sirasa.users u ON u.id = da.user_id
               WHERE cs.counter_id = %s AND t.service_date = %s
                     AND cs.finished_at IS NOT NULL
          ) events
         ORDER BY at DESC, event_type DESC, daily_number DESC
         LIMIT 5
    """, (counter_id, day, counter_id, day, counter_id, day))
