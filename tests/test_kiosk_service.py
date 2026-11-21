"""DEV-004A: Kios tanpa database nyata, validasi sebelum SQL dan rollback."""
from __future__ import annotations

from datetime import date, time
import pytest

from app.core.permissions import AccessDenied
from app.core.session import UserSession
from app.services import kiosk_service as service

KIOS = UserSession(9, "kios01", "Siti Petugas", "LOKET")
ADMIN = UserSession(1, "admin", "Admin", "ADMIN")


def assignment(**changes):
    row = {
        "assignment_id": 5, "station_id": 3, "station_code": "K01",
        "station_name": "Kios Utama", "shift_name": "Pagi",
        "start_time": time(8), "end_time": time(12),
        "user_role": "LOKET", "user_active": True,
        "station_active": True, "shift_active": True, "in_shift": True,
        "attendance_id": None, "checked_out_at": None, "availability": None,
    }
    row.update(changes)
    return row


class FakeConnection:
    def __init__(self):
        self.entered = False
        self.exit_args = None
    def __enter__(self):
        self.entered = True
        return self
    def __exit__(self, *args):
        self.exit_args = args
        return False


@pytest.fixture
def env(monkeypatch):
    connection = FakeConnection()
    audit = []
    tickets = []
    attendance = []
    monkeypatch.setattr(service, "load_settings", lambda: object())
    monkeypatch.setattr(service, "open_connection", lambda _: connection)
    monkeypatch.setattr(service.kiosk_repo, "get_account_status", lambda c, uid: ("LOKET", True))
    monkeypatch.setattr(service.kiosk_repo, "list_duties", lambda c, uid: [assignment()])
    monkeypatch.setattr(service.kiosk_repo, "lock_duty", lambda c, uid, assign: assignment())
    monkeypatch.setattr(service.kiosk_repo, "insert_checkin", lambda c, assign:
                        attendance.append(assign) or 77)
    monkeypatch.setattr(service.kiosk_repo, "lock_attendance", lambda c, aid: ("AKTIF", None))
    monkeypatch.setattr(service.kiosk_repo, "issue_ticket", lambda c, cat, aid, sid:
                        tickets.append((cat, aid, sid)) or {
                            "id": 101, "service_date": date(2026, 11, 16),
                            "daily_number": 1, "category": cat,
                        })
    monkeypatch.setattr(service.kiosk_repo, "log_kiosk_action", lambda *args: audit.append(args))
    return connection, audit, tickets, attendance


def test_list_penugasan_hari_ini(env):
    duties = service.list_kiosk_duties(KIOS)
    assert len(duties) == 1
    assert duties[0].station_name == "Kios Utama"
    assert duties[0].can_check_in
    assert not duties[0].can_issue


def test_role_selain_loket_ditolak_sebelum_koneksi(env):
    with pytest.raises(AccessDenied):
        service.list_kiosk_duties(ADMIN)
    with pytest.raises(AccessDenied):
        service.issue_ticket(ADMIN, 5, "REGULER")
    assert not env[0].entered


def test_akun_nonaktif_tidak_bisa_melihat_tugas(env, monkeypatch):
    monkeypatch.setattr(service.kiosk_repo, "get_account_status", lambda *a: ("LOKET", False))
    with pytest.raises(AccessDenied):
        service.list_kiosk_duties(KIOS)


def test_checkin_berhasil_dan_teraudit(env):
    assert service.check_in(KIOS, 5) is True
    assert env[3] == [5]
    assert env[1][0][2:5] == ("KIOS_CHECK_IN", "attendances", 77)
    assert env[0].exit_args == (None, None, None)


def test_checkin_dua_kali_tidak_duplikasi(env, monkeypatch):
    monkeypatch.setattr(service.kiosk_repo, "lock_duty", lambda *a:
                        assignment(attendance_id=77, availability="AKTIF"))
    assert service.check_in(KIOS, 5) is False
    assert env[3] == [] and env[1] == []


def test_checkin_ulang_setelah_checkout_ditolak(env, monkeypatch):
    monkeypatch.setattr(service.kiosk_repo, "lock_duty", lambda *a:
                        assignment(attendance_id=77, checked_out_at="timestamp", availability="AKTIF"))
    with pytest.raises(service.KioskValidationError, match="check-out"):
        service.check_in(KIOS, 5)


@pytest.mark.parametrize("change", [
    {"in_shift": False}, {"station_active": False}, {"shift_active": False},
])
def test_checkin_ditolak_jika_diluar_jam_atau_nonaktif(env, monkeypatch, change):
    monkeypatch.setattr(service.kiosk_repo, "lock_duty", lambda *a: assignment(**change))
    with pytest.raises(service.KioskValidationError):
        service.check_in(KIOS, 5)
    assert env[3] == []


def test_penerbitan_butuh_checkin(env):
    with pytest.raises(service.KioskValidationError, match="check-in"):
        service.issue_ticket(KIOS, 5, "REGULER")
    assert env[2] == []


def test_penerbitan_sukses_berikan_nomor_global(env, monkeypatch):
    monkeypatch.setattr(service.kiosk_repo, "lock_duty", lambda *a:
                        assignment(attendance_id=77, availability="AKTIF"))
    receipt = service.issue_ticket(KIOS, 5, "PRIORITAS")
    assert receipt.display_number == "001"
    assert receipt.category == "PRIORITAS"
    assert env[2] == [("PRIORITAS", 77, 3)]
    assert env[1][0][2:5] == ("KIOS_ISSUE_TICKET", "tickets", 101)
    assert env[0].exit_args == (None, None, None)


def test_absensi_berubah_sebelum_issue_mencegah_tiket(env, monkeypatch):
    monkeypatch.setattr(service.kiosk_repo, "lock_duty", lambda *a:
                        assignment(attendance_id=77, availability="AKTIF"))
    monkeypatch.setattr(service.kiosk_repo, "lock_attendance", lambda *a: ("ISTIRAHAT", None))
    with pytest.raises(service.KioskValidationError):
        service.issue_ticket(KIOS, 5, "REGULER")
    assert not env[2]


@pytest.mark.parametrize("category", ["", "VIP", "reguler", "REGULER; DROP TABLE tickets"])
def test_kategori_invalid_sebelum_koneksi(env, category):
    with pytest.raises(service.KioskValidationError):
        service.issue_ticket(KIOS, 5, category)
    assert not env[0].entered


@pytest.mark.parametrize("bad_id", [0, -1, True, 5.2, "5"])
def test_assignment_id_invalid_sebelum_koneksi(env, bad_id):
    with pytest.raises(service.KioskValidationError):
        service.check_in(KIOS, bad_id)
    assert not env[0].entered


def test_penugasan_milik_orang_lain_tidak_bisa_digunakan(env, monkeypatch):
    monkeypatch.setattr(service.kiosk_repo, "lock_duty", lambda *a: None)
    with pytest.raises(service.KioskValidationError):
        service.check_in(KIOS, 1000)
    assert not env[3]


def test_status_role_di_db_dicek_ulang(env, monkeypatch):
    monkeypatch.setattr(service.kiosk_repo, "lock_duty", lambda *a:
                        assignment(user_role="POLI"))
    with pytest.raises(AccessDenied):
        service.check_in(KIOS, 5)


def test_gagal_audit_rollback_satu_transaksi(env, monkeypatch):
    monkeypatch.setattr(service.kiosk_repo, "lock_duty", lambda *a:
                        assignment(attendance_id=77, availability="AKTIF"))
    def fail_log(*args):
        raise RuntimeError("audit storage down")
    monkeypatch.setattr(service.kiosk_repo, "log_kiosk_action", fail_log)
    with pytest.raises(RuntimeError):
        service.issue_ticket(KIOS, 5, "REGULER")
    assert env[0].exit_args[0] is RuntimeError


def test_role_user_nonaktif_ditolak_saat_issue(env, monkeypatch):
    monkeypatch.setattr(service.kiosk_repo, "lock_duty", lambda *a:
                        assignment(user_active=False, attendance_id=77, availability="AKTIF"))
    with pytest.raises(AccessDenied):
        service.issue_ticket(KIOS, 5, "REGULER")
    assert not env[2]
