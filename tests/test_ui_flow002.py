"""UI-FLOW-002: dashboard tunggal dan aksi sesuai status, tanpa database."""
from datetime import time, date
from types import SimpleNamespace

from app.session import UserSession
from app.services.loket_service import Duty
from app.services.poli_service import PoliDuty


def _loket(*, checked_in=True):
    return Duty(3, 5, 'LK1', 'Loket Satu', 'Pagi', time(8), time(12),
                True, 7 if checked_in else None, False,
                'AKTIF' if checked_in else None, True, True)


def _poli(*, checked_in=True):
    return PoliDuty(9, 4, 'Poli Umum', 5, 'Pagi', time(8), time(12),
                    True, 10 if checked_in else None, False,
                    'AKTIF' if checked_in else None, True, True)


def _values(options):
    return [row.value for row in options]


def test_loket_menampilkan_aksi_sesuai_status():
    from app.ui import menu_loket as ui
    from workspace_fakes import info, current, choices
    assert choices(ui.queue_page(info(waiting_reguler=2))) == ['next','back']
    assert choices(ui.queue_page(info())) == ['back']
    assert choices(ui.queue_page(info(current=current()))) == ['start','absent','back']
    assert choices(ui.queue_page(info(current=current('DILAYANI')))) == ['register','cancel','back']
    assert choices(ui.queue_page(info(can_work=False))) == ['back']


def test_poli_menampilkan_aksi_sesuai_status():
    from app.ui import menu_poli as ui
    waiting = {'counts': {'MENUNGGU': 3}, 'current': []}
    assert 'call' in _values(ui._pilihan_menu(_poli(), waiting))
    empty = {'counts': {'MENUNGGU': 0}, 'current': []}
    assert 'call' not in _values(ui._pilihan_menu(_poli(), empty))
    called = {'counts': {'MENUNGGU': 2}, 'current': [{'status': 'DIPANGGIL'}]}
    assert 'arrived' in _values(ui._pilihan_menu(_poli(), called))
    assert 'checkin' in _values(ui._pilihan_menu(_poli(checked_in=False), empty))


def test_loket_tetap_pada_penugasan_selepas_aksi(monkeypatch):
    from app.ui import menu_loket as ui
    from workspace_fakes import ACTIVE, View, info, dashboard_reads
    dashboard_reads(monkeypatch)
    from dataclasses import replace
    other=replace(ACTIVE, assignment_id=6, counter_name='Loket Dua')
    selected=[]
    monkeypatch.setattr(ui.loket,'list_duties',lambda *_:[ACTIVE,other])
    monkeypatch.setattr(ui.loket,'queue_status',lambda _s, ident: selected.append(ident) or info())
    View([4,'calls','back','tickets','back','logout']).run()
    assert selected == [4,4]


def test_poli_tetap_pada_penugasan_selepas_refresh(monkeypatch):
    from app.ui import menu_poli as ui
    session = UserSession(8, 'nadya', 'Nadya', 'POLI')
    duty = _poli()
    other = PoliDuty(11, 6, 'Poli Gigi', 5, 'Pagi', time(8), time(12),
                     True, 12, False, 'AKTIF', True, True)
    selected = []
    moves = iter(['refresh', 'logout'])
    monkeypatch.setattr(ui.service, 'list_duties', lambda *_: [duty, other])
    monkeypatch.setattr(ui, '_pilih_penugasan', lambda *_: duty)
    monkeypatch.setattr(ui.service, 'overview', lambda *args: (
        selected.append(args[1]) or {'counts': {}, 'current': []}
    ))
    monkeypatch.setattr(ui, '_tampilkan_dashboard_poli', lambda *_: None)
    monkeypatch.setattr(ui, '_choose', lambda *_: next(moves))
    ui.run_poli_dashboard(session)
    assert selected == [9, 9]


def test_admin_dashboard_ringkasan_tidak_mengarang_kehadiran(monkeypatch):
    from app.services import admin_service as svc
    groups = {
        'users': [{'is_active': True}, {'is_active': False}],
        'clinics': [{'is_active': True}], 'rooms': [{'is_active': True}],
        'counters': [{'is_active': True}], 'shifts': [{'is_active': True}],
        'daily': [{'work_date': date.today(), 'staff_name': 'Fajar',
                   'location_name': 'Loket Satu', 'shift': 'Pagi', 'status': 'DITUGASKAN'}],
    }
    class FakeConnection:
        def __enter__(self): return self
        def __exit__(self, *args): return False
    monkeypatch.setattr(svc, 'open_connection', lambda *_: FakeConnection())
    monkeypatch.setattr(svc, 'load_settings', lambda: object())
    monkeypatch.setattr(svc, '_authorize', lambda *_: None)
    monkeypatch.setattr(svc.admin_repo, 'list_records', lambda _conn, kind: groups[kind])
    report = svc.dashboard_overview(UserSession(1, 'admin', 'Admin', 'ADMIN'))
    assert report['active_staff'] == 1
    assert len(report['today_assignments']) == 1
    assert 'attended_staff' not in report


def test_loket_satu_layar_setelah_checkin(monkeypatch):
    from app.ui import menu_loket as ui
    from workspace_fakes import ACTIVE, UNATTENDED, View, dashboard_reads
    dashboard_reads(monkeypatch)
    duties=[UNATTENDED]; checked=[]
    monkeypatch.setattr(ui.loket,'list_duties',lambda *_:duties)
    def checkin(_s, ident):
        checked.append(ident); duties[:]=[ACTIVE]
    monkeypatch.setattr(ui.loket,'check_in',checkin)
    v=View(['checkin','logout']); v.run()
    assert checked==[4] and [p.title for p in v.pages]==['Konfirmasi Check-in','Dashboard Loket']


def test_poli_tidak_menawarkan_panggilan_tanpa_dokter_siap():
    from app.ui import menu_poli as ui
    overview = {'counts': {'MENUNGGU': 4}, 'current': [], 'ready_rooms': []}
    assert 'call' not in _values(ui._pilihan_menu(_poli(), overview))
    overview['ready_rooms'] = [{'room_name': 'Ruang A'}]
    assert 'call' in _values(ui._pilihan_menu(_poli(), overview))
