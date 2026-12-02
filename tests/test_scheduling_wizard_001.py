from datetime import date, datetime, time, timedelta
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
import pytest
from app.services import scheduling_wizard_service as w
from app.services.scheduling_rules import WIB, SchedulingRuleError
from app.utils.permissions import AccessDenied

ADMIN=SimpleNamespace(role='ADMIN',user_id=1)
DAY=date(2026,11,26)
NOW=datetime(2026,11,25,18,tzinfo=WIB)
F=w.Facility
LOKET=F('LOKET',1)
POLI=F('POLI',1)
DOKTER=F('DOKTER',1)
SELECTED=(LOKET,POLI,DOKTER)
ROW=dict(id=7,weekday=4,duty_type='LOKET',shift_id=4,needed=1,valid_from=DAY,valid_until=DAY,counter_id=1,clinic_id=None,room_id=None)

@pytest.fixture
def db(monkeypatch):
    state=dict(holidays=(),stored=[],weekly=[deepcopy(ROW)],overrides=[],staff=[dict(id=3,role='LOKET'),dict(id=7,role='POLI'),dict(id=12,role='DOKTER')],
               locations=[dict(id=1,name=r,duty_type=r,is_active=True) for r in ('LOKET','POLI','DOKTER')],
               shifts=[dict(id=4,name='Sore',start_time=time(17,30),end_time=time(21),is_active=True)],
               periods=[],daily=[],duties=[],leave=[],mapping={1:[12]},now=NOW,status=('ADMIN',True),deps=False,writes=[],fail=False)
    @contextmanager
    def connection():
        old=deepcopy(state)
        try: yield object()
        except Exception:
            state.clear();state.update(old);raise
    monkeypatch.setattr(w.management,'_connect',connection)
    monkeypatch.setattr(w.inp,'begin_read_only',lambda c:None)
    monkeypatch.setattr(w.repo,'lock_wizard',lambda c:None)
    monkeypatch.setattr(w.inp,'account_status',lambda c,u:state['status'])
    monkeypatch.setattr(w.gen,'database_now',lambda c:state['now'])
    for func,key in [('weekly_demands','weekly'),('day_overrides','overrides'),('shifts','shifts'),('locations','locations'),('active_staff','staff'),('unavailability','leave')]:
        monkeypatch.setattr(w.inp,func,lambda *a,key=key:deepcopy(state[key]))
    monkeypatch.setattr(w.repo,'metadata',lambda *a:(deepcopy(state['periods']),deepcopy(state['daily'])))
    monkeypatch.setattr(w.gen,'existing_assignments',lambda *a:deepcopy(state['duties']))
    monkeypatch.setattr(w.gen,'stored_windows',lambda *a:deepcopy(state['stored']))
    monkeypatch.setattr(w.holiday_repo,'dates',lambda *a:state['holidays'])
    monkeypatch.setattr(w.gen,'doctor_room_eligibility',lambda *a:deepcopy(state['mapping']))
    monkeypatch.setattr(w.cfg,'has_dependencies',lambda *a:state['deps'])
    def insert(c,row,actor):
        pid=100+len(state['weekly']);state['weekly'].append({**row,'id':pid});state['writes'].append('pattern');return pid
    monkeypatch.setattr(w.cfg,'insert_pattern',insert)
    monkeypatch.setattr(w.cfg,'audit',lambda *a:state['writes'].append('pattern audit'))
    def assign(c,**kw):
        if state['fail'] and state['writes'].count('assignment')==1: raise RuntimeError('simulated DB failure')
        state['writes'].append('assignment');return 200+state['writes'].count('assignment')
    monkeypatch.setattr(w.pub.repo,'insert_assignment',assign)
    monkeypatch.setattr(w.pub.repo,'log_assignment',lambda *a:state['writes'].append('assignment audit'))
    monkeypatch.setattr(w.pub.repo,'notify_admin',lambda *a:state['writes'].append('notify'))
    return state


def preview(selected=SELECTED,day=DAY): return w.preview(ADMIN,day,4,selected)


def test_preview_reuses_loket_and_adds_two_in_memory(db):
    p=preview();assert not p.blockers and len(p.new_patterns)==2
    assert {dict(r)['duty_type'] for r in p.new_patterns}=={'POLI','DOKTER'}
    assert all(dict(r)['valid_from']==dict(r)['valid_until']==DAY for r in p.new_patterns)
    assert len(db['weekly'])==1 and db['writes']==[]
    assert {s.slot.duty_type:s.proposed_ids for s in p.plan.slots}=={'LOKET':(3,),'POLI':(7,),'DOKTER':(12,)}


def test_existing_loket_included_even_when_only_new_roles_selected(db):
    p=preview((POLI,DOKTER));assert not p.blockers and len(p.plan.slots)==3


def test_publish_atomic_combined(db):
    p=preview();result=w.publish(ADMIN,p,confirmed=True)
    assert len(result.assignment_ids)==3 and len(db['weekly'])==3
    assert db['weekly'][0]==ROW
    assert db['writes']==['pattern','pattern audit']*2+['assignment','assignment audit']*3+['notify']


def test_rollback_after_assignment_error(db):
    p=preview();db['fail']=True
    with pytest.raises(RuntimeError): w.publish(ADMIN,p,confirmed=True)
    assert db['weekly']==[ROW] and db['writes']==[]


def test_no_confirm_no_writes(db):
    with pytest.raises(w.WizardError): w.publish(ADMIN,preview())
    assert not db['writes']


def test_stale_mapping(db):
    p=preview();db['mapping']={1:[]}
    with pytest.raises(w.WizardError): w.publish(ADMIN,p,confirmed=True)
    assert not db['writes']


def test_inactive_admin(db):
    db['status']=('ADMIN',False)
    with pytest.raises(AccessDenied): preview()


def test_non_admin(db):
    with pytest.raises(AccessDenied): w.preview(SimpleNamespace(role='LOKET',user_id=3),DAY,4,SELECTED)


def test_legacy_wizard_requires_future_date(db):
    db['now']=datetime(2026,11,26,10,tzinfo=WIB)
    with pytest.raises(w.WizardError): preview()


def test_previous_evening_allowed(db):
    # 07:00 tomorrow is still eligible at 23:01 tonight.
    db['shifts'][0].update(start_time=time(7),end_time=time(12))
    db['now']=datetime(2026,11,25,23,1,tzinfo=WIB)
    assert preview().plan.slots


def test_invalid_existing_need(db):
    db['weekly'][0].update(duty_type='POLI',counter_id=None,clinic_id=1,needed=2)
    with pytest.raises(w.WizardError,match='kebutuhan sudah'): preview()


def test_dependency_blocks_new_need(db):
    db['deps']=True
    with pytest.raises(w.WizardError,match='penugasan/override'): preview()


def test_closed_override_not_reopened(db):
    db['overrides']=[dict(id=1,service_date=DAY,duty_type='LOKET',shift_id=4,needed=0,counter_id=1,clinic_id=None,room_id=None)]
    with pytest.raises(w.WizardError): preview()


def test_other_day_usulan_blocks(db):
    db['weekly'].append({**ROW,'id':8,'weekday':5,'valid_from':DAY+timedelta(days=1),'valid_until':DAY+timedelta(days=1)})
    assert any('tanggal/shift lain' in b for b in preview().blockers)


def test_doctor_not_qualified_blocks(db):
    db['mapping']={1:[]};assert preview().blockers


def test_insufficient_staff_blocks(db):
    db['staff']=[s for s in db['staff'] if s['role']!='POLI'];assert preview().blockers


def test_published_period_blocks(db):
    db['periods']=[dict(id=1,status='PUBLISHED')]
    with pytest.raises(w.WizardError,match='sudah terbit'): preview()


def test_matching_draft_allowed(db):
    db['periods']=[dict(id=1,status='DRAFT')]
    db['daily']=[dict(id=1,period_id=1,shift_id=4,shift_index=None,status='TERBUKA',start_time=time(17,30),end_time=time(21))]
    assert not preview().blockers


def test_closed_draft_blocks(db):
    db['periods']=[dict(id=1,status='DRAFT')]
    db['daily']=[dict(id=1,period_id=1,shift_id=4,shift_index=None,status='DITUTUP',start_time=time(17,30),end_time=time(21))]
    with pytest.raises(w.WizardError,match='Metadata draft'): preview()


@pytest.mark.parametrize('selected',[(),(LOKET,LOKET),(F('ADMIN',1),),(F('LOKET',1,2),),(F('POLI',1,4),),(F('DOKTER',0),)])
def test_invalid_selection(selected):
    with pytest.raises(w.WizardError): w.normalize(selected)

@pytest.fixture
def wizard_ui(monkeypatch):
    import sys, importlib.util
    from pathlib import Path
    from types import ModuleType
    ws=ModuleType('app.ui.admin_workspace')
    ws.Page=lambda title,**kw:SimpleNamespace(title=title,**kw)
    ws.Field=lambda *a,**kw:None
    monkeypatch.setitem(sys.modules,ws.__name__,ws)
    parent=ModuleType('app.ui.admin_scheduling_01d2')
    parent._normal_shifts=lambda data:[(4,'Sore 17:30–21:00')]
    monkeypatch.setitem(sys.modules,parent.__name__,parent)
    spec=importlib.util.spec_from_file_location('app.ui._test_wizard',Path(__file__).resolve().parents[1]/'app/ui/admin_scheduling_wizard_001.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod


def test_wizard_ui_cancel_and_reuse_fixed(wizard_ui):
    import asyncio
    actions=iter([4,'LOKET',1,'back','POLI',1,1,'back','DOKTER',1,'back','back'])
    pages=[];calls=[]
    data=dict(today=NOW.date(),locations=[dict(id=1,name=r,duty_type=r,is_active=True) for r in ('LOKET','POLI','DOKTER')])
    class View:
        async def form(self,*a,**kw): return {'day':str(DAY)}
        async def menu(self,p):
            pages.append(p);action=next(actions);assert action in dict(p.choices);return action
    async def call(fn,*args,**kw):
        calls.append(fn)
        if fn is w.management.snapshot: return data
        if fn is w.configured_slots: return [SimpleNamespace(duty_type='LOKET',location_id=1,needed=1,location_name='Loket 1')]
        pytest.fail('Unexpected mutation or preview')
    c=wizard_ui.WizardController(SimpleNamespace(view=View(),call=call))
    asyncio.run(c.choose())
    assert calls==[w.management.snapshot,w.configured_slots]
    assert any('[Tetap]' in text for p in pages for _,text in p.choices)
    assert any('Ruang Dokter (1 dipilih)' in text for p in pages for _,text in p.choices)


def test_wizard_ui_cancel_preview_keeps_choices(wizard_ui,db):
    import asyncio
    actions=iter([4,'POLI',1,1,'back','DOKTER',1,'back','preview','back'])
    data=dict(today=NOW.date(),locations=db['locations'])
    actual=preview();calls=[]
    class View:
        async def form(self,*a,**kw): return {'day':str(DAY)}
        async def menu(self,p):
            action=next(actions);assert action in dict(p.choices);return action
    async def call(fn,*args,**kw):
        calls.append(fn)
        if fn is w.management.snapshot: return data
        if fn is w.configured_slots: return [SimpleNamespace(duty_type='LOKET',location_id=1,needed=1,location_name='Loket 1')]
        if fn is w.preview:
            assert set(args[2])==set(SELECTED);return actual
        pytest.fail('Mutation not expected')
    async def review(*a,**kw): return False
    c=wizard_ui.WizardController(SimpleNamespace(view=View(),call=call,list_pages=review))
    asyncio.run(c.choose())
    assert w.publish not in calls and db['writes']==[]


def test_holiday_blocks_wizard_without_writes(db):
    db['holidays']=(DAY,)
    with pytest.raises(w.WizardError,match='libur'):
        preview()
    assert db['writes']==[]
