"""Tes khusus keterbacaan refactor: alur UI -> service tetap bekerja."""
from __future__ import annotations

import importlib
from datetime import date, time
from types import SimpleNamespace


def test_main_memulai_menu_utama(monkeypatch):
    from app import main
    calls = []
    monkeypatch.setattr(main, "jalankan", lambda: calls.append("beranda"))
    main.main()
    assert calls == ["beranda"]


def test_menu_lama_adalah_alias_menu_baru():
    """Satu implementasi aktif; jalur impor lama tidak membuat duplikasi alur."""
    for old, new in (
        ("app.ui.admin", "app.ui.menu_admin"),
        ("app.ui.loket", "app.ui.menu_loket"),
        ("app.ui.poli", "app.ui.menu_poli"),
        ("app.ui.router", "app.ui.menu_utama"),
        ("app.ui.dashboard", "app.ui.menu_dashboard"),
        ("app.core.session", "app.session"),
        ("app.core.security", "app.utils.security"),
    ):
        assert importlib.import_module(old) is importlib.import_module(new)


def _session():
    from app.session import UserSession
    return UserSession(12, "petugas", "Petugas Demo", "LOKET")


def _loket_duty():
    from app.services.loket_service import Duty
    return Duty(3, 5, "L1", "Loket 1", "Pagi", time(8), time(12),
                True, 7, False, "AKTIF", True, True)


def test_menu_loket_panggil_mendelegasikan_ke_service(monkeypatch):
    from app.ui import menu_loket as ui
    from workspace_fakes import ACTIVE, SESSION, View, service
    service(monkeypatch); original=ui.loket.call_next; recorded=[]
    def call(*args):
        recorded.append(args); return original(*args)
    monkeypatch.setattr(ui.loket,'call_next',call)
    View(['next','back']).run('calls',ACTIVE)
    assert recorded == [(SESSION,4)]


def test_menu_loket_pendaftaran_hanya_sekali_memanggil_service(monkeypatch):
    from app.ui import menu_loket as ui
    from workspace_fakes import ACTIVE, SESSION, View, service, current
    service(monkeypatch,start=current('DILAYANI')); original=ui.loket.complete_registration; recorded=[]
    def complete(*args):
        recorded.append(args); return original(*args)
    monkeypatch.setattr(ui.loket,'complete_registration',complete)
    View(['register','yes','back'],[(['123456','Nama Demo'],4)]).run('calls',ACTIVE)
    assert recorded == [(SESSION,4,'123456','Nama Demo',3)]


def test_menu_poli_pilih_satu_handler_aksi(monkeypatch):
    from app.ui import menu_poli as ui
    calls = []
    monkeypatch.setattr(ui, "_call_next", lambda *args: calls.append(args))
    session = _session()
    duty = object()
    result = ui._jalankan_aksi_menu("call", session, duty, {"current": []})
    assert calls == [(session, duty)]
    assert result == "continue"


def test_menu_admin_panggil_form_sesuai_jenis(monkeypatch):
    from app.ui import menu_admin as ui
    calls = []
    monkeypatch.setattr(ui, "_create_clinic", lambda session: calls.append(session))
    session = _session()
    ui._buat_data_admin(session, "clinics")
    assert calls == [session]


def test_helper_prioritas_loket_mencoba_sesuai_rasio(monkeypatch):
    from app.services import loket_service as service
    asked = []
    def fake_select(conn, queue_id, category, service_date):
        assert service_date == date(2026,11,20)
        asked.append(category)
        return {"category": category, "call_cycles": 0}
    monkeypatch.setattr(service.repo, "next_waiting", fake_select)
    service._pilih_nomor_menunggu(None, 1, 0,date(2026,11,20))
    assert asked == ["PRIORITAS"]
    asked.clear()
    service._pilih_nomor_menunggu(None, 1, 2,date(2026,11,20))
    assert asked == ["REGULER"]


def test_pemisahan_lokasi_utama_dan_kompatibilitas():
    from app.utils.formatters import time_label
    from app.ui.components.formatters import time_label as old_time_label
    from app.ui.tabel import build_table
    from app.ui.components.tables import build_table as old_build_table
    assert time_label is old_time_label
    assert build_table is old_build_table
