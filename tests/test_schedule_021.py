from datetime import date, time, timedelta
from contextlib import contextmanager
import asyncio
import pytest
from app.services import schedule_service as svc
from app.services.admin_service import AdminValidationError
from app.session import UserSession
from app.utils.permissions import AccessDenied
from app.ui.admin_preview import PreviewService
from app.ui.admin_controller import AdminController
from app.ui.admin_schedule import ScheduleController,today_wib
from test_admin_workspace_019 import View

DAY=date(2026,11,23)
ADMIN=UserSession(1,'admin','Admin','ADMIN')


def weekly(id=1,role='LOKET',user=2,shift=1,loc=1,**kwargs):
    r=dict(id=id,user_id=user,shift_id=shift,duty_type=role,role=role,staff='Petugas '+str(user),shift='Pagi',location='Lokasi '+str(loc),counter_id=loc if role=='LOKET' else None,clinic_id=loc if role=='POLI' else None,room_id=loc if role=='DOKTER' else None,station_id=None,account_active=True,shift_active=True,location_active=True,start_time=time(7),end_time=time(12),target_clinic=1 if role=='DOKTER' else None,clinic_name='Poli Umum',weekday=DAY.isoweekday(),valid_from=DAY,valid_until=None)
    return dict(r,**kwargs)


def daily(w,**kwargs):
    return dict(dict(w,work_date=DAY,status='TERJADWAL',weekly_schedule_id=None),**kwargs)


def plan(w,d=(),s=(),end=DAY):return svc.make_plan(DAY,end,w,d,s)


def test_rolling_window_and_boundary():
    assert svc.bounds(DAY)==(DAY,DAY+timedelta(days=6))
    assert svc.bounds(DAY,str(DAY))==(DAY,DAY)
    assert svc.bounds(DAY,DAY,DAY+timedelta(days=30))[1]==DAY+timedelta(days=30)
    for a,b in [(DAY-timedelta(days=1),DAY),(DAY,DAY-timedelta(days=1)),(DAY,DAY+timedelta(days=31))]:
        with pytest.raises(AdminValidationError):svc.bounds(DAY,a,b)


def test_validity_dates_and_iso_weekday():
    w=[weekly(valid_until=DAY),weekly(2,user=3,loc=2,valid_from=DAY+timedelta(days=1)),weekly(3,user=4,loc=3,weekday=2)]
    p=plan(w,end=DAY+timedelta(days=6))
    assert [(e.row['id'],e.row['work_date']) for e in p.entries]==[(1,DAY),(3,DAY+timedelta(days=1))]


@pytest.mark.parametrize('status,expect',[('TERJADWAL','SUDAH ADA'),('DIBATALKAN','DILEWATI'),('DIGANTIKAN','DILEWATI')])
@pytest.mark.parametrize('linked',[True,False])
def test_existing_and_history_preserved(status,expect,linked):
    w=weekly(); d=daily(w,status=status,weekly_schedule_id=1 if linked else None)
    p=plan([w],[d]);assert p.entries[0].status==expect and p.new==0


@pytest.mark.parametrize('field,value',[('role','POLI'),('account_active',False),('shift_active',False),('location_active',False)])
def test_invalid_master_conflict(field,value):
    assert plan([dict(weekly(), **{field:value})]).conflicts==1


def test_legacy_not_generated():
    assert plan([weekly(role='PENERBIT_TIKET')]).skipped==1


@pytest.mark.parametrize('other',[weekly(2,user=2,shift=2,loc=2),weekly(2,user=3,shift=2,loc=1)])
def test_conflict_different_shift_ids(other):
    p=plan([weekly(),other]);assert p.conflicts==2 and p.new==0
    p=plan([weekly()],[daily(other)]);assert p.conflicts==1


def test_adjacent_shifts_allowed_and_poli_shared():
    assert plan([weekly(),weekly(2,shift=2,start_time=time(12),end_time=time(17))]).new==2
    assert plan([weekly(role='POLI'),weekly(2,role='POLI',user=3)]).new==2


def test_clinic_session_dedupe_and_existing_manual():
    w=[weekly(role='DOKTER'),weekly(2,role='DOKTER',user=3,loc=2)]
    p=plan(w);assert p.new==2 and p.sessions==((DAY,1,1),) and p.session_labels==(('Poli Umum','Pagi'),)
    assert not plan(w,s=[dict(service_date=DAY,clinic_id=1,shift_id=1)]).sessions
    assert plan([],d=[daily(w[0])]).sessions==((DAY,1,1),)
    assert not plan([],d=[daily(w[0],status='DIBATALKAN')]).sessions


def test_wrong_role_rejected_before_connection(monkeypatch):
    monkeypatch.setattr(svc,'open_connection',lambda _:pytest.fail('Must not connect'))
    for f in (svc.generate,svc.preview):
        with pytest.raises(AccessDenied):f(UserSession(2,'x','X','LOKET'))


class DB:
    def __init__(self,weekly_rows):self.weekly=weekly_rows;self.daily=[];self.sessions=[];self.audit=[];self.locked=False;self.fail_session=False
    @contextmanager
    def connection(self,_):
        snapshot=(self.daily[:],self.sessions[:],self.audit[:])
        try:yield self
        except BaseException:
            self.daily,self.sessions,self.audit=snapshot;raise
        finally:self.locked=False
    @contextmanager
    def cursor(self):yield self
    def execute(self,*args):pass


def fake_db(monkeypatch,rows):
    db=DB(rows);repo=svc.repo
    monkeypatch.setattr(svc,'open_connection',db.connection)
    monkeypatch.setattr(svc,'_authorize',lambda *_:None)
    monkeypatch.setattr(repo,'today',lambda _:DAY)
    monkeypatch.setattr(repo,'weekly',lambda *args:db.weekly)
    monkeypatch.setattr(repo,'daily',lambda *args:db.daily)
    monkeypatch.setattr(repo,'sessions',lambda *args:db.sessions)
    monkeypatch.setattr(repo,'lock_generation',lambda _:setattr(db,'locked',True))
    def insert(_,r,actor):
        assert db.locked and actor==1
        db.daily.append(daily(r,weekly_schedule_id=r['id']));db.audit.append('assignment')
    def session(_,key,actor):
        assert db.locked
        if db.fail_session:raise RuntimeError('fake DB failure')
        d,c,s=key;db.sessions.append(dict(service_date=d,clinic_id=c,shift_id=s));db.audit.append('session');return True
    monkeypatch.setattr(repo,'insert_assignment',insert);monkeypatch.setattr(repo,'insert_session',session)
    return db


def test_preview_then_atomic_generate_and_repeat(monkeypatch):
    db=fake_db(monkeypatch,[weekly(role='DOKTER')]);p=svc.preview(ADMIN)
    assert not db.daily and not db.audit
    r=svc.generate(ADMIN,expected=p);assert (r.assignments,r.sessions)==(1,1)
    assert svc.generate(ADMIN).assignments==0 and len(db.audit)==2


def test_stale_preview_and_rollback(monkeypatch):
    db=fake_db(monkeypatch,[weekly(role='DOKTER')]);p=svc.preview(ADMIN)
    db.weekly.append(weekly(2,user=4,loc=4))
    with pytest.raises(AdminValidationError):svc.generate(ADMIN,expected=p)
    db.fail_session=True
    with pytest.raises(RuntimeError):svc.generate(ADMIN)
    assert not db.daily and not db.sessions and not db.audit


def test_conflict_no_partial_write(monkeypatch):
    db=fake_db(monkeypatch,[weekly(),weekly(2,user=3),weekly(3,user=4,loc=4)])
    r=svc.generate(ADMIN);assert r.plan.conflicts==2 and r.plan.new==1 and not db.daily


def test_ui_preview_confirm_and_repeat():
    s=PreviewService();day=today_wib();s.create_weekly_schedule(ADMIN,4,day.isoweekday(),1,'DOKTER',1,str(day),None)
    values=dict(begin=str(day),end=str(day))
    v=View(['details',0,'back','back','sessions','back','confirm','yes','back'],[values])
    asyncio.run(ScheduleController(AdminController(ADMIN,v,s)).generate())
    assert len(s.rows['daily'])==len(s.rows['sessions'])==1 and v.pages[-1].success
    assert s.schedule_generate(ADMIN).assignments==0


def test_ui_cancel_never_writes():
    s=PreviewService();day=today_wib();s.create_weekly_schedule(ADMIN,2,day.isoweekday(),1,'LOKET',1,str(day),None)
    v=View(['confirm','back','back'],[dict(begin=str(day),end=str(day))])
    asyncio.run(ScheduleController(AdminController(ADMIN,v,s)).generate())
    assert not s.rows['daily']


def test_auto_login_runs_once_not_polling():
    s=PreviewService();day=today_wib();s.create_weekly_schedule(ADMIN,2,day.isoweekday(),1,'LOKET',1,str(day),None)
    v=View(['back','logout']);asyncio.run(AdminController(ADMIN,v,s).run())
    assert len(s.rows['daily'])==1 and v.pages[0].success


def test_repository_parameters_and_audit(monkeypatch):
    from app.repositories import schedule_repo as repo
    class Conn:
        calls=[]
        @contextmanager
        def cursor(self):yield self
        def execute(self,sql,params=()):self.calls.append((sql,params))
        def fetchone(self):return (42,)
    conn=Conn();logs=[]
    monkeypatch.setattr(repo,'log_action',lambda *a:logs.append(a[1:]))
    repo.lock_generation(conn)
    assert 'SHARE ROW EXCLUSIVE MODE' in conn.calls[-1][0]
    r=dict(weekly(role='DOKTER'),work_date=DAY)
    assert repo.insert_assignment(conn,r,1)==42
    assert conn.calls[-1][1]==(2,DAY,1,'DOKTER',None,None,1,None,1,1)
    assert repo.insert_session(conn,(DAY,1,1),1)
    sql,params=conn.calls[-1]
    assert 'ON CONFLICT (clinic_id,service_date,shift_id) DO NOTHING' in sql and params==(DAY,1,1)
    assert [x[2] for x in logs]==['duty_assignments','clinic_sessions']


def test_ui_conflict_preview_no_confirmation():
    from app.ui.admin_schedule import plan_page
    p=plan([weekly(),weekly(2,user=3)])
    page=plan_page(p)
    assert page.error and 'confirm' not in dict(page.choices)
