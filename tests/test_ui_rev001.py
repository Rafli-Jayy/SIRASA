"""Tes UI-REV-001: label manusiawi, tabel adaptif, dan paginasi."""
from __future__ import annotations

from datetime import date, time
from io import StringIO

from rich.console import Console
from rich.table import Table

from app.repositories.admin_repo import _LIST_QUERIES
from app.ui.components.formatters import date_label, format_value, time_label
from app.ui.components.tables import build_detail, build_table, columns_for_width


def render_table(table: Table, *, width: int = 120) -> str:
    output = StringIO()
    Console(file=output, width=width, color_system=None).print(table)
    return output.getvalue()


def test_poli_tampil_dengan_label_dan_satuan_yang_jelas():
    data = [{"id": 2, "code": "GIGI", "name": "Poli Gigi",
             "estimated_exam_minutes": 15, "is_active": True}]
    output = render_table(build_table("clinics", data), width=120)
    assert "Nama Poli" in output and "Estimasi Periksa" in output
    assert "15 menit" in output and "Aktif" in output
    assert "estimated exam minutes" not in output.lower()
    assert " id " not in output.lower()


def test_narrow_termin_lacks_extra_columns_but_has_detail():
    columns = columns_for_width("clinics", 55)
    assert "estimated_exam_minutes" not in [c.field for c in columns]
    detail = render_table(build_detail("clinics", {
        "code": "UMUM", "name": "Poli Umum",
        "estimated_exam_minutes": 15, "buffer_minutes": 10,
        "is_active": True,
    }), width=65)
    assert "Estimasi Periksa" in detail
    assert "15 menit" in detail and "10 menit" in detail


def test_nama_lokasi_ditampilkan_bukan_foreign_key():
    row = {"id": 17, "work_date": date(2026, 11, 16), "username": "poli01",
           "shift": "Pagi", "staff_name": "Siti Perawat", "duty_type": "POLI", "location_name": "Poli Gigi",
           "status": "TERJADWAL"}
    output = render_table(build_table("daily", [row]), width=120)
    assert "Poli Gigi" in output and "16 Nov 2026" in output
    assert "Siti Perawat" in output
    assert "Terjadwal" in output and "17" not in output
    assert "location_name" not in output


def test_formatters_tanggal_hari_role_jam():
    assert date_label("2026-11-16") == "16 Nov 2026"
    assert date_label(None) == "—"
    assert time_label(time(8, 30)) == "08:30"
    assert format_value("weekly", "weekday", {"weekday": 1}) == "Senin"
    assert format_value("users", "role", {"role": "POLI"}) == "Petugas Poli"
    assert format_value("clinics", "is_active", {"is_active": False}) == "Nonaktif"


def test_repository_jadwal_menjoin_nama_lokasi():
    for kind in ("weekly", "daily"):
        sql = _LIST_QUERIES[kind]
        assert "AS location_name" in sql
        assert "LEFT JOIN sirasa.rooms" in sql
        assert "LEFT JOIN sirasa.clinics" in sql
        assert "u.full_name AS staff_name" in sql


def test_jenis_tabel_didukung_seluruh_menu_admin():
    for kind in ("users", "clinics", "rooms", "counters",
                 "shifts", "weekly", "daily"):
        assert build_table(kind, [], width=55)


def test_pagination_tidak_memuat_semua_data_di_satu_layar(monkeypatch):
    # Impor UI hanya di test ini, agar komponen formatter tetap bisa dites terpisah.
    from app.ui import admin as ui
    from app.core.session import UserSession

    class ConsoleFake:
        width = 80
        height = 24
        def __init__(self): self.printed = []
        def print(self, item, *args, **kwargs): self.printed.append(item)

    console = ConsoleFake()
    headers = []
    items = [dict(id=i, code=f"P{i:02}", name=f"Poli {i}",
                  estimated_exam_minutes=15, is_active=True) for i in range(1, 11)]
    actions = iter(("next", "back"))
    monkeypatch.setattr(ui, "console", console)
    monkeypatch.setattr(ui, "clear_and_header", lambda title, sub: headers.append((title, sub)))
    monkeypatch.setattr(ui, "_records", lambda session, kind: items)
    monkeypatch.setattr(ui, "_choose", lambda prompt, choices: next(actions))
    session = UserSession(1, "admin", "Admin", "ADMIN")
    ui._show_records(session, "clinics")
    tables = [x for x in console.printed if isinstance(x, Table)]
    assert len(tables) == 2
    assert len(tables[0].rows) == 8 and len(tables[1].rows) == 2
    assert "Halaman 1/2" in headers[0][1] and "Halaman 2/2" in headers[1][1]
