from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
import pytest
from app.services import shift_closure_service as svc
from app.services.schedule_calendar_service import CalendarShift
from app.services.scheduling_rules import WIB
from app.utils.permissions import AccessDenied

DAY=date(2026,12,2)
ADMIN=SimpleNamespace(role='ADMIN',user_id=1)
SHIFT=CalendarShift(DAY,2,99,1,'Siang',time(12),time(17),'TERBUKA','PUBLISHED',())
NOW=datetime.combine(DAY,time(9),WIB)

def duty(**changes):
    return dict(id=10,shift_id=2,user_id=8,duty_type='LOKET',status='TERJADWAL',
                counter_id=5,clinic_id=None,room_id=None,has_attendance=False)|changes

def weekly(**changes):
    return dict(shift_id=2,weekday=DAY.isoweekday(),valid_from=DAY-timedelta(days=7),
                valid_until=None,duty_type='POLI',clinic_id=3,counter_id=None,room_id=None,needed=1)|changes

def override(**changes):
    return dict(id=41,shift_id=2,service_date=DAY,duty_type='LOKET',counter_id=5,clinic_id=None,room_id=None,needed=1)|changes

def plan(**changes):
    return svc.evaluate(**(dict(now=NOW,day=DAY,daily_id=99,shifts=[SHIFT],duties=[duty()],
        weekly=[weekly()],overrides=[override()],masters=[dict(id=2,start_time=time(12),end_time=time(17))],
        patient_blockers=(False,False),reason='Perawatan fasilitas')|changes))


def test_preview_does_not_write_and_includes_all_effective_slots():
    p=plan(); assert p.assignment_ids==(10,)
    assert p.slots==(svc.Slot('LOKET',5,41,1),svc.Slot('POLI',3,None,None))
    assert p.shift.index==1

@pytest.mark.parametrize('changes',[
    dict(now=NOW+timedelta(seconds=1)),dict(daily_id=123),dict(day=DAY+timedelta(days=1)),
    dict(shifts=[replace(SHIFT,status='DITUTUP')]),dict(shifts=[replace(SHIFT,daily_id=None)]),
    dict(patient_blockers=(True,False)),dict(patient_blockers=(False,True)),
    dict(duties=[duty(has_attendance=True)]),dict(duties=[duty(status='DIGANTIKAN',has_attendance=True)]),
    dict(duties=[duty(duty_type='PENERBIT_TIKET')]),dict(masters=[]),
    dict(masters=[dict(id=2,start_time=time(13),end_time=time(17))]),
    dict(reason='  '),dict(reason='x'*151),dict(reason='a\nb'),
    dict(overrides=[override(),override(id=42)]),dict(duties=[],weekly=[],overrides=[]),
])
def test_blocks(changes):
    with pytest.raises(ValueError): plan(**changes)


def test_filters_other_dates_shifts_and_weekdays():
    p=plan(weekly=[weekly(),weekly(shift_id=9),weekly(weekday=1),weekly(valid_from=DAY+timedelta(days=1))],
           overrides=[override(),override(id=99,shift_id=9),override(id=98,service_date=DAY-timedelta(days=1))])
    assert p.slots==plan().slots


def test_already_zero_and_historical_duty():
    p=plan(duties=[duty(),duty(id=11,status='DIBATALKAN',counter_id=6)],overrides=[override(needed=0)])
    assert p.assignment_ids==(10,) and p.slots[0].old_needed==0
    assert all(x.location_id!=6 for x in p.slots)


def test_non_admin_and_confirmation():
    with pytest.raises(AccessDenied):svc.preview(SimpleNamespace(role='POLI'),DAY,99,'Valid')
    with pytest.raises(AccessDenied):svc.save(SimpleNamespace(role='LOKET'),plan(),confirmed=True)
    with pytest.raises(ValueError):svc.save(ADMIN,plan())


@pytest.fixture
def tx(monkeypatch):
    events=[]
    @contextmanager
    def connect():
        events.append('begin')
        try:
            yield object()
        except Exception:
            events.append('rollback');raise
        else:
            events.append('commit')
    monkeypatch.setattr(svc.management,'_connect',connect)
    monkeypatch.setattr(svc.repo,'lock',lambda c:events.append('lock'))
    monkeypatch.setattr(svc,'_prepare',lambda *a:plan())
    monkeypatch.setattr(svc.repo,'zero_need',lambda c,*a:events.append(('zero',a)) or 41)
    monkeypatch.setattr(svc.repo,'cancel_duty',lambda c,*a:events.append(('cancel',a)))
    monkeypatch.setattr(svc.repo,'close_daily',lambda c,*a:events.append(('close',a)))
    monkeypatch.setattr(svc.management.repo,'audit',lambda c,*a:events.append(('audit',a)))
    monkeypatch.setattr(svc.gen,'database_now',lambda c:NOW)
    monkeypatch.setattr(svc.management.pub,'notify_admin',lambda c:events.append('notify'))
    monkeypatch.setattr(svc.inputs,'begin_read_only',lambda c:events.append('read_only'))
    return events


def test_preview_reads_only(tx):
    assert svc.preview(ADMIN,DAY,99,'Perawatan fasilitas')==plan()
    assert tx==['begin','read_only','commit']


def test_atomic_save(tx):
    assert svc.save(ADMIN,plan(),confirmed=True)==1
    assert tx[:2]==['begin','lock'] and tx[-2:]==['notify','commit']
    writes=[x for x in tx if isinstance(x,tuple)]
    assert [x[0] for x in writes]==['zero','audit','zero','audit','cancel','audit','close','audit']
    assert writes[-2]==('close',(DAY,99,2))
    assert writes[4][1][:3]==(DAY,2,10)


def test_changed_preview_no_write(tx,monkeypatch):
    monkeypatch.setattr(svc,'_prepare',lambda *a:plan(duties=[duty(id=11)]))
    with pytest.raises(ValueError,match='berubah'):svc.save(ADMIN,plan(),confirmed=True)
    assert tx==['begin','lock','rollback']


def test_cutoff_rechecked_after_write(tx,monkeypatch):
    monkeypatch.setattr(svc.gen,'database_now',lambda c:NOW+timedelta(seconds=1))
    with pytest.raises(ValueError):svc.save(ADMIN,plan(),confirmed=True)
    assert tx[-1]=='rollback' and 'notify' not in tx


def test_db_error_rollback(tx,monkeypatch):
    def fail(*args):raise RuntimeError('DB error')
    monkeypatch.setattr(svc.repo,'close_daily',fail)
    with pytest.raises(RuntimeError):svc.save(ADMIN,plan(),confirmed=True)
    assert tx[-1]=='rollback' and 'notify' not in tx


def test_prepare_queries_exact_target(monkeypatch):
    daily=dict(id=99,work_date=DAY,shift_id=2,shift_index=1,name='Siang',start_time=time(12),end_time=time(17),status='TERBUKA',period_status='PUBLISHED')
    monkeypatch.setattr(svc.management,'_authorized',lambda *a:None)
    monkeypatch.setattr(svc.gen,'database_now',lambda c:NOW)
    monkeypatch.setattr(svc.cal_repo,'read',lambda c,a,b:([daily],[]))
    monkeypatch.setattr(svc.repo,'duties',lambda c,day,sid:[duty()] if (day,sid)==(DAY,2) else [])
    monkeypatch.setattr(svc.inputs,'weekly_demands',lambda *a:[weekly()])
    monkeypatch.setattr(svc.inputs,'day_overrides',lambda *a:[override()])
    monkeypatch.setattr(svc.inputs,'shifts',lambda *a:[dict(id=2,start_time=time(12),end_time=time(17))])
    monkeypatch.setattr(svc.repo,'patient_blockers',lambda c,day,sid:(False,False))
    assert svc._prepare(object(),ADMIN,DAY,99,'Perawatan fasilitas')==plan()
