from datetime import date, datetime, time
from copy import deepcopy
from contextlib import contextmanager
from types import SimpleNamespace
import pytest
from app.services import scheduling_management_service as m
from app.services.scheduling_rules import WIB, SchedulingRuleError
from app.utils.permissions import AccessDenied

ADMIN=SimpleNamespace(role='ADMIN',user_id=1)
DAY=date(2026,11,30)
NOW=datetime(2026,11,25,12,tzinfo=WIB)
OLD=dict(id=1,weekday=1,duty_type='LOKET',shift_id=3,counter_id=1,clinic_id=None,room_id=None,needed=1,valid_from=DAY,valid_until=None)
SHIFTS=[dict(id=1,name='Pagi',start_time=time(7),end_time=time(12),is_active=True),dict(id=3,name='Layanan Harian',start_time=time(0),end_time=time(23,59),is_active=True)]

@pytest.fixture
def db(monkeypatch):
    state={'patterns':[deepcopy(OLD)],'shifts':deepcopy(SHIFTS),'audit':[],'writes':[],'now':NOW,'status':('ADMIN',True),'dependencies':False,'notify':0}
    @contextmanager
    def connection():
        saved=deepcopy(state)
        try: yield object()
        except Exception:
            state.clear();state.update(saved);raise
    monkeypatch.setattr(m,'_connect',connection)
    monkeypatch.setattr(m.repo,'lock_configuration',lambda c: None)
    monkeypatch.setattr(m.inputs,'begin_read_only',lambda c: None)
    monkeypatch.setattr(m.inputs,'account_status',lambda c,u:state['status'])
    monkeypatch.setattr(m.gen,'database_now',lambda c:state['now'])
    monkeypatch.setattr(m.inputs,'shifts',lambda c:deepcopy(state['shifts']))
    monkeypatch.setattr(m.inputs,'locations',lambda c:[dict(id=1,duty_type='LOKET',name='Loket 1',is_active=True)])
    monkeypatch.setattr(m.repo,'relevant_patterns',lambda c,d:deepcopy(state['patterns']))
    monkeypatch.setattr(m.repo,'future_patterns',lambda c,d:deepcopy([r for r in state['patterns'] if r['valid_from']>d]))
    monkeypatch.setattr(m.repo,'has_dependencies',lambda *a:state['dependencies'])
    def insert(c,r,a):
        state['writes'].append('insert');pid=10+len(state['writes']);state['patterns'].append({**r,'id':pid});return pid
    def retire(c,pid):
        state['writes'].append('retire');state['patterns'][:]=[r for r in state['patterns'] if r['id']!=pid]
    def shift(c,n,s,e):
        state['writes'].append('shift');return 4
    monkeypatch.setattr(m.repo,'insert_pattern',insert)
    monkeypatch.setattr(m.repo,'retire_pattern',retire)
    monkeypatch.setattr(m.repo,'insert_shift',shift)
    monkeypatch.setattr(m.repo,'audit',lambda *a:state['audit'].append(a[2:]))
    monkeypatch.setattr(m.pub,'notify_admin',lambda c:state.update(notify=state['notify']+1))
    return state


def test_snapshot_read_only(db):
    assert m.snapshot(ADMIN)['patterns']==[OLD]
    assert not db['writes']


def test_requires_admin(db):
    with pytest.raises(AccessDenied): m.snapshot(SimpleNamespace(role='LOKET',user_id=1))


def test_inactive_admin(db):
    db['status']=('ADMIN',False)
    with pytest.raises(AccessDenied): m.move_patterns(ADMIN,[OLD],1,confirmed=True)
    assert not db['writes']


def test_no_confirmation(db):
    with pytest.raises(m.ManagementError): m.move_patterns(ADMIN,[OLD],1)
    assert not db['writes']


def test_move_atomic(db):
    ids=m.move_patterns(ADMIN,[OLD],1,confirmed=True)
    assert len(ids)==1 and db['patterns'][0]['shift_id']==1
    assert db['writes']==['retire','insert'] and len(db['audit'])==2 and db['notify']==1
    assert db['shifts']==SHIFTS


def test_stale_preview(db):
    stale={**OLD,'needed':2}
    with pytest.raises(m.ManagementError): m.move_patterns(ADMIN,[stale],1,confirmed=True)
    assert not db['writes']


def test_same_shift(db):
    with pytest.raises(m.ManagementError): m.move_patterns(ADMIN,[OLD],3,confirmed=True)


def test_dependencies(db):
    db['dependencies']=True
    with pytest.raises(m.ManagementError): m.move_patterns(ADMIN,[OLD],1,confirmed=True)
    assert not db['writes']


def test_old_h3(db):
    db['now']=datetime(2026,11,29,21,1,tzinfo=WIB)
    with pytest.raises(SchedulingRuleError): m.move_patterns(ADMIN,[OLD],1,confirmed=True)
    assert not db['writes']


def test_old_already_effective(db):
    db['now']=datetime(2026,11,30,0,tzinfo=WIB)
    with pytest.raises(m.ManagementError): m.move_patterns(ADMIN,[OLD],1,confirmed=True)


def test_rollback_audit(db,monkeypatch):
    def fail(*a): raise RuntimeError('simulated audit failure')
    monkeypatch.setattr(m.repo,'audit',fail)
    with pytest.raises(RuntimeError): m.move_patterns(ADMIN,[OLD],1,confirmed=True)
    assert db['patterns']==[OLD] and not db['writes']


def test_create_shift(db):
    assert m.create_shift(ADMIN,'Sore',time(17,30),time(21,30),confirmed=True)==4
    assert db['writes']==['shift']


def test_create_shift_invalid(db):
    with pytest.raises(SchedulingRuleError): m.create_shift(ADMIN,'Invalid',time(0),'24:00',confirmed=True)
    assert not db['writes']


def test_create_shift_duplicate(db):
    with pytest.raises(m.ManagementError): m.create_shift(ADMIN,'pagi',time(7),time(12),confirmed=True)


def add(db,**kwargs):
    args=dict(weekdays=[1,2],role='LOKET',shift_id=1,location_id=1,needed=1,start=DAY,confirmed=True);args.update(kwargs)
    return m.add_patterns(ADMIN,**args)


def test_add_days(db):
    assert len(add(db))==2
    assert len(db['audit'])==2 and db['notify']==1


@pytest.mark.parametrize('kwargs',[dict(weekdays=[1,1]),dict(needed=2),dict(location_id=99),dict(end=date(2026,11,30)),dict(start=date(2026,11,25))])
def test_invalid_patterns(db,kwargs):
    with pytest.raises(m.ManagementError): add(db,**kwargs)
    assert not db['writes']


def test_legacy_shift_cannot_add(db):
    db['shifts'][1].update(start_time=time(22),end_time=time(6))
    with pytest.raises(SchedulingRuleError): add(db,shift_id=3)
    assert not db['writes']


def test_rev006_normal_extended_shift_can_add(db):
    assert len(add(db,shift_id=3))==2
    assert db['writes']==['insert','insert']


def test_rev006_create_midnight_boundary(db):
    assert m.create_shift(ADMIN,'Malam',time(18),'24:00',confirmed=True)==4
    assert db['writes']==['shift']


def test_duplicate_input_rows(db):
    with pytest.raises(m.ManagementError): m.move_patterns(ADMIN,[OLD,OLD],1,confirmed=True)


@pytest.fixture
def ui(monkeypatch):
    # Test control flow only: no real terminal, no rendering claim.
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
    path=Path(__file__).resolve().parents[1]/'app/ui/admin_scheduling_01d2.py'
    spec=importlib.util.spec_from_file_location('app.ui._test_scheduling_01d2',path)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod


def fake_controller(ui,actions):
    class View:
        async def menu(self,page):
            action=next(actions)
            assert action is None or action in dict(page.choices)
            return action
    return ui.SchedulingController(SimpleNamespace(session=ADMIN,view=View()))


@pytest.mark.parametrize('action',[None,'back'])
def test_review_cancel(ui,action):
    import asyncio
    c=fake_controller(ui,iter([action]))
    assert asyncio.run(c.list_pages('REVIEW',['one'],review=True)) is False


def test_review_requires_last_page(ui):
    import asyncio
    c=fake_controller(ui,iter(['next','continue']))
    assert asyncio.run(c.list_pages('REVIEW',['one']*5,review=True)) is True
