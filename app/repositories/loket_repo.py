"""Repository Loket — HANYA SQL, tanpa input pengguna atau aturan prioritas.

Baca dari service `loket_service.py`, lihat pemanggilan `repo.nama_fungsi()`.
Seluruh `%s` merupakan parameter psycopg, tidak diinterpolasi dari input.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any
from ..realtime import publish_change
from .scheduling_inputs_repo import _decode_shift_ends

_DUTIES = """
SELECT da.id AS assignment_id, da.counter_id,
       c.code AS counter_code, c.name AS counter_name,
       sh.id AS shift_id, sh.name AS shift_name, sh.start_time, sh.end_time::text AS end_time,
       u.role AS user_role, u.is_active AS user_active,
       c.is_active AS counter_active, sh.is_active AS shift_active,
       (sh.starts_at <= statement_timestamp()
        AND statement_timestamp() < sh.ends_at
        AND sh.daily_status IS DISTINCT FROM 'DITUTUP'
        AND sirasa.operational_clear_rev006(da.id,statement_timestamp())
       ) AS in_shift,
       (sh.is_active AND sh.daily_status IS DISTINCT FROM 'DITUTUP' AND sh.starts_at-interval '15 minutes'<=statement_timestamp()
          AND statement_timestamp()<sh.starts_at AND sirasa.operational_clear_rev006(da.id,statement_timestamp())) AS preparation,
       (a.id IS NOT NULL AND a.checked_out_at IS NULL AND a.checked_in_at<=statement_timestamp()
          AND sh.ends_at<=statement_timestamp() AND sh.daily_status IS DISTINCT FROM 'DITUTUP' AND sirasa.operational_pending_rev006(a.id)>0
          AND sirasa.operational_clear_rev006(da.id,statement_timestamp())) AS soft_closing,
       (statement_timestamp()<sh.ends_at-interval '10 minutes' AND sh.starts_at<=statement_timestamp()) AS issue_window,
       (statement_timestamp()+interval '15 minutes'<=sh.ends_at) AS rest_window,
       EXISTS(SELECT 1 FROM sirasa.staff_readiness_history h WHERE h.attendance_id=a.id AND h.event_kind='REST') AS rest_used,
       (SELECT h.rest_until FROM sirasa.staff_readiness_history h WHERE h.attendance_id=a.id AND h.event_kind='REST' ORDER BY h.event_no DESC LIMIT 1) AS rest_until,
       (SELECT seconds_left FROM sirasa.operational_status_rev006(a.id)) AS checkout_seconds,
       a.availability AS raw_availability,
       (sh.ends_at <= statement_timestamp()) AS checkout_ended,
       CASE WHEN a.id IS NOT NULL THEN sirasa.operational_pending_rev006(a.id) END AS checkout_pending,
       a.id AS attendance_id, a.checked_out_at, sirasa.clinical_availability_rev006(a.id,a.availability,da.duty_type,statement_timestamp()) AS availability,
       a.checked_in_at, da.work_date, clock_timestamp() AS observed_at
 FROM sirasa.duty_assignments da
 JOIN sirasa.users u ON u.id=da.user_id
 JOIN sirasa.counters c ON c.id=da.counter_id
 JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date, da.shift_id) sh ON TRUE
 LEFT JOIN sirasa.attendances a ON a.assignment_id=da.id
 WHERE da.user_id=%s AND da.duty_type='LOKET'
   AND da.status='TERJADWAL'
   AND (da.work_date=(statement_timestamp() AT TIME ZONE 'Asia/Jakarta')::date
        OR (sh.starts_at-interval '15 minutes'<=statement_timestamp() AND statement_timestamp()<sh.starts_at)
        OR (a.id IS NOT NULL AND a.checked_out_at IS NULL))
"""


def _records(cursor) -> list[dict[str, Any]]:
    """Ubah cursor.fetchall() menjadi daftar dict berdasarkan nama kolom SELECT."""
    columns = [col.name for col in cursor.description]
    return _decode_shift_ends([dict(zip(columns, row)) for row in cursor.fetchall()])


def _one(cursor) -> dict[str, Any] | None:
    """Ambil satu hasil cursor sebagai dict atau None bila kosong."""
    rows = _records(cursor)
    return rows[0] if rows else None


def account_status(connection, user_id: int):
    """Baca role dan status aktif akun untuk otorisasi service."""
    with connection.cursor() as cur:
        cur.execute("SELECT role,is_active FROM sirasa.users WHERE id=%s", (user_id,))
        return cur.fetchone()


def list_duties(connection, user_id: int):
    """Daftar tugas Loket petugas pada tanggal DB saat ini."""
    with connection.cursor() as cur:
        cur.execute(_DUTIES + " ORDER BY da.work_date,sh.start_time,c.code", (user_id,))
        return _records(cur)


def read_duty(connection, user_id: int, assignment_id: int):
    """Baca penugasan untuk monitoring berkala tanpa row lock."""
    with connection.cursor() as cur:
        cur.execute(_DUTIES + " AND da.id=%s", (user_id, assignment_id))
        return _one(cur)


def lock_duty(connection, user_id: int, assignment_id: int):
    """Kunci baris penugasan Loket sebelum perubahan status antrean."""
    with connection.cursor() as cur:
        cur.execute(_DUTIES + " AND da.id=%s FOR UPDATE OF da", (user_id, assignment_id))
        return _one(cur)


def lock_attendance(connection, attendance_id: int):
    """Kunci data kehadiran untuk mencegah perubahan status bersamaan."""
    with connection.cursor() as cur:
        cur.execute("SELECT availability,checked_out_at FROM sirasa.attendances "
                    "WHERE id=%s FOR UPDATE", (attendance_id,))
        return cur.fetchone()


def insert_checkin(connection, assignment_id: int) -> int:
    """Tambah kehadiran AKTIF untuk satu penugasan dan ambil ID-nya."""
    with connection.cursor() as cur:
        cur.execute("INSERT INTO sirasa.attendances (assignment_id,availability) "
                    "VALUES (%s,'AKTIF') RETURNING id", (assignment_id,))
        return int(cur.fetchone()[0])


def capacity_lock(connection):
    with connection.cursor() as cur:
        cur.execute("SELECT sirasa.capacity_lock_rev006()")


def capacity_choices(connection, attendance_id):
    """Read-only quote; final check is inside the serialized SQL issuer."""
    with connection.cursor() as cur:
        cur.execute("""SELECT c.id,c.name,q.loket_free,q.poli_free,q.doctor_free,q.free_slots,q.reason
          FROM sirasa.attendances a JOIN sirasa.duty_assignments d ON d.id=a.assignment_id
          CROSS JOIN sirasa.clinics c
          CROSS JOIN LATERAL sirasa.capacity_quote_rev006(d.work_date,d.shift_id,c.id) q
          WHERE a.id=%s AND c.is_active ORDER BY c.name,c.id""", (attendance_id,))
        return _records(cur)


def issue_ticket(connection, category: str, attendance_id: int, counter_id: int, clinic_id: int):
    """Call the issuer exactly once; destination and reservation are atomic."""
    with connection.cursor() as cur:
        cur.execute("SELECT t.id,t.service_date,t.daily_number,t.category, "
                    "(SELECT name FROM sirasa.clinics WHERE id=%s) AS clinic_name "
                    "FROM sirasa.issue_counter_ticket(%s,%s,%s,%s) t",
                    (clinic_id, category, attendance_id, counter_id, clinic_id))
        record = _one(cur)
        if record is None:
            raise RuntimeError("Penerbitan tiket tidak menghasilkan data.")
        return record


def reserved_destination(connection, ticket_id: int, service_date):
    """An immutable ticket reservation pins clinic AND session; never re-select a doctor shift."""
    with connection.cursor() as cur:
        cur.execute("""SELECT s.clinic_id,c.name,s.id AS session_id
          FROM sirasa.ticket_capacity_reservations r JOIN sirasa.tickets t ON t.id=r.ticket_id
          JOIN sirasa.clinic_sessions s ON s.id=r.clinic_session_id JOIN sirasa.clinics c ON c.id=s.clinic_id
          WHERE t.id=%s AND t.service_date=%s AND s.service_date=t.service_date AND t.final_status='AKTIF'""",
          (ticket_id,service_date))
        return _one(cur)

def log_action(connection, user_id: int, action: str, entity: str,
               entity_id: int, reason: str) -> None:
    """Tulis jejak audit tindakan petugas ke activity_logs."""
    with connection.cursor() as cur:
        cur.execute("INSERT INTO sirasa.activity_logs "
                    "(actor_user_id,action,entity_name,entity_id,reason) "
                    "VALUES (%s,%s,%s,%s,%s)",
                    (user_id, action, entity, entity_id, reason))
    publish_change(connection, 'LOKET')


def queue_summary(connection, service_date):
    """Hitung nomor MENUNGGU per kategori Reguler dan Prioritas."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT t.category, COUNT(*)::int AS total
          FROM sirasa.queue_entries qe JOIN sirasa.tickets t ON t.id=qe.ticket_id
          WHERE qe.stage='LOKET' AND qe.status='MENUNGGU'
            AND t.service_date=%s
          GROUP BY t.category
        """, (service_date,))
        return {str(category): int(total) for category, total in cur.fetchall()}


def queue_summary_shift(connection, service_date, shift_id):
    """Hitung nomor MENUNGGU per kategori Reguler dan Prioritas."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT t.category, COUNT(*)::int AS total
          FROM sirasa.queue_entries qe JOIN sirasa.tickets t ON t.id=qe.ticket_id
          WHERE qe.stage='LOKET' AND qe.status='MENUNGGU'
            AND t.service_date=%s AND t.final_status='AKTIF'
            AND EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations rr JOIN sirasa.clinic_sessions ss ON ss.id=rr.clinic_session_id
                WHERE rr.ticket_id=t.id AND ss.service_date=t.service_date AND ss.shift_id=%s)
          GROUP BY t.category
        """, (service_date, shift_id))
        return {str(category): int(total) for category, total in cur.fetchall()}


def monitoring_totals(connection, service_date):
    """Statistik harian global untuk UI; tidak mengubah data atau antrean."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT COUNT(*)::int, COALESCE(MAX(t.daily_number),0)::int,
                 COUNT(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM sirasa.queue_entries qe
                   WHERE qe.ticket_id=t.id AND qe.stage='LOKET'
                     AND qe.status='DITANGGUHKAN'
                 ))::int
          FROM sirasa.tickets t
          WHERE t.service_date=%s
        """, (service_date,))
        total, last, suspended = cur.fetchone()
        return {"total_issued": int(total), "last_number": int(last),
                "suspended": int(suspended)}


_DAILY_STREAK = """COALESCE((
    SELECT CASE WHEN categories[1]='PRIORITAS'
                THEN CASE WHEN categories[2]='PRIORITAS' THEN 2 ELSE 1 END
                ELSE 0 END
    FROM (
      SELECT array_agg(recent.category ORDER BY recent.id DESC) AS categories
      FROM (
        SELECT ce.id,t.category FROM sirasa.call_events ce
        JOIN sirasa.queue_entries qe ON qe.id=ce.queue_entry_id
        JOIN sirasa.tickets t ON t.id=qe.ticket_id
        WHERE qe.queue_control_id=qc.id AND ce.call_type='AWAL'
          AND t.service_date=%s
        ORDER BY ce.id DESC LIMIT 2
      ) recent
    ) history
),0)"""


def queue_control_for_update(connection, service_date):
    """Lock dulu, baru baca histori panggilan pada snapshot statement berikutnya."""
    with connection.cursor() as cur:
        cur.execute("SELECT id FROM sirasa.queue_controls WHERE queue_kind='LOKET' FOR UPDATE")
        if cur.fetchone() is None:
            return None
        cur.execute("SELECT qc.id," + _DAILY_STREAK + " FROM sirasa.queue_controls qc WHERE qc.queue_kind='LOKET'", (service_date,))
        return cur.fetchone()


def current_entry(connection, counter_id: int, service_date, *, lock: bool = False, all_dates: bool = False):
    """Cari nomor DIPANGGIL/DILAYANI yang sedang dipegang meja Loket ini."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.id AS queue_id,qe.ticket_id,t.daily_number,t.category,
                 qe.call_cycles,qe.status,qe.queue_order,t.service_date,
                 t.service_date<>%s AS outside_today
          FROM sirasa.queue_entries qe JOIN sirasa.tickets t ON t.id=qe.ticket_id
          WHERE qe.stage='LOKET' AND qe.claimed_counter_id=%s
            AND qe.status IN ('DIPANGGIL','DILAYANI')
        """ + ("" if all_dates else " AND t.service_date=%s") +
          " ORDER BY qe.id LIMIT 1" + (" FOR UPDATE OF qe" if lock else ""), (service_date, counter_id) if all_dates else (service_date, counter_id, service_date))
        return _one(cur)


def next_waiting(connection, queue_control_id: int, category: str, service_date):
    """Ambil nomor pertama menurut queue_order dalam kategori terpilih."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.id AS queue_id,qe.ticket_id,t.daily_number,t.category,
                 qe.call_cycles,qe.queue_order
          FROM sirasa.queue_entries qe JOIN sirasa.tickets t ON t.id=qe.ticket_id
          WHERE qe.queue_control_id=%s AND qe.stage='LOKET'
            AND qe.status='MENUNGGU' AND t.category=%s
            AND t.service_date=%s
          ORDER BY qe.queue_order,qe.id LIMIT 1 FOR UPDATE OF qe
        """, (queue_control_id, category, service_date))
        return _one(cur)


def next_waiting_shift(connection, queue_control_id: int, category: str, service_date, shift_id):
    """Ambil nomor pertama menurut queue_order dalam kategori terpilih."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.id AS queue_id,qe.ticket_id,t.daily_number,t.category,
                 qe.call_cycles,qe.queue_order
          FROM sirasa.queue_entries qe JOIN sirasa.tickets t ON t.id=qe.ticket_id
          WHERE qe.queue_control_id=%s AND qe.stage='LOKET'
            AND qe.status='MENUNGGU' AND t.category=%s
            AND t.service_date=%s AND t.final_status='AKTIF'
            AND EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations rr JOIN sirasa.clinic_sessions ss ON ss.id=rr.clinic_session_id
                WHERE rr.ticket_id=t.id AND ss.service_date=t.service_date AND ss.shift_id=%s)
          ORDER BY qe.queue_order,qe.id LIMIT 1 FOR UPDATE OF qe
        """, (queue_control_id, category, service_date, shift_id))
        return _one(cur)


def advance_call(connection, record: dict, counter_id: int, attendance_id: int,
                 queue_control_id: int, new_streak: int):
    """Ubah status nomor menjadi DIPANGGIL, update jatah, lalu buat call_event."""
    cycle = int(record["call_cycles"]) + 1
    with connection.cursor() as cur:
        cur.execute("UPDATE sirasa.queue_entries SET status='DIPANGGIL', "
                    "claimed_counter_id=%s, call_cycles=%s WHERE id=%s "
                    "AND status='MENUNGGU' RETURNING id",
                    (counter_id, cycle, record["queue_id"]))
        if cur.fetchone() is None:
            raise RuntimeError("Antrean sudah berubah. Segarkan tampilan.")
        cur.execute("UPDATE sirasa.queue_controls SET priority_streak=%s WHERE id=%s",
                    (new_streak, queue_control_id))
        cur.execute("""
          INSERT INTO sirasa.call_events
          (queue_entry_id,cycle_number,attempt_number,call_type,
           caller_attendance_id,counter_id)
          VALUES (%s,%s,1,'AWAL',%s,%s) RETURNING id
        """, (record["queue_id"], cycle, attendance_id, counter_id))
        return int(cur.fetchone()[0])


def last_attempt(connection, queue_id: int, cycle: int) -> int:
    """Ambil jumlah panggilan yang sudah dilakukan pada satu siklus."""
    with connection.cursor() as cur:
        cur.execute("SELECT COALESCE(MAX(attempt_number),0) FROM sirasa.call_events "
                    "WHERE queue_entry_id=%s AND cycle_number=%s", (queue_id, cycle))
        return int(cur.fetchone()[0])


def add_recall(connection, row: dict, attendance_id: int, counter_id: int,
               next_attempt: int) -> int:
    """Catat event panggilan ulang tanpa membuat nomor antrean baru."""
    with connection.cursor() as cur:
        cur.execute("""INSERT INTO sirasa.call_events
          (queue_entry_id,cycle_number,attempt_number,call_type,
           caller_attendance_id,counter_id)
          VALUES (%s,%s,%s,'ULANG',%s,%s) RETURNING id""",
          (row["queue_id"], row["call_cycles"], next_attempt, attendance_id, counter_id))
        return int(cur.fetchone()[0])


def waiting_positions(connection, queue_control_id: int, category: str, service_date,
                      *, excluded_queue_id: int | None = None) -> list[Decimal]:
    """Ambil posisi nomor sejenis untuk menghitung geser lima nomor."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.queue_order FROM sirasa.queue_entries qe
          JOIN sirasa.tickets t ON t.id=qe.ticket_id
          WHERE qe.queue_control_id=%s AND qe.status='MENUNGGU'
            AND t.category=%s AND t.service_date=%s AND (%s::bigint IS NULL OR qe.id<>%s::bigint)
          ORDER BY qe.queue_order,qe.id
        """, (queue_control_id, category, service_date, excluded_queue_id, excluded_queue_id))
        return [Decimal(str(r[0])) for r in cur.fetchall()]


def set_entry_state(connection, queue_id: int, state: str,
                    order: Decimal | None = None):
    # state konstan dari service, bukan input tak tepercaya.
    """Perbarui status antrean, posisi, dan waktu tutup bila terminal."""
    terminal = state in {"SELESAI", "TIDAK_HADIR"}
    with connection.cursor() as cur:
        cur.execute("""
          UPDATE sirasa.queue_entries SET status=%s,
            claimed_counter_id=NULL,
            queue_order=COALESCE(%s,queue_order),
            closed_at=CASE WHEN %s THEN now() ELSE NULL END
          WHERE id=%s
        """, (state, order, terminal, queue_id))


def mark_no_show_ticket(connection, ticket_id: int):
    """Tutup tiket aktif sebagai TIDAK_HADIR setelah siklus terakhir."""
    with connection.cursor() as cur:
        cur.execute("UPDATE sirasa.tickets SET final_status='TIDAK_HADIR', "
                    "closed_at=now() WHERE id=%s AND final_status='AKTIF'", (ticket_id,))


def list_suspended(connection, queue_control_id: int, service_date):
    """Daftar nomor Loket tertunda yang masih dapat diaktifkan."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.id AS queue_id,t.daily_number,t.category,qe.call_cycles
          FROM sirasa.queue_entries qe JOIN sirasa.tickets t ON t.id=qe.ticket_id
          WHERE qe.queue_control_id=%s AND qe.status='DITANGGUHKAN'
            AND t.final_status='AKTIF'
            AND t.service_date=%s
          ORDER BY qe.id
        """, (queue_control_id, service_date))
        return _records(cur)


def list_suspended_shift(connection, queue_control_id: int, service_date, shift_id):
    """Daftar nomor Loket tertunda yang masih dapat diaktifkan."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.id AS queue_id,t.daily_number,t.category,qe.call_cycles
          FROM sirasa.queue_entries qe JOIN sirasa.tickets t ON t.id=qe.ticket_id
          WHERE qe.queue_control_id=%s AND qe.status='DITANGGUHKAN'
            AND t.final_status='AKTIF'
            AND t.service_date=%s AND t.final_status='AKTIF'
            AND EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations rr JOIN sirasa.clinic_sessions ss ON ss.id=rr.clinic_session_id
                WHERE rr.ticket_id=t.id AND ss.service_date=t.service_date AND ss.shift_id=%s)
          ORDER BY qe.id
        """, (queue_control_id, service_date, shift_id))
        return _records(cur)


def suspended_for_update(connection, queue_control_id: int, queue_id: int, service_date):
    """Kunci satu nomor tertunda sebelum diaktifkan kembali."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT qe.id AS queue_id,t.id AS ticket_id,t.daily_number,t.category,
                 qe.call_cycles
          FROM sirasa.queue_entries qe JOIN sirasa.tickets t ON t.id=qe.ticket_id
          WHERE qe.queue_control_id=%s AND qe.id=%s AND qe.status='DITANGGUHKAN'
            AND t.final_status='AKTIF'
            AND t.service_date=%s
          FOR UPDATE OF qe
        """, (queue_control_id, queue_id, service_date))
        return _one(cur)


def start_service(connection, row: dict, counter_id: int,
                  attendance_id: int) -> int:
    """Tandai nomor DILAYANI dan buat counter_services."""
    with connection.cursor() as cur:
        cur.execute("UPDATE sirasa.queue_entries SET status='DILAYANI' "
                    "WHERE id=%s AND status='DIPANGGIL' RETURNING id", (row["queue_id"],))
        if cur.fetchone() is None:
            raise RuntimeError("Nomor sudah berubah. Segarkan halaman.")
        cur.execute("""INSERT INTO sirasa.counter_services
           (ticket_id,queue_entry_id,counter_id,staff_attendance_id)
           VALUES (%s,%s,%s,%s) RETURNING id""",
           (row["ticket_id"], row["queue_id"], counter_id, attendance_id))
        return int(cur.fetchone()[0])


def service_for_update(connection, queue_id: int):
    """Kunci pendaftaran Loket yang sedang diproses."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT id, result FROM sirasa.counter_services
          WHERE queue_entry_id=%s FOR UPDATE
        """, (queue_id,))
        return cur.fetchone()


def clinic_choices(connection):
    """Ambil ID/nama Poli aktif untuk pilihan pendaftaran di UI."""
    with connection.cursor() as cur:
        cur.execute("""SELECT id,name FROM sirasa.clinics WHERE is_active ORDER BY name""")
        return [(int(i), name) for i, name in cur.fetchall()]


def current_doctor_shift(connection, clinic_id: int, service_date):
    """Cari shift Dokter yang dijadwalkan untuk Poli dan waktu saat ini."""
    with connection.cursor() as cur:
        cur.execute("""
          SELECT sh.id,sh.name
          FROM sirasa.duty_assignments da
          JOIN sirasa.rooms r ON r.id=da.room_id
          JOIN LATERAL sirasa.effective_shift_window_004b3(da.work_date, da.shift_id) sh ON TRUE
          WHERE da.duty_type='DOKTER' AND da.status='TERJADWAL'
            AND da.work_date=%s
            AND r.clinic_id=%s AND r.is_active AND sh.is_active
            AND sh.starts_at <= statement_timestamp()
            AND statement_timestamp() < sh.ends_at
            AND sh.daily_status IS DISTINCT FROM 'DITUTUP'
          ORDER BY sh.starts_at,sh.id LIMIT 1
        """, (service_date, clinic_id))
        return cur.fetchone()


def upsert_patient(connection, simulated_nik: str, name: str) -> int:
    """Cari/buat pasien simulasi dan pastikan ID tidak dipakai nama lain."""
    with connection.cursor() as cur:
        cur.execute("INSERT INTO sirasa.patients(simulated_nik,full_name) "
                    "VALUES (%s,%s) ON CONFLICT (simulated_nik) DO NOTHING",
                    (simulated_nik, name))
        cur.execute("SELECT id,full_name FROM sirasa.patients "
                    "WHERE simulated_nik=%s FOR UPDATE", (simulated_nik,))
        found = cur.fetchone()
        if found is None:
            raise RuntimeError("Identitas pasien gagal disimpan.")
        if found[1].strip().casefold() != name.strip().casefold():
            raise ValueError("Nomor identitas simulasi sudah dipakai nama lain. Periksa identitas pasien.")
        return int(found[0])


def get_or_create_clinic_session(connection, clinic_id: int, shift_id: int, service_date) -> int:
    """Buat atau temukan sesi Poli aktif untuk tanggal pelayanan/shift terpilih."""
    with connection.cursor() as cur:
        cur.execute("""
          INSERT INTO sirasa.clinic_sessions
            (clinic_id,service_date,shift_id,estimated_exam_minutes,buffer_minutes)
          SELECT c.id,%s,
                 %s,c.estimated_exam_minutes,c.buffer_minutes
          FROM sirasa.clinics c WHERE c.id=%s AND c.is_active
          ON CONFLICT (clinic_id,service_date,shift_id) DO NOTHING
        """, (service_date,shift_id,clinic_id))
        cur.execute("""
          SELECT id FROM sirasa.clinic_sessions
          WHERE clinic_id=%s AND shift_id=%s
            AND service_date=%s
          FOR UPDATE
        """, (clinic_id,shift_id,service_date))
        row = cur.fetchone()
        if row is None:
            raise ValueError("Poli tidak aktif atau sesi pelayanan tidak tersedia.")
        return int(row[0])


def enter_clinic(connection, counter_service_id: int, ticket_id: int,
                 patient_id: int, clinic_id: int, clinic_session_id: int) -> int:
    """Buat kunjungan; trigger DB mengaktifkan antrean Poli."""
    with connection.cursor() as cur:
        cur.execute("UPDATE sirasa.counter_services SET patient_id=%s, "
                    "requested_clinic_id=%s WHERE id=%s AND result='SEDANG_PROSES'",
                    (patient_id,clinic_id,counter_service_id))
        cur.execute("""INSERT INTO sirasa.visits
             (ticket_id,patient_id,clinic_session_id,counter_service_id)
             VALUES (%s,%s,%s,%s) RETURNING id""",
             (ticket_id,patient_id,clinic_session_id,counter_service_id))
        # Trigger validate_new_visit mengecek slot; trigger auto_enter_clinic_queue
        # menutup antrean Loket, menandai service BERHASIL dan membuat antrean Poli.
        return int(cur.fetchone()[0])


def cancel_counter_service(connection, row: dict, counter_service_id: int,
                           reason: str, result: str):
    """Batalkan pendaftaran, tutup antrean Loket, dan tandai tiket gagal daftar."""
    with connection.cursor() as cur:
        cur.execute("UPDATE sirasa.counter_services SET result=%s, "
                    "result_note=%s,finished_at=now() WHERE id=%s "
                    "AND result='SEDANG_PROSES'", (result,reason,counter_service_id))
        cur.execute("UPDATE sirasa.queue_entries SET status='SELESAI', "
                    "closed_at=now(),claimed_counter_id=NULL WHERE id=%s", (row["queue_id"],))
        cur.execute("UPDATE sirasa.tickets SET final_status='GAGAL_DAFTAR', "
                    "closed_at=now() WHERE id=%s", (row["ticket_id"],))


def readonly_snapshot(connection):
    """Snapshot konsisten tanpa mengunci baris pelayanan atau menulis data."""
    with connection.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")


def waiting_preview(connection, service_date, limit=3):
    """Baca jatah dan maksimal limit kandidat per kategori, tanpa FOR UPDATE."""
    with connection.cursor() as cur:
        cur.execute("SELECT qc.id," + _DAILY_STREAK + " FROM sirasa.queue_controls qc WHERE qc.queue_kind='LOKET'", (service_date,))
        control = cur.fetchone()
        if control is None:
            return None, []
        rows = []
        for category in ('REGULER', 'PRIORITAS'):
            cur.execute("""
                SELECT qe.id AS queue_id,t.daily_number,t.category,qe.call_cycles
                FROM sirasa.queue_entries qe JOIN sirasa.tickets t ON t.id=qe.ticket_id
                WHERE qe.queue_control_id=%s AND qe.stage='LOKET'
                  AND qe.status='MENUNGGU' AND t.category=%s
                  AND t.service_date=%s
                ORDER BY qe.queue_order,qe.id LIMIT %s
            """, (control[0], category, service_date, limit))
            rows.extend(_records(cur))
        return int(control[1]), rows


def waiting_preview_shift(connection, service_date, shift_id, limit=3):
    """Baca jatah dan maksimal limit kandidat per kategori, tanpa FOR UPDATE."""
    with connection.cursor() as cur:
        cur.execute("SELECT qc.id," + _DAILY_STREAK + " FROM sirasa.queue_controls qc WHERE qc.queue_kind='LOKET'", (service_date,))
        control = cur.fetchone()
        if control is None:
            return None, []
        rows = []
        for category in ('REGULER', 'PRIORITAS'):
            cur.execute("""
                SELECT qe.id AS queue_id,t.daily_number,t.category,qe.call_cycles
                FROM sirasa.queue_entries qe JOIN sirasa.tickets t ON t.id=qe.ticket_id
                WHERE qe.queue_control_id=%s AND qe.stage='LOKET'
                  AND qe.status='MENUNGGU' AND t.category=%s
                  AND t.service_date=%s AND t.final_status='AKTIF'
            AND EXISTS(SELECT 1 FROM sirasa.ticket_capacity_reservations rr JOIN sirasa.clinic_sessions ss ON ss.id=rr.clinic_session_id
                WHERE rr.ticket_id=t.id AND ss.service_date=t.service_date AND ss.shift_id=%s)
                ORDER BY qe.queue_order,qe.id LIMIT %s
            """, (control[0], category, service_date, shift_id, limit))
            rows.extend(_records(cur))
        return int(control[1]), rows


def attendance_totals(connection, attendance_id):
    """Statistik pendaftaran per kehadiran, bukan total seluruh loket."""
    with connection.cursor() as cur:
        cur.execute("""
            SELECT COUNT(*) FILTER (WHERE result='BERHASIL'),
                   COUNT(*) FILTER (WHERE result='SEDANG_PROSES'),
                   COUNT(*) FILTER (WHERE result NOT IN ('BERHASIL','SEDANG_PROSES'))
            FROM sirasa.counter_services WHERE staff_attendance_id=%s
        """, (attendance_id,))
        success, active, failed = cur.fetchone()
        return dict(success=int(success), active=int(active), failed=int(failed))


def ticket_matches_shift(connection, queue_id, shift_id):
    with connection.cursor() as cur:
        cur.execute("""SELECT EXISTS(SELECT 1 FROM sirasa.queue_entries q
          JOIN sirasa.ticket_capacity_reservations rr ON rr.ticket_id=q.ticket_id
          JOIN sirasa.clinic_sessions ss ON ss.id=rr.clinic_session_id
          WHERE q.id=%s AND ss.shift_id=%s)""",(queue_id,shift_id))
        return bool(cur.fetchone()[0])
