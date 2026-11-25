from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace
import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
import pytest
from app.services import doctor_eligibility_service as s
from app.utils.permissions import AccessDenied

ADMIN=SimpleNamespace(role='ADMIN',user_id=1)
NOW=datetime(2026,11,25,12,tzinfo=timezone.utc)

@pytest.fixture
def db(monkeypatch):
    state={'doctors':[dict(id=10,full_name='Dokter A',is_active=True),dict(id=11,full_name='Dokter B',is_active=False)],
           'clinics':[dict(id=1,name='Umum',is_active=True),dict(id=2,name='Gigi',is_active=True),dict(id=3,name='Anak',is_active=False)],
           'mappings':[], 'audit':[], 'notify':0,'protected':[], 'status':('ADMIN',True),'locks':0}
    @contextmanager
    def connect():
        saved=deepcopy(state)
        try: yield object()
        except Exception:
            state.clear();state.update(saved);raise
    monkeypatch.setattr(s,'_connect',connect)
    monkeypatch.setattr(s.inputs,'begin_read_only',lambda c: None)
    monkeypatch.setattr(s.inputs,'account_status',lambda c,u:state['status'])
    monkeypatch.setattr(s.repo,'lock_changes',lambda c:state.update(locks=state['locks']+1))
    for k in ('doctors','clinics','mappings'):
        monkeypatch.setattr(s.repo,k,lambda c,k=k:deepcopy(state[k]))
    def insert(c,d,p,a):
        state['mappings'].append(dict(doctor_user_id=d,clinic_id=p,is_active=True,updated_at=NOW,
            doctor_name='Dokter A',clinic_name='Umum',doctor_active=True,clinic_active=True,doctor_role='DOKTER'))
    def update(c,d,p,a):
        next(r for r in state['mappings'] if r['doctor_user_id']==d and r['clinic_id']==p)['is_active']=a
    monkeypatch.setattr(s.repo,'insert_mapping',insert)
    monkeypatch.setattr(s.repo,'set_active',update)
    monkeypatch.setattr(s.repo,'audit',lambda c,*args:state['audit'].append(args))
    monkeypatch.setattr(s.repo,'notify',lambda c:state.update(notify=state['notify']+1))
    monkeypatch.setattr(s.repo,'protected_assignments',lambda *a:state['protected'])
    monkeypatch.setattr(s.generator,'database_now',lambda c:NOW)
    return state


def change(**kw):
    args=dict(doctor_id=10,clinic_id=1,active=True,expected=None,confirmed=True);args.update(kw)
    s.change(ADMIN,**args)


def test_snapshot_readonly(db):
    assert len(s.snapshot(ADMIN)['doctors'])==2 and db['locks']==0 and not db['audit']


def test_wrong_role(db):
    with pytest.raises(AccessDenied): s.snapshot(SimpleNamespace(role='POLI',user_id=1))


def test_inactive_admin(db):
    db['status']=('ADMIN',False)
    with pytest.raises(AccessDenied): change()
    assert not db['mappings']


def test_confirm_required(db):
    with pytest.raises(s.EligibilityError): change(confirmed=False)
    assert not db['mappings']


@pytest.mark.parametrize('args',[{'doctor_id':0},{'doctor_id':True},{'clinic_id':False},{'active':1},{'doctor_id':11},{'clinic_id':3},{'doctor_id':999},{'clinic_id':999}])
def test_invalid(db,args):
    with pytest.raises(s.EligibilityError): change(**args)
    assert not db['mappings']


def test_multiple_clinics(db):
    change();change(clinic_id=2)
    assert len(db['mappings'])==2 and len(db['audit'])==2 and db['notify']==2


def test_duplicate_stale(db):
    change()
    with pytest.raises(s.EligibilityError,match='berubah'): change()
    assert len(db['mappings'])==1


def test_noop(db):
    change()
    with pytest.raises(s.EligibilityError,match='sudah sama'): change(expected=(True,NOW))


def test_disable_reactivate(db):
    change();change(active=False,expected=(True,NOW));change(expected=(False,NOW))
    assert len(db['mappings'])==1 and db['mappings'][0]['is_active'] and len(db['audit'])==3


def test_missing_disable(db):
    with pytest.raises(s.EligibilityError): change(active=False)


def test_protected_duty(db):
    change();db['protected']=[{'id':78}]
    with pytest.raises(s.EligibilityError,match='78'): change(active=False,expected=(True,NOW))
    assert db['mappings'][0]['is_active'] and len(db['audit'])==1


def test_rollback_audit(db,monkeypatch):
    def fail(*a): raise RuntimeError('audit failed')
    monkeypatch.setattr(s.repo,'audit',fail)
    with pytest.raises(RuntimeError): change()
    assert not db['mappings'] and db['notify']==0


def test_disable_inactive_doctor(db):
    change();db['doctors'][0]['is_active']=False
    change(active=False,expected=(True,NOW))
    assert not db['mappings'][0]['is_active']


def test_stale_timestamp(db):
    change()
    with pytest.raises(s.EligibilityError,match='berubah'): change(active=False,expected=(True,None))


@pytest.fixture
def ui(monkeypatch):
    ws=ModuleType('app.ui.admin_workspace');ws.Page=lambda title,**kw:SimpleNamespace(title=title,**kw);ws.Field=lambda *a,**k:None
    ctrl=ModuleType('app.ui.admin_controller');ctrl.ERRORS=(RuntimeError,);ctrl.error_message=str
    monkeypatch.setitem(sys.modules,ws.__name__,ws);monkeypatch.setitem(sys.modules,ctrl.__name__,ctrl)
    path=Path(__file__).resolve().parents[1]/'app/ui/admin_doctor_eligibility.py'
    spec=importlib.util.spec_from_file_location('app.ui.admin_doctor_eligibility',path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize('action,mutates',[('back',False),(None,False),('confirm',True)])
def test_ui_confirmation(ui,db,action,mutates):
    async def menu(page): return action
    async def message(*a,**k): pass
    parent=SimpleNamespace(session=ADMIN,view=SimpleNamespace(menu=menu),message=message)
    c=ui.DoctorEligibilityController(parent)
    asyncio.run(c.confirm(s.snapshot(ADMIN),10,1,True,'A','Umum'))
    assert bool(db['mappings']) is mutates


def test_effective(ui):
    row=dict(is_active=True,doctor_active=True,clinic_active=True,doctor_role='DOKTER')
    assert ui.effective(row)
    for key in ('is_active','doctor_active','clinic_active'):
        assert not ui.effective({**row,key:False})
    assert not ui.effective({**row,'doctor_role':'POLI'})
