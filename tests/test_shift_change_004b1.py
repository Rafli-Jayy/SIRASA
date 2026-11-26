from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
import pytest
from app.services import shift_change_service as svc
from app.services.schedule_calendar_service import CalendarShift
from app.services.scheduling_rules import WIB
from app.utils.permissions import AccessDenied

DAY = date(2026, 11, 26)


def shift(sid=4, did=8, start=time(17,30), end=time(21), status='TERBUKA', index=2):
    return CalendarShift(DAY, sid, did, index, 'Sore' if sid==4 else 'Siang', start, end, status, 'DRAFT', ())


def duty(**kw):
    return dict(id=90,shift_id=4,user_id=3,duty_type='LOKET',status='TERJADWAL',
                counter_id=1,clinic_id=None,room_id=None,role='LOKET',is_active=True,
                has_attendance=False) | kw


def data(**kw):
    return dict(now=datetime.combine(DAY,time(10),WIB),day=DAY,daily_id=8,start=time(18),end=time(21,30),
                shifts=[shift()],duties=[duty()],sessions=[],leave=[],
                locations=[dict(duty_type='LOKET',id=1,is_active=True)],eligibility={},
                masters=[dict(id=4,is_active=True)]) | kw


def test_valid():
    p=svc.evaluate(**data()); assert p.valid and p.assignment_ids==(90,) and p.index==2
    assert p.deadline.hour==14 and p.deadline.minute==30

@pytest.mark.parametrize('now,valid',[(time(14,30),True),(time(14,30,1),False)])
def test_h3(now,valid):
    assert svc.evaluate(**data(now=datetime.combine(DAY,now,WIB))).valid==valid


def test_earlier_new_deadline():
    assert not svc.evaluate(**data(start=time(16),now=datetime.combine(DAY,time(13,1),WIB))).valid

@pytest.mark.parametrize('start,end',[(time(6),time(21)),(time(18),time(22)),(time(18),'24:00')])
def test_rev006_wider_hours_valid(start,end):
    assert svc.evaluate(**data(start=start,end=end,now=datetime.combine(DAY,time(2),WIB))).valid


def test_noop_and_overnight():
    assert not svc.evaluate(**data(start=time(17,30),end=time(21))).valid
    with pytest.raises(ValueError):
        svc.evaluate(**data(start=time(23),end=time(1)))

@pytest.mark.parametrize('end,valid',[(time(17,30),True),(time(17,31),False),(time(18,1),False)])
def test_gap(end,valid):
    assert svc.evaluate(**data(shifts=[shift(),shift(2,7,time(12),end)])).valid==valid

@pytest.mark.parametrize('changes',[
    {'shifts':[shift(status='DITUTUP')]}, {'duties':[]},
    {'duties':[duty(has_attendance=True)]}, {'sessions':[dict(id=1,shift_id=4)]},
    {'duties':[duty(is_active=False)]}, {'duties':[duty(role='POLI')]},
    {'locations':[]}, {'masters':[]}, {'duties':[duty(),duty(id=91,shift_id=2)]},
    {'shifts':[shift(),shift(2,None,time(12),time(17))]},
    {'duties':[duty(duty_type='DOKTER',role='DOKTER',room_id=1)],
     'locations':[dict(duty_type='DOKTER',id=1,is_active=True)]},
])
def test_blocked(changes):
    assert not svc.evaluate(**data(**changes)).valid


def test_leave():
    l=dict(staff_user_id=3,starts_at=datetime.combine(DAY,time(19)),ends_at=datetime.combine(DAY,time(20)))
    assert not svc.evaluate(**data(leave=[l])).valid
    l['starts_at']=datetime.combine(DAY,time(21,30)); l['ends_at']+=timedelta(days=1)
    assert svc.evaluate(**data(leave=[l])).valid


def test_non_admin():
    with pytest.raises(AccessDenied):svc.preview(SimpleNamespace(role='LOKET'),DAY,8,time(18),time(21))


def test_invalid_identity():
    with pytest.raises(ValueError,match='tidak ditemukan'):svc.evaluate(**data(daily_id=100))


def test_preview_read_only(monkeypatch):
    from contextlib import contextmanager
    calls=[]
    @contextmanager
    def connect():
        yield object()
    monkeypatch.setattr(svc.management,'_connect',connect)
    monkeypatch.setattr(svc.inputs,'begin_read_only',lambda c:calls.append('read_only'))
    monkeypatch.setattr(svc.management,'_authorized',lambda c,s:calls.append('authorized'))
    monkeypatch.setattr(svc.generator,'database_now',lambda c:data()['now'])
    monkeypatch.setattr(svc.calendar_repo,'read',lambda *a:([],[]))
    monkeypatch.setattr(svc.calendar,'build_calendar',lambda *a:SimpleNamespace(shifts=(shift(),)))
    monkeypatch.setattr(svc.repo,'duties',lambda *a:[duty()])
    monkeypatch.setattr(svc.repo,'sessions',lambda *a:[])
    monkeypatch.setattr(svc.inputs,'unavailability',lambda *a:[])
    monkeypatch.setattr(svc.inputs,'locations',lambda *a:data()['locations'])
    monkeypatch.setattr(svc.generator,'doctor_room_eligibility',lambda *a:{})
    monkeypatch.setattr(svc.inputs,'shifts',lambda *a:data()['masters'])
    assert svc.preview(SimpleNamespace(role='ADMIN'),DAY,8,time(18),time(21,30)).valid
    assert calls==['read_only','authorized']
