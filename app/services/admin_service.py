"""Aturan bisnis manajemen Admin SIRASA.

Semua aksi memeriksa Admin di database, kemudian berlangsung dalam transaksi.
Tidak mengimpor Questionary/Rich dan tidak menyusun SQL dari input pengguna.
"""
from __future__ import annotations

import re
from datetime import date, time
from typing import Any

from ..config import load_settings
from ..utils.permissions import AccessDenied, require_role
from ..utils.security import hash_password
from ..session import UserSession
from ..db import open_connection
from ..repositories import admin_repo
from .scheduling_rules import ShiftWindow, parse_shift_clock, validate_normal_shift

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,50}$")
CODE_RE = re.compile(r"^[A-Z0-9_-]{1,20}$")
ROLES = frozenset({"ADMIN", "LOKET", "POLI", "DOKTER"})
LOCATION_FOR_DUTY = {
    "LOKET": ("counter_id", "LOKET"),
    "POLI": ("clinic_id", "POLI"),
    "DOKTER": ("room_id", "DOKTER"),
}
CATALOGS = frozenset({
    "users", "clinics", "rooms", "counters", "shifts", "weekly", "daily"
})


class AdminValidationError(ValueError):
    """Input tindakan Admin tidak valid atau tindakan tidak aman."""


def _text(value: str, label: str, limit: int) -> str:
    if not isinstance(value, str):
        raise AdminValidationError(f"{label} harus berupa teks.")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > limit:
        raise AdminValidationError(f"{label} wajib diisi (maksimal {limit} karakter).")
    return cleaned


def _code(value: str, *, limit: int = 20) -> str:
    code = _text(value, "Kode", limit).upper()
    if not CODE_RE.fullmatch(code):
        raise AdminValidationError("Kode hanya boleh huruf, angka, underscore, atau tanda minus.")
    return code


def _positive(value: int | str, label: str) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise AdminValidationError(f"{label} harus angka bulat positif.") from exc
    if result <= 0:
        raise AdminValidationError(f"{label} harus angka bulat positif.")
    return result


def _minutes(value: int | str, label: str, *, allow_zero: bool = False) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise AdminValidationError(f"{label} harus berupa menit (angka).") from exc
    if result < (0 if allow_zero else 1) or result > 1440:
        raise AdminValidationError(f"{label} harus antara {0 if allow_zero else 1}–1440 menit.")
    return result


def _date(value: str | date, label: str) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise AdminValidationError(f"{label} harus berformat YYYY-MM-DD.") from exc


def _time(value: str | time, label: str) -> time:
    if isinstance(value, time):
        return value
    try:
        parsed = time.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise AdminValidationError(f"{label} harus berformat HH:MM.") from exc
    if parsed.tzinfo is not None:
        raise AdminValidationError(f"{label} tidak boleh memiliki timezone.")
    return parsed


def _authorize(connection, session: UserSession) -> None:
    require_role(session, "ADMIN")
    status = admin_repo.get_admin_status(connection, session.user_id)
    if status != ("ADMIN", True):
        raise AccessDenied("Sesi Admin sudah tidak aktif. Silakan login ulang.")


def list_data(session: UserSession, kind: str) -> list[dict[str, Any]]:
    if kind not in CATALOGS:
        raise AdminValidationError("Jenis data tidak dikenal.")
    with open_connection(load_settings()) as connection:
        _authorize(connection, session)
        return admin_repo.list_records(connection, kind)


def dashboard_overview(session: UserSession) -> dict[str, Any]:
    """Satu koneksi read-only untuk ringkasan operasional Admin.

    Tidak menyimpulkan bahwa petugas hadir hanya karena memiliki penugasan.
    """
    from datetime import date

    with open_connection(load_settings()) as connection:
        _authorize(connection, session)
        groups = {
            kind: admin_repo.list_records(connection, kind)
            for kind in ("users", "clinics", "rooms", "counters", "shifts", "daily")
        }
    staff = groups["users"]
    today = date.today()
    scheduled = [
        row for row in groups["daily"]
        if row["work_date"] == today or str(row["work_date"]) == today.isoformat()
    ]
    role_names = ("LOKET", "POLI", "DOKTER")
    # Penugasan tidak sama dengan kehadiran: jangan menyebut staf sebagai check-in.
    active_by_role = {
        role: sum(1 for row in staff if row.get("role") == role and row.get("is_active"))
        for role in role_names
    }
    assignment_by_role = {
        role: sum(1 for row in scheduled if row.get("duty_type") == role)
        for role in role_names
    }
    scheduled_usernames = {row.get("username") for row in scheduled}
    not_scheduled = [
        row.get("full_name", row.get("username", "Petugas")) for row in staff
        if row.get("is_active") and row.get("role") in role_names
        and row.get("username") not in scheduled_usernames
    ]
    return {
        "active_staff": sum(bool(row["is_active"]) for row in staff),
        "total_staff": len(staff),
        "active_clinics": sum(bool(row["is_active"]) for row in groups["clinics"]),
        "active_rooms": sum(bool(row["is_active"]) for row in groups["rooms"]),
        "active_counters": sum(bool(row["is_active"]) for row in groups["counters"]),
        "active_shifts": sum(bool(row["is_active"]) for row in groups["shifts"]),
        "today_assignments": scheduled,
        "active_by_role": active_by_role,
        "assignment_by_role": assignment_by_role,
        "staff_without_daily_assignment": not_scheduled,
        "today_date": today,
    }


def create_staff(session: UserSession, username: str, full_name: str,
                 password: str, role: str) -> int:
    username = _text(username, "Username", 50)
    if not USERNAME_RE.fullmatch(username):
        raise AdminValidationError("Username: 3–50 karakter, huruf, angka, underscore.")
    full_name = _text(full_name, "Nama lengkap", 120)
    if role not in ROLES:
        raise AdminValidationError("Role tidak valid.")
    password_hash = hash_password(password)  # Hash sebelum memperoleh koneksi/kunci.
    with open_connection(load_settings()) as connection:
        _authorize(connection, session)
        staff_id = admin_repo.create_staff(connection, username, full_name, password_hash, role)
        admin_repo.log_action(connection, session.user_id, "CREATE", "users", staff_id,
                              f"Membuat akun role {role}")
        return staff_id


def set_staff_active(session: UserSession, staff_id: int, active: bool) -> None:
    staff_id = _positive(staff_id, "ID akun")
    if not isinstance(active, bool):
        raise AdminValidationError("Status akun tidak valid.")
    with open_connection(load_settings()) as connection:
        _authorize(connection, session)
        admin_repo.lock_staff_management(connection)
        target = admin_repo.get_staff_for_update(connection, staff_id)
        if target is None:
            raise AdminValidationError("Akun tidak ditemukan.")
        role, currently_active = target
        if staff_id == session.user_id and not active:
            raise AdminValidationError("Tidak boleh menonaktifkan akun sendiri.")
        if role == "ADMIN" and currently_active and not active:
            if admin_repo.count_active_admins(connection) <= 1:
                raise AdminValidationError("Admin aktif terakhir tidak boleh dinonaktifkan.")
        if currently_active == active:
            return
        admin_repo.set_staff_active(connection, staff_id, active)
        admin_repo.log_action(connection, session.user_id, "CHANGE_STATUS", "users", staff_id,
                              "Aktif" if active else "Nonaktif")


def create_clinic(session: UserSession, code: str, name: str,
                  exam_minutes: int, buffer_minutes: int) -> int:
    values = (_code(code, limit=12), _text(name, "Nama Poli", 100),
              _minutes(exam_minutes, "Durasi pemeriksaan"),
              _minutes(buffer_minutes, "Buffer", allow_zero=True))
    return _create_master(session, "clinic", "clinics", values)


def create_room(session: UserSession, clinic_id: int, code: str, name: str) -> int:
    values = (_positive(clinic_id, "ID Poli"), _code(code), _text(name, "Nama Ruang", 100))
    return _create_master(session, "room", "rooms", values)


def create_counter(session: UserSession, code: str, name: str) -> int:
    return _create_master(session, "counter", "counters",
                          (_code(code), _text(name, "Nama Loket", 100)))


def create_shift(session: UserSession, name: str, starts: str, ends: str) -> int:
    try:
        start = parse_shift_clock(str(starts))
        end = parse_shift_clock(str(ends), end=True)
        validate_normal_shift(ShiftWindow(date(2000, 1, 1), start, end))
    except ValueError as exc:
        raise AdminValidationError(str(exc)) from exc
    return _create_master(session, "shift", "shifts",
                          (_text(name, "Nama shift", 40), start, end))


def _create_master(session: UserSession, kind: str, entity: str, values: tuple) -> int:
    with open_connection(load_settings()) as connection:
        _authorize(connection, session)
        entity_id = admin_repo.create_master(connection, kind, values)
        admin_repo.log_action(connection, session.user_id, "CREATE", entity, entity_id,
                              "Data master dibuat Admin")
        return entity_id


def _location(duty_type: str, location_id: int) -> dict[str, int | None]:
    if duty_type not in LOCATION_FOR_DUTY:
        raise AdminValidationError("Jenis tugas tidak valid.")
    field, _ = LOCATION_FOR_DUTY[duty_type]
    result: dict[str, int | None] = {
        "station_id": None, "counter_id": None, "clinic_id": None, "room_id": None
    }
    result[field] = _positive(location_id, "ID lokasi tugas")
    return result


def create_weekly_schedule(session: UserSession, user_id: int, weekday: int,
                           shift_id: int, duty_type: str, location_id: int,
                           valid_from: str, valid_until: str | None = None) -> int:
    user_id, shift_id = _positive(user_id, "ID petugas"), _positive(shift_id, "ID shift")
    day = _positive(weekday, "Hari (1=Senin)")
    if day > 7:
        raise AdminValidationError("Hari harus 1 (Senin) sampai 7 (Minggu).")
    if duty_type == "PENERBIT_TIKET":
        raise AdminValidationError("Tugas Kios tidak digunakan lagi. Pilih LOKET.")
    location = _location(duty_type, location_id)
    begin = _date(valid_from, "Tanggal mulai")
    end = _date(valid_until, "Tanggal akhir") if valid_until else None
    if end and end < begin:
        raise AdminValidationError("Tanggal akhir tidak boleh sebelum tanggal mulai.")
    with open_connection(load_settings()) as connection:
        _authorize(connection, session)
        schedule_id = admin_repo.create_weekly_schedule(
            connection, user_id=user_id, weekday=day, shift_id=shift_id,
            duty_type=duty_type, location=location, valid_from=begin,
            valid_until=end, created_by=session.user_id)
        admin_repo.log_action(connection, session.user_id, "CREATE", "weekly_schedules",
                              schedule_id, "Jadwal mingguan dibuat Admin")
        return schedule_id


def create_daily_assignment(session: UserSession, user_id: int, work_date: str,
                            shift_id: int, duty_type: str, location_id: int) -> int:
    user_id, shift_id = _positive(user_id, "ID petugas"), _positive(shift_id, "ID shift")
    day = _date(work_date, "Tanggal tugas")
    if duty_type == "PENERBIT_TIKET":
        raise AdminValidationError("Tugas Kios tidak digunakan lagi. Pilih LOKET.")
    location = _location(duty_type, location_id)
    with open_connection(load_settings()) as connection:
        _authorize(connection, session)
        assignment_id = admin_repo.create_daily_assignment(
            connection, user_id=user_id, work_date=day, shift_id=shift_id,
            duty_type=duty_type, location=location, created_by=session.user_id)
        admin_repo.log_action(connection, session.user_id, "CREATE", "duty_assignments",
                              assignment_id, "Penugasan harian dibuat Admin")
        return assignment_id


def monitoring_snapshot(session, kind):
    from .admin_monitor_service import snapshot
    return snapshot(session, kind)


def monitoring_history(session, kind, day=None):
    from .admin_monitor_service import history
    return history(session, kind, day)


# Entry point terpisah untuk generator jadwal; import lokal menghindari siklus.
def schedule_preview(session, begin=None, end=None):
    from .schedule_service import preview
    return preview(session, begin, end)


def schedule_generate(session, begin=None, end=None, expected=None):
    from .schedule_service import generate
    return generate(session, begin, end, expected)


def schedule_sessions(session, begin, end):
    from .schedule_service import list_sessions
    return list_sessions(session, begin, end)


def contextual_dashboard(session,kind):
    from .admin_dashboard_service import snapshot
    return snapshot(session,kind)


def contextual_history(session,kind,day=None):
    from .admin_dashboard_service import history
    return history(session,kind,day)

# DEV-023 — façade UI; service konfigurasi terpisah untuk menghindari SQL di UI.
def voice_snapshot(session):
    from .voice_config_service import snapshot
    return snapshot(session)


def voice_save(session, model, scale, volume, expected, engine="piper", options=None):
    from .voice_config_service import save
    return save(session,model,scale,volume,expected,engine,options)


def voice_request_test(session, model, scale, volume, engine="piper", options=None):
    from .voice_config_service import request_test
    return request_test(session,model,scale,volume,engine,options)


def rollover_dates(session):
    from . import rollover_service
    return rollover_service.dates(session)


def rollover_preview(session, day):
    from . import rollover_service
    return rollover_service.preview(session, day)


def rollover_close(session, plan, registration_number=None):
    from . import rollover_service
    return rollover_service.close(session, plan, registration_number)


def rollover_recover(session, plan, number, reason):
    from . import rollover_service
    return rollover_service.recover(session, plan, number, reason)


def rollover_history(session):
    from . import rollover_service
    return rollover_service.history(session)
