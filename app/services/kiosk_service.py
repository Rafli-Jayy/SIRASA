"""Aturan bisnis Kios: otorisasi penugasan, check-in, dan penerbitan tiket."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from typing import Any

from ..config import load_settings
from ..core.permissions import AccessDenied, require_role
from ..core.session import UserSession
from ..db import open_connection
from ..repositories import kiosk_repo

CATEGORIES = frozenset({"REGULER", "PRIORITAS"})


class KioskValidationError(ValueError):
    """Tindakan Kios tidak memenuhi persyaratan operasional."""


@dataclass(frozen=True)
class KioskDuty:
    assignment_id: int
    station_id: int
    station_code: str
    station_name: str
    shift_name: str
    start_time: time
    end_time: time
    in_shift: bool
    attendance_id: int | None
    checked_out: bool
    availability: str | None
    station_active: bool
    shift_active: bool

    @property
    def can_issue(self) -> bool:
        return (self.in_shift and self.station_active and self.shift_active
                and self.attendance_id is not None and not self.checked_out
                and self.availability == "AKTIF")

    @property
    def can_check_in(self) -> bool:
        return (self.in_shift and self.station_active and self.shift_active
                and self.attendance_id is None)


@dataclass(frozen=True)
class TicketReceipt:
    number: int
    service_date: date
    category: str
    station_name: str

    @property
    def display_number(self) -> str:
        return f"{self.number:03d}"


def _require_kiosk_role(session: UserSession) -> None:
    require_role(session, "LOKET")


def _require_active_account(connection, user_id: int) -> None:
    if kiosk_repo.get_account_status(connection, user_id) != ("LOKET", True):
        raise AccessDenied("Akun petugas tidak aktif atau tidak berwenang. Silakan login ulang.")


def _as_duty(row: dict[str, Any]) -> KioskDuty:
    return KioskDuty(
        assignment_id=int(row["assignment_id"]), station_id=int(row["station_id"]),
        station_code=row["station_code"], station_name=row["station_name"],
        shift_name=row["shift_name"], start_time=row["start_time"],
        end_time=row["end_time"], in_shift=bool(row["in_shift"]),
        attendance_id=(int(row["attendance_id"]) if row["attendance_id"] is not None else None),
        checked_out=(row["checked_out_at"] is not None),
        availability=row["availability"],
        station_active=bool(row["station_active"]), shift_active=bool(row["shift_active"]),
    )


def list_kiosk_duties(session: UserSession) -> list[KioskDuty]:
    """Hanya menampilkan penugasan Kios yang berlaku hari ini (WIB)."""
    _require_kiosk_role(session)
    with open_connection(load_settings()) as connection:
        _require_active_account(connection, session.user_id)
        rows = kiosk_repo.list_duties(connection, session.user_id)
        return [_as_duty(row) for row in rows]


def _positive_assignment_id(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise KioskValidationError("Penugasan Kios tidak valid.")
    return value


def _load_active_duty(connection, session: UserSession, assignment_id: int) -> KioskDuty:
    """Pemeriksaan ulang di dalam transaksi; pilihan UI tidak dianggap otorisasi."""
    row = kiosk_repo.lock_duty(connection, session.user_id, assignment_id)
    if row is None:
        raise KioskValidationError("Tidak ada penugasan Kios aktif untuk hari ini.")
    if row["user_role"] != "LOKET" or not row["user_active"]:
        raise AccessDenied("Akun petugas tidak aktif atau tidak berwenang.")
    duty = _as_duty(row)
    if not duty.station_active or not duty.shift_active:
        raise KioskValidationError("Kios atau shift sedang dinonaktifkan oleh Admin.")
    if not duty.in_shift:
        raise KioskValidationError("Saat ini berada di luar jam shift penugasan Kios.")
    return duty


def check_in(session: UserSession, assignment_id: int) -> bool:
    """Check-in eksplisit; False artinya sudah check-in, tanpa duplikasi."""
    _require_kiosk_role(session)
    assignment_id = _positive_assignment_id(assignment_id)
    with open_connection(load_settings()) as connection:
        duty = _load_active_duty(connection, session, assignment_id)
        if duty.checked_out:
            raise KioskValidationError("Penugasan ini sudah check-out. Hubungi Admin.")
        if duty.attendance_id is not None:
            return False
        attendance_id = kiosk_repo.insert_checkin(connection, assignment_id)
        kiosk_repo.log_kiosk_action(
            connection, session.user_id, "KIOS_CHECK_IN", "attendances",
            attendance_id, f"Check-in Kios {duty.station_code}",
        )
        return True


def issue_ticket(session: UserSession, assignment_id: int,
                 category: str) -> TicketReceipt:
    """Satu transaksi: validasi shift → kunci absensi → fungsi tiket → audit.

    Fungsi DB issue_ticket mengalokasikan nomor harian secara atomik dan trigger
    DB otomatis mendaftarkan tiket baru ke antrean bersama Loket.
    """
    _require_kiosk_role(session)
    assignment_id = _positive_assignment_id(assignment_id)
    if category not in CATEGORIES:
        raise KioskValidationError("Kategori tiket harus Reguler atau Prioritas.")
    with open_connection(load_settings()) as connection:
        duty = _load_active_duty(connection, session, assignment_id)
        if not duty.can_issue:
            raise KioskValidationError("Petugas belum check-in atau sedang tidak aktif.")
        attendance = kiosk_repo.lock_attendance(connection, duty.attendance_id)
        if attendance != ("AKTIF", None):
            raise KioskValidationError("Absensi tidak aktif. Periksa kembali status penugasan.")
        ticket = kiosk_repo.issue_ticket(
            connection, category, duty.attendance_id, duty.station_id
        )
        kiosk_repo.log_kiosk_action(
            connection, session.user_id, "KIOS_ISSUE_TICKET", "tickets",
            int(ticket["id"]), f"Tiket {category} dari Kios {duty.station_code}",
        )
        return TicketReceipt(
            number=int(ticket["daily_number"]),
            service_date=ticket["service_date"],
            category=ticket["category"], station_name=duty.station_name,
        )
