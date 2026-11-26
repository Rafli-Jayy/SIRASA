from copy import deepcopy
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from dataclasses import replace
from types import SimpleNamespace
import pytest
from app.services import staff_replacement_service as s
from app.services.scheduling_inputs_service import DemandSlot, WeekInputs
from app.services.scheduling_rules import ShiftWindow, WIB, SchedulingRuleError
from app.utils.permissions import AccessDenied

ADMIN=SimpleNamespace(user_id=1,role='ADMIN')
DAY=date(2026,12,7)
START=datetime.combine(DAY,time(7)); END=datetime.combine(DAY,time(12))
NOW=datetime(2026,11,25,19,tzinfo=WIB)
WINDOW=ShiftWindow(DAY,time(7),time(12))

@pytest.fixture
def db(monkeypatch):
    old=dict(id=68,user_id=10,work_date=DAY,shift_id=1,duty_type='DOKTER',counter_id=None,clinic_id=None,room_id=3,station_id=None,status='TERJADWAL',start_time=time(7),end_time=time(12),has_attendance=False,has_session=False,shift_active=True,daily_status='TERBUKA')
    slot=DemandSlot(DAY,'DOKTER',1,3,1,'MINGGUAN',2,'Pagi','Ruang Gigi',WINDOW,(),(10,11,12))
    d=dict(old=old,slot=slot,others=[],qualified={3:{10,11,12}},open=set(),affected=[68],overlap=[],now=NOW,staff=[dict(id=i,full_name=f'Dokter {i}',role='DOKTER',is_active=True) for i in (10,11,12)],writes=[],status=('ADMIN',True))
    @contextmanager
    def connect():
        before=deepcopy(d)
        try:yield object()
        except Exception:d.clear();d.update(before);raise
    monkeypatch.setattr(s.leave,'_connect',connect)
    monkeypatch.setattr(s.inputs,'begin_read_only',lambda c:None)
    monkeypatch.setattr(s.inputs,'account_status',lambda c,u:d['status'])
    monkeypatch.setattr(s.gen,'database_now',lambda c:d['now'])
    monkeypatch.setattr(s.availability_repo,'staff',lambda c:deepcopy(d['staff']))
    monkeypatch.setattr(s.availability_repo,'affected',lambda *a:[{'id':i} for i in d['affected']])
    monkeypatch.setattr(s.availability_repo,'overlaps',lambda *a:[{'id':i} for i in d['overlap']])
    monkeypatch.setattr(s.repo,'duty',lambda c,i:deepcopy(d['old']))
    monkeypatch.setattr(s.repo,'open_attendance_staff',lambda c:d['open'])
    # Independent stored snapshot, not reconstructed from the current master or duty.
    d['stored']=[dict(work_date=DAY,shift_id=1,start_time=time(7),end_time=time(12))]
    monkeypatch.setattr(s.gen,'stored_windows',lambda c,b,e:deepcopy([r for r in d['stored'] if b<=r['work_date']<=e]))
    def load_week(conn,session,day,*,window_overrides):
        assert day==DAY
        assert window_overrides=={(DAY,1):WINDOW}
        return WeekInputs(DAY,DAY+timedelta(days=6),(d['slot'],),1,0,0)
    monkeypatch.setattr(s,'_load_week_snapshot',load_week)
    monkeypatch.setattr(s.gen,'existing_assignments',lambda *a:deepcopy([d['old']]+d['others']))
    monkeypatch.setattr(s.gen,'doctor_room_eligibility',lambda c:d['qualified'])
    monkeypatch.setattr(s.repo,'lock_changes',lambda c:None)
    monkeypatch.setattr(s.repo,'retire',lambda c,i,status,reason:(d['old'].update(status=status),d['writes'].append(('retire',i,status))))
    def insert(c,old,uid,actor,reason):d['writes'].append(('replacement',old['id'],uid));return 75
    def close(c,slot,old,actor,reason):d['writes'].append(('override',slot.source_id));return 6
    def period(c,uid,start,end,actor):d['writes'].append(('leave',uid));return 3
    monkeypatch.setattr(s.repo,'insert_replacement',insert)
    monkeypatch.setattr(s.repo,'close_slot',close)
    monkeypatch.setattr(s.availability_repo,'insert_period',period)
    monkeypatch.setattr(s.repo,'audit',lambda c,*a:d['writes'].append(('audit',a)))
    monkeypatch.setattr(s.availability_repo,'audit',lambda c,*a:d['writes'].append(('audit_leave',a)))
    monkeypatch.setattr(s.pub,'notify_admin',lambda c:d['writes'].append(('notify',)))
    return d

def preview():return s.preview(ADMIN,10,START,END)
def apply(plan=None,**kwargs):
    return s.apply(ADMIN,plan or preview(),'Uji izin normal',**kwargs)

def test_preview(db):
    p=preview(); assert [c.user_id for c in p.candidates]==[11,12]; assert not db['writes']

def test_qualification(db):
    db['qualified']={3:{10,12}};assert [c.user_id for c in preview().candidates]==[12]

def test_leave_filter(db):
    db['slot']=replace(db['slot'],role_available_ids=(10,12));assert [c.user_id for c in preview().candidates]==[12]

def test_existing_day(db):
    db['others']=[dict(db['old'],id=70,user_id=11,room_id=4)];assert [c.user_id for c in preview().candidates]==[12]

def test_workload(db):
    db['others']=[dict(db['old'],id=70,user_id=11,work_date=DAY+timedelta(days=1),room_id=4)];assert [c.user_id for c in preview().candidates]==[12,11]

def test_open_attendance(db):
    db['open']={11};assert [c.user_id for c in preview().candidates]==[12]

@pytest.mark.parametrize('field',['has_session','has_attendance'])
def test_active_service_blocked(db,field):
    db['old'][field]=True
    with pytest.raises(s.leave.AvailabilityError,match='check-in'):preview()

@pytest.mark.parametrize('ids',[[],[68,69]])
def test_one_assignment_only(db,ids):
    db['affected']=ids
    with pytest.raises(s.leave.AvailabilityError,match='tepat satu'):preview()

def test_overlap(db):
    db['overlap']=[1]
    with pytest.raises(s.leave.AvailabilityError,match='bertumpang'):preview()

def test_previous_evening_allowed(db):
    db['now']=datetime(2026,12,6,23,1,tzinfo=WIB)
    assert preview().candidates

def test_h1(db):
    db['now']=START.replace(tzinfo=WIB)
    with pytest.raises(SchedulingRuleError,match='satu hari'):preview()

def test_gap(db):
    db['others']=[dict(db['old'],id=70,user_id=11,shift_id=2,start_time=time(12),end_time=time(17),room_id=4)]
    with pytest.raises(SchedulingRuleError,match='30 menit'):preview()

def test_commit_replace(db):
    r=apply(replacement_id=12,confirmed=True)
    assert (r.period_id,r.replacement_id,r.override_id)==(3,75,None)
    assert db['old']['status']=='DIGANTIKAN' and ('replacement',68,12) in db['writes']
    assert db['writes'][-1]==('notify',)

def test_commit_close(db):
    db['qualified']={3:{10}};p=preview();assert p.can_close and not p.candidates
    r=apply(p,close=True,confirmed=True)
    assert (r.period_id,r.replacement_id,r.override_id)==(3,None,6)
    assert db['old']['status']=='DIBATALKAN'

def test_no_close_if_candidate(db):
    with pytest.raises(s.leave.AvailabilityError,match='Penutupan'):apply(close=True,confirmed=True)
    assert not db['writes']

def test_multi_poli_no_close(db):
    db['old'].update(duty_type='POLI',room_id=None,clinic_id=1)
    db['others']=[dict(db['old'],id=70,user_id=11)]
    db['slot']=replace(db['slot'],duty_type='POLI',location_id=1,needed=2,role_available_ids=(10,11))
    p=preview();assert p.blockers and not p.can_close
    with pytest.raises(s.leave.AvailabilityError):apply(p,close=True,confirmed=True)

def test_bad_choice(db):
    with pytest.raises(s.leave.AvailabilityError,match='Pengganti'):apply(replacement_id=99,confirmed=True)
    assert not db['writes']

def test_confirmation(db):
    with pytest.raises(s.leave.AvailabilityError,match='konfirmasi'):apply(replacement_id=11)

def test_stale_preview(db):
    p=preview();db['qualified']={3:{10,12}}
    with pytest.raises(s.leave.AvailabilityError,match='Data berubah'):apply(p,replacement_id=11,confirmed=True)
    assert not db['writes']

def test_access(db):
    with pytest.raises(AccessDenied):s.preview(SimpleNamespace(role='POLI',user_id=1),10,START,END)

def test_inactive_admin(db):
    p=preview();db['status']=('ADMIN',False)
    with pytest.raises(AccessDenied):apply(p,replacement_id=11,confirmed=True)

def test_rollback(db,monkeypatch):
    def fail(*a):raise RuntimeError('audit failure')
    monkeypatch.setattr(s.availability_repo,'audit',fail)
    with pytest.raises(RuntimeError):apply(replacement_id=11,confirmed=True)
    assert db['writes']==[] and db['old']['status']=='TERJADWAL'


def test_stale_override_note(db,monkeypatch):
    db['slot']=replace(db['slot'],source='OVERRIDE')
    db['qualified']={3:{10}}
    note={'id':2,'needed':1,'change_note':'Awal'}
    monkeypatch.setattr(s.repo,'override_detail',lambda *a:dict(note))
    p=preview();note['change_note']='Berubah'
    with pytest.raises(s.leave.AvailabilityError,match='Data berubah'):apply(p,close=True,confirmed=True)
    assert not db['writes']


def test_stale_old_reason(db):
    p=preview();db['old']['change_reason']='Perubahan lain'
    with pytest.raises(s.leave.AvailabilityError,match='Data berubah'):apply(p,replacement_id=11,confirmed=True)


@pytest.fixture
def ui(monkeypatch):
    import sys, importlib.util
    from pathlib import Path
    from types import ModuleType
    workspace=ModuleType('app.ui.admin_workspace')
    workspace.Page=lambda title,**kw:SimpleNamespace(title=title,**kw)
    workspace.Field=lambda *args,**kw:None
    controller=ModuleType('app.ui.admin_controller')
    controller.ERRORS=(RuntimeError,)
    controller.error_message=str
    monkeypatch.setitem(sys.modules,workspace.__name__,workspace)
    monkeypatch.setitem(sys.modules,controller.__name__,controller)
    spec=importlib.util.spec_from_file_location('app.ui._test_availability_01f2a',Path(__file__).resolve().parents[1]/'app/ui/admin_staff_availability_01f1.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize('actions',[['back'],['best','back']])
def test_ui_cancel(ui,db,actions):
    import asyncio
    p=preview()
    class View:
        async def menu(self,page):
            action=actions.pop(0);assert action in dict(page.choices);return action
    async def message(*a,**k):raise AssertionError('must not save')
    c=ui.StaffAvailabilityController(SimpleNamespace(session=ADMIN,view=View(),message=message))
    asyncio.run(c.replace(p.leave,'Uji izin normal'))
    assert not db['writes']


def test_ui_confirm_closure(ui,db):
    import asyncio
    db['qualified']={3:{10}};p=preview();actions=iter(['close','save'])
    messages=[]
    class View:
        async def menu(self,page):
            action=next(actions);assert action in dict(page.choices);return action
    async def message(*a,**k):messages.append(a)
    c=ui.StaffAvailabilityController(SimpleNamespace(session=ADMIN,view=View(),message=message))
    asyncio.run(c.replace(p.leave,'Uji izin normal'))
    assert db['old']['status']=='DIBATALKAN' and messages[0][0]=='PENUTUPAN TERSIMPAN'



def test_rev006_missing_snapshot_rejected(db):
    db['stored']=[]
    with pytest.raises(s.leave.AvailabilityError,match='Snapshot'):
        preview()
    assert not db['writes']


def test_rev006_closed_snapshot_rejected(db):
    db['old']['daily_status']='DITUTUP'
    db['stored']=[]
    with pytest.raises(s.leave.AvailabilityError,match='ditutup'):
        preview()
    assert not db['writes']
