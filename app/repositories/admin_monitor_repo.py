"""Pembacaan monitoring Admin. Tidak mengunci antrean atau mengubah data."""
from .loket_repo import _DAILY_STREAK
from .scheduling_inputs_repo import _decode_shift_ends


def fetch(connection, sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        columns = [c.name for c in cursor.description]
        return _decode_shift_ends([dict(zip(columns, row)) for row in cursor.fetchall()])


def clock(connection):
    return fetch(connection, "SELECT transaction_timestamp() AT TIME ZONE 'Asia/Jakarta' AS wib")[0]['wib']


def active_service_dates(connection, day):
    """Read active dates from scheduled assignments and effective snapshots."""
    rows = fetch(connection, """
        WITH shift_keys AS (
            SELECT DISTINCT work_date,shift_id FROM sirasa.duty_assignments
             WHERE status='TERJADWAL' AND work_date=%s::date
        )
        SELECT DISTINCT k.work_date
          FROM shift_keys k
          JOIN LATERAL sirasa.effective_shift_window_004b3(k.work_date,k.shift_id) w ON TRUE
         WHERE w.is_active AND w.daily_status IS DISTINCT FROM 'DITUTUP'
           AND w.starts_at <= transaction_timestamp()
           AND transaction_timestamp() < w.ends_at
         ORDER BY k.work_date
    """, (day,))
    return tuple(row['work_date'] for row in rows)


def attendance(connection, day):
    return fetch(connection, """
        SELECT da.id, da.work_date, da.duty_type AS role, da.status AS assignment_status,
               u.full_name AS staff, (u.is_active AND u.role=da.duty_type) AS account_active,
               s.name AS shift, s.start_time, s.end_time::text AS end_time, s.is_active AS shift_active,
               s.daily_status,
               COALESCE(ct.name, cl.name, r.name) AS location,
               da.counter_id, COALESCE(da.clinic_id,r.clinic_id) AS clinic_id,
               da.room_id, da.shift_id,
               COALESCE(ct.is_active,cl.is_active,r.is_active AND rc.is_active,FALSE) AS location_active,
               a.checked_in_at AT TIME ZONE 'Asia/Jakarta' AS check_in,
               a.checked_out_at AT TIME ZONE 'Asia/Jakarta' AS check_out, a.availability
          FROM sirasa.duty_assignments da
          JOIN sirasa.users u ON u.id=da.user_id
          JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date, da.shift_id) s ON TRUE
          LEFT JOIN sirasa.attendances a ON a.assignment_id=da.id
          LEFT JOIN sirasa.counters ct ON ct.id=da.counter_id
          LEFT JOIN sirasa.clinics cl ON cl.id=da.clinic_id
          LEFT JOIN sirasa.rooms r ON r.id=da.room_id
          LEFT JOIN sirasa.clinics rc ON rc.id=r.clinic_id
         WHERE da.work_date=%s AND da.duty_type IN ('LOKET','POLI','DOKTER')
         ORDER BY s.start_time, da.duty_type, u.full_name,da.id
    """, (day,))


def totals(connection, day):
    return fetch(connection, """
        SELECT (SELECT count(*) FROM sirasa.tickets WHERE service_date=%s) AS issued,
               (SELECT count(*) FROM sirasa.tickets WHERE service_date=%s AND final_status='SELESAI') AS completed,
               (SELECT count(*) FROM sirasa.counter_services cs JOIN sirasa.tickets t ON t.id=cs.ticket_id
                 WHERE t.service_date=%s AND cs.result='BERHASIL') AS registered,
               (SELECT count(*) FROM sirasa.queue_entries q JOIN sirasa.tickets t ON t.id=q.ticket_id
                 WHERE t.service_date=%s AND q.stage='LOKET' AND q.status='MENUNGGU') AS loket_waiting,
               (SELECT count(*) FROM sirasa.queue_entries q JOIN sirasa.tickets t ON t.id=q.ticket_id
                 WHERE t.service_date=%s AND q.stage='POLI' AND q.status='MENUNGGU') AS poli_waiting,
               (SELECT count(*) FROM sirasa.queue_entries q JOIN sirasa.tickets t ON t.id=q.ticket_id
                 WHERE t.service_date < %s AND q.status IN ('DIPANGGIL','DILAYANI')
                 AND (q.claimed_counter_id IS NOT NULL OR q.claimed_room_id IS NOT NULL)) AS old_claims,
               (SELECT count(*) FROM sirasa.counters WHERE is_active) AS counters,
               (SELECT count(*) FROM sirasa.clinics WHERE is_active) AS clinics,
               (SELECT count(*) FROM sirasa.rooms WHERE is_active) AS rooms,
               (SELECT count(*) FROM sirasa.shifts WHERE is_active) AS shifts,
               (SELECT count(*) FROM sirasa.users WHERE is_active) AS active_staff,
               (SELECT count(*) FROM sirasa.users) AS total_staff
    """, (day,)*6)[0]


def loket(connection, day):
    counters = fetch(connection, """
        SELECT c.id,c.name,c.is_active,q.status,t.daily_number,t.category,t.service_date,
               voice.state AS voice_state, voice.tts_id AS voice_tts_id,
               voice.called_at AT TIME ZONE 'Asia/Jakarta' AS last_called_at,
               voice.call_type AS last_call_type,
               registration.started_at AT TIME ZONE 'Asia/Jakarta' AS registration_started_at
        FROM sirasa.counters c
        LEFT JOIN sirasa.queue_entries q ON q.claimed_counter_id=c.id AND q.stage='LOKET'
            AND q.status IN ('DIPANGGIL','DILAYANI')
        LEFT JOIN sirasa.tickets t ON t.id=q.ticket_id
        LEFT JOIN LATERAL (
            SELECT te.id AS tts_id, te.state, ce.called_at, ce.call_type
            FROM sirasa.call_events ce
            LEFT JOIN sirasa.tts_events te ON te.call_event_id=ce.id
            WHERE ce.queue_entry_id=q.id AND ce.counter_id=c.id
              AND ce.cycle_number=q.call_cycles
              AND q.status='DIPANGGIL' AND t.service_date=%s
            ORDER BY ce.id DESC,te.id DESC LIMIT 1
        ) voice ON TRUE
        LEFT JOIN LATERAL (
            SELECT cs.started_at
            FROM sirasa.counter_services cs
            WHERE cs.queue_entry_id=q.id AND cs.counter_id=c.id
              AND cs.result='SEDANG_PROSES' AND q.status='DILAYANI'
            ORDER BY cs.id DESC LIMIT 1
        ) registration ON TRUE
        ORDER BY c.code,c.id
    """, (day,))  # Klaim tanggal lama tetap terlihat; voice hanya untuk panggilan hari ini.
    groups = fetch(connection, """
        SELECT t.category,q.status,count(*) AS count
        FROM sirasa.queue_entries q JOIN sirasa.tickets t ON t.id=q.ticket_id
        WHERE t.service_date=%s AND q.stage='LOKET'
          AND q.status IN ('MENUNGGU','DITANGGUHKAN')
        GROUP BY t.category,q.status
    """, (day,))
    # Snapshot tanggal yang sama dengan laporan; urutan dan limit identik dengan Loket.
    streak_sql = _DAILY_STREAK.replace("(clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date", "%s")
    controls = fetch(connection, "SELECT qc.id," + streak_sql + " AS priority_streak FROM sirasa.queue_controls qc WHERE qc.queue_kind='LOKET'", (day,))
    streak = controls[0]['priority_streak'] if controls else None
    waiting = []
    if controls:
        for category in ('REGULER','PRIORITAS'):
            waiting.extend(fetch(connection, """
                SELECT t.daily_number,t.category,q.call_cycles
                FROM sirasa.queue_entries q JOIN sirasa.tickets t ON t.id=q.ticket_id
                WHERE q.queue_control_id=%s AND q.stage='LOKET' AND q.status='MENUNGGU'
                  AND t.category=%s AND t.service_date=%s
                ORDER BY q.queue_order,q.id LIMIT 3
            """, (controls[0]['id'],category,day)))
    return dict(counters=counters, groups=groups, streak=streak, waiting=waiting)


def poli(connection, day, now):
    clinics = fetch(connection, """
        SELECT c.id,c.name,c.is_active,
            count(q.id) FILTER (WHERE q.status='MENUNGGU') AS waiting,
            count(q.id) FILTER (WHERE q.status='DIPANGGIL') AS called,
            count(q.id) FILTER (WHERE q.status='DILAYANI') AS serving,
            count(q.id) FILTER (WHERE q.status='DITANGGUHKAN') AS suspended
        FROM sirasa.clinics c LEFT JOIN sirasa.queue_controls qc ON qc.clinic_id=c.id AND qc.queue_kind='POLI'
        LEFT JOIN (sirasa.queue_entries q JOIN sirasa.tickets t ON t.id=q.ticket_id AND t.service_date=%s)
          ON q.queue_control_id=qc.id AND q.stage='POLI'
        GROUP BY c.id,c.name,c.is_active,c.code ORDER BY c.code,c.id
    """, (day,))
    sessions = fetch(connection, """
        SELECT cs.id, cs.clinic_id,s.name AS shift,s.start_time,s.end_time::text AS end_time,
               CASE WHEN c.is_active AND s.is_active AND s.daily_status IS DISTINCT FROM 'DITUTUP'
                         AND s.starts_at <= transaction_timestamp()
                         AND transaction_timestamp() < s.ends_at
                    THEN sirasa.available_clinic_slots(cs.id) ELSE NULL END AS slots
        FROM sirasa.clinic_sessions cs JOIN LATERAL sirasa.effective_shift_window_004b3(cs.service_date, cs.shift_id) s ON TRUE
        JOIN sirasa.clinics c ON c.id=cs.clinic_id
        WHERE cs.service_date=%s ORDER BY s.start_time,cs.id
    """, (day,))
    rooms = fetch(connection, """
        SELECT r.id,r.clinic_id,r.name,r.is_active,q.status,t.daily_number,t.service_date,
               (e.id IS NOT NULL) AS exam_active, et.daily_number AS exam_number, et.service_date AS exam_date
        FROM sirasa.rooms r LEFT JOIN sirasa.queue_entries q ON q.claimed_room_id=r.id
             AND q.stage='POLI' AND q.status IN ('DIPANGGIL','DILAYANI')
        LEFT JOIN sirasa.tickets t ON t.id=q.ticket_id
        LEFT JOIN sirasa.examinations e ON e.room_id=r.id AND e.ended_at IS NULL
        LEFT JOIN sirasa.visits ev ON ev.id=e.visit_id LEFT JOIN sirasa.tickets et ON et.id=ev.ticket_id
        ORDER BY r.code,r.id
    """)
    return dict(clinics=clinics,sessions=sessions,rooms=rooms)


# Hanya kolom operasional; tidak mengambil identitas pasien, JSON audit atau rahasia akun.
HISTORY = {
    'attendance': """SELECT da.id, da.work_date, u.full_name AS staff,da.duty_type AS role,
                      da.status AS assignment_status,s.name AS shift,s.start_time,s.end_time::text AS end_time,
                      COALESCE(ct.name,cl.name,r.name) AS location,
                      a.checked_in_at AT TIME ZONE 'Asia/Jakarta' AS check_in,
                      a.checked_out_at AT TIME ZONE 'Asia/Jakarta' AS check_out,a.availability
                FROM sirasa.duty_assignments da JOIN sirasa.users u ON u.id=da.user_id JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date, da.shift_id) s ON TRUE
                LEFT JOIN sirasa.attendances a ON a.assignment_id=da.id LEFT JOIN sirasa.counters ct ON ct.id=da.counter_id
                LEFT JOIN sirasa.clinics cl ON cl.id=da.clinic_id LEFT JOIN sirasa.rooms r ON r.id=da.room_id
                WHERE da.work_date >= %s AND da.work_date <= %s AND da.duty_type IN ('LOKET','POLI','DOKTER')
                ORDER BY s.start_time, da.id LIMIT 101""",
    'calls': """SELECT ce.id, ce.called_at AT TIME ZONE 'Asia/Jakarta' AS at,
                t.daily_number,t.service_date,q.stage, t.category,ce.call_type,
                ce.cycle_number,ce.attempt_number,COALESCE(c.name,r.name) AS location,
                u.full_name AS staff
                FROM sirasa.call_events ce JOIN sirasa.queue_entries q ON q.id=ce.queue_entry_id
                JOIN sirasa.tickets t ON t.id=q.ticket_id
                LEFT JOIN sirasa.counters c ON c.id=ce.counter_id LEFT JOIN sirasa.rooms r ON r.id=ce.room_id
                JOIN sirasa.attendances a ON a.id=ce.caller_attendance_id JOIN sirasa.duty_assignments da ON da.id=a.assignment_id
                JOIN sirasa.users u ON u.id=da.user_id
                WHERE ce.called_at >= (%s::date::timestamp AT TIME ZONE 'Asia/Jakarta')
                AND ce.called_at < ((%s::date+1)::timestamp AT TIME ZONE 'Asia/Jakarta') ORDER BY ce.called_at DESC,ce.id DESC LIMIT 101""",
    'tts': """SELECT te.id,te.created_at AT TIME ZONE 'Asia/Jakarta' AS at,
                t.daily_number,t.service_date,q.stage,te.state,ce.call_type,ce.attempt_number,ce.cycle_number,
                te.claimed_at AT TIME ZONE 'Asia/Jakarta' AS claimed_at,te.finished_at AT TIME ZONE 'Asia/Jakarta' AS finished_at,
                (te.failure_note IS NOT NULL) AS has_failure_note
                FROM sirasa.tts_events te JOIN sirasa.call_events ce ON ce.id=te.call_event_id
                JOIN sirasa.queue_entries q ON q.id=ce.queue_entry_id JOIN sirasa.tickets t ON t.id=q.ticket_id
                WHERE te.created_at >= (%s::date::timestamp AT TIME ZONE 'Asia/Jakarta')
                AND te.created_at < ((%s::date+1)::timestamp AT TIME ZONE 'Asia/Jakarta') ORDER BY te.created_at DESC,te.id DESC LIMIT 101""",
    'activity': """SELECT al.id,al.created_at AT TIME ZONE 'Asia/Jakarta' AS at,
                al.action,al.entity_name,COALESCE(u.full_name,'Sistem / tidak diketahui') AS staff
                FROM sirasa.activity_logs al LEFT JOIN sirasa.users u ON u.id=al.actor_user_id
                WHERE al.created_at >= (%s::date::timestamp AT TIME ZONE 'Asia/Jakarta')
                AND al.created_at < ((%s::date+1)::timestamp AT TIME ZONE 'Asia/Jakarta') ORDER BY al.created_at DESC,al.id DESC LIMIT 101""",
    'service': """SELECT cs.id,cs.started_at AT TIME ZONE 'Asia/Jakarta' AS at,
                t.daily_number,t.service_date,t.category,cs.result,c.name AS location,cl.name AS clinic,v.status AS visit_status,
                cs.finished_at AT TIME ZONE 'Asia/Jakarta' AS finished_at
                FROM sirasa.counter_services cs JOIN sirasa.tickets t ON t.id=cs.ticket_id
                JOIN sirasa.counters c ON c.id=cs.counter_id LEFT JOIN sirasa.clinics cl ON cl.id=cs.requested_clinic_id
                LEFT JOIN sirasa.visits v ON v.counter_service_id=cs.id
                WHERE cs.started_at >= (%s::date::timestamp AT TIME ZONE 'Asia/Jakarta')
                AND cs.started_at < ((%s::date+1)::timestamp AT TIME ZONE 'Asia/Jakarta') ORDER BY cs.started_at DESC,cs.id DESC LIMIT 101""",
}


def history(connection, kind, day):
    return fetch(connection,HISTORY[kind],(day,day))


# Hasil dibatasi 7 detik oleh waktu database, bukan status card kosong.

def recent_loket_results(connection, day):
    """Hasil Loket yang baru dicatat, satu event terbaru per counter.

    BERHASIL/batal: counter_services; terlewat: audit LOKET_MISSED.
    Untuk log terlewat, counter disimpulkan dari panggilan terakhir *sebelum*
    audit tersebut, bukan dari claimed_counter_id yang sudah dikosongkan.
    Semua query SELECT, tanpa mutasi status atau trigger.
    """
    return fetch(connection, """
        WITH result_events AS (
            SELECT cs.counter_id, t.daily_number, t.category,
                   cs.finished_at AS event_at,
                   CASE cs.result
                       WHEN 'BERHASIL' THEN 'BERHASIL'
                       WHEN 'DIBATALKAN' THEN 'DIBATALKAN'
                       WHEN 'KAPASITAS_TIDAK_CUKUP' THEN 'KAPASITAS'
                   END::text AS result_kind,
                   ('SERVICE-' || cs.id::text) AS event_key
              FROM sirasa.counter_services cs
              JOIN sirasa.tickets t ON t.id=cs.ticket_id
             WHERE t.service_date=%s
               AND cs.result IN ('BERHASIL','DIBATALKAN','KAPASITAS_TIDAK_CUKUP')
               AND cs.finished_at >= transaction_timestamp() - interval '7 seconds'
               AND cs.finished_at <= transaction_timestamp()
            UNION ALL
            SELECT previous_call.counter_id, t.daily_number, t.category,
                   al.created_at AS event_at,
                   CASE
                       WHEN al.reason LIKE 'Nomor dipindahkan setelah lima antrean%%' THEN 'DIKEMBALIKAN'
                       WHEN al.reason LIKE 'Nomor ditangguhkan%%' THEN 'DITANGGUHKAN'
                       WHEN al.reason LIKE 'Tiket ditutup sebagai Tidak Hadir%%' THEN 'TIDAK_HADIR'
                   END::text AS result_kind,
                   ('MISSED-' || al.id::text) AS event_key
              FROM sirasa.activity_logs al
              JOIN sirasa.queue_entries qe ON qe.id=al.entity_id AND qe.stage='LOKET'
              JOIN sirasa.tickets t ON t.id=qe.ticket_id
              LEFT JOIN LATERAL (
                   SELECT ce.counter_id
                     FROM sirasa.call_events ce
                    WHERE ce.queue_entry_id=qe.id AND ce.counter_id IS NOT NULL
                      AND ce.called_at <= al.created_at
                    ORDER BY ce.called_at DESC, ce.id DESC LIMIT 1
              ) previous_call ON TRUE
             WHERE al.action='LOKET_MISSED' AND al.entity_name='queue_entries'
               AND t.service_date=%s
               AND al.created_at >= transaction_timestamp() - interval '7 seconds'
               AND al.created_at <= transaction_timestamp()
        )
        SELECT DISTINCT ON (counter_id)
               counter_id,daily_number,category,event_at,result_kind,event_key
          FROM result_events
         WHERE counter_id IS NOT NULL AND result_kind IS NOT NULL
         ORDER BY counter_id,event_at DESC,event_key DESC
    """, (day, day))
