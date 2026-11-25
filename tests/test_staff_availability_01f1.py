from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime,timedelta
from types import SimpleNamespace
import pytest
from app.services import staff_availability_service as s
from app.services.scheduling_rules import WIB,SchedulingRuleError
from app.utils.permissions import AccessDenied

ADMIN=SimpleNamespace(role='ADMIN',user_id=1)
NOW=datetime(2026,11,25,19,tzinfo=WIB)
START=datetime(2026,12,7,7)
END=datetime(2026,12,7,12)

@pytest.fixture
def db(monkeypatch):
    state=dict(staff=[dict(id=10,full_name='Dokter A',role='DOKTER',is_active=True),dict(id=4,full_name='Loket A',role='LOKET',is_active=False)],periods=[],affected=[],audit=[],notifications=0,locks=0,status=('ADMIN',True),now=NOW)
    @contextmanager
    def connect():
        old=deepcopy(state)
        try: yield object()
        except Exception:
            state.clear();state.update(old);raise
    monkeypatch.setattr(s,'_connect',connect)
    monkeypatch.setattr(s.inputs,'begin_read_only',lambda c:None)
    monkeypatch.setattr(s.inputs,'account_status',lambda c,u:state['status'])
    monkeypatch.setattr(s.gen,'database_now',lambda c:state['now'])
    monkeypatch.setattr(s.repo,'lock_changes',lambda c:state.update(locks=state['locks']+1))
    monkeypatch.setattr(s.repo,'staff',lambda c:deepcopy(state['staff']))
    monkeypatch.setattr(s.repo,'periods',lambda c,t:deepcopy([r for r in state['periods'] if r['ends_at']>t]))
    monkeypatch.setattr(s.repo,'affected',lambda *a:deepcopy(state['affected']))
    monkeypatch.setattr(s.repo,'overlaps',lambda c,u,a,b:[r for r in state['periods'] if r['staff_user_id']==u and r['revoked_at'] is None and r['starts_at']<b and r['ends_at']>a])
    def insert(c,u,a,b,actor):
        pid=len(state['periods'])+1
        state['periods'].append(dict(id=pid,staff_user_id=u,starts_at=a,ends_at=b,revoked_at=None,recorded_at=NOW,full_name='Dokter A',role='DOKTER'))
        return pid
    def revoke(c,pid,actor):
        next(r for r in state['periods'] if r['id']==pid)['revoked_at']=NOW
    monkeypatch.setattr(s.repo,'insert_period',insert)
    monkeypatch.setattr(s.repo,'revoke_period',revoke)
    monkeypatch.setattr(s.repo,'audit',lambda c,*a:state['audit'].append(a))
    monkeypatch.setattr(s.pub,'notify_admin',lambda c:state.update(notifications=state['notifications']+1))
    return state


def preview(start=START,end=END,uid=10):return s.preview(ADMIN,uid,start,end)
def record(plan=None,**kw):
    args={'reason':'Keperluan pribadi','confirmed':True};args.update(kw)
    return s.record(ADMIN,plan if plan is not None else preview(),**args)


def test_readonly(db):
    assert s.snapshot(ADMIN)['staff']==db['staff']
    assert preview().blockers==()
    assert not db['locks'] and not db['periods']


def test_wrong_role(db):
    with pytest.raises(AccessDenied):s.preview(SimpleNamespace(role='POLI',user_id=1),10,START,END)


def test_inactive_admin(db):
    plan=preview();db['status']=('ADMIN',False)
    with pytest.raises(AccessDenied):record(plan)


@pytest.mark.parametrize('uid',[0,True,4,99])
def test_invalid_staff(db,uid):
    with pytest.raises(s.AvailabilityError):preview(uid=uid)


@pytest.mark.parametrize('a,b',[(START,START),(END,START),(START,START+timedelta(days=32)),(START.replace(tzinfo=WIB),END)])
def test_invalid_range(db,a,b):
    with pytest.raises(s.AvailabilityError):preview(a,b)


def test_h1_calendar(db):
    assert preview(datetime(2026,11,26,0),datetime(2026,11,26,7)).blockers==()
    with pytest.raises(SchedulingRuleError):preview(datetime(2026,11,25,21),datetime(2026,11,25,22))


def test_h1_changes_after_preview(db):
    plan=preview();db['now']=START.replace(tzinfo=WIB)
    with pytest.raises(SchedulingRuleError):record(plan)
    assert not db['periods']


def test_record(db):
    assert record()==1
    assert len(db['periods'])==1 and len(db['audit'])==1 and db['notifications']==1


def test_confirm_required(db):
    with pytest.raises(s.AvailabilityError):record(confirmed=False)
    assert not db['periods']


@pytest.mark.parametrize('reason',['', '  a ', 'x'*201, None])
def test_invalid_reason(db,reason):
    with pytest.raises(s.AvailabilityError):record(reason=reason)


def test_existing_duty_blocks(db):
    db['affected']=[{'id':68}];p=preview()
    assert p.affected==(68,) and p.blockers
    with pytest.raises(s.AvailabilityError,match='68'):record(p)
    assert not db['periods']


def test_stale_duty_blocks(db):
    p=preview();db['affected']=[{'id':68}]
    with pytest.raises(s.AvailabilityError,match='berubah'):record(p)


def test_overlap_and_boundary(db):
    record();assert preview().overlaps==(1,)
    with pytest.raises(s.AvailabilityError,match='bertumpang'):record()
    assert preview(END,END+timedelta(hours=1)).overlaps==()


def test_revoke(db):
    record();row=s.snapshot(ADMIN)['periods'][0]
    s.revoke(ADMIN,row,'Izin dibatalkan',confirmed=True)
    assert db['periods'][0]['revoked_at'] is not None and preview().overlaps==()
    assert len(db['audit'])==2 and db['notifications']==2
    with pytest.raises(s.AvailabilityError):s.revoke(ADMIN,row,'Izin dibatalkan',confirmed=True)


def test_revoke_started(db):
    record();row=s.snapshot(ADMIN)['periods'][0];db['now']=START.replace(tzinfo=WIB)
    with pytest.raises(SchedulingRuleError):s.revoke(ADMIN,row,'Izin dibatalkan',confirmed=True)
    assert db['periods'][0]['revoked_at'] is None


def test_rollback_audit(db,monkeypatch):
    def fail(*args):raise RuntimeError('audit failure')
    monkeypatch.setattr(s.repo,'audit',fail)
    with pytest.raises(RuntimeError):record()
    assert not db['periods'] and not db['notifications']
