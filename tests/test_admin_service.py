"""Unit test DEV-003: validasi dan flow transaksi tanpa PostgreSQL sungguhan."""
from __future__ import annotations

from datetime import date
import pytest

from app.core.permissions import AccessDenied
from app.core.session import UserSession
from app.services import admin_service as a

ADMIN = UserSession(1, "admin01", "Admin", "ADMIN")
POLI = UserSession(2, "poli01", "Perawat", "POLI")


class FakeConn:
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
def setup(monkeypatch):
    conn = FakeConn()
    events = []
    monkeypatch.setattr(a, "open_connection", lambda _: conn)
    monkeypatch.setattr(a, "load_settings", lambda: object())
    monkeypatch.setattr(a.admin_repo, "get_admin_status", lambda c, uid: ("ADMIN", True))
    monkeypatch.setattr(a.admin_repo, "log_action", lambda *args: events.append(("audit", args[2], args[3])))
    monkeypatch.setattr(a.admin_repo, "create_master", lambda c, kind, values:
                        events.append(("master", kind, values)) or 21)
    monkeypatch.setattr(a.admin_repo, "create_staff", lambda c, u, n, h, role:
                        events.append(("user", u, n, h, role)) or 22)
    monkeypatch.setattr(a.admin_repo, "create_weekly_schedule", lambda c, **kwargs:
                        events.append(("weekly", kwargs)) or 23)
    monkeypatch.setattr(a.admin_repo, "create_daily_assignment", lambda c, **kwargs:
                        events.append(("daily", kwargs)) or 24)
    monkeypatch.setattr(a.admin_repo, "list_records", lambda c, kind:
                        events.append(("list", kind)) or [{"id": 1}])
    monkeypatch.setattr(a, "hash_password", lambda pwd: "fake-hash")
    return conn, events


def test_admin_dapat_melihat_data(setup):
    assert a.list_data(ADMIN, "clinics") == [{"id": 1}]
    assert setup[1] == [("list", "clinics")]
    assert setup[0].exit_args == (None, None, None)


def test_nonadmin_ditolak(setup):
    with pytest.raises(AccessDenied):
        a.list_data(POLI, "users")


def test_admin_dinonaktifkan_ditolak(setup, monkeypatch):
    monkeypatch.setattr(a.admin_repo, "get_admin_status", lambda c, uid: ("ADMIN", False))
    with pytest.raises(AccessDenied):
        a.create_counter(ADMIN, "L01", "Loket Satu")
    assert not setup[1]


@pytest.mark.parametrize("kind", ["users; DROP TABLE", "unknown", "rooms--"])
def test_tidak_boleh_list_jenis_arbitrer(setup, kind):
    with pytest.raises(a.AdminValidationError):
        a.list_data(ADMIN, kind)
    assert not setup[0].entered


def test_buat_user_hash_dan_audit(setup):
    assert a.create_staff(ADMIN, "staff01", "Petugas Satu", "password panjang", "LOKET") == 22
    assert setup[1] == [
        ("user", "staff01", "Petugas Satu", "fake-hash", "LOKET"),
        ("audit", "CREATE", "users"),
    ]


@pytest.mark.parametrize("username", ["", "ab", "contains space", "x" * 51, "a;b"])
def test_username_invalid_sebelum_koneksi(setup, username):
    with pytest.raises(a.AdminValidationError):
        a.create_staff(ADMIN, username, "nama", "pass", "LOKET")
    assert not setup[0].entered


def test_klinik_dibuat_dengan_data_tervalidasi(setup):
    assert a.create_clinic(ADMIN, " umum ", " Poli Umum ", "15", 0) == 21
    assert setup[1][0] == ("master", "clinic", ("UMUM", "Poli Umum", 15, 0))
    assert setup[1][1] == ("audit", "CREATE", "clinics")


@pytest.mark.parametrize("code,exam,buffer", [("A"*13, 15, 1), ("!", 15, 1), ("UMUM", 0, 1), ("UMUM", 15, -1)])
def test_klinik_tidak_valid_ditolak_sebelum_koneksi(setup, code, exam, buffer):
    with pytest.raises(a.AdminValidationError):
        a.create_clinic(ADMIN, code, "Poli", exam, buffer)
    assert not setup[0].entered


def test_ruang_dengan_clinic_id(setup):
    a.create_room(ADMIN, "8", "R01", "Ruang Periksa")
    assert setup[1][0] == ("master", "room", (8, "R01", "Ruang Periksa"))


def test_shift_dengan_jam_benar(setup):
    a.create_shift(ADMIN, "Pagi", "08:00", "12:00")
    record = setup[1][0]
    assert record[0:2] == ("master", "shift")
    assert str(record[2][1]) == "08:00:00"
    assert str(record[2][2]) == "12:00:00"


@pytest.mark.parametrize("start,end", [("12:00", "08:00"), ("08:00", "08:00"), ("tidak valid", "12:00")])
def test_shift_tidak_valid_ditolak(setup, start, end):
    with pytest.raises(a.AdminValidationError):
        a.create_shift(ADMIN, "Shift", start, end)
    assert not setup[0].entered


def test_jadwal_mingguan_memetakan_poli(setup):
    assert a.create_weekly_schedule(ADMIN, 9, 1, 2, "POLI", 3, "2026-11-16") == 23
    record = setup[1][0][1]
    assert record["location"]["clinic_id"] == 3
    assert record["location"]["counter_id"] is None
    assert record["valid_from"] == date(2026, 11, 16)
    assert record["weekday"] == 1


def test_penugasan_kios_lama_tidak_boleh_dibuat_lagi(setup):
    with pytest.raises(a.AdminValidationError, match="Kios"):
        a.create_daily_assignment(ADMIN, 8, "2026-11-16", 1, "PENERBIT_TIKET", 4)
    assert setup[1] == []


@pytest.mark.parametrize("duty", ["UNKNOWN", "ADMIN", "PENIPUAN"])
def test_duty_tidak_valid(setup, duty):
    with pytest.raises(a.AdminValidationError):
        a.create_daily_assignment(ADMIN, 4, "2026-11-16", 2, duty, 8)
    assert not setup[0].entered


@pytest.mark.parametrize("day", [0, 8])
def test_weekday_tidak_valid(setup, day):
    with pytest.raises(a.AdminValidationError):
        a.create_weekly_schedule(ADMIN, 2, day, 1, "POLI", 1, "2026-11-16")


def test_jadwal_akhir_sebelum_mulai(setup):
    with pytest.raises(a.AdminValidationError):
        a.create_weekly_schedule(ADMIN, 2, 1, 1, "POLI", 1, "2026-11-16", "2026-11-15")


def test_tidak_bisa_nonaktifkan_diri(setup, monkeypatch):
    monkeypatch.setattr(a.admin_repo, "lock_staff_management", lambda c: None)
    monkeypatch.setattr(a.admin_repo, "get_staff_for_update", lambda c, uid: ("ADMIN", True))
    with pytest.raises(a.AdminValidationError, match="sendiri"):
        a.set_staff_active(ADMIN, 1, False)


def test_admin_terakhir_tidak_bisa_dinonaktifkan(setup, monkeypatch):
    monkeypatch.setattr(a.admin_repo, "lock_staff_management", lambda c: None)
    monkeypatch.setattr(a.admin_repo, "get_staff_for_update", lambda c, uid: ("ADMIN", True))
    monkeypatch.setattr(a.admin_repo, "count_active_admins", lambda c: 1)
    with pytest.raises(a.AdminValidationError, match="terakhir"):
        a.set_staff_active(ADMIN, 2, False)


def test_aktivasi_user_dan_audit(setup, monkeypatch):
    monkeypatch.setattr(a.admin_repo, "lock_staff_management", lambda c: None)
    monkeypatch.setattr(a.admin_repo, "get_staff_for_update", lambda c, uid: ("LOKET", False))
    monkeypatch.setattr(a.admin_repo, "set_staff_active", lambda c, uid, status: setup[1].append(("active", uid, status)))
    a.set_staff_active(ADMIN, 7, True)
    assert setup[1][0] == ("active", 7, True)
    assert setup[1][1] == ("audit", "CHANGE_STATUS", "users")


def test_perubahan_status_tidak_perlu_sql_jika_sama(setup, monkeypatch):
    monkeypatch.setattr(a.admin_repo, "lock_staff_management", lambda c: None)
    monkeypatch.setattr(a.admin_repo, "get_staff_for_update", lambda c, uid: ("LOKET", True))
    monkeypatch.setattr(a.admin_repo, "set_staff_active", lambda *x: pytest.fail("Seharusnya tidak update"))
    a.set_staff_active(ADMIN, 5, True)
    assert setup[1] == []


def test_kegagalan_audit_rollback_transaksi(setup, monkeypatch):
    monkeypatch.setattr(a.admin_repo, "log_action", lambda *args: (_ for _ in ()).throw(RuntimeError("audit gagal")))
    with pytest.raises(RuntimeError, match="audit gagal"):
        a.create_counter(ADMIN, "L01", "Loket 1")
    assert setup[0].exit_args is not None
    assert setup[0].exit_args[0] is RuntimeError
