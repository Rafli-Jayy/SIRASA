from datetime import date, time, timedelta
from dataclasses import replace
from unittest.mock import MagicMock
import pytest
from app.services import snapshot_reader_compat as compat
from app.services import shift_append_service as append
from app.services import shift_closure_service as close
from test_shift_closure_complete_001 import DAY, SHIFT, NOW, ADMIN, plan

MASTER={'id':2,'start_time':time(12),'end_time':time(17),'is_active':True,'name':'Siang'}
EDITED=replace(SHIFT,start=time(13),end=time(16))


def test_master_comparison():
    assert compat.matches_master(SHIFT,MASTER)
    assert not compat.matches_master(EDITED,MASTER)
    assert not compat.matches_master(SHIFT,None)


@pytest.fixture
def db(monkeypatch):
    conn=MagicMock()
    cur=conn.cursor.return_value.__enter__.return_value
    cur.fetchall.return_value=[(EDITED.daily_id,EDITED.start,EDITED.end.isoformat(),EDITED.status,True)]
    monkeypatch.setattr(compat.edit_repo,'source_ready',lambda:True)
    monkeypatch.setattr(compat.edit_repo,'database_ready',lambda c:True)
    return conn,cur


def test_actual_snapshot(db):
    conn,cur=db
    assert compat.verified_snapshot(conn,EDITED,MASTER)
    assert cur.execute.call_args.args[1]==(DAY,2)


@pytest.mark.parametrize('row',[[],[(98,time(13),'16:00:00','TERBUKA',True)],[(99,time(12),'16:00:00','TERBUKA',True)],[(99,time(13),'16:00:00','DITUTUP',True)],[(99,time(13),'16:00:00','TERBUKA',False)],[(99,time(13),'16:00:00','TERBUKA',True)]*2])
def test_reject_inconsistent_snapshot(db,row):
    conn,cur=db;cur.fetchall.return_value=row
    assert not compat.verified_snapshot(conn,EDITED,MASTER)


@pytest.mark.parametrize('gate',['source_ready','database_ready'])
def test_gate_required(db,monkeypatch,gate):
    conn,cur=db
    monkeypatch.setattr(compat.edit_repo,gate,lambda *a:False)
    assert not compat.verified_snapshot(conn,EDITED,MASTER)
    cur.execute.assert_not_called()


def test_missing_master_or_daily_id(db):
    conn,cur=db
    assert not compat.verified_snapshot(conn,EDITED,None)
    assert not compat.verified_snapshot(conn,replace(EDITED,daily_id=None),MASTER)
    cur.execute.assert_not_called()


def test_closure_uses_edited_window():
    with pytest.raises(close.ClosureError,match='snapshot'):
        plan(shifts=[EDITED],masters=[MASTER])
    assert plan(shifts=[EDITED],masters=[MASTER],snapshot_verified=True).shift==EDITED
    with pytest.raises(ValueError):
        plan(shifts=[EDITED],masters=[MASTER],snapshot_verified=True,now=NOW+timedelta(hours=1,seconds=1))
    with pytest.raises(close.ClosureError):
        plan(shifts=[EDITED],masters=[],snapshot_verified=True)
    with pytest.raises(close.ClosureError):
        plan(shifts=[EDITED],masters=[MASTER],snapshot_verified=True,patient_blockers=(True,False))


def test_append_options(db,monkeypatch):
    conn,cur=db
    daily=dict(id=99,work_date=DAY,shift_id=2,shift_index=1,name='Siang',start_time=time(13),end_time=time(16),status='TERBUKA',period_status='PUBLISHED')
    monkeypatch.setattr(append.management,'_authorized',lambda *a:None)
    monkeypatch.setattr(append.gen,'database_now',lambda c:NOW)
    monkeypatch.setattr(append.allocation_repo,'protected_dates',lambda *a:{})
    monkeypatch.setattr(append.repo,'period',lambda *a:dict(id=1,status='PUBLISHED',published_from=DAY))
    monkeypatch.setattr(append.calendar_repo,'read',lambda *a:([daily],[]))
    monkeypatch.setattr(append.calendar,'build_calendar',lambda *a:type('Calendar',(),{'on':lambda self,d:(replace(EDITED,assignments=({'id':10,'status':'TERJADWAL'},)),)})())
    monkeypatch.setattr(append.inputs,'shifts',lambda *a:[MASTER,dict(id=4,name='Sore',start_time=time(16,30),end_time=time(20),is_active=True)])
    monkeypatch.setattr(append.repo,'dependencies',lambda *a:[])
    monkeypatch.setattr(append,'read_neighbor_context',lambda c,b,e:((),()))
    result=append._options(conn,ADMIN,DAY)
    assert result.candidates[1].reason==''
    assert result.index==2
    monkeypatch.setattr(compat.edit_repo,'source_ready',lambda:False)
    with pytest.raises(append.AppendError,match='integrasi'):
        append._options(conn,ADMIN,DAY)
