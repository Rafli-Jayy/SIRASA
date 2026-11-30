"""PROSES POLI: UI -> service -> repository -> DB.

Mulai dari: `list_duties`, `check_in`, `call_next`, `recall`, `confirm_arrival`.
Setiap operasi cek sesi + penugasan + status antrean lalu tulis dalam satu transaksi.
Poli hanya menerima pasien terdaftar dari Loket, tidak menjalankan pemeriksaan dokter.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal
from typing import Any

from . import voice_call_service as voice
from .scheduling_rules import ShiftEnd
from ..config import load_settings
from .checkout_rules import checkout_block
from ..utils.permissions import AccessDenied, require_role
from ..session import UserSession
from ..db import open_connection
from ..repositories import poli_repo as repo
from .queue_order import after_five, QueueOrderError


class PoliValidationError(ValueError):
    """Input atau status pelayanan Poli tidak memenuhi prasyarat."""


@dataclass(frozen=True)
class PoliDuty:
    assignment_id: int
    clinic_id: int
    clinic_name: str
    shift_id: int
    shift_name: str
    start_time: time
    end_time: ShiftEnd
    in_shift: bool
    attendance_id: int | None
    checked_out: bool
    availability: str | None
    clinic_active: bool
    shift_active: bool
    work_date: date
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
    def can_check_in(self) -> bool:
        return (self.in_shift and self.clinic_active and self.shift_active
                and self.attendance_id is None)

    @property
    def can_work(self) -> bool:
        return (self.in_shift and self.clinic_active and self.shift_active
                and self.attendance_id is not None and not self.checked_out
                and self.availability == "AKTIF")


def _pastikan_id_positif(value: int, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise PoliValidationError(f"{label} tidak valid.")
    return value


def _bentuk_penugasan(row: dict[str, Any]) -> PoliDuty:
    """Ubah satu baris hasil query menjadi objek PoliDuty."""
    work_date = row.get('work_date')
    if type(work_date) is not date:
        raise PoliValidationError('Tanggal penugasan Poli tidak valid.')
    return PoliDuty(
        assignment_id=int(row["assignment_id"]),clinic_id=int(row["clinic_id"]),
        clinic_name=row["clinic_name"],shift_id=int(row["shift_id"]),
        shift_name=row["shift_name"],start_time=row["start_time"],
        end_time=row["end_time"],in_shift=bool(row["in_shift"]),
        attendance_id=int(row["attendance_id"]) if row["attendance_id"] is not None else None,
        checked_out=row["checked_out_at"] is not None,availability=row["availability"],
        clinic_active=bool(row["clinic_active"]),shift_active=bool(row["shift_active"]),
        work_date=work_date,
        checkout_ended=row.get("checkout_ended"), checkout_pending=row.get("checkout_pending"),
    )


def _pastikan_akun_poli_aktif(conn, session: UserSession) -> None:
    """Verifikasi role POLI dan status akun petugas yang terbaru di database."""
    require_role(session, "POLI")
    if repo.account_status(conn, session.user_id) != ("POLI", True):
        raise AccessDenied("Akun petugas Poli sudah dinonaktifkan. Login ulang.")


def _periksa_penugasan_poli(conn, session: UserSession, assignment_id: int) -> PoliDuty:
    """Kunci penugasan petugas, lalu periksa shift dan Poli."""
    _pastikan_akun_poli_aktif(conn, session)
    record = repo.lock_duty(conn,session.user_id,assignment_id)
    if record is None:
        raise PoliValidationError("Belum ada penugasan Poli aktif untuk hari ini.")
    duty = _bentuk_penugasan(record)
    if not duty.clinic_active or not duty.shift_active:
        raise PoliValidationError("Poli atau shift sedang dinonaktifkan.")
    if not duty.in_shift:
        raise PoliValidationError("Sekarang di luar jam shift petugas Poli.")
    return duty


def _pastikan_poli_siap(conn, session: UserSession, assignment_id: int) -> PoliDuty:
    """Pastikan petugas sudah check-in dan masih tersedia melayani."""
    duty = _periksa_penugasan_poli(conn,session,assignment_id)
    if not duty.can_work:
        raise PoliValidationError("Petugas belum check-in, sudah check-out, atau istirahat.")
    if repo.lock_attendance(conn,duty.attendance_id) != ("AKTIF",None):
        raise PoliValidationError("Status petugas berubah. Segarkan tampilan.")
    return duty


def _kunci_antrian_poli(conn, duty: PoliDuty) -> int:
    """Kunci pengendali antrean satu Poli supaya tidak terjadi panggilan ganda."""
    queue_id = repo.queue_control_for_update(conn,duty.clinic_id)
    if queue_id is None:
        raise PoliValidationError("Antrean Poli belum tersedia. Hubungi Admin.")
    return queue_id


def list_duties(session: UserSession) -> list[PoliDuty]:
    """Ambil penugasan Poli yang sesuai akun petugas dan hari ini."""
    require_role(session,"POLI")
    with open_connection(load_settings()) as conn:
        _pastikan_akun_poli_aktif(conn,session)
        return [_bentuk_penugasan(row) for row in repo.list_duties(conn,session.user_id)]


def check_in(session: UserSession, assignment_id: int) -> bool:
    """Buat satu catatan check-in untuk penugasan aktif."""
    require_role(session,"POLI")
    assignment_id = _pastikan_id_positif(assignment_id,"Penugasan")
    with open_connection(load_settings()) as conn:
        duty = _periksa_penugasan_poli(conn,session,assignment_id)
        if duty.checked_out:
            raise PoliValidationError("Petugas sudah check-out. Hubungi Admin.")
        if duty.attendance_id is not None:
            return False
        attendance_id = repo.insert_checkin(conn,assignment_id)
        repo.log_action(conn,session.user_id,"POLI_CHECK_IN","attendances",
                        attendance_id,f"Check-in {duty.clinic_name}")
        return True


def overview(session: UserSession, assignment_id: int) -> dict:
    """Ambil jumlah antrean dan panggilan aktif pada Poli ini."""
    require_role(session,"POLI")
    with open_connection(load_settings()) as conn:
        duty = _periksa_penugasan_poli(conn,session,_pastikan_id_positif(assignment_id,"Penugasan"))
        counts = repo.queue_summary(conn,duty.clinic_id,duty.shift_id,duty.work_date)
        active = repo.called_entries(conn,duty.clinic_id,duty.shift_id,duty.work_date)
        speaker = voice.speaker_snapshot(conn)
        for row in active:
            if row['status'] == 'DIPANGGIL':
                row['voice'] = voice.call_snapshot(conn, row, speaker)
        return {"counts":counts,"current":active,"speaker":speaker}


def ready_rooms(session: UserSession, assignment_id: int) -> list[dict]:
    """Daftar ruang dengan dokter yang sudah berstatus SIAP."""
    require_role(session,"POLI")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_poli_siap(conn,session,_pastikan_id_positif(assignment_id,"Penugasan"))
        return repo.available_rooms(conn,duty.clinic_id,duty.shift_id,duty.work_date)


def _cari_ruangan_siap(rooms: list[dict], room_id: int) -> dict:
    """Batasi panggilan hanya ke ruangan dengan dokter SIAP."""
    room = next((room for room in rooms if int(room["room_id"]) == room_id), None)
    if room is None:
        raise PoliValidationError("Ruangan tidak tersedia atau Dokter belum berstatus SIAP.")
    return room


def call_next(session: UserSession, assignment_id: int, room_id: int) -> dict:
    """Panggil satu nomor terdaftar ke ruang dokter yang siap.

    1. Validasi petugas, check-in, dan ruang tujuan.
    2. Kunci antrean Poli agar terminal lain tidak memanggil nomor yang sama.
    3. Cari nomor menunggu, buat event panggilan, catat audit.
    """
    require_role(session, "POLI")
    assignment_id = _pastikan_id_positif(assignment_id, "Penugasan")
    room_id = _pastikan_id_positif(room_id, "Ruangan")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_poli_siap(conn, session, assignment_id)
        queue_id = _kunci_antrian_poli(conn, duty)
        rooms = repo.available_rooms(conn, duty.clinic_id, duty.shift_id, duty.work_date)
        room = _cari_ruangan_siap(rooms, room_id)
        entry = repo.next_waiting(conn, queue_id, duty.clinic_id, duty.shift_id, duty.work_date)
        if entry is None:
            raise PoliValidationError("Belum ada pasien terdaftar yang menunggu di Poli ini.")
        if int(entry["call_cycles"]) >= 3:
            raise PoliValidationError("Siklus panggilan pasien sudah mencapai batas.")
        event_id = repo.create_call(conn, entry, room_id, duty.attendance_id)
        repo.log_action(
            conn, session.user_id, "POLI_CALL", "call_events", event_id,
            f"Panggil {int(entry['daily_number']):03d} ke {room['room_name']}",
        )
        return {
            "number": int(entry["daily_number"]),
            "room_name": room["room_name"],
            "category": entry["category"],
        }


def _current_for_change(conn, duty: PoliDuty, queue_id: int) -> dict:
    record = repo.called_for_update(conn,duty.clinic_id,duty.shift_id,queue_id,duty.work_date)
    if record is None:
        raise PoliValidationError("Nomor sudah tidak aktif pada Poli/shift ini.")
    return record


def recall(session: UserSession, assignment_id: int, queue_id: int, manual_call_id=None, expected_call_id=None) -> dict:
    """Buat panggilan ulang terhadap nomor DIPANGGIL."""
    require_role(session,"POLI")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_poli_siap(conn,session,_pastikan_id_positif(assignment_id,"Penugasan"))
        _kunci_antrian_poli(conn,duty)
        entry = _current_for_change(conn,duty,_pastikan_id_positif(queue_id,"Antrean"))
        if entry["status"] != "DIPANGGIL":
            raise PoliValidationError("Pasien tidak sedang dipanggil.")
        attempt = repo.last_attempt(conn,queue_id,entry["call_cycles"]) + 1
        if attempt > 3:
            raise PoliValidationError("Maksimal dua kali panggilan ulang.")
        try:
            voice.check_before_absence(conn, entry, manual_call_id, session.user_id, repo.log_action, expected_call_id)
        except voice.VoiceActionError as exc:
            raise PoliValidationError(str(exc)) from exc
        event_id = repo.add_recall(conn,entry,duty.attendance_id,attempt)
        repo.log_action(conn,session.user_id,"POLI_RECALL","call_events",event_id,
                        f"Panggilan ulang ke-{attempt-1}")
        return {"number":int(entry["daily_number"]),"attempt":attempt}


def confirm_arrival(session: UserSession, assignment_id: int, queue_id: int) -> int:
    """Hanya menandai serah-terima ke Dokter; bukan memulai pemeriksaan."""
    require_role(session,"POLI")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_poli_siap(conn,session,_pastikan_id_positif(assignment_id,"Penugasan"))
        _kunci_antrian_poli(conn,duty)
        row = _current_for_change(conn,duty,_pastikan_id_positif(queue_id,"Antrean"))
        if row["status"] != "DIPANGGIL":
            raise PoliValidationError("Nomor tidak sedang dipanggil.")
        repo.mark_arrived(conn,queue_id)
        repo.log_action(conn,session.user_id,"POLI_PATIENT_ARRIVED","queue_entries",
                        queue_id,"Pasien hadir dan diserahkan ke dokter bertugas")
        return int(row["daily_number"])


def _tentukan_status_terlewat(
    conn, control_id: int, duty: PoliDuty, row: dict,
) -> tuple[str, Decimal | None, str]:
    """Aturan 3 siklus: geser lima antrean -> tangguhkan -> tutup kunjungan."""
    cycle = int(row["call_cycles"])
    if cycle == 1:
        positions = repo.waiting_positions(
            conn, control_id, row["category"], duty.shift_id, duty.work_date
        )
        try:
            order = after_five(positions)
        except QueueOrderError as exc:
            raise PoliValidationError(str(exc)) from exc
        return "MENUNGGU", order, "Nomor kembali menunggu, digeser setelah lima nomor sejenis."
    if cycle == 2:
        return "DITANGGUHKAN", None, "Nomor ditangguhkan; bisa diaktifkan kembali selama shift berlangsung."
    if cycle == 3:
        return "TIDAK_HADIR", None, "Kunjungan ditutup karena pasien tidak hadir."
    raise PoliValidationError("Siklus panggilan tidak valid.")


def mark_missed(session: UserSession, assignment_id: int, queue_id: int, manual_call_id=None, expected_call_id=None) -> str:
    """Setelah dua recall, proses pasien terlewat dan catat status secara atomik."""
    require_role(session, "POLI")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_poli_siap(conn, session, _pastikan_id_positif(assignment_id, "Penugasan"))
        control_id = _kunci_antrian_poli(conn, duty)
        row = _current_for_change(conn, duty, _pastikan_id_positif(queue_id, "Antrean"))
        if row["status"] != "DIPANGGIL":
            raise PoliValidationError("Pasien tidak sedang dipanggil.")
        if repo.last_attempt(conn, queue_id, row["call_cycles"]) < 3:
            raise PoliValidationError("Lakukan dua panggilan ulang sebelum menandai terlewat.")
        try:
            voice.check_before_absence(conn, row, manual_call_id, session.user_id, repo.log_action, expected_call_id)
        except voice.VoiceActionError as exc:
            raise PoliValidationError(str(exc)) from exc
        status, order, message = _tentukan_status_terlewat(conn, control_id, duty, row)
        repo.update_missed(conn, row, status, order)
        repo.log_action(conn, session.user_id, "POLI_MISSED", "queue_entries", queue_id, message)
        return message


def suspended(session: UserSession, assignment_id: int) -> list[dict]:
    """Daftar nomor Poli berstatus DITANGGUHKAN."""
    require_role(session,"POLI")
    with open_connection(load_settings()) as conn:
        duty = _periksa_penugasan_poli(conn,session,_pastikan_id_positif(assignment_id,"Penugasan"))
        return repo.suspended_entries(conn,duty.clinic_id,duty.shift_id,duty.work_date)


def reactivate(session: UserSession, assignment_id: int, queue_id: int) -> None:
    """Pindahkan nomor tertunda ke akhir antrean Poli."""
    require_role(session,"POLI")
    with open_connection(load_settings()) as conn:
        duty = _pastikan_poli_siap(conn,session,_pastikan_id_positif(assignment_id,"Penugasan"))
        ctl_id = _kunci_antrian_poli(conn,duty)
        row = repo.suspended_for_update(conn,duty.clinic_id,duty.shift_id,
                                        _pastikan_id_positif(queue_id,"Antrean"), duty.work_date)
        if row is None:
            raise PoliValidationError("Nomor tidak ditangguhkan pada Poli ini.")
        positions = repo.waiting_positions(conn,ctl_id,row["category"],duty.shift_id,duty.work_date)
        order = (positions[-1] if positions else Decimal(0))+Decimal(1024)
        repo.reactivate(conn,queue_id,order)
        repo.log_action(conn,session.user_id,"POLI_REACTIVATE","queue_entries",
                        queue_id,"Nomor kembali ke akhir antrean dengan nomor yang sama")


def public_screen(session: UserSession, assignment_id: int) -> list[dict]:
    """Data read-only untuk layar di dashboard Poli, tanpa identitas pasien."""
    require_role(session,"POLI")
    with open_connection(load_settings()) as conn:
        duty = _periksa_penugasan_poli(conn,session,_pastikan_id_positif(assignment_id,"Penugasan"))
        return repo.public_calls(conn,duty.clinic_id,duty.shift_id,duty.work_date)
