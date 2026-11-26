from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
import pytest
from app.services import day_closure_service as svc
from app.services import shift_closure_service as single
from app.services.schedule_calendar_service import CalendarShift
from app.services.scheduling_rules import WIB
from app.utils.permissions import AccessDenied

DAY=date(2026,12,2)
NOW=datetime.combine(DAY,time(9),WIB)
ADMIN=SimpleNamespace(role='ADMIN',user_id=1)
S1=CalendarShift(DAY,2,99,1,'Siang',time(12),time(17),'TERBUKA','PUBLISHED',())
S2=CalendarShift(DAY,4,100,2,'Sore',time(17,30),time(21),'TERBUKA','PUBLISHED',())

def item(s,aid):
    return single.Plan(s,({'id':aid,'status':'TERJADWAL'},),
        (single.Slot('LOKET',1,None,None),),'Perawatan fasilitas')

PLAN=svc.DayPlan(DAY,(S1,S2),(item(S1,101),item(S2,102)),'Perawatan fasilitas')

def test_targets_and_totals():
    assert svc.targets(DAY,[S1,S2],NOW)==(S1,S2)
    assert PLAN.assignment_ids==(101,102) and PLAN.changed_slots==2

@pytest.mark.parametrize('shifts,now',[
    ([],NOW),([replace(S1,daily_id=None),S2],NOW),([S1,S1],NOW),
    ([S1,S2],NOW+timedelta(seconds=1)),([S1,S2],NOW.replace(tzinfo=None)),
    ([replace(S1,status='DITUTUP'),replace(S2,status='DITUTUP')],NOW),
    ([replace(S1,status='DITUTUP',assignments=({'status':'TERJADWAL'},)),S2],NOW),
    ([replace(S1,day=DAY+timedelta(days=1)),S2],NOW),
    ([S1,S2],NOW+timedelta(days=1)),
])
def test_reject_whole_day(shifts,now):
    with pytest.raises(ValueError):svc.targets(DAY,shifts,now)

def test_already_closed_not_written_again():
    assert svc.targets(DAY,[replace(S1,status='DITUTUP'),S2],NOW)==(S2,)

@pytest.fixture
def tx(monkeypatch):
    events=[]
    @contextmanager
    def connect():
        events.append('begin')
        try:yield object()
        except Exception:
            events.append('rollback');raise
        else:events.append('commit')
    monkeypatch.setattr(single.management,'_connect',connect)
    monkeypatch.setattr(single.repo,'lock',lambda c:events.append('lock'))
    monkeypatch.setattr(single.inputs,'begin_read_only',lambda c:events.append('read_only'))
    monkeypatch.setattr(single.management.pub,'notify_admin',lambda c:events.append('notify'))
    monkeypatch.setattr(single.gen,'database_now',lambda c:NOW)
    monkeypatch.setattr(svc,'_prepare',lambda *a:PLAN)
    monkeypatch.setattr(single,'write_plan',lambda c,u,p:events.append(('write',p.shift.daily_id)))
    return events

def test_preview_read_only(tx):
    assert svc.preview(ADMIN,DAY,PLAN.reason)==PLAN
    assert tx==['begin','read_only','commit']

def test_one_transaction(tx):
    assert svc.save(ADMIN,PLAN,confirmed=True)==(2,2)
    assert tx==['begin','lock',('write',99),('write',100),'notify','commit']

def test_failure_second_rollback(tx,monkeypatch):
    def write(c,u,p):
        tx.append(('write',p.shift.daily_id))
        if p.shift.daily_id==100:raise ValueError('gagal')
    monkeypatch.setattr(single,'write_plan',write)
    with pytest.raises(ValueError):svc.save(ADMIN,PLAN,confirmed=True)
    assert tx==['begin','lock',('write',99),('write',100),'rollback']

def test_stale_no_write(tx,monkeypatch):
    monkeypatch.setattr(svc,'_prepare',lambda *a:replace(PLAN,plans=(PLAN.plans[0],)))
    with pytest.raises(ValueError,match='berubah'):svc.save(ADMIN,PLAN,confirmed=True)
    assert tx==['begin','lock','rollback']

def test_cutoff_at_commit(tx,monkeypatch):
    monkeypatch.setattr(single.gen,'database_now',lambda c:NOW+timedelta(seconds=1))
    with pytest.raises(ValueError):svc.save(ADMIN,PLAN,confirmed=True)
    assert tx[-1]=='rollback' and 'notify' not in tx

def test_confirmation_role(tx):
    with pytest.raises(ValueError):svc.save(ADMIN,PLAN)
    with pytest.raises(AccessDenied):svc.save(SimpleNamespace(role='POLI'),PLAN,confirmed=True)
    with pytest.raises(AccessDenied):svc.preview(SimpleNamespace(role='LOKET'),DAY,PLAN.reason)
    assert not tx

def test_prepare_reads_every_open_shift(monkeypatch):
    calls=[]
    monkeypatch.setattr(single.management,'_authorized',lambda *a:None)
    monkeypatch.setattr(single.gen,'database_now',lambda c:NOW)
    monkeypatch.setattr(single.cal_repo,'read',lambda c,a,b:([],[]))
    monkeypatch.setattr(single.calendar,'build_calendar',lambda *a:SimpleNamespace(on=lambda day:(S1,S2)))
    def prepare(c,session,day,did,reason):
        calls.append(did)
        return next(p for p in PLAN.plans if p.shift.daily_id==did)
    monkeypatch.setattr(single,'_prepare',prepare)
    assert svc._prepare(object(),ADMIN,DAY,PLAN.reason)==PLAN
    assert calls==[99,100]

def test_prepare_failure_any_shift(monkeypatch):
    monkeypatch.setattr(single.management,'_authorized',lambda *a:None)
    monkeypatch.setattr(single.gen,'database_now',lambda c:NOW)
    monkeypatch.setattr(single.cal_repo,'read',lambda c,a,b:([],[]))
    monkeypatch.setattr(single.calendar,'build_calendar',lambda *a:SimpleNamespace(on=lambda day:(S1,S2)))
    def prepare(c,session,day,did,reason):
        if did==100:raise single.ClosureError('Pasien masih aktif')
        return PLAN.plans[0]
    monkeypatch.setattr(single,'_prepare',prepare)
    with pytest.raises(ValueError,match='Pasien'):svc._prepare(object(),ADMIN,DAY,PLAN.reason)
