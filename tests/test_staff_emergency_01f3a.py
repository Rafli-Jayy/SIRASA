from datetime import datetime, timedelta
from dataclasses import replace
from types import SimpleNamespace
import asyncio
import pytest
from test_staff_replacement_01f2a import db, ui, ADMIN, START, END, DAY
from app.services import staff_emergency_service as e
from app.services import staff_replacement_service as s
from app.services.scheduling_rules import WIB, SchedulingRuleError
from app.utils.permissions import AccessDenied

NOW = START.replace(tzinfo=WIB) - timedelta(minutes=20)

@pytest.fixture
def emergency_db(db):
    db['now'] = NOW
    return db


def preview():
    return e.preview(ADMIN, 68, 'Uji darurat')


def test_preview(emergency_db):
    p = preview(); assert p.resolution.assignment_id == 68
    assert (p.resolution.leave.start, p.resolution.leave.end) == (START, END)
    assert [c.user_id for c in p.resolution.candidates] == [11,12]
    assert not emergency_db['writes']


def test_options(emergency_db):
    assert e.options(ADMIN)[0][0] == 68
    emergency_db['now'] = START.replace(tzinfo=WIB)
    assert e.options(ADMIN) == ()


@pytest.mark.parametrize('offset',[timedelta(days=-1), timedelta(minutes=20), timedelta(hours=6)])
def test_time_guard(emergency_db,offset):
    emergency_db['now'] = NOW + offset
    with pytest.raises(s.leave.AvailabilityError,match='hari ini sebelum shift'): preview()
    assert not emergency_db['writes']


@pytest.mark.parametrize('field',['has_attendance','has_session'])
def test_history(emergency_db,field):
    emergency_db['old'][field]=True
    with pytest.raises(s.leave.AvailabilityError,match='check-in'): preview()


def test_open_attendance(emergency_db):
    emergency_db['open']={10}
    with pytest.raises(s.leave.AvailabilityError,match='kehadiran terbuka'): preview()


@pytest.mark.parametrize('field,value',[('affected',[68,69]),('overlap',[1])])
def test_ambiguous(emergency_db,field,value):
    emergency_db[field]=value
    with pytest.raises(s.leave.AvailabilityError,match='tidak tunggal'): preview()


def test_inactive(emergency_db):
    emergency_db['staff'][0]['is_active']=False
    with pytest.raises(s.leave.AvailabilityError,match='Role atau status'): preview()


def test_multi_shift(emergency_db):
    emergency_db['others']=[dict(emergency_db['old'],id=69,shift_id=2,room_id=4)]
    with pytest.raises(s.leave.AvailabilityError,match='multi-shift'): preview()


def test_normal_path_not_bypassed(emergency_db):
    with pytest.raises(SchedulingRuleError): s.preview(ADMIN,10,START,END)


def test_replacement(emergency_db):
    r=e.apply(ADMIN,preview(),replacement_id=11,confirmed=True)
    assert (r.period_id,r.replacement_id,r.override_id)==(3,75,None)
    assert emergency_db['old']['status']=='DIGANTIKAN'
    audit=next(w[1][-1] for w in emergency_db['writes'] if w[0]=='audit_leave')
    assert audit['mode']=='DARURAT_SEBELUM_SHIFT'
    assert emergency_db['writes'][-1]==('notify',)


def test_closure(emergency_db):
    emergency_db['qualified']={3:{10}}
    r=e.apply(ADMIN,preview(),close=True,confirmed=True)
    assert r.override_id==6 and emergency_db['old']['status']=='DIBATALKAN'


def test_closure_not_if_candidate(emergency_db):
    with pytest.raises(s.leave.AvailabilityError,match='Penutupan'):e.apply(ADMIN,preview(),close=True,confirmed=True)
    assert not emergency_db['writes']


def test_confirm_required(emergency_db):
    with pytest.raises(s.leave.AvailabilityError,match='konfirmasi'):e.apply(ADMIN,preview(),replacement_id=11)
    assert not emergency_db['writes']


def test_invalid_reason(emergency_db):
    with pytest.raises(s.leave.AvailabilityError,match='Alasan'):e.preview(ADMIN,68,' ')


def test_role(emergency_db):
    with pytest.raises(AccessDenied):e.preview(SimpleNamespace(user_id=10,role='DOKTER'),68,'Uji darurat')


def test_stale(emergency_db):
    p=preview();emergency_db['qualified']={3:{10,12}}
    with pytest.raises(s.leave.AvailabilityError,match='Data berubah'):e.apply(ADMIN,p,replacement_id=11,confirmed=True)
    assert not emergency_db['writes']


def test_clock_crosses_during_write(emergency_db,monkeypatch):
    p=preview(); orig=e.availability_repo.insert_period
    def insert(*a):
        result=orig(*a); emergency_db['now']=START.replace(tzinfo=WIB);return result
    monkeypatch.setattr(e.availability_repo,'insert_period',insert)
    with pytest.raises(s.leave.AvailabilityError,match='sebelum shift'):e.apply(ADMIN,p,replacement_id=11,confirmed=True)
    assert not emergency_db['writes'] and emergency_db['old']['status']=='TERJADWAL'


def test_audit_failure_rolls_back(emergency_db,monkeypatch):
    p=preview()
    def fail(*a):raise RuntimeError('audit failed')
    monkeypatch.setattr(e.availability_repo,'audit',fail)
    with pytest.raises(RuntimeError):e.apply(ADMIN,p,replacement_id=11,confirmed=True)
    assert not emergency_db['writes'] and emergency_db['old']['status']=='TERJADWAL'


@pytest.mark.parametrize('actions,expected', [(['best','back'],False),(['best','save'],True)])
def test_ui_confirmation(emergency_db,ui,actions,expected):
    p=preview(); messages=[]
    class View:
        async def menu(self,page):
            assert 'DARURAT' in page.title
            action=actions.pop(0);assert action in dict(page.choices);return action
    async def message(*a,**k):messages.append(a)
    c=ui.StaffAvailabilityController(SimpleNamespace(session=ADMIN,view=View(),message=message))
    asyncio.run(c.resolve_single(p.resolution,p.reason,emergency_plan=p))
    assert bool(emergency_db['writes']) is expected
    assert bool(messages) is expected


def test_ui_no_assignment(emergency_db,ui):
    emergency_db['now']=START.replace(tzinfo=WIB)
    class View:
        async def menu(self,page):
            assert page.title=='KETIDAKTERSEDIAAN DARURAT'
            assert page.choices==[ui.BACK]
            return 'back'
        async def form(self,*a):raise AssertionError('No input expected')
    c=ui.StaffAvailabilityController(SimpleNamespace(session=ADMIN,view=View()))
    asyncio.run(c.emergency())
    assert not emergency_db['writes']


def test_inactive_admin(emergency_db):
    emergency_db['status']=('ADMIN',False)
    with pytest.raises(AccessDenied):preview()
    assert not emergency_db['writes']


def test_late_checkin_after_preview(emergency_db):
    p=preview();emergency_db['old']['has_attendance']=True
    with pytest.raises(s.leave.AvailabilityError,match='check-in'):
        e.apply(ADMIN,p,replacement_id=11,confirmed=True)
    assert not emergency_db['writes']
