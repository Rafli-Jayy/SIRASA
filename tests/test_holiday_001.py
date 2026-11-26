from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
import pytest
from app.services import holiday_service as h
from app.services import shift_closure_service as single
from app.services.schedule_calendar_service import CalendarShift, build_calendar
from app.services.scheduling_rules import WIB
from app.utils.permissions import AccessDenied

DAY=date(2026,12,2)
NOW=datetime.combine(DAY,time(10),WIB)
ADMIN=SimpleNamespace(role='ADMIN',user_id=1)
S1=CalendarShift(DAY,2,99,1,'Siang',time(12),time(17),'TERBUKA','PUBLISHED',())
S2=CalendarShift(DAY,4,100,2,'Sore',time(17,30),time(21),'TERBUKA','PUBLISHED',())
P1=single.Plan(S1,({'id':10,'status':'TERJADWAL'},),(single.Slot('LOKET',1,None,None),),'Hari libur')
P2=single.Plan(S2,({'id':11,'status':'TERJADWAL'},),(single.Slot('POLI',1,None,None),),'Hari libur')
PLAN=h.HolidayPlan(DAY,'Hari libur',datetime.combine(DAY,time(11),WIB),(S1,S2),(P1,P2))


def test_exact_h1():
    assert h.deadline(DAY,PLAN.deadline,(S1,S2))==PLAN.deadline
    with pytest.raises(ValueError,match='H-1'):h.deadline(DAY,PLAN.deadline+timedelta(seconds=1),(S1,S2))


def test_earlier_appended_shift():
    s=replace(S2,start=time(7),end=time(11))
    now=datetime.combine(DAY,time(6),WIB)
    assert h.deadline(DAY,now,(S1,s))==now


def test_closed_index_one_still_counts():
    assert h.deadline(DAY,NOW,(replace(S1,status='DITUTUP'),S2))==PLAN.deadline


def test_draft_earliest_without_index():
    assert h.deadline(DAY,NOW,tuple(replace(s,index=None,period_status='DRAFT') for s in (S1,S2)))==PLAN.deadline

@pytest.mark.parametrize('shifts',[
    (replace(S1,daily_id=None),), (replace(S1,index=None),S2), (replace(S1,index=3),S2),
    (S1,S1), (replace(S1,status='DITUTUP',assignments=({'status':'TERJADWAL'},)),),
    (replace(S1,day=DAY+timedelta(days=1)),), (replace(S1,period_status='UNKNOWN'),),
])
def test_invalid_shift_history(shifts):
    with pytest.raises(ValueError):h.deadline(DAY,NOW,shifts)


def test_no_stored_shift_routine_reference():
    assert h.deadline(DAY,NOW,(),(time(12),time(17)))==PLAN.deadline


def test_no_reference_today_blocked():
    with pytest.raises(ValueError,match='acuan'):h.deadline(DAY,NOW,())


def test_no_reference_future_conservative():
    assert h.deadline(DAY,NOW-timedelta(days=1),())==datetime.combine(DAY-timedelta(days=1),time(23),WIB)


def test_past_day():
    with pytest.raises(ValueError):h.deadline(DAY,NOW+timedelta(days=1),())


def test_calendar_holidays_are_explicit():
    report=build_calendar(NOW,DAY,DAY,[],[],{DAY},((DAY,'Hari libur'),))
    assert dict(report.holidays)=={DAY:'Hari libur'} and not report.on(DAY)


def test_holiday_closure_does_not_change_normal_h3():
    kw=dict(now=NOW,day=DAY,daily_id=99,shifts=[S1],duties=[],weekly=[],overrides=[],
            masters=[dict(id=2,start_time=S1.start,end_time=S1.end)],patient_blockers=(False,False),reason='Hari libur')
    with pytest.raises(ValueError):single.evaluate(**kw)
    assert single.evaluate(**kw,holiday_deadline=PLAN.deadline).slots==()


def test_holiday_still_blocks_patient_or_checkin():
    kw=dict(now=NOW,day=DAY,daily_id=99,shifts=[S1],duties=[],weekly=[],overrides=[],
            masters=[dict(id=2,start_time=S1.start,end_time=S1.end)],patient_blockers=(False,True),reason='Hari libur',holiday_deadline=PLAN.deadline)
    with pytest.raises(ValueError):single.evaluate(**kw)

@pytest.fixture
def tx(monkeypatch):
    events=[]
    @contextmanager
    def connect():
        events.append('begin')
        try:yield object()
        except Exception:events.append('rollback');raise
        else:events.append('commit')
    monkeypatch.setattr(single.management,'_connect',connect)
    monkeypatch.setattr(single.repo,'lock',lambda c:events.append('lock'))
    monkeypatch.setattr(single.inputs,'begin_read_only',lambda c:events.append('read_only'))
    monkeypatch.setattr(single.gen,'database_now',lambda c:NOW)
    monkeypatch.setattr(h,'_prepare',lambda *a:PLAN)
    monkeypatch.setattr(single,'write_plan',lambda c,u,p:events.append(('close',p.shift.daily_id)))
    monkeypatch.setattr(h.repo,'insert',lambda *a:events.append('holiday') or 7)
    monkeypatch.setattr(single.management.repo,'audit',lambda *a:events.append('audit'))
    monkeypatch.setattr(single.management.pub,'notify_admin',lambda c:events.append('notify'))
    return events


def test_preview_only(tx):
    assert h.preview(ADMIN,DAY,'Hari libur')==PLAN
    assert tx==['begin','read_only','commit']


def test_atomic_save(tx):
    assert h.save(ADMIN,PLAN,confirmed=True)==7
    assert tx==['begin','lock',('close',99),('close',100),'holiday','audit','notify','commit']


def test_insert_failure_rolls_back_closures(tx,monkeypatch):
    def fail(*a):raise RuntimeError('insert gagal')
    monkeypatch.setattr(h.repo,'insert',fail)
    with pytest.raises(RuntimeError):h.save(ADMIN,PLAN,confirmed=True)
    assert tx==['begin','lock',('close',99),('close',100),'rollback']


def test_stale_plan(tx,monkeypatch):
    monkeypatch.setattr(h,'_prepare',lambda *a:replace(PLAN,closures=(P1,)))
    with pytest.raises(ValueError,match='berubah'):h.save(ADMIN,PLAN,confirmed=True)
    assert tx==['begin','lock','rollback']


def test_cutoff_at_commit(tx,monkeypatch):
    monkeypatch.setattr(single.gen,'database_now',lambda c:PLAN.deadline+timedelta(seconds=1))
    with pytest.raises(ValueError):h.save(ADMIN,PLAN,confirmed=True)
    assert tx[-1]=='rollback' and 'notify' not in tx


def test_roles_and_confirmation(tx):
    with pytest.raises(AccessDenied):h.preview(SimpleNamespace(role='LOKET'),DAY,'Hari libur')
    with pytest.raises(AccessDenied):h.save(SimpleNamespace(role='POLI'),PLAN,confirmed=True)
    with pytest.raises(ValueError):h.save(ADMIN,PLAN)
    assert not tx


def test_generator_skips_official_holiday():
    from app.services import routine_allocation_service as a
    result=a.build_preview((DAY,DAY+timedelta(days=1)),now=NOW,versions=(),masters=(),locations=(),
        room_clinics={},staff=(),periods=(),eligibility={},protected={DAY:('Hari libur resmi',)},existing=())
    assert [d.state for d in result]==['LIBUR','BELUM DIATUR']
    assert not result[0].shifts


def test_prepare_empty_date(monkeypatch):
    monkeypatch.setattr(single.management,'_authorized',lambda *a:None)
    monkeypatch.setattr(h.repo,'dates',lambda *a:{})
    monkeypatch.setattr(single.gen,'database_now',lambda c:NOW)
    monkeypatch.setattr(single.cal_repo,'read',lambda *a:([],[]))
    monkeypatch.setattr(h.repo,'day_blocked',lambda *a:False)
    monkeypatch.setattr(single.inputs,'day_overrides',lambda *a:[])
    monkeypatch.setattr(h.policies,'versions',lambda *a:[dict(id=1,effective_from=DAY)])
    monkeypatch.setattr(h.policies,'selections',lambda *a:[dict(weekday=DAY.isoweekday(),start_time=time(12))])
    monkeypatch.setattr(single.inputs,'shifts',lambda *a:[])
    monkeypatch.setattr(single.inputs,'weekly_demands',lambda *a:[])
    p=h._prepare(object(),ADMIN,DAY,'Hari libur')
    assert p.deadline==PLAN.deadline and not p.closures
    monkeypatch.setattr(h.repo,'day_blocked',lambda *a:True)
    with pytest.raises(ValueError,match='tiket'):h._prepare(object(),ADMIN,DAY,'Hari libur')
