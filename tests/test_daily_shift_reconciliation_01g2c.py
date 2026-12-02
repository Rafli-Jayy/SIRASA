from copy import deepcopy
from datetime import date, time, timedelta
from unittest.mock import Mock
import pytest
from app.session import UserSession
from app.utils.permissions import AccessDenied
from app.services import daily_shift_reconciliation_service as svc
from tools.reconcile_daily_shifts_01g2c import show

MON=date(2026,11,30)
TODAY=date(2026,11,25)
ADMIN=UserSession(1,'admin','Admin','ADMIN')


def assignment(id=61,day=MON,shift=1,status='TERJADWAL',role='LOKET'):
    return dict(id=id,user_id=3,work_date=day,shift_id=shift,duty_type=role,status=status,
                counter_id=1,clinic_id=None,room_id=None,station_id=None,replaces_assignment_id=None)


def master(id=1,start=time(7),end=time(12),active=True):
    return dict(id=id,name='Pagi',start_time=start,end_time=end,is_active=active)


def data():
    return dict(assignments=[assignment()],masters=[master()],periods=[],daily=[],overrides=[],sessions=[])


def existing(d):
    d['periods']=[dict(id=10,week_start=MON,week_end=MON+timedelta(days=6),status='DRAFT',published_from=None)]
    d['daily']=[dict(id=20,period_id=10,work_date=MON,shift_id=1,shift_index=None,start_time=time(7),end_time=time(12),status='TERBUKA')]
    return d


def build(d=None,today=TODAY):
    return svc.build_week(MON,data() if d is None else d,today)


def test_week_normalization():
    assert svc.normalize_weeks([MON+timedelta(days=8),MON+timedelta(days=2),MON])==(MON,MON+timedelta(days=7))

@pytest.mark.parametrize('days',[[],[MON+timedelta(weeks=i) for i in range(9)]])
def test_scope_limit(days):
    with pytest.raises(svc.ReconciliationError): svc.normalize_weeks(days)


def test_single_group():
    w=build(); assert not w.blockers and len(w.rows)==1 and w.rows[0].active_ids==(61,)
    assert svc.ReconciliationPlan((w,)).new_periods==1


def test_group_same_shift_multiple_roles_and_history():
    d=data(); d['assignments'] += [assignment(62,role='DOKTER',status='DIBATALKAN'),assignment(75)]
    d['overrides']=[dict(id=1,work_date=MON,shift_id=1,needed=0)]
    w=build(d); assert not w.blockers and len(w.rows)==1
    assert w.rows[0].active_ids==(61,75) and w.rows[0].history_ids==(62,)


def test_two_dates():
    d=data(); d['assignments'].append(assignment(65,MON+timedelta(days=4)))
    assert len(build(d).rows)==2


def test_empty_no_insert():
    d=data(); d['assignments']=[]; p=svc.ReconciliationPlan((build(d),))
    assert p.new_periods==p.new_shifts==0 and not p.blockers


def test_matching_existing_idempotent():
    p=svc.ReconciliationPlan((build(existing(data())),))
    assert not p.blockers and p.new_periods==p.new_shifts==0


def test_existing_period_missing_shift():
    d=existing(data()); d['daily']=[]; p=svc.ReconciliationPlan((build(d),))
    assert not p.blockers and p.new_periods==0 and p.new_shifts==1

@pytest.mark.parametrize('field,value',[('status','DITUTUP'),('shift_index',1),('start_time',time(8)),('period_id',99)])
def test_existing_conflict(field,value):
    d=existing(data()); d['daily'][0][field]=value
    assert build(d).blockers


def test_published_blocked():
    d=existing(data()); d['periods'][0]['status']='PUBLISHED'
    assert build(d).blockers


def test_extra_daily_blocked():
    d=existing(data()); d['daily'][0]['work_date']=MON+timedelta(days=1)
    assert build(d).blockers

@pytest.mark.parametrize('key',['overrides','sessions'])
def test_orphan_dependency(key):
    d=data(); d[key]=[dict(id=1,work_date=MON,shift_id=2)]
    assert build(d).blockers

@pytest.mark.parametrize('status',['DIGANTIKAN','DIBATALKAN'])
def test_history_only(status):
    d=data(); d['assignments'][0]['status']=status
    assert build(d).blockers


def test_legacy_role():
    d=data(); d['assignments'][0]['duty_type']='PENERBIT_TIKET'
    assert build(d).blockers


def test_past_no_snapshot():
    assert build(today=MON+timedelta(days=1)).blockers

@pytest.mark.parametrize('masters',[[],[master(active=False)],[master(start=time(13))]])
def test_invalid_master(masters):
    d=data(); d['masters']=masters
    assert build(d).blockers

@pytest.mark.parametrize('start,blocked',[(time(11),True),(time(12),True),(time(12,30),False)])
def test_gap(start,blocked):
    d=data(); d['masters'].append(master(2,start,time(17))); d['assignments'].append(assignment(62,shift=2))
    assert bool(build(d).blockers)==blocked


def test_fingerprint_detects_history_change():
    d=data(); d['assignments'].append(assignment(62,status='DIGANTIKAN')); before=build(d)
    d['assignments'][1]['user_id']=99; after=build(d)
    assert before.rows==after.rows and before!=after


def test_fingerprint_order_independent():
    d=data(); d['assignments'].append(assignment(62)); before=build(d)
    d['assignments'].reverse(); assert build(d)==before


def fake_repo(monkeypatch,d=None):
    r=Mock(); r.check_database.return_value=TODAY; r.account_status.return_value=('ADMIN',True)
    r.snapshot.return_value=data() if d is None else d
    r.insert_period.return_value=10; r.insert_daily.return_value=20
    monkeypatch.setattr(svc,'repo',r)
    # Empty independent neighboring duty/snapshot input for this isolated week.
    monkeypatch.setattr(svc,'read_neighbor_context',lambda c,b,e:((),()))
    return r


def test_preview_read_only(monkeypatch):
    r=fake_repo(monkeypatch); p=svc._preview_on_connection('conn',ADMIN,[MON])
    assert not p.blockers and r.method_calls[0][0]=='begin_read_only'
    r.insert_period.assert_not_called(); r.insert_daily.assert_not_called(); r.audit.assert_not_called()


def test_preview_role(monkeypatch):
    r=fake_repo(monkeypatch)
    with pytest.raises(AccessDenied): svc._preview_on_connection('conn',UserSession(2,'x','x','LOKET'),[MON])
    assert not r.method_calls


def test_account_recheck(monkeypatch):
    r=fake_repo(monkeypatch); r.account_status.return_value=('ADMIN',False)
    with pytest.raises(AccessDenied): svc._preview_on_connection('conn',ADMIN,[MON])
    r.snapshot.assert_not_called()


def test_apply_requires_confirmation():
    with pytest.raises(svc.ReconciliationError): svc.apply(ADMIN,svc.ReconciliationPlan((build(),)))


def test_apply_additive_and_audit(monkeypatch):
    r=fake_repo(monkeypatch); p=svc.ReconciliationPlan((build(),))
    out=svc._apply_on_connection('conn',ADMIN,p)
    assert out.period_ids==(10,) and out.daily_ids==(20,)
    assert r.method_calls[0][0]=='lock_reconciliation'
    assert r.audit.call_count==2; r.notify_admin.assert_called_once_with('conn')


def test_apply_noop(monkeypatch):
    d=existing(data()); r=fake_repo(monkeypatch,d)
    out=svc._apply_on_connection('conn',ADMIN,svc.ReconciliationPlan((build(d),)))
    assert out.period_ids==out.daily_ids==()
    r.insert_period.assert_not_called(); r.insert_daily.assert_not_called(); r.notify_admin.assert_not_called()


def test_stale_preview_no_write(monkeypatch):
    d=data(); d['assignments'][0]['user_id']=99; r=fake_repo(monkeypatch,d)
    with pytest.raises(svc.ReconciliationError): svc._apply_on_connection('conn',ADMIN,svc.ReconciliationPlan((build(),)))
    r.insert_period.assert_not_called()


def test_blocked_preview_no_lock(monkeypatch):
    r=fake_repo(monkeypatch); d=data(); d['masters']=[]
    with pytest.raises(svc.ReconciliationError): svc._apply_on_connection('conn',ADMIN,svc.ReconciliationPlan((build(d),)))
    assert not r.method_calls


def test_insert_failure_propagates(monkeypatch):
    r=fake_repo(monkeypatch); r.insert_daily.side_effect=RuntimeError('simulated failure')
    with pytest.raises(RuntimeError): svc._apply_on_connection('conn',ADMIN,svc.ReconciliationPlan((build(),)))
    r.notify_admin.assert_not_called()


def test_show_labels(capsys):
    show(svc.ReconciliationPlan((build(),)))
    out=capsys.readouterr().out
    assert 'USULAN DRAFT' in out and 'Indeks tetap NULL' in out and 'Aktif: [61]' in out
