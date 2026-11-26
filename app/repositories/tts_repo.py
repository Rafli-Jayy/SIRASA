"""Repository TTS — menyimpan dan memproses event suara di PostgreSQL.
Worker memanggil fungsi-fungsi ini; tidak memanggil piper.exe langsung.
"""
from __future__ import annotations

from typing import Any


# Satu speaker/worker untuk setiap database. Session advisory lock tetap aktif
# saat transaksi COMMIT, berbeda dengan pg_try_advisory_xact_lock.
_ADVISORY_KEY = (2026, 4101)


def acquire_speaker_lock(connection) -> bool:
    """Kunci advisory PostgreSQL untuk satu worker speaker aktif."""
    with connection.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s,%s)", _ADVISORY_KEY)
        return bool(cur.fetchone()[0])


def release_speaker_lock(connection) -> None:
    """Lepas kunci speaker yang sebelumnya diambil."""
    with connection.cursor() as cur:
        cur.execute("SELECT pg_advisory_unlock(%s,%s)", _ADVISORY_KEY)


def _record(cur) -> dict[str, Any] | None:
    """Bentuk satu hasil cursor menjadi dictionary."""
    row = cur.fetchone()
    if row is None:
        return None
    return dict(zip((col.name for col in cur.description), row))


def oldest_pending(connection) -> dict[str, Any] | None:
    """Kunci hanya satu pekerjaan. Event tidak relevan akan dilewati."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT te.id AS tts_event_id, t.daily_number, qe.stage,
                 ce.attempt_number,
                 c.name AS counter_name, r.name AS room_name,
                 p.full_name AS full_name,
                 (t.service_date=(clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
                  AND qe.status='DIPANGGIL'
                  AND ce.cycle_number=qe.call_cycles
                  AND ce.id=(SELECT MAX(ce2.id) FROM sirasa.call_events ce2
                             WHERE ce2.queue_entry_id=qe.id)) AS relevant
          FROM sirasa.tts_events te
          JOIN sirasa.call_events ce ON ce.id=te.call_event_id
          JOIN sirasa.queue_entries qe ON qe.id=ce.queue_entry_id
          JOIN sirasa.tickets t ON t.id=qe.ticket_id
          LEFT JOIN sirasa.counters c ON c.id=ce.counter_id
          LEFT JOIN sirasa.rooms r ON r.id=ce.room_id
          LEFT JOIN sirasa.visits v ON qe.stage='POLI' AND v.ticket_id=t.id AND v.ended_at IS NULL
          LEFT JOIN sirasa.patients p ON p.id=v.patient_id
          WHERE te.state='MENUNGGU'
          ORDER BY te.created_at,te.id LIMIT 1 FOR UPDATE OF te SKIP LOCKED
        """)
        return _record(cur)


def is_current_call(connection, tts_event_id: int) -> bool:
    """Periksa ulang sesudah claim, karena pasien mungkin sudah dilayani."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT EXISTS (
            SELECT 1 FROM sirasa.tts_events te
            JOIN sirasa.call_events ce ON ce.id=te.call_event_id
            JOIN sirasa.queue_entries qe ON qe.id=ce.queue_entry_id
            JOIN sirasa.tickets t ON t.id=qe.ticket_id
            WHERE te.id=%s
              AND t.service_date=(clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
              AND qe.status='DIPANGGIL' AND ce.cycle_number=qe.call_cycles
              AND ce.id=(SELECT MAX(ce2.id) FROM sirasa.call_events ce2
                         WHERE ce2.queue_entry_id=qe.id)
          )
        """, (tts_event_id,))
        return bool(cur.fetchone()[0])


def mark_processing(connection, tts_event_id: int) -> None:
    """Ubah status event menjadi SEDANG_DIPROSES."""
    with connection.cursor() as cur:
        cur.execute("""
          UPDATE sirasa.tts_events
          SET state='DIPROSES',claimed_at=clock_timestamp(),failure_note=NULL
          WHERE id=%s AND state='MENUNGGU'
        """, (tts_event_id,))
        if cur.rowcount != 1:
            raise RuntimeError("Event TTS sudah diambil oleh proses lain.")


def mark_finished(connection, tts_event_id: int, state: str, note: str | None = None) -> None:
    """Tandai event sebagai DIPUTAR/DILEWATI/GAGAL."""
    if state not in ("DIPUTAR", "DILEWATI", "GAGAL"):
        raise ValueError("Status akhir TTS tidak valid.")
    with connection.cursor() as cur:
        cur.execute("""
          UPDATE sirasa.tts_events
          SET state=%s,finished_at=clock_timestamp(),failure_note=%s
          WHERE id=%s AND state IN ('MENUNGGU','DIPROSES')
        """, (state, note, tts_event_id))
        if cur.rowcount != 1:
            raise RuntimeError("Status event suara berubah di luar worker.")


def recover_interrupted(connection) -> int:
    """Pemulihan manual: tidak memutar otomatis karena hasil audio sebelumnya tidak pasti."""
    with connection.cursor() as cur:
        cur.execute("""
          UPDATE sirasa.tts_events
          SET state='GAGAL',finished_at=clock_timestamp(),
              failure_note='Proses suara terputus; perlu pemeriksaan sebelum diputar ulang'
          WHERE state='DIPROSES'
        """)
        return cur.rowcount


def retry_failed_if_current(connection, tts_event_id: int) -> bool:
    """Operator memilih ID secara eksplisit; suara lama yang tidak relevan ditolak."""
    if not is_current_call(connection, tts_event_id):
        return False
    with connection.cursor() as cur:
        cur.execute("""
          UPDATE sirasa.tts_events
          SET state='MENUNGGU',claimed_at=NULL,finished_at=NULL,failure_note=NULL
          WHERE id=%s AND state='GAGAL'
        """, (tts_event_id,))
        return cur.rowcount == 1


def latest_call_voice(connection, queue_id, cycle):
    """ID event terakhir per antrean/siklus, bukan nomor tiket tampilan."""
    with connection.cursor() as cur:
        cur.execute('''SELECT ce.id AS call_id, te.id AS tts_id, te.state
            FROM sirasa.call_events ce
            LEFT JOIN sirasa.tts_events te ON te.call_event_id=ce.id
            WHERE ce.queue_entry_id=%s AND ce.cycle_number=%s
            ORDER BY ce.id DESC LIMIT 1''', (queue_id, cycle))
        return _record(cur)


def try_manual_speaker_lock(connection):
    with connection.cursor() as cur:
        cur.execute('SELECT pg_try_advisory_xact_lock(%s,%s)', _ADVISORY_KEY)
        return bool(cur.fetchone()[0])
