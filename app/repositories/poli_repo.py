"""Repository Poli — seluruh query, lock baris, update status dan audit;
tidak punya menu, tidak memutuskan nomor mana yang boleh dipanggil.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any
from ..realtime import publish_change
from .scheduling_inputs_repo import _decode_shift_ends


_DUTIES = """
SELECT da.id AS assignment_id,da.clinic_id,c.name AS clinic_name,
       sh.id AS shift_id,sh.name AS shift_name,sh.start_time,sh.end_time::text AS end_time,
       u.role AS user_role,u.is_active AS user_active,
       c.is_active AS clinic_active,sh.is_active AS shift_active,
       (sh.starts_at <= statement_timestamp()
        AND statement_timestamp() < sh.ends_at
        AND sh.daily_status IS DISTINCT FROM 'DITUTUP'
       ) AS in_shift,
       (sh.ends_at <= statement_timestamp()) AS checkout_ended,
       CASE WHEN a.id IS NOT NULL THEN sirasa.operational_pending_rev006(a.id) END AS checkout_pending,
       a.id AS attendance_id,a.checked_out_at,a.availability,da.work_date
FROM sirasa.duty_assignments da
JOIN sirasa.users u ON u.id=da.user_id
JOIN sirasa.clinics c ON c.id=da.clinic_id
JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date, da.shift_id) sh ON TRUE
LEFT JOIN sirasa.attendances a ON a.assignment_id=da.id
WHERE da.user_id=%s AND da.duty_type='POLI'
  AND da.status='TERJADWAL'
  AND da.work_date=(statement_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
"""


_CALLED = """
SELECT qe.id AS queue_id,qe.ticket_id,v.id AS visit_id,
       t.daily_number,t.category,qe.status,qe.call_cycles,
       qe.claimed_room_id AS room_id,r.name AS room_name
FROM sirasa.queue_entries qe
JOIN sirasa.tickets t ON t.id=qe.ticket_id
JOIN sirasa.visits v ON v.ticket_id=t.id
JOIN sirasa.clinic_sessions cs ON cs.id=v.clinic_session_id
JOIN sirasa.rooms r ON r.id=qe.claimed_room_id
WHERE qe.stage='POLI' AND cs.clinic_id=%s AND cs.shift_id=%s
  AND cs.service_date=%s
  AND qe.status IN ('DIPANGGIL','DILAYANI')
"""


def _rows(cursor) -> list[dict[str, Any]]:
    """Ubah beberapa baris cursor menjadi daftar dictionary."""
    keys = [item.name for item in cursor.description]
    return _decode_shift_ends([dict(zip(keys, row)) for row in cursor.fetchall()])


def _one(cursor):
    """Ambil baris pertama hasil cursor sebagai dictionary."""
    results = _rows(cursor)
    return results[0] if results else None


def account_status(connection, user_id: int):
    """Baca role dan status akun petugas Poli."""
    with connection.cursor() as cur:
        cur.execute("SELECT role,is_active FROM sirasa.users WHERE id=%s", (user_id,))
        return cur.fetchone()


def list_duties(connection, user_id: int):
    """Ambil seluruh penugasan Poli aktif untuk hari ini."""
    with connection.cursor() as cur:
        cur.execute(_DUTIES + " ORDER BY da.work_date,sh.start_time,c.name", (user_id,))
        return _rows(cur)


def lock_duty(connection, user_id: int, assignment_id: int):
    """Kunci penugasan Poli saat aksi akan mengubah database."""
    with connection.cursor() as cur:
        cur.execute(_DUTIES + " AND da.id=%s FOR UPDATE OF da", (user_id, assignment_id))
        return _one(cur)


def lock_attendance(connection, attendance_id: int):
    """Kunci catatan check-in petugas."""
    with connection.cursor() as cur:
        cur.execute("SELECT availability,checked_out_at FROM sirasa.attendances "
                    "WHERE id=%s FOR UPDATE", (attendance_id,))
        return cur.fetchone()


def insert_checkin(connection, assignment_id: int):
    """Simpan check-in Poli dan kembalikan ID kehadiran."""
    with connection.cursor() as cur:
        cur.execute("INSERT INTO sirasa.attendances(assignment_id,availability) "
                    "VALUES (%s,'AKTIF') RETURNING id", (assignment_id,))
        return int(cur.fetchone()[0])


def queue_control_for_update(connection, clinic_id: int):
    """Kunci satu antrean Poli agar dua petugas tidak memanggil nomor sama."""
    with connection.cursor() as cur:
        cur.execute("SELECT id FROM sirasa.queue_controls "
                    "WHERE queue_kind='POLI' AND clinic_id=%s FOR UPDATE", (clinic_id,))
        row = cur.fetchone()
        return int(row[0]) if row else None


def queue_summary(connection, clinic_id: int, shift_id: int, service_date):
    """Hitung antrean Poli berdasarkan tahap dan status."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.status,COUNT(*)::integer
          FROM sirasa.queue_entries qe
          JOIN sirasa.visits v ON v.ticket_id=qe.ticket_id
          JOIN sirasa.clinic_sessions cs ON cs.id=v.clinic_session_id
          WHERE qe.stage='POLI' AND cs.clinic_id=%s AND cs.shift_id=%s
            AND cs.service_date=%s
          GROUP BY qe.status
        """, (clinic_id,shift_id,service_date))
        return {str(status):int(total) for status,total in cur.fetchall()}


def called_entries(connection, clinic_id: int, shift_id: int, service_date):
    """Daftar nomor aktif yang sedang dipanggil/menunggu dokter di Poli."""
    with connection.cursor() as cur:
        cur.execute(_CALLED + " ORDER BY qe.id", (clinic_id,shift_id,service_date))
        return _rows(cur)


def called_for_update(connection, clinic_id: int, shift_id: int, queue_id: int, service_date):
    """Kunci satu panggilan aktif sebelum recall/hadir/terlewat."""
    with connection.cursor() as cur:
        cur.execute(_CALLED + " AND qe.id=%s FOR UPDATE OF qe,v", (clinic_id,shift_id,service_date,queue_id))
        return _one(cur)


def available_rooms(connection, clinic_id: int, shift_id: int, service_date):
    """Dokter hadir dan SIAP; ruang tidak sedang dipanggil/diperiksa."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT r.id AS room_id,r.name AS room_name,u.full_name AS doctor_name
          FROM sirasa.rooms r
          JOIN sirasa.duty_assignments da ON da.room_id=r.id
          JOIN sirasa.users u ON u.id=da.user_id
          JOIN sirasa.attendances a ON a.assignment_id=da.id
          JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date, da.shift_id) sh ON TRUE
          WHERE r.clinic_id=%s AND da.shift_id=%s
            AND da.duty_type='DOKTER' AND da.status='TERJADWAL'
            AND da.work_date=%s
            AND u.role='DOKTER' AND u.is_active AND r.is_active AND sh.is_active
            AND sh.starts_at <= statement_timestamp()
            AND statement_timestamp() < sh.ends_at
            AND sh.daily_status IS DISTINCT FROM 'DITUTUP'
            AND a.checked_out_at IS NULL AND a.availability='SIAP'
            AND NOT EXISTS (
              SELECT 1 FROM sirasa.examinations e
              WHERE e.room_id=r.id AND e.ended_at IS NULL)
            AND NOT EXISTS (
              SELECT 1 FROM sirasa.queue_entries qe
              WHERE qe.claimed_room_id=r.id AND qe.stage='POLI'
                AND qe.status IN ('DIPANGGIL','DILAYANI'))
          ORDER BY r.name, r.id FOR UPDATE OF a
        """, (clinic_id,shift_id,service_date))
        return _rows(cur)


def next_waiting(connection, queue_control_id: int, clinic_id: int, shift_id: int, service_date):
    """FIFO dalam sesi Poli; baris dikunci setelah queue_control terkunci."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.id AS queue_id,qe.ticket_id,v.id AS visit_id,
                 t.daily_number,t.category,qe.call_cycles
          FROM sirasa.queue_entries qe
          JOIN sirasa.tickets t ON t.id=qe.ticket_id
          JOIN sirasa.visits v ON v.ticket_id=t.id
          JOIN sirasa.clinic_sessions cs ON cs.id=v.clinic_session_id
          WHERE qe.stage='POLI' AND qe.queue_control_id=%s
            AND qe.status='MENUNGGU' AND v.status='MENUNGGU_POLI'
            AND t.final_status='AKTIF'
            AND cs.clinic_id=%s AND cs.shift_id=%s AND t.final_status='AKTIF'
            AND cs.service_date=%s
          ORDER BY qe.queue_order,qe.id LIMIT 1 FOR UPDATE OF qe,v
        """, (queue_control_id,clinic_id,shift_id,service_date))
        return _one(cur)


def create_call(connection, entry: dict, room_id: int, attendance_id: int):
    """Ubah nomor menjadi DIPANGGIL dan tulis satu call_event Poli."""
    cycle = int(entry["call_cycles"]) + 1
    with connection.cursor() as cur:
        cur.execute("""
          UPDATE sirasa.queue_entries SET status='DIPANGGIL',
                 claimed_room_id=%s,call_cycles=%s
          WHERE id=%s AND status='MENUNGGU' RETURNING id
        """, (room_id,cycle,entry["queue_id"]))
        if cur.fetchone() is None:
            raise RuntimeError("Antrean sudah berubah. Segarkan halaman.")
        cur.execute("""
          UPDATE sirasa.visits SET status='DIPANGGIL_POLI'
          WHERE id=%s AND status='MENUNGGU_POLI' RETURNING id
        """, (entry["visit_id"],))
        if cur.fetchone() is None:
            raise RuntimeError("Kunjungan sudah berubah. Segarkan halaman.")
        cur.execute("""
          INSERT INTO sirasa.call_events
          (queue_entry_id,cycle_number,attempt_number,call_type,
           caller_attendance_id,room_id)
          VALUES (%s,%s,1,'AWAL',%s,%s) RETURNING id
        """, (entry["queue_id"],cycle,attendance_id,room_id))
        return int(cur.fetchone()[0])


def last_attempt(connection, queue_id: int, cycle: int):
    """Hitung panggilan pada siklus aktif untuk pembatasan recall."""
    with connection.cursor() as cur:
        cur.execute("SELECT COALESCE(MAX(attempt_number),0) FROM sirasa.call_events "
                    "WHERE queue_entry_id=%s AND cycle_number=%s", (queue_id,cycle))
        return int(cur.fetchone()[0])


def add_recall(connection, entry: dict, attendance_id: int, attempt: int):
    """Tambah event panggilan ulang ke ruang pemeriksaan."""
    with connection.cursor() as cur:
        cur.execute("""
          INSERT INTO sirasa.call_events
          (queue_entry_id,cycle_number,attempt_number,call_type,caller_attendance_id,room_id)
          VALUES (%s,%s,%s,'ULANG',%s,%s) RETURNING id
        """, (entry["queue_id"],entry["call_cycles"],attempt,attendance_id,entry["room_id"]))
        return int(cur.fetchone()[0])


def mark_arrived(connection, queue_id: int):
    """Tandai pasien hadir sebagai DILAYANI, untuk diserahkan ke Dokter."""
    with connection.cursor() as cur:
        cur.execute("UPDATE sirasa.queue_entries SET status='DILAYANI' "
                    "WHERE id=%s AND status='DIPANGGIL' RETURNING id", (queue_id,))
        if cur.fetchone() is None:
            raise RuntimeError("Antrean sudah berubah. Segarkan halaman.")


def waiting_positions(connection, queue_control_id: int, category: str, shift_id: int, service_date):
    """Ambil posisi nomor menunggu untuk aturan geser lima."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.queue_order
          FROM sirasa.queue_entries qe
          JOIN sirasa.tickets t ON t.id=qe.ticket_id
          JOIN sirasa.visits v ON v.ticket_id=t.id
          JOIN sirasa.clinic_sessions cs ON cs.id=v.clinic_session_id
          WHERE qe.queue_control_id=%s AND qe.stage='POLI'
            AND qe.status='MENUNGGU' AND t.category=%s
            AND cs.shift_id=%s AND t.final_status='AKTIF'
            AND cs.service_date=%s
          ORDER BY qe.queue_order,qe.id
        """, (queue_control_id,category,shift_id,service_date))
        return [Decimal(str(row[0])) for row in cur.fetchall()]


def update_missed(connection, entry: dict, new_status: str, order: Decimal | None):
    """Mutasi antrean, kunjungan, tiket dalam satu transaksi."""
    final = new_status == "TIDAK_HADIR"
    with connection.cursor() as cur:
        cur.execute("""
          UPDATE sirasa.queue_entries SET status=%s,claimed_room_id=NULL,
                 queue_order=COALESCE(%s,queue_order),
                 closed_at=CASE WHEN %s THEN now() ELSE NULL END
          WHERE id=%s AND status='DIPANGGIL' RETURNING id
        """, (new_status,order,final,entry["queue_id"]))
        if cur.fetchone() is None:
            raise RuntimeError("Antrean sudah berubah. Segarkan halaman.")
        cur.execute("""
          UPDATE sirasa.visits
          SET status=%s,ended_at=CASE WHEN %s THEN now() ELSE NULL END
          WHERE id=%s AND status='DIPANGGIL_POLI' RETURNING id
        """, ("TIDAK_HADIR" if final else "MENUNGGU_POLI",final,entry["visit_id"]))
        if cur.fetchone() is None:
            raise RuntimeError("Kunjungan sudah berubah. Segarkan halaman.")
        if final:
            cur.execute("UPDATE sirasa.tickets SET final_status='TIDAK_HADIR', "
                        "closed_at=now() WHERE id=%s AND final_status='AKTIF' RETURNING id",
                        (entry["ticket_id"],))
            if cur.fetchone() is None:
                raise RuntimeError("Tiket sudah berubah. Segarkan halaman.")


def suspended_entries(connection, clinic_id: int, shift_id: int, service_date):
    """Daftar nomor Poli tertunda yang bisa diaktifkan kembali."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.id AS queue_id,t.daily_number,t.category
          FROM sirasa.queue_entries qe
          JOIN sirasa.tickets t ON t.id=qe.ticket_id
          JOIN sirasa.visits v ON v.ticket_id=t.id
          JOIN sirasa.clinic_sessions cs ON cs.id=v.clinic_session_id
          WHERE qe.stage='POLI' AND qe.status='DITANGGUHKAN'
            AND cs.clinic_id=%s AND cs.shift_id=%s
            AND cs.service_date=%s
          ORDER BY qe.id
        """, (clinic_id,shift_id,service_date))
        return _rows(cur)


def suspended_for_update(connection, clinic_id: int, shift_id: int, queue_id: int, service_date):
    """Kunci antrean tertunda untuk reaktivasi."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.id AS queue_id,t.category
          FROM sirasa.queue_entries qe
          JOIN sirasa.tickets t ON t.id=qe.ticket_id
          JOIN sirasa.visits v ON v.ticket_id=t.id
          JOIN sirasa.clinic_sessions cs ON cs.id=v.clinic_session_id
          WHERE qe.stage='POLI' AND qe.status='DITANGGUHKAN'
            AND cs.clinic_id=%s AND cs.shift_id=%s AND qe.id=%s
            AND cs.service_date=%s
          FOR UPDATE OF qe
        """, (clinic_id,shift_id,queue_id,service_date))
        return _one(cur)


def reactivate(connection, queue_id: int, new_order: Decimal):
    """Kembalikan antrean DITANGGUHKAN menjadi MENUNGGU."""
    with connection.cursor() as cur:
        cur.execute("""
          UPDATE sirasa.queue_entries SET status='MENUNGGU',queue_order=%s,
                 claimed_room_id=NULL,closed_at=NULL
          WHERE id=%s AND status='DITANGGUHKAN' RETURNING id
        """, (new_order,queue_id))
        if cur.fetchone() is None:
            raise RuntimeError("Antrean sudah berubah. Segarkan halaman.")


def public_calls(connection, clinic_id: int, shift_id: int, service_date):
    """Nomor aktif pada sesi petugas, tidak mengekspos nama pasien."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT pc.ticket_number,pc.room_name,pc.called_at
          FROM sirasa.v_public_active_calls pc
          JOIN sirasa.tickets t ON t.service_date=pc.service_date
            AND lpad(t.daily_number::text,3,'0')=pc.ticket_number
          JOIN sirasa.visits v ON v.ticket_id=t.id
          JOIN sirasa.clinic_sessions cs ON cs.id=v.clinic_session_id
          WHERE pc.stage='POLI' AND cs.clinic_id=%s AND cs.shift_id=%s
            AND cs.service_date=%s
          ORDER BY pc.called_at DESC LIMIT 8
        """, (clinic_id,shift_id,service_date))
        return _rows(cur)


def log_action(connection, user_id: int, action: str, entity: str,
               entity_id: int, reason: str):
    """Simpan catatan audit tindakan Petugas Poli."""
    with connection.cursor() as cur:
        cur.execute("INSERT INTO sirasa.activity_logs "
                    "(actor_user_id,action,entity_name,entity_id,reason) "
                    "VALUES (%s,%s,%s,%s,%s)", (user_id,action,entity,entity_id,reason))
    publish_change(connection, 'POLI')
