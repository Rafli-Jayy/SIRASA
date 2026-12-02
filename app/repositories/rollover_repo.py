"""Penutupan tanggal lama. Semua mutasi dipanggil dalam satu transaksi Admin."""
from .loket_repo import _records

OPEN = ('MENUNGGU', 'DIPANGGIL', 'DILAYANI', 'DITANGGUHKAN')


def today(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT (clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date")
        return cur.fetchone()[0]


def lock_for_closure(conn):
    # EXCLUSIVE masih mengizinkan SELECT biasa, tetapi menolak DML/SELECT FOR UPDATE.
    # NOWAIT: bila petugas sedang bertransaksi, batalkan seluruh operasi Admin.
    with conn.cursor() as cur:
        cur.execute("""LOCK TABLE sirasa.queue_controls, sirasa.tickets,
            sirasa.queue_entries, sirasa.counter_services, sirasa.visits,
            sirasa.examinations, sirasa.exam_transfers, sirasa.call_events,
            sirasa.tts_events IN EXCLUSIVE MODE NOWAIT""")


def lock_recovery(conn):
    """Tambahan lock untuk bukti serah terima dan relasi kandidat pemulihan."""
    with conn.cursor() as cur:
        cur.execute("""LOCK TABLE sirasa.staff_readiness_history, sirasa.activity_logs,
            sirasa.clinic_sessions, sirasa.rooms, sirasa.ticket_capacity_reservations
            IN EXCLUSIVE MODE NOWAIT""")


# Satu baris per tiket (relasi stage dan visit unik pada schema).
_DETAIL = """
    SELECT t.id AS ticket_id, t.service_date, t.daily_number, t.final_status,
           l.id AS loket_id, l.status AS loket_status, l.claimed_counter_id,
           c.name AS counter_name, p.id AS poli_id, p.status AS poli_status,
           p.claimed_room_id, r.name AS room_name, s.id AS service_id,
           s.result AS service_result, v.id AS visit_id, v.status AS visit_status,
           (s.id IS NULL OR s.queue_entry_id=l.id) AS service_matches,
           (v.id IS NULL OR v.counter_service_id=s.id) AS visit_matches,
           EXISTS(SELECT 1 FROM sirasa.examinations e WHERE e.visit_id=v.id
                  AND e.ended_at IS NULL) AS active_exam,
           EXISTS(SELECT 1 FROM sirasa.exam_transfers x WHERE x.visit_id=v.id
                  AND x.status IN ('DIAJUKAN','DIKONFIRMASI_POLI')) AS active_transfer,
           EXISTS(SELECT 1 FROM sirasa.examinations e WHERE e.visit_id=v.id) AS has_exam,
           EXISTS(SELECT 1 FROM sirasa.staff_readiness_history h
                  WHERE h.queue_entry_id=p.id AND h.event_kind='ACCEPT') AS doctor_accepted,
           EXISTS(SELECT 1 FROM sirasa.activity_logs a WHERE a.entity_name='queue_entries'
                  AND a.entity_id=p.id AND a.action='DOKTER_ACCEPT') AS doctor_accept_logged,
           EXISTS(SELECT 1 FROM sirasa.exam_transfers x WHERE x.visit_id=v.id) AS has_transfer,
           COALESCE(t.closed_at IS NULL AND l.closed_at IS NOT NULL AND p.closed_at IS NULL
                  AND v.ended_at IS NULL AND s.finished_at IS NOT NULL
                  AND v.patient_id=s.patient_id AND s.requested_clinic_id=cs.clinic_id
                  AND cs.service_date=t.service_date AND r.clinic_id=cs.clinic_id
                  AND qc.queue_kind='POLI' AND qc.clinic_id=cs.clinic_id
                  AND NOT EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations cr
                         WHERE cr.ticket_id=t.id AND cr.clinic_session_id<>cs.id)
                  AND EXISTS(SELECT 1 FROM sirasa.effective_shift_window_004b3(cs.service_date,cs.shift_id) w
                         WHERE w.ends_at<=statement_timestamp()),false) AS recovery_context_ok
    FROM sirasa.tickets t
    LEFT JOIN sirasa.queue_entries l ON l.ticket_id=t.id AND l.stage='LOKET'
    LEFT JOIN sirasa.queue_entries p ON p.ticket_id=t.id AND p.stage='POLI'
    LEFT JOIN sirasa.counters c ON c.id=l.claimed_counter_id
    LEFT JOIN sirasa.rooms r ON r.id=p.claimed_room_id
    LEFT JOIN sirasa.counter_services s ON s.ticket_id=t.id
    LEFT JOIN sirasa.visits v ON v.ticket_id=t.id
    LEFT JOIN sirasa.clinic_sessions cs ON cs.id=v.clinic_session_id
    LEFT JOIN sirasa.queue_controls qc ON qc.id=p.queue_control_id
"""
_OPEN = """(t.final_status='AKTIF' OR l.status IN ('MENUNGGU','DIPANGGIL','DILAYANI','DITANGGUHKAN')
    OR p.status IN ('MENUNGGU','DIPANGGIL','DILAYANI','DITANGGUHKAN')
    OR s.result='SEDANG_PROSES' OR v.status IN ('MENUNGGU_POLI','DIPANGGIL_POLI',
       'SEDANG_DIPERIKSA','MENUNGGU_PENGALIHAN')
    OR EXISTS(SELECT 1 FROM sirasa.examinations e WHERE e.visit_id=v.id AND e.ended_at IS NULL)
    OR EXISTS(SELECT 1 FROM sirasa.exam_transfers x WHERE x.visit_id=v.id
              AND x.status IN ('DIAJUKAN','DIKONFIRMASI_POLI')))"""


def dates(conn, cutoff):
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT service_date FROM (" + _DETAIL +
                    " WHERE t.service_date < %s AND " + _OPEN +
                    ") a ORDER BY service_date", (cutoff,))
        rows = {r[0] for r in cur.fetchall()}
        cur.execute("""SELECT DISTINCT t.service_date FROM sirasa.tts_events te
            JOIN sirasa.call_events ce ON ce.id=te.call_event_id
            JOIN sirasa.queue_entries qe ON qe.id=ce.queue_entry_id
            JOIN sirasa.tickets t ON t.id=qe.ticket_id
            WHERE t.service_date < %s AND te.state IN ('MENUNGGU','DIPROSES')""", (cutoff,))
        return sorted(rows | {r[0] for r in cur.fetchall()})


def items(conn, day):
    with conn.cursor() as cur:
        cur.execute(_DETAIL + ' WHERE t.service_date=%s AND ' + _OPEN +
                    ' ORDER BY t.daily_number,t.id', (day,))
        return _records(cur)


def audio(conn, day):
    with conn.cursor() as cur:
        cur.execute("""SELECT te.id,te.state FROM sirasa.tts_events te
            JOIN sirasa.call_events ce ON ce.id=te.call_event_id
            JOIN sirasa.queue_entries qe ON qe.id=ce.queue_entry_id
            JOIN sirasa.tickets t ON t.id=qe.ticket_id
            WHERE t.service_date=%s AND te.state IN ('MENUNGGU','DIPROSES')
            ORDER BY te.id""", (day,))
        return tuple(cur.fetchall())


def _change(cur, sql, params):
    cur.execute(sql, params)
    if cur.rowcount != 1:
        raise RuntimeError('Rencana penutupan berubah dalam transaksi.')


def close_item(conn, item, registration=False):
    """Hanya dipanggil untuk baris yang sudah diklasifikasi dan dikonfirmasi."""
    with conn.cursor() as cur:
        if registration:
            _change(cur, """UPDATE sirasa.counter_services SET result='DIBATALKAN',
                finished_at=clock_timestamp(),result_note='Penutupan pendaftaran tanggal lama oleh Admin'
                WHERE id=%s AND result='SEDANG_PROSES'""", (item['service_id'],))
        if item['visit_id'] is not None:
            _change(cur, """UPDATE sirasa.visits SET status='DIBATALKAN',ended_at=clock_timestamp()
                WHERE id=%s AND status=%s""", (item['visit_id'],item['visit_status']))
        for stage in ('loket','poli'):
            if item[stage+'_status'] in OPEN:
                _change(cur, """UPDATE sirasa.queue_entries SET status=%s,
                    closed_at=clock_timestamp(),claimed_counter_id=NULL,claimed_room_id=NULL
                    WHERE id=%s AND status=%s""",
                    ('SELESAI' if registration else 'DIBATALKAN',item[stage+'_id'],item[stage+'_status']))
        _change(cur, """UPDATE sirasa.tickets SET final_status=%s,closed_at=clock_timestamp()
            WHERE id=%s AND final_status='AKTIF'""",
            ('GAGAL_DAFTAR' if registration else 'DIBATALKAN',item['ticket_id']))


def skip_audio(conn, ids):
    with conn.cursor() as cur:
        for ident in ids:
            _change(cur, """UPDATE sirasa.tts_events SET state='DILEWATI',
                finished_at=clock_timestamp(),failure_note='Tanggal pelayanan telah berakhir'
                WHERE id=%s AND state='MENUNGGU'""", (ident,))


def history(conn):
    with conn.cursor() as cur:
        cur.execute("""SELECT l.created_at AT TIME ZONE 'Asia/Jakarta' AS created_at,l.action,l.reason,COALESCE(u.full_name,'—') AS actor
            FROM sirasa.activity_logs l LEFT JOIN sirasa.users u ON u.id=l.actor_user_id
            WHERE l.action IN ('DAILY_ROLLOVER','DAILY_ROLLOVER_REGISTRATION','DAILY_ROLLOVER_RECOVERY')
            ORDER BY l.id DESC LIMIT 100""")
        return _records(cur)
