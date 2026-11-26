from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from datetime import date, datetime, time
from types import SimpleNamespace
import pytest
from app.services import routine_policy_service as p
from app.services.scheduling_rules import WIB
from app.utils.permissions import AccessDenied

ADMIN=SimpleNamespace(role='ADMIN',user_id=1)
LOKET=SimpleNamespace(role='LOKET',user_id=3)
DAY=date(2026,11,30)
SELECT={1:[1,2],6:[1]}

@pytest.fixture
def db(monkeypatch):
    s=dict(now=datetime(2026,11,25,18,tzinfo=WIB),status=('ADMIN',True),versions=[],rows=[],writes=[],fail=None,
           masters=[dict(id=1,name='Pagi',start_time=time(7),end_time=time(12),is_active=True),
                    dict(id=2,name='Siang',start_time=time(12,30),end_time=time(17),is_active=True)])
    @contextmanager
    def connect():
        original=deepcopy(s)
        try: yield object()
        except Exception:
            s.clear();s.update(original);raise
    monkeypatch.setattr(p.management,'_connect',connect)
    monkeypatch.setattr(p.inputs,'begin_read_only',lambda c:None)
    monkeypatch.setattr(p.inputs,'account_status',lambda c,u:s['status'])
    monkeypatch.setattr(p.gen,'database_now',lambda c:s['now'])
    monkeypatch.setattr(p.inputs,'shifts',lambda c:deepcopy(s['masters']))
    monkeypatch.setattr(p.repo,'versions',lambda c:deepcopy(sorted(s['versions'],key=lambda v:v['effective_from'],reverse=True)))
    monkeypatch.setattr(p.repo,'lock_policies',lambda c:s['writes'].append('lock'))
    def insert(c,day,actor):
        pid=len(s['versions'])+1
        s['versions'].append(dict(id=pid,effective_from=day,created_by=actor));s['writes'].append('version');return pid
    def row(c,pid,r):
        if s['fail']=='row': raise RuntimeError('simulated failure')
        s['rows'].append((pid,r));s['writes'].append('row')
    def seal(c,pid):
        if s['fail']=='seal': raise RuntimeError('simulated failure')
        s['writes'].append('seal')
    monkeypatch.setattr(p.repo,'insert_version',insert)
    monkeypatch.setattr(p.repo,'insert_selection',row)
    monkeypatch.setattr(p.repo,'seal',seal)
    monkeypatch.setattr(p.config_repo,'audit',lambda *a:s['writes'].append('audit'))
    monkeypatch.setattr(p.pub,'notify_admin',lambda c:s['writes'].append('notify'))
    monkeypatch.setattr(p.repo,'selections',lambda c,pid:[dict(weekday=r.weekday,shift_id=r.shift_id,name=r.name,start_time=r.start,end_time=r.end) for i,r in s['rows'] if i==pid])
    return s


def preview(): return p.preview(ADMIN,DAY,SELECT)

def test_preview(db):
    plan=preview();assert len(plan.rows)==3 and plan.latest_version is None and db['writes']==[]
    assert [r.weekday for r in plan.rows]==[1,1,6]

def test_save(db):
    assert p.save(ADMIN,preview(),confirmed=True)==1
    assert db['writes']==['lock','version','row','row','row','seal','audit','notify']
    assert len(db['rows'])==3

def test_no_confirmation(db):
    with pytest.raises(p.RoutinePolicyError): p.save(ADMIN,preview())
    assert not db['writes']

@pytest.mark.parametrize('method,args',[(p.snapshot,()),(p.detail,(1,)),(p.preview,(DAY,SELECT)),(p.save,(None,))])
def test_non_admin(db,method,args):
    with pytest.raises(AccessDenied): method(LOKET,*args)

@pytest.mark.parametrize('status',[('ADMIN',False),('LOKET',True),None])
def test_account_changed(db,status):
    db['status']=status
    with pytest.raises(AccessDenied): preview()

@pytest.mark.parametrize('day',[date(2026,11,24),date(2026,11,25),datetime(2026,11,30,0,tzinfo=WIB),'2026-11-30'])
def test_date(db,day):
    with pytest.raises(p.RoutinePolicyError): p.preview(ADMIN,day,SELECT)

@pytest.mark.parametrize('selection',[{}, {1:[1,1]}, {8:[1]}, {1:[999]}])
def test_invalid_selection(db,selection):
    with pytest.raises(ValueError): p.preview(ADMIN,DAY,selection)

def test_gap(db):
    db['masters'][1]['start_time']=time(12)
    with pytest.raises(ValueError): preview()

def test_master_changed(db):
    plan=preview();db['masters'][1]['end_time']=time(16)
    with pytest.raises(p.RoutinePolicyError): p.save(ADMIN,plan,confirmed=True)
    assert not db['writes']

def test_new_version_after_preview(db):
    plan=preview();db['versions']=[dict(id=8,effective_from=date(2026,11,28))]
    with pytest.raises(p.RoutinePolicyError): p.save(ADMIN,plan,confirmed=True)
    assert not db['writes']

@pytest.mark.parametrize('when',[date(2026,11,30),date(2026,12,1)])
def test_cannot_insert_before_latest(db,when):
    db['versions']=[dict(id=8,effective_from=when)]
    with pytest.raises(p.RoutinePolicyError): preview()

@pytest.mark.parametrize('failure',['row','seal'])
def test_rollback(db,failure):
    db['fail']=failure
    with pytest.raises(RuntimeError): p.save(ADMIN,preview(),confirmed=True)
    assert not db['versions'] and not db['rows'] and not db['writes']

def test_snapshot(db):
    db['versions']=[dict(id=1,effective_from=date(2026,11,20)),dict(id=2,effective_from=date(2026,11,29)),dict(id=3,effective_from=DAY)]
    snap=p.snapshot(ADMIN)
    assert snap['current']['id']==1 and snap['upcoming']['id']==2 and not db['writes']

def test_detail(db):
    plan=preview();pid=p.save(ADMIN,plan,confirmed=True)
    ver,rows=p.detail(ADMIN,pid);assert ver['id']==pid and rows==plan.rows

def test_detail_missing(db):
    with pytest.raises(p.RoutinePolicyError): p.detail(ADMIN,99)
