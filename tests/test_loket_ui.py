"""Nama lokasi, status manusiawi, dan router Loket tetap kompatibel."""
from workspace_fakes import ACTIVE, UNATTENDED, SESSION, View, dashboard_reads
from app.ui import loket as ui, dashboard


def test_duty_jelas():
    text=' '.join(t for _,t in ui.duty_lines(ACTIVE))
    assert 'Loket 1' in text and '08:00–12:00 WIB' in text and 'Siap melayani' in text
    assert 'counter_id' not in text


def test_belum_checkin():
    assert ui.duty_status(UNATTENDED)=='Belum check-in'


def test_tanpa_penugasan_bisa_logout(monkeypatch):
    dashboard_reads(monkeypatch)
    monkeypatch.setattr(ui.loket,'list_duties',lambda *_:[])
    v=View(['logout']); v.run()
    assert 'Belum ada penugasan' in ' '.join(t for _,t in v.pages[0].lines)


def test_dashboard_role_loket_memanggil_ui_loket(monkeypatch):
    called=[]; monkeypatch.setattr(ui,'run_loket_dashboard',lambda s:called.append(s))
    dashboard.run_dashboard(SESSION); assert called==[SESSION]
