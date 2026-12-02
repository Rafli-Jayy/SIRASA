from copy import deepcopy
from dataclasses import replace
from datetime import timedelta, datetime, time
from types import SimpleNamespace
import asyncio
import pytest
from test_staff_replacement_01f2a import db, ui, ADMIN, DAY, START, END, NOW
from app.services import staff_replacement_service as s
from app.services import staff_multi_replacement_service as m
from app.services.scheduling_inputs_service import WeekInputs
from app.services.scheduling_rules import week_bounds, WIB, SchedulingRuleError
from app.utils.permissions import AccessDenied

END_MULTI=END+timedelta(days=2)

@pytest.fixture
def multi_db(db,monkeypatch):
    db['rows']={68:deepcopy(db['old']),69:dict(db['old'],id=69,work_date=DAY+timedelta(days=1),room_id=4),70:dict(db['old'],id=70,work_date=DAY+timedelta(days=2))}
    db['slots']=[db['slot'],replace(db['slot'],day=DAY+timedelta(days=1),location_id=4,window=replace(db['slot'].window,work_date=DAY+timedelta(days=1))),replace(db['slot'],day=DAY+timedelta(days=2),window=replace(db['slot'].window,work_date=DAY+timedelta(days=2)))]
    db['affected']=[70,68,69];db['qualified'][4]={10}
    # Separate persisted snapshots for each date, not derived from the mutable duty rows.
    db['stored']=[dict(work_date=DAY+timedelta(days=i),shift_id=1,start_time=time(7),end_time=time(12)) for i in range(3)]
    monkeypatch.setattr(s.repo,'duty',lambda c,i:deepcopy(db['rows'].get(i)))
    def snapshot(c,session,day,*,window_overrides):
        assert window_overrides[(day,1)]==next(x.window for x in db['slots'] if x.day==day and x.shift_id==1)
        begin,end=week_bounds(day)
        return WeekInputs(begin,end,tuple(x for x in db['slots'] if begin<=x.day<=end),3,0,0)
    monkeypatch.setattr(s,'_load_week_snapshot',snapshot)
    monkeypatch.setattr(s.gen,'existing_assignments',lambda c,b,e:deepcopy([r for r in list(db['rows'].values())+db['others'] if b<=r['work_date']<=e and r['status']=='TERJADWAL']))
    def retire(c,i,status,reason):
        db['rows'][i]['status']=status;db['writes'].append(('retire',i,status))
    def insert(c,old,uid,actor,reason):
        i=100+old['id'];db['rows'][i]=dict(old,id=i,user_id=uid,status='TERJADWAL');db['writes'].append(('replacement',old['id'],uid));return i
    def close(c,slot,old,actor,reason):db['writes'].append(('override',old['id']));return 200+old['id']
    monkeypatch.setattr(s.repo,'retire',retire)
    monkeypatch.setattr(s.repo,'insert_replacement',insert)
    monkeypatch.setattr(s.repo,'close_slot',close)
    return db

def preview():return m.preview(ADMIN,10,START,END_MULTI)

def actions():return (m.Resolution(68,11),m.Resolution(69,close=True),m.Resolution(70,12))

def apply(plan=None,choices=None,**kw):return m.apply(ADMIN,plan or preview(),'Izin beberapa hari',actions() if choices is None else choices,**kw)

def test_preview(multi_db):
    p=preview();assert [x.assignment_id for x in p.assignments]==[68,69,70];assert p.assignments[1].can_close;assert not multi_db['writes']

def test_adaptive_rank(multi_db):
    p=preview(); assert [c.user_id for c in m.ranked_candidates(p,p.assignments[2],[actions()[0]])]==[12,11]

def test_cross_week_rank_reset(multi_db):
    p=preview();x=p.assignments[2];newday=DAY+timedelta(days=7);x=replace(x,slot=replace(x.slot,day=newday,window=replace(x.slot.window,work_date=newday)));p=replace(p,assignments=(p.assignments[0],p.assignments[1],x));assert m.ranked_candidates(p,x,[actions()[0]])[0].user_id==11

def test_commit_mixed(multi_db):
    r=apply(confirmed=True);assert r.period_id==3;assert [(x.old_assignment_id,x.replacement_id,x.override_id) for x in r.assignments]==[(68,168,None),(69,None,269),(70,170,None)]
    assert [multi_db['rows'][i]['status'] for i in (68,69,70)]==['DIGANTIKAN','DIBATALKAN','DIGANTIKAN'];assert sum(w[0]=='leave' for w in multi_db['writes'])==1;assert multi_db['writes'][-1]==('notify',)
    audit=next(w[1][-1] for w in multi_db['writes'] if w[0]=='audit_leave');assert len(audit['resolutions'])==3

def test_same_candidate_distinct_day(multi_db):
    r=apply(choices=(actions()[0],actions()[1],m.Resolution(70,11)),confirmed=True);assert len(r.assignments)==3

@pytest.mark.parametrize('choices',[(),(m.Resolution(68,11),),(m.Resolution(68,11),m.Resolution(68,12),m.Resolution(70,12)),(m.Resolution(68,11),m.Resolution(69,close=True),m.Resolution(999,12)),(m.Resolution(68,99),m.Resolution(69,close=True),m.Resolution(70,12)),(m.Resolution(68,close=True),m.Resolution(69,close=True),m.Resolution(70,12)),(m.Resolution(68,True),m.Resolution(69,close=True),m.Resolution(70,12))])
def test_invalid_actions_no_writes(multi_db,choices):
    with pytest.raises(s.leave.AvailabilityError):apply(choices=choices,confirmed=True)
    assert not multi_db['writes']

def test_confirmation(multi_db):
    with pytest.raises(s.leave.AvailabilityError,match='konfirmasi'):apply()
    assert not multi_db['writes']

def test_stale_candidate(multi_db):
    p=preview();multi_db['qualified'][3]={10,12}
    with pytest.raises(s.leave.AvailabilityError,match='Data berubah'):apply(p,confirmed=True)
    assert not multi_db['writes']

def test_stale_assignment_set(multi_db):
    p=preview();multi_db['affected']=[68,69]
    with pytest.raises(s.leave.AvailabilityError,match='Data berubah'):apply(p,confirmed=True)
    assert not multi_db['writes']

@pytest.mark.parametrize('field',['has_session','has_attendance'])
def test_late_assignment_protected(multi_db,field):
    multi_db['rows'][70][field]=True
    with pytest.raises(s.leave.AvailabilityError,match='check-in'):preview()
    assert not multi_db['writes']

def test_same_day_blocked(multi_db):
    multi_db['rows'][69]['work_date']=DAY
    slot=multi_db['slots'][1];multi_db['slots'][1]=replace(slot,day=DAY,window=replace(slot.window,work_date=DAY))
    with pytest.raises(s.leave.AvailabilityError,match='satu tanggal'):preview()

def test_multi_person_blocked(multi_db):
    old=multi_db['rows'][69];old.update(duty_type='POLI',clinic_id=1,room_id=None)
    multi_db['others']=[dict(old,id=80,user_id=11)]
    multi_db['slots'][1]=replace(multi_db['slots'][1],duty_type='POLI',location_id=1,needed=2,role_available_ids=(10,11))
    p=preview();assert p.assignments[1].blockers
    with pytest.raises(s.leave.AvailabilityError):apply(p,confirmed=True)
    assert not multi_db['writes']

def test_overlap(multi_db):
    multi_db['overlap']=[4]
    with pytest.raises(s.leave.AvailabilityError,match='bertumpang'):preview()

def test_access(multi_db):
    with pytest.raises(AccessDenied):m.preview(SimpleNamespace(role='POLI',user_id=10),10,START,END_MULTI)

def test_inactive_admin(multi_db):
    p=preview();multi_db['status']=('ADMIN',False)
    with pytest.raises(AccessDenied):apply(p,confirmed=True)
    assert not multi_db['writes']

def test_atomic_rollback_after_first(multi_db,monkeypatch):
    def fail(*a):raise RuntimeError('override gagal')
    monkeypatch.setattr(s.repo,'close_slot',fail)
    with pytest.raises(RuntimeError):apply(confirmed=True)
    assert not multi_db['writes'];assert set(multi_db['rows'])=={68,69,70};assert all(x['status']=='TERJADWAL' for x in multi_db['rows'].values())

def test_atomic_rollback_after_all(multi_db,monkeypatch):
    def fail(*a):raise RuntimeError('audit gagal')
    monkeypatch.setattr(s.availability_repo,'audit',fail)
    with pytest.raises(RuntimeError):apply(confirmed=True)
    assert not multi_db['writes'];assert set(multi_db['rows'])=={68,69,70}

def test_final_clock_recheck(multi_db,monkeypatch):
    def late(*a):multi_db['now']=datetime.combine(DAY,time(4,1),WIB);return 3
    monkeypatch.setattr(s.availability_repo,'insert_period',late)
    with pytest.raises(SchedulingRuleError,match='satu hari'):apply(confirmed=True)
    assert not multi_db['writes']

@pytest.mark.parametrize('flow',[['back'],['review','best','back'],['review','best','close','best','back']])
def test_ui_cancel(ui,multi_db,flow):
    p=preview();flow=iter(flow)
    class View:
        async def menu(self,page):
            action=next(flow);assert action in dict(page.choices);return action
    async def message(*a,**k):raise AssertionError('no mutation')
    c=ui.StaffAvailabilityController(SimpleNamespace(session=ADMIN,view=View(),message=message));asyncio.run(c.replace(p.leave,'Uji multi izin'));assert not multi_db['writes']

def test_ui_save(ui,multi_db):
    p=preview();flow=iter(['review','best','close','best','save']);messages=[]
    class View:
        async def menu(self,page):
            action=next(flow);assert action in dict(page.choices);return action
    async def message(*a,**k):messages.append(a)
    c=ui.StaffAvailabilityController(SimpleNamespace(session=ADMIN,view=View(),message=message));asyncio.run(c.replace(p.leave,'Uji multi izin'));assert messages[0][0]=='IZIN MULTI TERSIMPAN';assert ('replacement',70,12) in multi_db['writes']


def test_missing_snapshot_of_second_day_blocks_multi(multi_db):
    multi_db['stored']=[r for r in multi_db['stored'] if r['work_date']!=DAY+timedelta(days=1)]
    with pytest.raises(s.leave.AvailabilityError,match='Snapshot jam'):
        preview()
    assert not multi_db['writes']
