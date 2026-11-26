from contextlib import contextmanager
from dataclasses import replace
from datetime import time
from types import SimpleNamespace
from pathlib import Path
import pytest
from app.services import shift_time_edit_service as svc
from app.services import shift_change_service as base
from app.utils.permissions import AccessDenied
from test_shift_change_004b1 import data

ADMIN=SimpleNamespace(role='ADMIN',user_id=1)


def plan():
    return svc.Plan(base.evaluate(**data()), ((('id',90),),), ())


def setup_save(monkeypatch, fresh=None, fail=None):
    p=plan(); events=[]
    @contextmanager
    def connect():
        events.append('begin')
        try:yield object()
        except Exception:
            events.append('rollback');raise
        else:events.append('commit')
    monkeypatch.setattr(base.management,'_connect',connect)
    monkeypatch.setattr(svc.repo,'lock',lambda c:events.append('lock'))
    monkeypatch.setattr(svc,'_prepare',lambda *args: (events.append('recheck'),fresh if fresh is not None else p)[1])
    monkeypatch.setattr(svc.repo,'update_time',lambda c,i:events.append(('update',i.daily_id,i.old,i.new)))
    def audit(*args):
        events.append('audit')
        if fail:raise RuntimeError('audit failed')
    monkeypatch.setattr(base.management.repo,'audit',audit)
    monkeypatch.setattr(base.generator,'database_now',lambda c:data()['now'])
    monkeypatch.setattr(base.management.pub,'notify_admin',lambda c:events.append('notify'))
    return p,events


def test_save_atomic_order(monkeypatch):
    p,e=setup_save(monkeypatch)
    assert svc.save(ADMIN,p,confirmed=True)==p.impact.daily_id
    assert e==['begin','lock','recheck',('update',p.impact.daily_id,p.impact.old,p.impact.new),'audit','notify','commit']


def test_stale_plan(monkeypatch):
    p,e=setup_save(monkeypatch,replace(plan(),duties=((('id',91),),)))
    with pytest.raises(ValueError,match='berubah'):svc.save(ADMIN,p,confirmed=True)
    assert e==['begin','lock','recheck','rollback']


def test_failed_audit_rolls_back(monkeypatch):
    p,e=setup_save(monkeypatch,fail=True)
    with pytest.raises(RuntimeError):svc.save(ADMIN,p,confirmed=True)
    assert e[-1]=='rollback' and 'notify' not in e and 'commit' not in e


def test_cutoff_recheck(monkeypatch):
    from datetime import timedelta
    p,e=setup_save(monkeypatch)
    monkeypatch.setattr(base.generator,'database_now',lambda c:p.impact.deadline+timedelta(seconds=1))
    with pytest.raises(ValueError):svc.save(ADMIN,p,confirmed=True)
    assert e[-1]=='rollback' and 'notify' not in e

@pytest.mark.parametrize('who,confirmed,error',[(ADMIN,False,ValueError),(SimpleNamespace(role='LOKET'),True,AccessDenied)])
def test_role_confirmation(monkeypatch,who,confirmed,error):
    p,e=setup_save(monkeypatch)
    with pytest.raises(error):svc.save(who,p,confirmed=confirmed)
    assert e==[]


def test_invalid_plan(monkeypatch):
    p,e=setup_save(monkeypatch)
    with pytest.raises(ValueError):svc.save(ADMIN,replace(p,blockers=('Tiket',)),confirmed=True)
    assert e==[]

@pytest.mark.parametrize('source,db',[(False,True),(True,False)])
def test_missing_gate(monkeypatch,source,db):
    monkeypatch.setattr(base.management,'_authorized',lambda *a:None)
    monkeypatch.setattr(svc.repo,'source_ready',lambda:source)
    monkeypatch.setattr(svc.repo,'database_ready',lambda c:db)
    with pytest.raises(ValueError,match='dinonaktifkan'):
        svc._prepare(object(),ADMIN,data()['day'],8,time(18),time(21))


def test_update_query_only_daily_row():
    class Cursor:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def execute(self,sql,args):self.sql=sql;self.args=args
        def fetchone(self):return (8,)
    cur=Cursor();conn=SimpleNamespace(cursor=lambda:cur)
    i=plan().impact;svc.repo.update_time(conn,i)
    assert 'UPDATE sirasa.daily_shifts SET start_time=%s::time,end_time=%s::time' in cur.sql
    assert 'shift_index IS NOT DISTINCT FROM %s' in cur.sql
    assert cur.args==(i.new.start_time.isoformat(),i.new.end_time.isoformat(),i.daily_id,i.day,i.shift_id,i.old.start_time.isoformat(),i.old.end_time.isoformat(),i.index)
    cur.fetchone=lambda:None
    with pytest.raises(ValueError):svc.repo.update_time(conn,i)


def test_missing_reader_files(tmp_path,monkeypatch):
    monkeypatch.setattr(svc.repo,'__file__',str(tmp_path/'shift_time_edit_repo.py'))
    assert not svc.repo.source_ready()
    for n,c in svc.repo.READERS.items():
        (tmp_path/(n+'.py')).write_text('JOIN LATERAL sirasa.effective_shift_window_004b3(\n'*c)
    assert svc.repo.source_ready()
    (tmp_path/'staff_availability_repo.py').write_text('JOIN sirasa.shifts')
    assert not svc.repo.source_ready()
