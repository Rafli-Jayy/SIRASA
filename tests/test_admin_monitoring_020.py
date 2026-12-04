"""Uji monitoring: snapshot read-only, klasifikasi, navigasi, animasi renderer."""
import asyncio
import os
import time as wall
from datetime import datetime, date, time, timedelta
from contextlib import contextmanager
from threading import Thread,Event
from types import SimpleNamespace
import pytest
from prompt_toolkit.input import create_pipe_input
from app.session import UserSession
from app.utils.permissions import AccessDenied
from app.services import admin_monitor_service as service
from app.repositories import admin_monitor_repo as repo
from app.ui import admin_monitor as ui
from app.ui.admin_controller import AdminController
from app.ui.admin_preview import PreviewService
from app.ui.admin_workspace import AdminWorkspace,Page
from test_loket_workspace_009 import ScreenOutput,snapshot

SESSION=UserSession(1,'test','Admin Fiktif','ADMIN')
NOW=datetime(2026,11,20,9,30)

def row(**kw):
    data=dict(id=1,role='LOKET',staff='Petugas Fiktif',location='Loket 1',counter_id=1,clinic_id=None,room_id=None,
        shift='Pagi',shift_id=1,start_time=time(7),end_time=time(12),assignment_status='TERJADWAL',account_active=True,
        shift_active=True,location_active=True,check_in=NOW-timedelta(minutes=10),check_out=None,availability='AKTIF')
    data.update(kw);return data

@pytest.mark.parametrize('changes,state,active',[({},'AKTIF',True),({'check_in':None,'availability':None},'BELUM CHECK-IN',False),
    ({'assignment_status':'DIBATALKAN'},'DIBATALKAN',False),({'assignment_status':'DIGANTIKAN'},'DIGANTIKAN',False),
    ({'check_out':NOW},'CHECK-OUT',False),({'start_time':time(10)},'BELUM MULAI SHIFT',False),
    ({'end_time':time(9)},'SHIFT BERAKHIR',False),({'account_active':False},'NONAKTIF',False),
    ({'location_active':False},'NONAKTIF',False),({'shift_active':False},'NONAKTIF',False),
    ({'availability':'BELUM_SIAP'},'BELUM_SIAP',True),({'availability':'ISTIRAHAT'},'ISTIRAHAT',True)])
def test_attendance_state(changes,state,active):
    result=service.summarize_attendance([row(**changes)],NOW)[0]
    assert (result['state'],result['on_duty'])==(state,active)


def test_dashboard_counts_assignment_not_unfiltered():
    d=PreviewService().monitoring_snapshot(SESSION,'dashboard')
    d['attendance']=service.summarize_attendance([row(),row(id=2,assignment_status='DIGANTIKAN'),row(id=3,start_time=time(10)),row(id=4,check_in=None)],NOW)
    assert ui.assignment_counts(d)['LOKET']==(1,2,3)
    p=ui.dashboard_page(d)
    assert 'LOKET 1/2' in str(p.cards) and 'bukan jumlah dokter siap' in str(p.cards)
    assert [k for k,_ in p.choices]==['monitor','users','facilities','schedules','attendance','history','voice','rollover','hsc','logout']


def test_monitor_loket_order_and_stale_claim():
    d=PreviewService().monitoring_snapshot(SESSION,'loket')
    d['counters'][0]['service_date']=d['day']-timedelta(days=1)
    p=ui.loket_page(d,0)
    assert [s.rstrip() for s in p.cards[1][1][:3]]==['1. 007 · PRIORITAS','2. 008 · PRIORITAS','3. 006 · REGULER']
    assert 'KLAIM TANGGAL LAMA' in str(p.cards)
    assert p.metrics=={'REGULER':1,'PRIORITAS':2,'Ditangguhkan':0}


def test_poli_capacity_no_assumed_future_slots_and_room_occupied():
    d=PreviewService().monitoring_snapshot(SESSION,'poli')
    d['sessions'].append(dict(d['sessions'][0],id=2,shift='Siang',slots=None))
    d['rooms'][0].update(exam_active=True,exam_number=4,exam_date=d['day'])
    p=ui.poli_page(d,0)
    assert 'estimasi 5 slot' in str(p.cards) and 'tidak dihitung' in str(p.cards)
    assert 'Siap & ruang tanpa klaim/pemeriksaan: 0' in str(p.cards)
    assert (('rooms',1),'Rincian ruang dan petugas Poli') in p.choices
    assert '004' in str(ui.room_page(d,1,0).cards)


def test_pagination_shrink_and_filter():
    d=PreviewService().monitoring_snapshot(SESSION,'attendance')
    p=ui.attendance_page(d,999,'DOKTER')
    assert 'Halaman 1/1' in p.pagination and 'Bima Saputra' in str(p.cards)
    assert 'Nadya' not in str(p.cards)

@pytest.mark.parametrize('kind',list(ui.HISTORY_LABELS))
def test_history_render(kind):
    s=PreviewService();d=s.monitoring_history(SESSION,kind)
    r=d['rows'][0]
    assert ui.history_line(kind,r)
    details=ui.history_details(kind,r)
    assert all(not x.startswith('id:') for x in details)
    if kind=='tts':assert any('tidak membedakan' in x for x in details)
    if kind=='attendance':assert any('Check-out' in x for x in details)


class Connection:
    def __init__(self):self.log=[]
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def cursor(self):return self
    def execute(self,sql,params=()):self.log.append((sql,params))


def test_service_readonly_first_and_reuses_queue_rule(monkeypatch):
    c=Connection();monkeypatch.setattr(service,'open_connection',lambda _:c);monkeypatch.setattr(service,'load_settings',lambda:None)
    def authorize(conn,session):
        assert conn.log[0][0].startswith('SET TRANSACTION') and 'READ ONLY' in conn.log[0][0]
        assert session==SESSION
    monkeypatch.setattr(service.admin,'_authorize',authorize)
    monkeypatch.setattr(repo,'clock',lambda _:NOW)
    monkeypatch.setattr(repo,'active_service_dates',lambda _,day:[])
    monkeypatch.setattr(repo,'attendance',lambda _,day: [row()] if day==NOW.date() else [])
    monkeypatch.setattr(repo,'loket',lambda _,day:dict(counters=[],streak=2,waiting=[dict(daily_number=9,category='REGULER',call_cycles=0),dict(daily_number=5,category='PRIORITAS',call_cycles=0)]))
    monkeypatch.setattr(repo,'recent_loket_results',lambda *_:[])
    monkeypatch.setattr(service,'speaker_snapshot',lambda *_:{'fresh':False})
    d=service.snapshot(SESSION,'loket')
    assert [r['daily_number'] for r in d['upcoming']]==[9,5]
    assert d['attendance'][0]['on_duty']


def test_invalid_role_and_kind_before_db(monkeypatch):
    def no(*args):pytest.fail('cannot open DB')
    monkeypatch.setattr(service,'open_connection',no);monkeypatch.setattr(service,'load_settings',no)
    with pytest.raises(AccessDenied):service.snapshot(UserSession(2,'x','X','LOKET'),'loket')
    with pytest.raises(AccessDenied):service.history(UserSession(2,'x','X','LOKET'),'tts')
    with pytest.raises(service.admin.AdminValidationError):service.snapshot(SESSION,'not-valid')
    with pytest.raises(service.admin.AdminValidationError):service.history(SESSION,'not-valid')


def test_history_parameterized_and_cap(monkeypatch):
    c=Connection();monkeypatch.setattr(service,'open_connection',lambda _:c);monkeypatch.setattr(service,'load_settings',lambda:None)
    monkeypatch.setattr(service.admin,'_authorize',lambda *_:None)
    def capture(conn,sql,params):
        assert conn is c and sql==repo.HISTORY['tts'] and params==(NOW.date(),NOW.date())
        return list(range(101))
    monkeypatch.setattr(repo,'fetch',capture)
    d=service.history(SESSION,'tts',str(NOW.date()))
    assert d['truncated'] and len(d['rows'])==100
    with pytest.raises(service.admin.AdminValidationError):service.history(SESSION,'tts',"2026-11-20'; DROP TABLE x")


def test_all_queries_parameterized_and_read_only(monkeypatch):
    calls=[]
    def fetch(conn,sql,params=()):
        assert sql.lstrip().upper().startswith('SELECT')
        assert sql.count('%s')==len(params)
        assert 'FOR UPDATE' not in sql.upper()
        calls.append(sql)
        if 'AS wib' in sql:return [{'wib':NOW}]
        if 'AS issued' in sql:return [{}]
        if 'AS priority_streak' in sql:return [dict(id=1,priority_streak=0)]
        return []
    monkeypatch.setattr(repo,'fetch',fetch)
    repo.clock(None);repo.attendance(None,NOW.date());repo.totals(None,NOW.date());repo.loket(None,NOW.date());repo.poli(None,NOW.date(),NOW)
    for k in repo.HISTORY:repo.history(None,k,NOW.date())
    assert len(calls)>=15 and any('sirasa.available_clinic_slots' in s for s in calls)
    assert all('password_hash' not in s and 'simulated_nik' not in s for s in calls)


def test_preview_navigation_including_history_and_attendance():
    from test_admin_workspace_019 import View
    v=View(['monitor','loket','back','poli',('rooms',1),'back','back','back','attendance','filter','back','history','tts',0,'back','back','back','logout'],[{'role':'DOKTER'}])
    asyncio.run(AdminController(SESSION,v,PreviewService()).run())
    titles=[p.title for p in v.pages]
    assert 'MONITORING SELURUH LOKET' in titles and 'RUANG & PETUGAS POLI' in titles and 'RINCIAN RIWAYAT' in titles
    assert 'KEHADIRAN & KESIAPAN PETUGAS' in titles


def test_live_card_accent_and_pageup_real_renderer():
    out=ScreenOutput(24,80);shown=Event();top=Event();changed=Event();res=[];errs=[]
    with create_pipe_input() as pipe:
        v=AdminWorkspace('Admin',input=pipe,output=out,interval=.35)
        def make(n):return Page('Monitor',cards=[('AWAL CARD',['Nomor '+str(n)])]+[(f'Card {k}',['data']*3) for k in range(4)],choices=[('back','Kembali')],metrics={'Jumlah':n})
        def render(_):
            f=snapshot(v,out.size)
            if 'Kembali' in f:shown.set()
            if 'AWAL CARD' in f:top.set()
            if v.changed_cards and any(style=='class:number' for lines in v._rows()[0] for style,text in lines if '┌' in text):changed.set()
        v.app.after_render+=render
        async def run():res.append(await v.menu(make(1),load=lambda:make(2)))
        def send():
            try:
                assert shown.wait(2)
                pipe.send_text('\x1b[5~')
                assert top.wait(2)
                assert changed.wait(2)
                pipe.send_text('\r');wall.sleep(.15);pipe.send_text('\r')
            except AssertionError:errs.append('timeout')
            finally:
                wall.sleep(.3)
                if v.app.is_running:v.app.loop.call_soon_threadsafe(v.app.exit)
        t=Thread(target=send,daemon=True);t.start();v.run(run);t.join(3)
    assert not errs and res==['back']


@pytest.mark.integration
def test_optional_real_postgresql_monitoring():
    if os.getenv('SIRASA_RUN_PG_TESTS')!='1':pytest.skip('PostgreSQL integration not enabled')
    from app.config import load_settings
    from app.db import open_connection
    with open_connection(load_settings()) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id,username,full_name,role FROM sirasa.users WHERE role='ADMIN' AND is_active ORDER BY id LIMIT 1")
            r=cur.fetchone()
    assert r, 'Memerlukan akun Admin aktif yang sudah ada; tidak membuat data.'
    s=UserSession(*r)
    for kind in service.KINDS:assert 'day' in service.snapshot(s,kind)
    for kind in repo.HISTORY:assert 'rows' in service.history(s,kind)
