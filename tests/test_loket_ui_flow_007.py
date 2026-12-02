"""Kontrak FLOW-007 pada controller WORKSPACE-009, tanpa database."""
from dataclasses import replace
import pytest
from workspace_fakes import ACTIVE, UNATTENDED, View, service, current, info, choices
from app.ui import menu_loket as ui
from workspace_fakes import dashboard_reads


def test_checkin_sebelum_dashboard(monkeypatch):
    dashboard_reads(monkeypatch)
    duties = [UNATTENDED]
    checked = []
    monkeypatch.setattr(ui.loket, 'list_duties', lambda *_: duties)
    def checkin(_s, ident):
        checked.append(ident)
        duties[:] = [ACTIVE]
        return True
    monkeypatch.setattr(ui.loket, 'check_in', checkin)
    v = View(['checkin','logout']); v.run()
    assert checked == [4]
    assert [p.title for p in v.pages] == ['Konfirmasi Check-in','Dashboard Loket']


@pytest.mark.parametrize('action', ['logout', None])
def test_menolak_checkin(monkeypatch, action):
    dashboard_reads(monkeypatch)
    monkeypatch.setattr(ui.loket, 'list_duties', lambda *_: [UNATTENDED])
    monkeypatch.setattr(ui.loket, 'check_in', lambda *_: pytest.fail('Check-in tanpa persetujuan'))
    View([action]).run()


def test_login_ulang_tidak_checkin_ganda(monkeypatch):
    dashboard_reads(monkeypatch)
    monkeypatch.setattr(ui.loket, 'list_duties', lambda *_: [ACTIVE])
    monkeypatch.setattr(ui.loket, 'check_in', lambda *_: pytest.fail('Check-in ganda'))
    v = View(['logout']); v.run()
    assert v.pages[0].title == 'Dashboard Loket'


@pytest.mark.parametrize('duty',[replace(UNATTENDED,in_shift=False), replace(ACTIVE,checked_out=True),
                                 replace(ACTIVE,counter_active=False),replace(ACTIVE,availability='ISTIRAHAT')])
def test_penugasan_tidak_siap(monkeypatch,duty):
    dashboard_reads(monkeypatch)
    monkeypatch.setattr(ui.loket, 'list_duties', lambda *_: [duty])
    v=View(['logout']); v.run()
    assert 'checkin' not in choices(v.pages[0]) and v.pages[0].title != 'Dashboard Loket'


def test_ganti_penugasan_memerlukan_checkin(monkeypatch):
    dashboard_reads(monkeypatch)
    other=replace(UNATTENDED, assignment_id=8)
    duties=[ACTIVE,other]
    monkeypatch.setattr(ui.loket,'list_duties',lambda *_: duties)
    checked=[]
    def checkin(_s, ident):
        checked.append(ident); duties[1]=replace(ACTIVE,assignment_id=8)
    monkeypatch.setattr(ui.loket,'check_in',checkin)
    View([4,'shift','switch',8,'checkin','logout']).run()
    assert checked==[8]


@pytest.mark.parametrize('waiting,action,expected',[(2,'next',2),(1,'back',1)])
def test_lanjut_panggil_hanya_jika_tersedia(monkeypatch,waiting,action,expected):
    state=service(monkeypatch,waiting=waiting)
    v=View(['next','start','yes',action]+(['back'] if action=='next' else []), [(['990001','Adit'],3)])
    v.run('calls',ACTIVE)
    assert state['calls']==expected and state['begun']==state['completed']==1
    assert v.pages[3].title=='Pendaftaran Berhasil'
    if waiting==1: assert 'next' not in choices(v.pages[3])


def test_pendaftaran_gagal_draft_tetap(monkeypatch):
    state=service(monkeypatch, start=current('DILAYANI'))
    original=ui.loket.complete_registration
    attempts=[]
    def fail_once(*args):
        attempts.append(args)
        if len(attempts)==1: raise ui.loket.LoketValidationError('Kapasitas tidak cukup')
        return original(*args)
    monkeypatch.setattr(ui.loket,'complete_registration',fail_once)
    v=View(['register','yes','yes','back'], [(['990001','Adit'],3),(['990001','Adit'],4)])
    v.run('calls',ACTIVE)
    assert v.form_pages[1][2]==[('ID pasien (6 digit)','990001'),('Nama lengkap pasien','Adit')]
    assert 'Poli Umum (terkunci)' in ' '.join(t for _,t in v.form_pages[1][1])
    assert [a[-1] for a in attempts]==[3,3]
    assert 'Kapasitas' in v.form_pages[1][3]['notice']
    assert state['completed']==1 and state['begun']==0


def test_pendaftaran_batal_tetap_aktif(monkeypatch):
    state=service(monkeypatch)
    View(['next','start','back'],[None]).run('calls',ACTIVE)
    assert state['current']['status']=='DILAYANI' and state['completed']==0


def test_tiket_tidak_otomatis_panggil(monkeypatch):
    state=service(monkeypatch)
    v=View(['REGULER',3,'yes','PRIORITAS',3,'yes','back']); v.run('tickets',ACTIVE)
    assert state['issued']==2 and state['calls']==0
    assert '001' in ' '.join(t for _,t in v.pages[3].lines)
    assert '002' in ' '.join(t for _,t in v.pages[6].lines)


def test_error_panggilan_tidak_retry_otomatis(monkeypatch):
    state=service(monkeypatch); attempts=[]
    def fail(*_):
        attempts.append(1); raise ui.loket.LoketValidationError('Antrean berubah')
    monkeypatch.setattr(ui.loket,'call_next',fail)
    v=View(['next','back']); v.run('calls',ACTIVE)
    assert attempts==[1] and state['calls']==0
    assert v.pages[-1].notice=='Antrean berubah' and v.pages[-1].failed


def test_old_shift_reminder_only_for_eligible_checkout(monkeypatch):
    from datetime import date
    import asyncio
    rows=[dict(assignment_id=8,work_date=date(2026,11,19),location='Loket 1',shift_name='Pagi',old_pending=True,checkout_ended=True,checkout_pending=0),
          dict(assignment_id=9,work_date=date(2026,11,19),location='Loket 2',shift_name='Pagi',old_pending=True,checkout_ended=False,checkout_pending=0),
          dict(assignment_id=10,work_date=date(2026,11,19),location='Loket 3',shift_name='Pagi',old_pending=True,checkout_ended=True,checkout_pending=1)]
    monkeypatch.setattr(ui.checkout,'pending',lambda *_:rows)
    v=View(['back']); c=v.controller()
    async def forbidden(*a):pytest.fail('Back must not check out')
    monkeypatch.setattr(c,'check_out_selected',forbidden)
    asyncio.run(c.remind_old_open())
    assert choices(v.pages[0])==[8,'back']
