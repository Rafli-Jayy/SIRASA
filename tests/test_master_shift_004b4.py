from copy import deepcopy
from contextlib import contextmanager
from datetime import time
from types import SimpleNamespace, ModuleType
import asyncio
import sys
import importlib
import pytest
from app.services import master_shift_service as m
from app.services.scheduling_management_service import ManagementError
from app.services.scheduling_rules import SchedulingRuleError
from app.utils.permissions import AccessDenied

ADMIN = SimpleNamespace(role='ADMIN',user_id=1)
SHIFT = dict(id=2,name='Siang',start_time=time(12),end_time=time(17),is_active=True)

@pytest.fixture
def db(monkeypatch):
    state = dict(shift=deepcopy(SHIFT), usage=0, active_admin=True, writes=0, audit=[], notify=0)
    @contextmanager
    def connect():
        before=deepcopy(state)
        try: yield object()
        except Exception:
            state.clear(); state.update(before); raise
    monkeypatch.setattr(m.management,'_connect',connect)
    monkeypatch.setattr(m.management.inputs,'begin_read_only',lambda c:None)
    monkeypatch.setattr(m.management.inputs,'account_status',lambda c,u:('ADMIN',state['active_admin']))
    monkeypatch.setattr(m.management.inputs,'shifts',lambda c:[deepcopy(state['shift']),dict(id=1,name='Pagi')])
    monkeypatch.setattr(m.management.repo,'lock_configuration',lambda c:None)
    monkeypatch.setattr(m.repo,'lock_shift',lambda c,i:deepcopy(state['shift']))
    monkeypatch.setattr(m.repo,'usage',lambda c,i:(('Penugasan',state['usage']),))
    def update(c,i,n,s,e,a):
        state['shift'].update(name=n,start_time=s,end_time=e,is_active=a); state['writes']+=1
    monkeypatch.setattr(m.repo,'update',update)
    monkeypatch.setattr(m.management.repo,'audit',lambda *a:state['audit'].append(a))
    monkeypatch.setattr(m.management.pub,'notify_admin',lambda c:state.update(notify=state['notify']+1))
    return state

def edit(**kwargs):
    args=dict(session=ADMIN,expected=deepcopy(SHIFT),name='Siang',start=time(12,30),end=time(17),confirmed=True)
    args.update(kwargs);return m.change(**args)

def test_edit_unused(db):
    assert edit(); assert db['shift']['start_time']==time(12,30)
    assert db['shift']['id']==2 and len(db['audit'])==1 and db['notify']==1

def test_detail_read_only(db):
    assert m.detail(ADMIN,2).editable; assert db['writes']==0
    db['usage']=2; assert not m.detail(ADMIN,2).editable

@pytest.mark.parametrize('kwargs', [dict(confirmed=False),dict(name='pagi'),dict(name=''),dict(name='A\nB'),dict(expected={**SHIFT,'name':'lama'})])
def test_reject(db,kwargs):
    with pytest.raises(ManagementError):edit(**kwargs)
    assert db['writes']==0

@pytest.mark.parametrize('start,end', [(time(0),'24:00'),(time(22),time(6)),(time(12),time(12))])
def test_limits_still_active(db,start,end):
    with pytest.raises(SchedulingRuleError):edit(start=start,end=end)
    assert db['writes']==0

@pytest.mark.parametrize('start,end', [(time(0),time(12)),(time(12),time(23)),(time(18),'24:00')])
def test_rev006_normal_midnight_boundary_allowed(db,start,end):
    assert edit(start=start,end=end)
    assert db['shift']['start_time']==start and db['shift']['end_time']==end


def test_references_block_edit_and_disable(db):
    db['usage']=1
    with pytest.raises(ManagementError):edit()
    with pytest.raises(ManagementError):edit(start=time(12),deactivate=True)
    assert db['writes']==0

def test_disable_unused(db):
    assert edit(start=time(12),deactivate=True); assert not db['shift']['is_active']

def test_disable_not_hidden_edit(db):
    with pytest.raises(ManagementError):edit(deactivate=True)
    assert db['writes']==0

def test_non_admin(db):
    with pytest.raises(AccessDenied):edit(session=SimpleNamespace(role='LOKET',user_id=1))
    assert db['writes']==0

def test_inactive_admin(db):
    db['active_admin']=False
    with pytest.raises(AccessDenied):edit()
    assert db['writes']==0

def test_noop(db):
    assert edit(start=time(12)) is False; assert db['writes']==0 and not db['audit']

def test_audit_rollback(db,monkeypatch):
    def fail(*a):raise RuntimeError('simulated failure')
    monkeypatch.setattr(m.management.repo,'audit',fail)
    with pytest.raises(RuntimeError):edit()
    assert db['shift']==SHIFT and db['writes']==0

def test_unknown_reference_fails_closed(monkeypatch):
    monkeypatch.setattr(m.repo,'_rows',lambda *a:[])
    with pytest.raises(ValueError,match='Struktur'):m.repo.usage(None,2)

@pytest.fixture
def ui(monkeypatch):
    module=ModuleType('app.ui.admin_workspace')
    module.Page=lambda title,**kw:SimpleNamespace(title=title,**kw)
    module.Field=lambda *a,**kw:a
    monkeypatch.setitem(sys.modules,module.__name__,module)
    import importlib.util
    from pathlib import Path
    spec=importlib.util.spec_from_file_location('app.ui._test_master_shift',Path(__file__).resolve().parents[1]/'app/ui/admin_master_shift.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

def test_master_table(ui):
    page=ui.master_page([SHIFT])
    assert page.table_rows[2][1]['name']=='Siang'
    assert page.choices==[(2,'Siang'),('add','Tambah shift'),('back','Kembali')]
    assert page.schedule_compact and page.table_columns

def test_protected_ui(ui):
    class View:
        async def menu(self,p):
            assert [k for k,_ in p.choices]==['usage','back'];return 'back'
    async def call(*a):return m.MasterDetail(SHIFT,(('Penugasan',1),))
    c=ui.MasterShiftController(SimpleNamespace(view=View(),call=call));asyncio.run(c.detail(2))

def test_cancel_edit_ui(ui):
    class View:
        async def form(self,*a):return None
    c=ui.MasterShiftController(SimpleNamespace(view=View()));assert asyncio.run(c.form(SHIFT))==''


def test_edit_rejects_gap_under_30_minutes(db, monkeypatch):
    monkeypatch.setattr(m.management.inputs, 'shifts', lambda c: [
        deepcopy(db['shift']),
        dict(id=1, name='Pagi', start_time=time(7, 0), end_time=time(12, 0), is_active=True),
        dict(id=9, name='Layanan Harian', start_time=time(0, 0), end_time=time(23, 59), is_active=True),
    ])
    with pytest.raises(ManagementError, match='30 menit|tumpang tindih|Bentrok'):
        edit(start=time(12, 0), end=time(17, 0))
    assert db['writes'] == 0
    assert edit(start=time(12, 30), end=time(17, 0))
