"""FOCUS-008: perlindungan pilihan dan kontrak monitoring read-only."""
from datetime import time, date
from contextlib import nullcontext
import pytest
from workspace_fakes import ACTIVE as DUTY, SESSION, info, current, choices, View, service as fake_service
from app.services import loket_service as service
from app.ui import menu_loket as ui
from app.ui.loket_workspace import MenuState
from app.repositories import loket_repo as repo


def test_menu_berubah_saat_tiket_masuk_dan_hilang():
    empty=ui.queue_page(info()); waiting=ui.queue_page(info(waiting_reguler=1,suspended=1))
    assert choices(empty)==['back'] and choices(waiting)==['next','reactivate','back']
    state=MenuState(empty); state.update(waiting)
    assert state.selection()[0]=='back'
    state.move(1); assert state.selection()[0]=='next'
    state.update(empty); assert state.selection() is None


def test_pasien_berbeda_membatalkan_highlight():
    state=MenuState(ui.queue_page(info(current=current(number=2))))
    state.update(ui.queue_page(info(current=current(number=3))))
    assert state.selection() is None


@pytest.mark.parametrize('attempt,expected',[(1,'recall'),(2,'recall'),(3,'miss')])
def test_tindak_lanjut_hanya_aksi_yang_sah(monkeypatch,attempt,expected):
    fake_service(monkeypatch,start=current(attempt=attempt))
    v=View(['absent','return','back']); v.run('calls',DUTY)
    assert choices(v.pages[1])[0]==expected
    assert ('miss' in choices(v.pages[1]))==(attempt==3)


def test_monitoring_tidak_mengunci_atau_menulis(monkeypatch):
    duty = dict(assignment_id=4, counter_id=2, counter_code='LK01', counter_name='Loket 1',
                shift_name='Pagi', start_time=time(8), end_time=time(12), in_shift=True,
                attendance_id=9, checked_out_at=None, availability='AKTIF',
                counter_active=True, shift_active=True, user_role='LOKET', user_active=True,work_date=date(2026,11,20))
    monkeypatch.setattr(service, 'load_settings', lambda: None)
    monkeypatch.setattr(service, 'open_connection', lambda _: nullcontext(object()))
    monkeypatch.setattr(repo, 'account_status', lambda *_: ('LOKET', True))
    monkeypatch.setattr(repo, 'read_duty', lambda *_: duty)
    monkeypatch.setattr(repo, 'lock_duty', lambda *_: pytest.fail('Monitoring tidak boleh lock duty'))
    monkeypatch.setattr(repo, 'log_action', lambda *_: pytest.fail('Monitoring tidak menulis audit'))
    monkeypatch.setattr(repo, 'queue_summary', lambda *_: {'REGULER': 2, 'PRIORITAS': 1})
    monkeypatch.setattr(repo, 'current_entry', lambda *_: {'queue_id': 1, 'status': 'DIPANGGIL', 'call_cycles': 2})
    monkeypatch.setattr(repo, 'last_attempt', lambda *_: 3)
    monkeypatch.setattr(service.voice.voice_config_repo,'available',lambda *_:False)
    monkeypatch.setattr(service.voice.tts_repo,'latest_call_voice',lambda *_:dict(call_id=1,tts_id=2,state='DIPUTAR'))
    monkeypatch.setattr(repo, 'monitoring_totals', lambda *_: {'total_issued': 8, 'last_number': 8, 'suspended': 1})
    result = service.queue_status(SESSION, 4)
    assert result['current']['attempt'] == 3
    assert result['total_issued'] == 8
    assert result['suspended'] == 1
    assert result['can_work']


def test_sql_monitoring_select_saja():
    from test_loket_repo import FakeConnection
    c = FakeConnection([(12, 13, 2)])
    assert repo.monitoring_totals(c,date(2026,11,20)) == {'total_issued': 12, 'last_number': 13, 'suspended': 2}
    sql = c.cur.queries[0][0]
    assert sql.lstrip().startswith('SELECT') and 'FOR UPDATE' not in sql
    assert 't.service_date=%s' in sql and 'DITANGGUHKAN' in sql
    c = FakeConnection([])
    repo.read_duty(c, 7, 4)
    sql, args = c.cur.queries[0]
    assert 'FOR UPDATE' not in sql and args == (7, 4)
