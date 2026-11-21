"""Kios: tampilan ringkas, status tanpa ID teknis, tidak ada tiket tanpa konfirmasi."""
from __future__ import annotations

from datetime import time
from io import StringIO

from rich.console import Console

from app.core.session import UserSession
from app.services.kiosk_service import KioskDuty
from app.ui import kiosk as ui

STAFF = UserSession(9, "kios01", "Siti Petugas", "LOKET")


def duty(**changes):
    data = {
        "assignment_id": 5, "station_id": 3, "station_code": "K01",
        "station_name": "Kios Utama", "shift_name": "Pagi",
        "start_time": time(8), "end_time": time(12),
        "in_shift": True, "attendance_id": None, "checked_out": False,
        "availability": None, "station_active": True, "shift_active": True,
    }
    data.update(changes)
    return KioskDuty(**data)


def test_status_belum_checkin_jelas(monkeypatch):
    buf = StringIO()
    monkeypatch.setattr(ui, "console", Console(file=buf, width=80, color_system=None))
    ui._show_duty(duty())
    output = buf.getvalue()
    assert "Kios Utama" in output and "08:00–12:00 WIB" in output
    assert "Belum check-in" in output
    assert "assignment_id" not in output and "station_id" not in output


def test_status_luar_shift_jelas(monkeypatch):
    buf = StringIO()
    monkeypatch.setattr(ui, "console", Console(file=buf, width=80, color_system=None))
    ui._show_duty(duty(in_shift=False))
    assert "Di luar jam shift" in buf.getvalue()


def test_tidak_ada_tugas_boleh_logout_tanpa_query_berbahaya(monkeypatch):
    calls = []
    monkeypatch.setattr(ui, "clear_and_header", lambda *a: None)
    monkeypatch.setattr(ui.kios, "list_kiosk_duties", lambda s: [])
    monkeypatch.setattr(ui, "_choose", lambda *a: "logout")
    monkeypatch.setattr(ui, "console", Console(file=StringIO(), width=80, color_system=None))
    assert ui.run_kiosk_dashboard(STAFF) is None


def test_penerbitan_batal_tidak_mengirim_tiket(monkeypatch):
    choices = iter(("issue", "REGULER"))
    actions = []
    monkeypatch.setattr(ui, "clear_and_header", lambda *a: None)
    monkeypatch.setattr(ui.kios, "list_kiosk_duties", lambda s: [
        duty(attendance_id=77, availability="AKTIF")
    ])
    monkeypatch.setattr(ui, "_choose", lambda *a: next(choices, "logout"))
    monkeypatch.setattr(ui.kios, "issue_ticket", lambda *a: actions.append(a))
    monkeypatch.setattr(ui.questionary, "confirm", lambda *a, **k: type("Prompt", (), {"ask": lambda self: False})())
    monkeypatch.setattr(ui, "console", Console(file=StringIO(), width=80, color_system=None))
    assert ui.run_kiosk_dashboard(STAFF) is None
    assert actions == []
