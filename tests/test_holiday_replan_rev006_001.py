from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace as NS
import pytest
from app.services import holiday_replan_service as r
from app.services import schema_contract as schema
from app.services.scheduling_rules import WIB
from app.utils.permissions import AccessDenied

DAY=date(2030,1,2)
NOW=datetime.combine(DAY,time(17),WIB)
ADMIN=NS(role='ADMIN',user_id=1)


def data():
    return dict(id=42,service_date=DAY,reason='Libur awal',declaration_deadline=NOW+timedelta(hours=2),supported=True,snapshot={
      'shifts':[dict(id=71,shift_id=2,shift_index=1,start_time='20:00:00',end_time='24:00:00',status='TERBUKA'),dict(id=72,shift_id=3,shift_index=2,start_time='05:00:00',end_time='06:00:00',status='DITUTUP')],
      'overrides':[dict(id=81,shift_id=2,duty_type='LOKET',counter_id=3,needed=1,change_note='Awal'),dict(id=82,shift_id=2,duty_type='POLI',clinic_id=4,needed=1,change_note='Awal')], 'duties':[], 'periods':[]})


def opt(oid,uid,load=0):return dict(override_id=oid,user_id=uid,full_name=f'Petugas {uid}',load_seconds=load,facility_name=f'Fasilitas {oid}')


def options():return [opt(81,2,10),opt(81,3,0),opt(82,3,0)]


def plan():return r.build_plan(data(),options(),NOW,'Batal libur')


def test_matching_reassigns_and_keeps_24_and_preclosed():
    p=plan()
    assert [(x.daily_id,x.index,x.end) for x in p.shifts]==[(71,1,'24:00')]
    assert [(x.override_id,x.user_id) for x in p.assignments]==[(81,2),(82,3)]
    assert '24:00' in ' '.join(p.lines()) and p.deadline==NOW


def test_staff_shortage_fails_without_partial():
    with pytest.raises(ValueError,match='tidak cukup'):r.build_plan(data(),[opt(81,3),opt(82,3)],NOW,'Batal libur')


def test_cutoff_plus_microsecond():
    with pytest.raises(ValueError,match='H-3'):r.build_plan(data(),options(),NOW+timedelta(microseconds=1),'Batal libur')


def test_incomplete_snapshot_fails():
    d=data();d['supported']=False
    with pytest.raises(ValueError,match='snapshot'):r.build_plan(d,options(),NOW,'Batal libur')
    d=data();d['snapshot']['overrides']=[]
    with pytest.raises(ValueError,match='eksplisit'):r.build_plan(d,[],NOW,'Batal libur')


def test_duplicate_eligibility_rejected():
    with pytest.raises(ValueError,match='ganda'):r.build_plan(data(),options()+[options()[0]],NOW,'Batal libur')


@pytest.fixture
def tx(monkeypatch):
    events=[];state={'row':data(),'options':options(),'now':NOW}
    @contextmanager
    def connect():
        events.append('begin')
        try:yield object()
        except Exception:events.append('rollback');raise
        else:events.append('commit')
    monkeypatch.setattr(r.single.management,'_connect',connect)
    monkeypatch.setattr(r.single.management,'_authorized',lambda *a:events.append('auth'))
    monkeypatch.setattr(r.single.inputs,'begin_read_only',lambda *a:events.append('read_only'))
    monkeypatch.setattr(r.single.repo,'lock',lambda *a:events.append('lock'))
    monkeypatch.setattr(r.single.gen,'database_now',lambda *a:state['now'])
    monkeypatch.setattr(r.repo,'context',lambda *a:state['row'])
    monkeypatch.setattr(r.repo,'validate',lambda *a,**k:events.append('validate'))
    monkeypatch.setattr(r.repo,'candidates',lambda *a:state['options'])
    monkeypatch.setattr(r.holiday_repo,'cancel',lambda *a:events.append('cancel') or 42)
    monkeypatch.setattr(r.repo,'reopen',lambda c,d,i:events.append(('reopen',i)))
    monkeypatch.setattr(r.repo,'restore_need',lambda c,d,i,n,note,why:events.append(('restore',i,n,note)))
    monkeypatch.setattr(r.writer,'insert_assignment',lambda c,**kw:events.append(('new',kw['user_id'])) or 901)
    monkeypatch.setattr(r.single.management.repo,'audit',lambda *a:events.append('audit'))
    monkeypatch.setattr(r.repo,'complete',lambda *a:events.append('complete'))
    monkeypatch.setattr(r.single.management.pub,'notify_admin',lambda *a:events.append('notify'))
    return state,events


def test_preview_read_only(tx):
    _,e=tx;assert r.preview(ADMIN,DAY,'Batal libur')==plan()
    assert e==['begin','read_only','auth','validate','commit']


def test_confirm_atomic_new_assignments_and_audit(tx):
    _,e=tx;assert r.save(ADMIN,plan(),confirmed=True)==42
    assert e==['begin','lock','auth','validate','cancel',('reopen',71),'audit',('restore',81,1,'Awal'),'audit',('restore',82,1,'Awal'),'audit',('new',2),'audit',('new',3),'audit','audit','complete','notify','commit']


def test_stale_candidate_set(tx):
    state,e=tx;p=plan();state['options'].append(opt(82,9,500))
    with pytest.raises(ValueError,match='berubah'):r.save(ADMIN,p,confirmed=True)
    assert e==['begin','lock','auth','validate','rollback']


def test_rollback_if_restore_fails(tx,monkeypatch):
    _,e=tx
    def fail(*a):raise RuntimeError('gagal')
    monkeypatch.setattr(r.repo,'restore_need',fail)
    with pytest.raises(RuntimeError):r.save(ADMIN,plan(),confirmed=True)
    assert 'cancel' in e and ('reopen',71) in e and e[-1]=='rollback' and 'notify' not in e


def test_rollback_if_audit_fails(tx,monkeypatch):
    _,e=tx
    def fail(*a):raise RuntimeError('audit gagal')
    monkeypatch.setattr(r.single.management.repo,'audit',fail)
    with pytest.raises(RuntimeError):r.save(ADMIN,plan(),confirmed=True)
    assert e[-1]=='rollback' and 'notify' not in e


def test_cutoff_after_write(tx,monkeypatch):
    state,e=tx
    def late(*a):state['now']+=timedelta(seconds=1)
    monkeypatch.setattr(r.repo,'complete',late)
    with pytest.raises(ValueError,match='H-3'):r.save(ADMIN,plan(),confirmed=True)
    assert e[-1]=='rollback' and 'notify' not in e


def test_role_and_confirmation(tx):
    _,e=tx
    with pytest.raises(AccessDenied):r.preview(NS(role='LOKET'),DAY,'Batal libur')
    with pytest.raises(ValueError):r.save(ADMIN,plan())
    assert not e


def test_schema_replan_gate():
    assert 'operational_holiday_replan_details' in schema.EXPECTED_TABLES
    assert 'validate_holiday_replan_rev006' in schema.EXPECTED_FUNCTIONS
    assert 'check_holiday_replan_completion_rev006' in schema.EXPECTED_TRIGGERS
