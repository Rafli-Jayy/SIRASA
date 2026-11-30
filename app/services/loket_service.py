"""PROSES LOKET (SIBIMA STYLE): UI -> service -> repo -> DB.

BACA DARI FUNGSI PUBLIC: `issue_ticket`, `call_next`, `begin_registration`,
`complete_registration`. Tiap fungsi public membuka SATU transaksi database,
memeriksa peran/penugasan, memanggil repository, lalu mengembalikan hasil ke UI.

Peta alur:
  issue_ticket      -> _pastikan_loket_siap -> repo.issue_ticket -> repo.log_action
  call_next         -> _pastikan_loket_siap -> _pilih_nomor_menunggu -> repo.advance_call
  complete_registration -> _periksa_pendaftaran_berjalan -> _daftarkan_pasien_ke_poli

Aturan bisnis ada di service, SQL hanya di repository. Tidak ada Rich/Questionary.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time, datetime
from decimal import Decimal
import re
from typing import Any

from .queue_order import QueueOrderError, after_five

from . import voice_call_service as voice
from .scheduling_rules import ShiftEnd
from ..config import load_settings
from .checkout_rules import checkout_block
from ..utils.permissions import AccessDenied, require_role
from ..session import UserSession
from ..db import open_connection
from ..repositories import loket_repo as repo

CATEGORIES = frozenset({"REGULER", "PRIORITAS"})
NIK_RE = re.compile(r"^[0-9]{6}$")


class LoketValidationError(ValueError):
    """Aksi Loket ditolak karena status / input / alur tidak sesuai."""


@dataclass(frozen=True)
class Duty:
    assignment_id: int
    counter_id: int
    counter_code: str
    counter_name: str
    shift_name: str
    start_time: time
    end_time: ShiftEnd
    in_shift: bool
    attendance_id: int | None
    checked_out: bool
    availability: str | None
    counter_active: bool
    shift_active: bool
    checked_in_at: datetime | None = None
    checked_out_at: datetime | None = None
    work_date: date | None = None
    observed_at: datetime | None = None
    shift_id: int | None = None
    preparation: bool = False
    soft_closing: bool = False
    issue_window: bool | None = None
    rest_window: bool = False
    rest_used: bool = False
    rest_until: datetime | None = None
    checkout_seconds: int | None = None
    raw_availability: str | None = None
    checkout_ended: bool | None = None
    checkout_pending: int | None = None

    @property
    def checkout_reason(self) -> str | None:
        if self.attendance_id is None or self.checked_out:
            return 'Kehadiran tidak aktif.'
        return checkout_block(self.checkout_ended, self.checkout_pending)

    @property
    def can_checkout(self) -> bool:
        return self.checkout_reason is None

    @property
    def can_issue(self) -> bool:
        return self.can_work and self.in_shift and self.issue_window is not False

    @property
    def can_rest(self) -> bool:
        return self.can_work and self.in_shift and self.rest_window and not self.rest_used

    @property
    def can_check_in(self) -> bool:
        return ((self.in_shift or self.preparation) and self.counter_active and self.shift_active
                and self.attendance_id is None)

    @property
    def can_work(self) -> bool:
        return ((self.in_shift or self.soft_closing) and self.counter_active and self.shift_active
                and self.attendance_id is not None and not self.checked_out
                and self.availability == "AKTIF")


@dataclass(frozen=True)
class Ticket:
    number: int
    service_date: date
    category: str
    counter_name: str
    clinic_name: str = ""

    @property
    def display_number(self) -> str:
        return f"{self.number:03d}"


def _pastikan_id_positif(value: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise LoketValidationError(f"{label} tidak valid.")
    return value


def _require_loket(session: UserSession) -> None:
    require_role(session, "LOKET")


def _bentuk_penugasan(row: dict[str, Any]) -> Duty:
    """Membentuk model Duty dari baris hasil query repository."""
    return Duty(
        assignment_id=int(row["assignment_id"]), counter_id=int(row["counter_id"]),
        counter_code=row["counter_code"], counter_name=row["counter_name"],
        shift_name=row["shift_name"], start_time=row["start_time"],
        end_time=row["end_time"], in_shift=bool(row["in_shift"]),
        attendance_id=(int(row["attendance_id"]) if row["attendance_id"] is not None else None),
        checked_out=(row["checked_out_at"] is not None),
        availability=row["availability"], counter_active=bool(row["counter_active"]),
        shift_active=bool(row["shift_active"]),
        checked_in_at=row.get("checked_in_at"), checked_out_at=row.get("checked_out_at"),
        work_date=row.get("work_date"), observed_at=row.get("observed_at"),
        shift_id=row.get("shift_id"), preparation=bool(row.get("preparation")), soft_closing=bool(row.get("soft_closing")),
        issue_window=row.get("issue_window"), rest_window=bool(row.get("rest_window")), rest_used=bool(row.get("rest_used")),
        rest_until=row.get("rest_until"),checkout_seconds=row.get("checkout_seconds"),raw_availability=row.get("raw_availability"),
        checkout_ended=row.get("checkout_ended"), checkout_pending=row.get("checkout_pending"),
    )


def _pastikan_akun_loket_aktif(conn, session: UserSession) -> None:
    """Memastikan sesi LOKET dan akun di DB masih aktif."""
    _require_loket(session)
    if repo.account_status(conn, session.user_id) != ("LOKET", True):
        raise AccessDenied("Akun Loket sudah tidak aktif. Silakan login ulang.")


def _periksa_penugasan_loket(conn, session: UserSession, assignment_id: int,
                              *, lock: bool = True) -> Duty:
    """Mengunci penugasan yang cocok dan memeriksa tanggal, shift, serta lokasi."""
    _pastikan_akun_loket_aktif(conn, session)
    read = repo.lock_duty if lock else repo.read_duty
    row = read(conn, session.user_id, assignment_id)
    if row is None:
        raise LoketValidationError("Tidak ditemukan penugasan Loket aktif hari ini.")
    if row["user_role"] != "LOKET" or not row["user_active"]:
        raise AccessDenied("Petugas tidak berwenang atau akun sudah nonaktif.")
    duty = _bentuk_penugasan(row)
    if not duty.counter_active or not duty.shift_active:
        raise LoketValidationError("Loket atau shift sedang dinonaktifkan.")
    if type(duty.work_date) is not date:
        raise LoketValidationError("Tanggal penugasan tidak valid.")
    if lock and not (duty.in_shift or duty.preparation or duty.soft_closing):
        raise LoketValidationError("Sekarang di luar jam shift Loket.")
    return duty


def _pastikan_loket_siap(conn, session: UserSession, assignment_id: int) -> Duty:
    """Memastikan petugas sudah check-in aktif sebelum mengubah antrean."""
    repo.capacity_lock(conn)
    duty = _periksa_penugasan_loket(conn, session, assignment_id)
    if not duty.can_work:
        raise LoketValidationError("Petugas belum check-in, check-out, atau sedang istirahat.")
    if duty.raw_availability == 'ISTIRAHAT' and duty.availability == 'AKTIF':
        from ..repositories.operational_repo import normalize_loket
        normalize_loket(conn,duty.attendance_id)
    if repo.lock_attendance(conn, duty.attendance_id) != ("AKTIF", None):
        raise LoketValidationError("Status check-in berubah. Silakan segarkan halaman.")
    return duty


def list_duties(session: UserSession) -> list[Duty]:
    """Ambil daftar penugasan Loket petugas hari ini."""
    _require_loket(session)
    with open_connection(load_settings()) as conn:
        _pastikan_akun_loket_aktif(conn, session)
        return [_bentuk_penugasan(row) for row in repo.list_duties(conn, session.user_id)]


def check_in(session: UserSession, assignment_id: int) -> bool:
    """Buat kehadiran satu kali jika petugas bertugas pada shift aktif."""
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    with open_connection(load_settings()) as conn:
        repo.capacity_lock(conn)
        duty = _periksa_penugasan_loket(conn, session, assignment_id)
        if duty.checked_out:
            raise LoketValidationError("Petugas sudah check-out. Hubungi Admin.")
        if duty.attendance_id is not None:
            return False
        if not duty.can_check_in:raise LoketValidationError('Check-in dibuka H-15 sampai akhir shift.')
        attendance_id = repo.insert_checkin(conn, assignment_id)
        repo.log_action(conn, session.user_id, "LOKET_CHECK_IN", "attendances",
                        attendance_id, f"Check-in {duty.counter_code}")
        return True


def issue_ticket(session: UserSession, assignment_id: int, category: str, clinic_id: int) -> Ticket:
    """Terbitkan tiket harian dengan reservasi tujuan atomik."""
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    if category not in CATEGORIES:
        raise LoketValidationError("Kategori harus Reguler atau Prioritas.")
    clinic_id = _pastikan_id_positif(clinic_id, "Poli")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_loket_siap(conn, session, assignment_id)
        if not duty.can_issue:raise LoketValidationError('Penerbitan tiket ditutup: persiapan, soft closing atau cutoff H-10.')
        result = repo.issue_ticket(conn, category, duty.attendance_id, duty.counter_id, clinic_id)
        if result["service_date"] != duty.work_date:
            raise LoketValidationError("Tanggal tiket berbeda dari penugasan; transaksi dibatalkan.")
        repo.log_action(conn, session.user_id, "LOKET_ISSUE_TICKET", "tickets",
                        int(result["id"]), f"Tiket {category} dari {duty.counter_code}; Poli {clinic_id}")
        return Ticket(int(result["daily_number"]), result["service_date"],
                      result["category"], duty.counter_name, result["clinic_name"])


def queue_status(session: UserSession, assignment_id: int) -> dict[str, Any]:
    """Ambil ringkasan antrean gabungan dan nomor aktif di Loket ini."""
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    with open_connection(load_settings()) as conn:
        duty = _periksa_penugasan_loket(conn, session, assignment_id, lock=False)
        summary = (repo.queue_summary_shift(conn,duty.work_date,duty.shift_id) if duty.shift_id is not None else repo.queue_summary(conn,duty.work_date))
        speaker = voice.speaker_snapshot(conn)
        active = repo.current_entry(conn, duty.counter_id, duty.work_date)
        if active and active["status"] == "DIPANGGIL":
            active["attempt"] = repo.last_attempt(conn, active["queue_id"], active["call_cycles"])
            active["voice"] = voice.call_snapshot(conn, active, speaker)
        return {**repo.monitoring_totals(conn, duty.work_date),
                "can_work": duty.can_work,"can_issue": duty.can_issue,"waiting_reguler": summary.get("REGULER", 0),
                "waiting_prioritas": summary.get("PRIORITAS", 0),
                "current": active, "speaker": speaker}


def _pilih_nomor_menunggu(conn, queue_id: int, priority_streak: int, service_date: date, shift_id=None) -> dict:
    """Pilih prioritas 2:1; jika kategori utama kosong, gunakan kategori lain.

    Query SELECT nomor menunggu dilakukan oleh repository dalam transaksi sama,
    setelah queue_controls dikunci oleh pemanggil.
    """
    first, second = _category_order(priority_streak)
    def pick(category):
        if shift_id is None:return repo.next_waiting(conn,queue_id,category,service_date)
        return repo.next_waiting_shift(conn,queue_id,category,service_date,shift_id)
    row=pick(first)
    if row is None:row=pick(second)
    if row is None:
        raise LoketValidationError("Belum ada pasien yang menunggu di antrean Loket.")
    if int(row["call_cycles"]) >= 3:
        raise LoketValidationError("Siklus panggilan tiket sudah mencapai batas.")
    return row


def _hitung_jatah_prioritas(row: dict, streak_sebelumnya: int) -> int:
    """Prioritas bertambah maksimal dua; nomor reguler me-reset hitungan."""
    return min(2, streak_sebelumnya + 1) if row["category"] == "PRIORITAS" else 0


def call_next(session: UserSession, assignment_id: int) -> dict:
    """Memanggil satu nomor Loket tanpa risiko dua terminal memanggil nomor sama.

    Urutan:
    1. Pastikan petugas benar-benar check-in di Loket yang ditugaskan.
    2. Kunci pengatur antrean untuk antrean gabungan seluruh Loket.
    3. Pastikan meja ini tidak sedang melayani nomor lain.
    4. Pilih nomor dengan rasio 2 Prioritas : 1 Reguler.
    5. Buat call_events dan log aktivitas sebelum transaksi commit.
    """
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_loket_siap(conn, session, assignment_id)
        control = repo.queue_control_for_update(conn, duty.work_date)
        if control is None:
            raise LoketValidationError("Pengaturan antrean Loket belum tersedia.")
        existing = repo.current_entry(conn, duty.counter_id, duty.work_date, all_dates=True)
        if existing and existing.get('outside_today'):
            raise LoketValidationError(
                f"Klaim Loket tanggal {existing['service_date']} belum ditutup. Hubungi Admin → Penutupan Harian."
            )
        if existing:
            raise LoketValidationError(
                "Selesaikan nomor aktif di Loket ini sebelum memanggil berikutnya."
            )
        queue_id, streak = int(control[0]), int(control[1])
        row = _pilih_nomor_menunggu(conn, queue_id, streak, duty.work_date, duty.shift_id)
        new_streak = _hitung_jatah_prioritas(row, streak)

        event_id = repo.advance_call(
            conn, row, duty.counter_id, duty.attendance_id, queue_id, new_streak
        )
        repo.log_action(
            conn, session.user_id, "LOKET_CALL", "call_events", event_id,
            f"Panggil {row['daily_number']:03d} ({row['category']})",
        )
        return {
            "number": int(row["daily_number"]),
            "category": row["category"],
            "cycle": int(row["call_cycles"]) + 1,
        }


def recall_current(session: UserSession, assignment_id: int, manual_call_id=None, expected_call_id=None) -> dict:
    """Tambahkan event panggilan ulang untuk nomor yang sedang DIPANGGIL."""
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_loket_siap(conn, session, assignment_id)
        row = repo.current_entry(conn, duty.counter_id, duty.work_date, lock=True)
        if row is None or row["status"] != "DIPANGGIL":
            raise LoketValidationError("Tidak ada pasien yang sedang dipanggil.")
        next_attempt = repo.last_attempt(conn, row["queue_id"], row["call_cycles"]) + 1
        if next_attempt > 3:
            raise LoketValidationError("Maksimal dua kali panggilan ulang per kesempatan.")
        try:
            voice.check_before_absence(conn, row, manual_call_id, session.user_id, repo.log_action, expected_call_id)
        except voice.VoiceActionError as exc:
            raise LoketValidationError(str(exc)) from exc
        event_id = repo.add_recall(conn, row, duty.attendance_id,
                                   duty.counter_id, next_attempt)
        repo.log_action(conn, session.user_id, "LOKET_RECALL", "call_events", event_id,
                        f"Panggilan ulang ke-{next_attempt-1}")
        return {"number": int(row["daily_number"]), "attempt": next_attempt}


def _after_five(positions: list[Decimal]) -> Decimal:
    """Kompatibilitas: aturan posisi bersama yang dipakai Loket dan Poli."""
    try:
        return after_five(positions)
    except QueueOrderError as exc:
        raise LoketValidationError(str(exc)) from exc


def mark_missed(session: UserSession, assignment_id: int, manual_call_id=None, expected_call_id=None) -> str:
    """Siklus 1 geser 5; siklus 2 ditangguhkan; siklus 3 tidak hadir."""
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_loket_siap(conn, session, assignment_id)
        ctl = repo.queue_control_for_update(conn, duty.work_date)  # urutan lock konsisten dengan call_next
        row = repo.current_entry(conn, duty.counter_id, duty.work_date, lock=True)
        if row is None or row["status"] != "DIPANGGIL":
            raise LoketValidationError("Tidak ada nomor yang sedang dipanggil.")
        if repo.last_attempt(conn, row["queue_id"], row["call_cycles"]) < 3:
            raise LoketValidationError("Lakukan dua panggilan ulang sebelum menandai terlewat.")
        try:
            voice.check_before_absence(conn, row, manual_call_id, session.user_id, repo.log_action, expected_call_id)
        except voice.VoiceActionError as exc:
            raise LoketValidationError(str(exc)) from exc
        cycle = int(row["call_cycles"])
        if cycle == 1:
            positions = repo.waiting_positions(conn, int(ctl[0]), row["category"], duty.work_date,
                                               excluded_queue_id=int(row["queue_id"]))
            repo.set_entry_state(conn, row["queue_id"], "MENUNGGU", _after_five(positions))
            message = "Nomor dipindahkan setelah lima antrean sejenis."
        elif cycle == 2:
            repo.set_entry_state(conn, row["queue_id"], "DITANGGUHKAN")
            message = "Nomor ditangguhkan; dapat diaktifkan kembali."
        elif cycle == 3:
            repo.set_entry_state(conn, row["queue_id"], "TIDAK_HADIR")
            repo.mark_no_show_ticket(conn, row["ticket_id"])
            message = "Tiket ditutup sebagai Tidak Hadir."
        else:
            raise LoketValidationError("Siklus panggilan tidak valid.")
        repo.log_action(conn, session.user_id, "LOKET_MISSED", "queue_entries",
                        int(row["queue_id"]), message)
        return message


def list_suspended(session: UserSession, assignment_id: int) -> list[dict]:
    """Daftar nomor yang sedang DITANGGUHKAN pada antrean Loket."""
    _require_loket(session)
    with open_connection(load_settings()) as conn:
        duty = _periksa_penugasan_loket(conn, session, _pastikan_id_positif(assignment_id, "Penugasan"))
        ctl = repo.queue_control_for_update(conn, duty.work_date)
        return (repo.list_suspended_shift(conn,int(ctl[0]),duty.work_date,duty.shift_id) if duty.shift_id is not None else repo.list_suspended(conn,int(ctl[0]),duty.work_date))


def reactivate(session: UserSession, assignment_id: int, queue_id: int) -> None:
    """Kembalikan nomor tertunda ke antrean menunggu tanpa mengganti nomornya."""
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    queue_id = _pastikan_id_positif(queue_id, "Antrean")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_loket_siap(conn, session, assignment_id)
        ctl = repo.queue_control_for_update(conn, duty.work_date)
        record = repo.suspended_for_update(conn, int(ctl[0]), queue_id, duty.work_date)
        if record is None:
            raise LoketValidationError("Nomor tidak ditangguhkan atau sudah selesai.")
        if duty.shift_id is not None and not repo.ticket_matches_shift(conn,queue_id,duty.shift_id):
            raise LoketValidationError('Nomor bukan reservasi shift ini.')
        positions = repo.waiting_positions(conn, int(ctl[0]), record["category"], duty.work_date)
        new_order = (positions[-1] if positions else Decimal(0)) + Decimal(1024)
        repo.set_entry_state(conn, queue_id, "MENUNGGU", new_order)
        repo.log_action(conn, session.user_id, "LOKET_REACTIVATE", "queue_entries",
                        queue_id, "Antrean diaktifkan kembali dengan nomor sama")


def begin_registration(session: UserSession, assignment_id: int) -> int:
    """Ubah nomor aktif DIPANGGIL menjadi DILAYANI untuk pendaftaran."""
    _require_loket(session)
    with open_connection(load_settings()) as conn:
        duty = _pastikan_loket_siap(conn, session, _pastikan_id_positif(assignment_id, "Penugasan"))
        row = repo.current_entry(conn, duty.counter_id, duty.work_date, lock=True)
        if row is None or row["status"] != "DIPANGGIL":
            raise LoketValidationError("Panggil pasien terlebih dahulu sebelum mendaftar.")
        service_id = repo.start_service(conn, row, duty.counter_id, duty.attendance_id)
        repo.log_action(conn, session.user_id, "LOKET_START_REGISTRATION",
                        "counter_services", service_id, "Mulai verifikasi pendaftaran")
        return int(row["daily_number"])


def list_capacity_destinations(session: UserSession, assignment_id: int):
    """Preview remaining shared quota; never writes or promises a slot."""
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    with open_connection(load_settings()) as conn:
        repo.readonly_snapshot(conn)
        duty = _periksa_penugasan_loket(conn, session, assignment_id, lock=False)
        if not duty.can_issue:
            raise LoketValidationError("Penerbitan tiket ditutup pada cutoff H-10 atau di luar shift.")
        return repo.capacity_choices(conn, duty.attendance_id)


def registration_destination(session: UserSession, assignment_id: int):
    """Read-only locked destination of the currently registered ticket."""
    _require_loket(session)
    with open_connection(load_settings()) as conn:
        repo.readonly_snapshot(conn)
        duty = _periksa_penugasan_loket(conn, session, _pastikan_id_positif(assignment_id, "Penugasan"), lock=False)
        if not duty.can_work:
            raise LoketValidationError("Petugas belum siap mendaftar.")
        entry = repo.current_entry(conn, duty.counter_id, duty.work_date)
        if entry is None or entry['status'] != 'DILAYANI':
            raise LoketValidationError("Tidak ada pendaftaran yang sedang diproses.")
        destination = repo.reserved_destination(conn, int(entry['ticket_id']), entry['service_date'])
        if destination is None:
            raise LoketValidationError("Reservasi tiket tidak ditemukan. Hubungi Admin; tiket tidak dibatalkan otomatis.")
        return int(destination['clinic_id']), destination['name']


def list_clinics(session: UserSession, assignment_id: int):
    """Ambil pilihan Poli aktif untuk pendaftaran pasien."""
    _require_loket(session)
    with open_connection(load_settings()) as conn:
        _periksa_penugasan_loket(conn, session, _pastikan_id_positif(assignment_id, "Penugasan"))
        return repo.clinic_choices(conn)


def _validasi_data_pasien_demo(simulated_nik: str, name: str) -> str:
    """Validasi input pasien simulasi sebelum transaksi dimulai."""
    if not isinstance(simulated_nik, str) or not NIK_RE.fullmatch(simulated_nik):
        raise LoketValidationError("ID pasien demo harus tepat enam digit angka.")
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 120:
        raise LoketValidationError("Nama pasien demo harus 2–120 karakter.")
    return name.strip()


def _periksa_pendaftaran_berjalan(conn, duty: Duty) -> tuple[dict, int]:
    """Ambil nomor DILAYANI dan pastikan counter_services masih diproses."""
    entry = repo.current_entry(conn, duty.counter_id, duty.work_date, lock=True)
    if entry is None or entry["status"] != "DILAYANI":
        raise LoketValidationError("Tidak ada pendaftaran yang sedang diproses.")
    service = repo.service_for_update(conn, entry["queue_id"])
    if service is None or service[1] != "SEDANG_PROSES":
        raise LoketValidationError("Pendaftaran sudah selesai atau dibatalkan.")
    return entry, int(service[0])


def _daftarkan_pasien_ke_poli(
    conn, entry: dict, counter_service_id: int,
    simulated_nik: str, full_name: str, clinic_id: int,
) -> int:
    """Honor accepted reservation even if new-ticket capacity has fallen to zero."""
    reserved = repo.reserved_destination(conn, int(entry['ticket_id']), entry['service_date'])
    if reserved is None:
        raise LoketValidationError("Reservasi tiket tidak ditemukan. Hubungi Admin.")
    if int(reserved['clinic_id']) != clinic_id:
        raise LoketValidationError("Poli tujuan sudah dikunci oleh reservasi tiket.")
    try:
        patient_id = repo.upsert_patient(conn, simulated_nik, full_name)
    except ValueError as exc:
        raise LoketValidationError(str(exc)) from exc
    return repo.enter_clinic(conn, counter_service_id, int(entry['ticket_id']),
                             patient_id, clinic_id, int(reserved['session_id']))

def complete_registration(session: UserSession, assignment_id: int,
                          simulated_nik: str, name: str, clinic_id: int) -> int:
    """Selesaikan pendaftaran pasien demo dan serahkan ke Poli.

    Alur: validasi input -> cek petugas -> cek nomor DILAYANI -> cek dokter
    -> buat/cari pasien -> sesi Poli -> kunjungan -> audit.
    Seluruh penulisan terjadi dalam satu transaksi; kegagalan meng-rollback.
    """
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    clinic_id = _pastikan_id_positif(clinic_id, "Poli")
    full_name = _validasi_data_pasien_demo(simulated_nik, name)
    with open_connection(load_settings()) as conn:
        duty = _pastikan_loket_siap(conn, session, assignment_id)
        entry, counter_service_id = _periksa_pendaftaran_berjalan(conn, duty)
        visit_id = _daftarkan_pasien_ke_poli(
            conn, entry, counter_service_id, simulated_nik, full_name, clinic_id
        )
        repo.log_action(
            conn, session.user_id, "LOKET_REGISTER", "visits", visit_id,
            f"Pendaftaran ke Poli ID {clinic_id}",
        )
        return int(entry["daily_number"])


def cancel_registration(session: UserSession, assignment_id: int,
                        reason: str, *, capacity_problem: bool = False) -> None:
    """Batalkan proses pendaftaran aktif beserta alasan tertulis."""
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    if not isinstance(reason, str) or not reason.strip():
        raise LoketValidationError("Alasan penolakan atau pembatalan wajib diisi.")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_loket_siap(conn, session, assignment_id)
        row = repo.current_entry(conn, duty.counter_id, duty.work_date, lock=True)
        if row is None or row["status"] != "DILAYANI":
            raise LoketValidationError("Tidak ada pendaftaran yang sedang diproses.")
        service = repo.service_for_update(conn, row["queue_id"])
        if service is None or service[1] != "SEDANG_PROSES":
            raise LoketValidationError("Pendaftaran sudah tidak aktif.")
        repo.cancel_counter_service(conn, row, int(service[0]), reason.strip(),
                                    "KAPASITAS_TIDAK_CUKUP" if capacity_problem else "DIBATALKAN")
        repo.log_action(conn, session.user_id, "LOKET_CANCEL_REGISTRATION",
                        "counter_services", int(service[0]), reason.strip())


def _category_order(streak):
    return ('REGULER', 'PRIORITAS') if streak >= 2 else ('PRIORITAS', 'REGULER')


def project_waiting(rows, streak, limit=3):
    """Simulasi lokal rasio 2:1; FIFO input berasal dari queue_order repo.

    Jika kepala antrean mencapai batas siklus, pemanggilan asli akan menolak;
    jangan memprediksi melewati nomor tersebut. Tidak mengubah input atau DB.
    """
    groups = {cat: [r for r in rows if r['category'] == cat] for cat in CATEGORIES}
    result = []
    for _ in range(limit):
        category = next((cat for cat in _category_order(streak) if groups[cat]), None)
        if category is None:
            break
        row = groups[category].pop(0)
        if int(row['call_cycles']) >= 3:
            return result, True
        result.append(dict(row))
        streak = _hitung_jatah_prioritas(row, streak)
    return result, False


def dashboard_status(session, assignment_id):
    """Satu pembacaan konsisten; nomor berikutnya bukan reservasi."""
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, 'Penugasan')
    with open_connection(load_settings()) as conn:
        repo.readonly_snapshot(conn)
        duty = _periksa_penugasan_loket(conn, session, assignment_id, lock=False)
        summary = (repo.queue_summary_shift(conn,duty.work_date,duty.shift_id) if duty.shift_id is not None else repo.queue_summary(conn,duty.work_date))
        speaker = voice.speaker_snapshot(conn)
        active = repo.current_entry(conn, duty.counter_id, duty.work_date)
        if active and active['status'] == 'DIPANGGIL':
            active['attempt'] = repo.last_attempt(conn, active['queue_id'], active['call_cycles'])
            active['voice'] = voice.call_snapshot(conn, active, speaker)
        streak, rows = (repo.waiting_preview_shift(conn,duty.work_date,duty.shift_id) if duty.shift_id is not None else repo.waiting_preview(conn,duty.work_date))
        upcoming, blocked = project_waiting(rows, streak) if streak is not None else ([], True)
        return dict(repo.monitoring_totals(conn, duty.work_date), duty=duty, can_work=duty.can_work,
                    waiting_reguler=summary.get('REGULER', 0), waiting_prioritas=summary.get('PRIORITAS', 0),
                    current=active, speaker=speaker, upcoming=upcoming, preview_blocked=blocked)


def duty_details(session, assignment_id):
    """Informasi milik petugas sendiri; boleh dibaca di luar jam shift hari ini."""
    _require_loket(session)
    assignment_id = _pastikan_id_positif(assignment_id, 'Penugasan')
    with open_connection(load_settings()) as conn:
        repo.readonly_snapshot(conn)
        _pastikan_akun_loket_aktif(conn, session)
        row = repo.read_duty(conn, session.user_id, assignment_id)
        if row is None:
            return None, None
        duty = _bentuk_penugasan(row)
        totals = repo.attendance_totals(conn, duty.attendance_id) if duty.attendance_id is not None else None
        return duty, totals


def rest(session,assignment_id):
    """One timed rest on the current shift; no rest during soft closing."""
    _require_loket(session)
    from ..repositories.operational_repo import rest_loket
    with open_connection(load_settings()) as conn:
        duty=_pastikan_loket_siap(conn,session,_pastikan_id_positif(assignment_id,'Penugasan'))
        if not duty.can_rest:raise LoketValidationError('Istirahat tidak tersedia: sisa shift atau jatah istirahat.')
        try:rest_loket(conn,duty.attendance_id)
        except ValueError as exc:raise LoketValidationError(str(exc)) from exc
        repo.log_action(conn,session.user_id,'LOKET_REST','attendances',duty.attendance_id,'Istirahat 15 menit')
