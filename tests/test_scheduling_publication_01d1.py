from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
import sys
import pytest

from app.services import scheduling_publication_service as svc
from app.repositories import scheduling_publication_repo as repo
from app.services.scheduling_rules import SchedulingRuleError
from app.utils.permissions import AccessDenied
from app.session import UserSession
from test_scheduling_generator_01c import ADMIN, MON, NOW, slot, run, duty


@pytest.fixture
def pipeline(monkeypatch):
    """Mock transaction; no real PostgreSQL or credentials."""
    plan = run(slot(),slot(loc=2))
    events = []
    conn = object()
    monkeypatch.setattr(repo,'lock_publication',lambda c: events.append('lock'))
    monkeypatch.setattr(svc.generator_repo,'existing_assignments',lambda c,b,e: ())
    monkeypatch.setattr(svc.generator_repo,'stored_windows',lambda c,b,e: ())
    # supply real begin/end properties for snapshot
    monkeypatch.setattr(svc,'_load_week_snapshot',lambda c,s,d: events.append('snapshot') or SimpleNamespace(begin=plan.begin,end=plan.end,slots=tuple(p.slot for p in plan.slots)))
    monkeypatch.setattr(svc.generator_repo,'database_now',lambda c: NOW)
    monkeypatch.setattr(svc,'build_schedule_preview',lambda *a,**k: plan)
    def insert(c,**kwargs):
        events.append(('insert', kwargs))
        return 100+sum(isinstance(e,tuple) and e[0]=='insert' for e in events)
    monkeypatch.setattr(repo,'insert_assignment',insert)
    monkeypatch.setattr(repo,'log_assignment',lambda c,a,i: events.append(('audit',a,i)))
    monkeypatch.setattr(repo,'notify_admin',lambda c: events.append('notify'))
    return conn,plan,events


def test_valid_plan():
    assert not svc.publication_blockers(run(slot()))


@pytest.mark.parametrize('state',['KURANG','TERBLOKIR','REVIEW','UNKNOWN'])
def test_blocker_prevents_partial_batch(state):
    p=run(slot(),slot(loc=2))
    p=replace(p,slots=(p.slots[0],replace(p.slots[1],state=state,proposed_ids=())))
    assert svc.publication_blockers(p)


def test_empty_or_already_filled():
    assert svc.publication_blockers(run())
    s=slot()
    assert svc.publication_blockers(run(s,existing=[duty(s,2)]))


def test_past_and_closed_no_new_assignment():
    p=run(slot(),slot(loc=2,needed=0))
    assert not svc.publication_blockers(p)


def test_outside_effective_existing_requires_review():
    assert svc.publication_blockers(run(slot(),existing=[duty(slot(loc=3),2)]))


def test_doctor_with_mapping_can_be_previewed_for_publication():
    p=run(slot(role='DOKTER'),mapping={1:[2]})
    assert not svc.publication_blockers(p)


def test_role_and_confirmation_before_connection():
    p=run(slot())
    with pytest.raises(AccessDenied): svc.publish_week(UserSession(2,'l','l','LOKET'),p,confirmed=True)
    with pytest.raises(svc.PublicationError): svc.publish_week(ADMIN,p)


def test_blocked_never_takes_lock(pipeline):
    conn,plan,events=pipeline
    with pytest.raises(svc.PublicationError): svc._publish_on_connection(conn,ADMIN,run(slot(blockers=('invalid',))))
    assert events==[]


def test_stale_preview_never_writes(pipeline,monkeypatch):
    conn,plan,events=pipeline
    monkeypatch.setattr(svc,'build_schedule_preview',lambda *a,**k: run(slot()))
    with pytest.raises(svc.PublicationError,match='berubah'): svc._publish_on_connection(conn,ADMIN,plan)
    assert events==['lock','snapshot']


def test_atomic_sequence(pipeline):
    conn,plan,events=pipeline
    result=svc._publish_on_connection(conn,ADMIN,plan)
    assert result.assignment_ids==(101,102)
    assert events[:2]==['lock','snapshot'] and events[-1]=='notify'
    assert [e[0] for e in events if isinstance(e,tuple)]==['insert','audit','insert','audit']
    assert events[2][1]['actor_id']==ADMIN.user_id


def test_deadline_crossed_no_success(pipeline,monkeypatch):
    conn,plan,events=pipeline
    times=iter([NOW,NOW,NOW,plan.slots[0].slot.window.starts_at-timedelta(hours=2)])
    monkeypatch.setattr(svc.generator_repo,'database_now',lambda c: next(times))
    with pytest.raises(SchedulingRuleError): svc._publish_on_connection(conn,ADMIN,plan)


def test_public_service_context_exit_rollback_on_error(pipeline,monkeypatch):
    conn,plan,events=pipeline
    class Connection:
        def __enter__(self): return conn
        def __exit__(self,exc_type,*_): events.append('rollback' if exc_type else 'commit')
    monkeypatch.setitem(sys.modules,'app.config',SimpleNamespace(load_settings=lambda: None))
    monkeypatch.setitem(sys.modules,'app.db',SimpleNamespace(open_connection=lambda _: Connection()))
    def fail(*a,**k): raise RuntimeError('audit failed')
    monkeypatch.setattr(repo,'log_assignment',fail)
    with pytest.raises(RuntimeError): svc.publish_week(ADMIN,plan,confirmed=True)
    assert events[-1]=='rollback'


def test_public_service_context_commit(pipeline,monkeypatch):
    conn,plan,events=pipeline
    class Connection:
        def __enter__(self): return conn
        def __exit__(self,exc_type,*_): events.append('rollback' if exc_type else 'commit')
    monkeypatch.setitem(sys.modules,'app.config',SimpleNamespace(load_settings=lambda: None))
    monkeypatch.setitem(sys.modules,'app.db',SimpleNamespace(open_connection=lambda _: Connection()))
    assert svc.publish_week(ADMIN,plan,confirmed=True).assignment_ids==(101,102)
    assert events[-1]=='commit'


def test_repo_queries_and_parameterization():
    calls=[]
    class Cursor:
        def __enter__(self): return self
        def __exit__(self,*a): return False
        def execute(self,sql,params=()): calls.append((' '.join(sql.split()),params))
        def fetchone(self): return (42,)
    class Conn:
        def cursor(self): return Cursor()
    conn=Conn(); repo.lock_publication(conn)
    assert 'SHARE ROW EXCLUSIVE' in calls[2][0]
    assert 'staff_unavailability' in calls[3][0]
    assert repo.insert_assignment(conn,user_id=2,day=MON,shift_id=1,role='LOKET',location_id=1,actor_id=1)==42
    assert calls[-1][1]==(2,MON,1,'LOKET',1,None,None,1)
    repo.insert_assignment(conn,user_id=7,day=MON,shift_id=1,role='POLI',location_id=3,actor_id=1)
    assert calls[-1][1]==(7,MON,1,'POLI',None,3,None,1)
    repo.insert_assignment(conn,user_id=10,day=MON,shift_id=1,role='DOKTER',location_id=1,actor_id=1)
    assert calls[-1][1]==(10,MON,1,'DOKTER',None,None,1,1)
    with pytest.raises(ValueError): repo.insert_assignment(conn,user_id=1,day=MON,shift_id=1,role='ADMIN',location_id=1,actor_id=1)
    repo.log_assignment(conn,1,42); repo.notify_admin(conn)
    assert calls[-1][1]==('sirasa_ui_v1','ADMIN')
    assert not any(q.startswith(('DELETE','UPDATE','TRUNCATE','DROP','ALTER')) for q,_ in calls)
