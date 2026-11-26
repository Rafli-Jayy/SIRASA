from datetime import date,datetime,time,timedelta
from dataclasses import replace
from types import SimpleNamespace
from contextlib import contextmanager
import pytest
from app.services import routine_allocation_service as a
from app.services.routine_schedule_service import RoutineShift
from app.services.scheduling_rules import WIB,ShiftWindow
from app.services.scheduling_generator_service import ExistingDuty
from app.utils.permissions import AccessDenied

DAY=date(2026,11,30)
NOW=datetime(2026,11,25,21,tzinfo=WIB)
ADMIN=SimpleNamespace(role='ADMIN',user_id=1)


def master(sid,name,start,end):
    return dict(id=sid,name=name,start_time=start,end_time=end,is_active=True)


def fixture():
    masters=[master(1,'Pagi',time(7),time(12)),master(2,'Siang',time(12,30),time(17)),master(4,'Sore',time(17,30),time(21))]
    return dict(now=NOW,versions=[(DAY,(RoutineShift(1,1,'Pagi',time(7),time(12)),))],masters=masters,
        locations=[dict(duty_type=role,id=lid,name=f'{role} {lid}',is_active=True) for role,lids in [('LOKET',[1,2]),('POLI',[1,2]),('DOKTER',[1,2,3])] for lid in lids],
        room_clinics={1:1,2:1,3:2},staff=[dict(id=i,role=role) for role,ids in [('LOKET',[3,4]),('POLI',[7,8]),('DOKTER',[10,11,12])] for i in ids],periods=[],eligibility={1:{10,11},2:{10,11},3:{12}},protected={},existing=[])


def plan(days=(DAY,),**kwargs): return a.build_preview(days,**(fixture()|kwargs))
def chosen(p): return [f for s in p.shifts for f in s.facilities if f.user_id is not None]

def test_allocation_full():
    p=plan()[0];assert p.state=='ADA USULAN';assert len(chosen(p))==7
    assert len({f.user_id for f in chosen(p)})==7

def test_no_loket():
    data=fixture();p=plan(staff=[r for r in data['staff'] if r['role']!='LOKET'])[0];assert not chosen(p)

def test_no_poli():
    data=fixture();assert not chosen(plan(staff=[r for r in data['staff'] if r['role']!='POLI'])[0])

def test_no_doctor_qualification(): assert not chosen(plan(eligibility={})[0])

def test_no_unsupported_clinic():
    p=plan(eligibility={1:{10},2:set(),3:set()})[0]
    assert {(f.role,f.location_id) for f in chosen(p)}=={('LOKET',1),('LOKET',2),('POLI',1),('DOKTER',1)}

def test_doctor_has_qualification():
    data=fixture();p=plan()[0]
    assert all(f.user_id in data['eligibility'][f.location_id] for f in chosen(p) if f.role=='DOKTER')

def test_inactive_facility():
    data=fixture();locations=[r|{'is_active':False} if r['duty_type']=='POLI' and r['id']==1 else r for r in data['locations']]
    assert not any(f.location_id in (1,2) for f in chosen(plan(locations=locations)[0]) if f.role=='DOKTER')

def test_unavailability():
    periods=[dict(staff_user_id=10,starts_at=datetime.combine(DAY,time(7)),ends_at=datetime.combine(DAY,time(12)))]
    assert 10 not in {f.user_id for f in chosen(plan(periods=periods)[0])}

def test_unavailability_half_open():
    periods=[dict(staff_user_id=10,starts_at=datetime.combine(DAY,time(5)),ends_at=datetime.combine(DAY,time(7)))]
    assert 10 in {f.user_id for f in chosen(plan(periods=periods)[0])}

def test_no_extra_shift():
    rows=fixture()['versions'][0][1]+(RoutineShift(1,2,'Siang',time(12,30),time(17)),)
    p=plan(versions=[(DAY,rows)])[0]
    assert len(p.shifts)==2
    assigned=[[f.user_id for f in s.facilities if f.user_id is not None] for s in p.shifts]
    assert all(len(users)>=3 for users in assigned)
    assert not set(assigned[0]) & set(assigned[1])

def test_protected():
    p=plan(protected={DAY:('Penugasan lama',)})[0];assert p.state=='DIPERTAHANKAN' and not p.shifts

def test_no_policy(): assert plan(versions=[])[0].state=='BELUM DIATUR'

def test_no_routine_day(): assert plan((DAY+timedelta(days=1),))[0].state=='TIDAK ADA SHIFT RUTIN'

def test_version_date():
    versions=fixture()['versions']+[(DAY+timedelta(days=7),(RoutineShift(1,4,'Sore',time(17,30),time(21)),))]
    p=plan((DAY,DAY+timedelta(days=7)),versions=versions)
    assert [d.shifts[0].shift.shift_id for d in p]==[1,4]

def test_special_ignores_policy(): assert plan(versions=[],special_shift=4)[0].shifts[0].shift.shift_id==4

def test_special_inactive():
    m=fixture()['masters'];m[2]['is_active']=False
    assert plan(masters=m,special_shift=4)[0].state=='PERLU DIPERIKSA'

def test_master_snapshot_change():
    m=fixture()['masters'];m[0]['end_time']=time(11)
    assert plan(masters=m)[0].state=='PERLU DIPERIKSA'

def test_h3():
    p=plan(now=datetime(2026,11,30,4,1,tzinfo=WIB))[0];assert not chosen(p) and '3 jam sebelum shift' in p.shifts[0].reason

def test_exact_h3(): assert chosen(plan(now=datetime(2026,11,30,4,tzinfo=WIB))[0])

def test_gap():
    m=fixture()['masters'];m[1]['start_time']=time(12)
    rows=fixture()['versions'][0][1]+(RoutineShift(1,2,'Siang',time(12),time(17)),)
    assert plan(versions=[(DAY,rows)],masters=m)[0].state=='PERLU DIPERIKSA'

def test_legacy_warning(): assert 'Pola kebutuhan lama' in plan(legacy_days={DAY})[0].notes[0]

def test_rotation_existing_week():
    # One active counter, unequal existing workload on same target week.
    data=fixture();loc=[r for r in data['locations'] if not (r['duty_type']=='LOKET' and r['id']==2)]
    previous=ExistingDuty(1,3,1,'LOKET',1,ShiftWindow(DAY+timedelta(days=1),time(7),time(12)))
    p=plan(locations=loc,existing=[previous])[0]
    assert next(f.user_id for f in chosen(p) if f.role=='LOKET')==4

@pytest.mark.parametrize('mode,n',[('current',5),('next',7),('both',12)])
def test_targets(mode,n): assert len(a.target_dates(NOW.date(),mode))==n

def test_special_past():
    with pytest.raises(a.AllocationError): a.target_dates(NOW.date(),'special',NOW.date()-timedelta(days=1))

def test_non_admin():
    with pytest.raises(AccessDenied): a.preview(SimpleNamespace(role='POLI'), 'next')

def test_snapshot_read_only(monkeypatch):
    data=fixture();calls=[]
    @contextmanager
    def connect(): yield object()
    monkeypatch.setattr(a.management,'_connect',connect)
    monkeypatch.setattr(a.inputs,'begin_read_only',lambda c:calls.append('read_only'))
    monkeypatch.setattr(a.management,'_authorized',lambda c,s:calls.append('auth'))
    monkeypatch.setattr(a.gen,'database_now',lambda c:NOW)
    monkeypatch.setattr(a.policies,'versions',lambda c:[dict(id=1,effective_from=DAY)])
    monkeypatch.setattr(a.policies,'selections',lambda c,i:[dict(weekday=1,shift_id=1,name='Pagi',start_time=time(7),end_time=time(12))])
    monkeypatch.setattr(a.inputs,'weekly_demands',lambda *x:[])
    monkeypatch.setattr(a.inputs,'shifts',lambda c:data['masters'])
    monkeypatch.setattr(a.inputs,'locations',lambda c:data['locations'])
    monkeypatch.setattr(a.inputs,'active_staff',lambda c:data['staff'])
    monkeypatch.setattr(a.inputs,'unavailability',lambda *x:[])
    monkeypatch.setattr(a.repo,'rooms',lambda c:[dict(id=k,clinic_id=v) for k,v in data['room_clinics'].items()])
    monkeypatch.setattr(a.repo,'protected_dates',lambda *x:{DAY+timedelta(days=1):('Penugasan lama',)})
    monkeypatch.setattr(a.gen,'doctor_room_eligibility',lambda c:data['eligibility'])
    monkeypatch.setattr(a.gen,'existing_assignments',lambda *x:[])
    monkeypatch.setattr(a.gen,'stored_windows',lambda c,b,e:[])
    monkeypatch.setattr(a.repo,'staff_names',lambda c:{3:'Petugas uji'})
    p,names=a.preview(ADMIN,'next');assert calls==['read_only','auth'] and len(p)==7 and names=={3:'Petugas uji'}
    assert p[0].state=='ADA USULAN' and p[1].state=='DIPERTAHANKAN'


def test_single_chain_resources_no_double_shift():
    rows=fixture()['versions'][0][1]+(RoutineShift(1,2,'Siang',time(12,30),time(17)),)
    staff=[r for r in fixture()['staff'] if r['id'] in (3,7,10)]
    p=plan(versions=[(DAY,rows)],staff=staff)[0]
    assert len(chosen(p))==3 and not any(f.user_id is not None for f in p.shifts[1].facilities)


def test_existing_protects_even_without_repository_marker():
    e=ExistingDuty(1,3,1,'LOKET',1,ShiftWindow(DAY,time(7),time(12)))
    assert plan(existing=[e])[0].state=='DIPERTAHANKAN'

@pytest.fixture
def ui(monkeypatch):
    import sys, importlib
    from types import ModuleType
    ws=ModuleType('app.ui.admin_workspace')
    ws.Page=lambda title,**kw:SimpleNamespace(title=title,**kw)
    ws.Field=lambda *args:args
    monkeypatch.setitem(sys.modules,'app.ui.admin_workspace',ws)
    monkeypatch.delitem(sys.modules,'app.ui.admin_routine_allocation_003',raising=False)
    module=importlib.import_module('app.ui.admin_routine_allocation_003')
    yield module
    sys.modules.pop('app.ui.admin_routine_allocation_003',None)


def test_ui_detail_labels(ui):
    text='\n'.join(ui.detail_lines(plan()[0],{3:'Petugas A'}))
    assert 'Petugas A (usulan)' in text and 'Pagi' in text


def test_ui_route_next_week(ui):
    import asyncio
    choices=iter(['next','back','back']);pages=[];calls=[]
    class View:
        async def menu(self,page): pages.append(page);return next(choices)
    class Parent:
        view=View()
        async def call(self,fn,*args):
            calls.append((fn,args))
            if fn is ui.policy.snapshot: return dict(current=None,upcoming=None)
            return plan(),{}
    asyncio.run(ui.RoutineAllocationController(Parent()).choose())
    assert calls[1]==(a.preview,('next',None,None))
    assert pages[1].title=='PERIKSA RANCANGAN JADWAL'
    assert not any('simpan' in label.lower() for _,label in pages[1].choices)


def test_ui_cancel_before_preview(ui):
    import asyncio
    calls=[]
    class View:
        async def menu(self,page):return 'back'
    class Parent:
        view=View()
        async def call(self,fn,*args):
            calls.append(fn);return dict(current=None,upcoming=None)
    asyncio.run(ui.RoutineAllocationController(Parent()).choose())
    assert calls==[ui.policy.snapshot]
