"""Kontrak submenu FOCUS-008 pada renderer baru."""
from workspace_fakes import ACTIVE, UNATTENDED, View, info, current, choices, service
from app.ui import menu_loket as ui
from workspace_fakes import dashboard_reads


def test_dashboard_tiga_bagian(monkeypatch):
    dashboard_reads(monkeypatch)
    monkeypatch.setattr(ui.loket,'list_duties',lambda *_:[ACTIVE])
    v=View(['logout']); v.run()
    assert choices(v.pages[0])==['calls','tickets','shift','logout']


def test_panggilan_sesuai_status():
    assert choices(ui.queue_page(info(waiting_reguler=1)))==['next','back']
    assert choices(ui.queue_page(info()))==['back']
    assert choices(ui.queue_page(info(current=current(), waiting_reguler=1)))==['start','absent','back']
    assert choices(ui.queue_page(info(current=current('DILAYANI'))))==['register','cancel','back']


def test_monitor_tiket_dan_panggilan_terpisah():
    data=info(waiting_reguler=12, waiting_prioritas=3,total_issued=20,last_number=25,suspended=2)
    tickets=ui.ticket_page(data); calls=ui.queue_page(data)
    assert 'Nomor terakhir: 025' in ' '.join(t for _,t in tickets.lines)
    assert 'Ditangguhkan: 2' in ' '.join(t for _,t in calls.lines)
    assert choices(tickets)==['REGULER','PRIORITAS','back']
    assert 'REGULER' not in choices(calls)


def test_nonaktif_tidak_menawarkan_mutasi():
    data=info(waiting_reguler=5,can_work=False)
    assert choices(ui.queue_page(data))==choices(ui.ticket_page(data))==['back']


def test_shift_dan_tetap_lokasi(monkeypatch):
    dashboard_reads(monkeypatch)
    monkeypatch.setattr(ui.loket,'list_duties',lambda *_:[ACTIVE])
    v=View(['shift','back','logout']); v.run()
    assert [p.title for p in v.pages]==['Dashboard Loket','03 / Shift & Penugasan','Dashboard Loket']
    assert 'Loket 1' in ' '.join(t for _,t in v.pages[1].lines)


def test_monitor_read_only(monkeypatch):
    state=service(monkeypatch)
    View(['back']).run('tickets',ACTIVE)
    assert state['issued']==state['calls']==state['completed']==0
