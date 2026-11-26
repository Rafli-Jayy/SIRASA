"""Holiday REV006: actual service rules, mocked transaction/repository boundaries."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace as NS
import pytest

from app.services import holiday_service as h
from app.services import shift_closure_service as single
from app.services import scheduling_generator_service as gen
from app.services import scheduling_inputs_service as inp
from app.services import schema_contract as schema
from app.services.scheduling_rules import WIB, ShiftWindow, END_OF_DAY, week_bounds
from app.utils.permissions import AccessDenied

DAY=date(2030,1,2)
ADMIN=NS(role='ADMIN',user_id=1)
NOW=datetime.combine(DAY,time(5),WIB)


@pytest.fixture
def ctx(monkeypatch):
    events=[]
    row=dict(id=11,reason='Hari libur uji',created_at=NOW-timedelta(days=2),opening=time(8),clear=True)
    state={'row':row,'now':NOW}
    @contextmanager
    def connect():
        events.append('begin')
        try:yield object()
        except Exception:
            events.append('rollback');raise
        else:events.append('commit')
    monkeypatch.setattr(single.management,'_connect',connect)
    monkeypatch.setattr(single.management,'_authorized',lambda *a:events.append('auth'))
    monkeypatch.setattr(single.inputs,'begin_read_only',lambda *a:events.append('read_only'))
    monkeypatch.setattr(single.gen,'database_now',lambda *a:state['now'])
    monkeypatch.setattr(single.repo,'lock',lambda *a:events.append('lock'))
    monkeypatch.setattr(h.repo,'cancel_context',lambda *a:state['row'])
    monkeypatch.setattr(h.repo,'cancel',lambda *a:events.append(('cancel',a[1:])) or 11)
    monkeypatch.setattr(single.management.repo,'audit',lambda *a:events.append('audit'))
    monkeypatch.setattr(single.management.pub,'notify_admin',lambda *a:events.append('notify'))
    return state,events


def test_cancel_exact_h3_and_readonly(ctx):
    state,events=ctx
    p=h.preview_cancel(ADMIN,DAY,'Batal karena pelayanan dibuka')
    assert p.deadline==NOW and p.holiday_id==11
    assert events==['begin','read_only','auth','commit']
    state['now']+=timedelta(microseconds=1)
    with pytest.raises(ValueError,match='H-3'):h.preview_cancel(ADMIN,DAY,'Batal karena pelayanan dibuka')


def test_cancel_history_requires_replan(ctx):
    state,events=ctx;state['row']['clear']=False
    with pytest.raises(ValueError,match='riwayat jadwal'):h.preview_cancel(ADMIN,DAY,'Batal libur')
    assert not any(isinstance(e,tuple) for e in events)


def test_cancel_no_opening_today_fail_closed(ctx):
    state,_=ctx;state['row']['opening']=None
    with pytest.raises(ValueError,match='acuan'):h.preview_cancel(ADMIN,DAY,'Batal libur')
    state['now']=NOW-timedelta(days=1)
    assert h.preview_cancel(ADMIN,DAY,'Batal libur').deadline==datetime.combine(DAY-timedelta(days=1),time(21),WIB)


def test_cancel_atomic_audit_no_schedule_write(ctx):
    _,events=ctx;p=h.preview_cancel(ADMIN,DAY,'Batal libur');events.clear()
    assert h.save_cancel(ADMIN,p,confirmed=True)==11
    assert events==['begin','lock','auth',('cancel',(11,DAY,1,'Batal libur')),'audit','notify','commit']


def test_cancel_stale_plan(ctx):
    state,events=ctx;p=h.preview_cancel(ADMIN,DAY,'Batal libur');events.clear();state['row']['id']=12
    with pytest.raises(ValueError,match='berubah'):h.save_cancel(ADMIN,p,confirmed=True)
    assert events==['begin','lock','auth','rollback']


def test_cancel_audit_failure(ctx,monkeypatch):
    _,events=ctx;p=h.preview_cancel(ADMIN,DAY,'Batal libur');events.clear()
    def fail(*a):raise RuntimeError('audit gagal')
    monkeypatch.setattr(single.management.repo,'audit',fail)
    with pytest.raises(RuntimeError):h.save_cancel(ADMIN,p,confirmed=True)
    assert events[-1]=='rollback' and 'notify' not in events


def test_cancel_role_confirmation(ctx):
    _,events=ctx;p=h.preview_cancel(ADMIN,DAY,'Batal libur');events.clear()
    with pytest.raises(AccessDenied):h.preview_cancel(NS(role='LOKET'),DAY,'Batal libur')
    with pytest.raises(ValueError):h.save_cancel(ADMIN,p)
    assert events==[]


def test_cancel_commit_cutoff_rechecked(ctx,monkeypatch):
    state,events=ctx;p=h.preview_cancel(ADMIN,DAY,'Batal libur');events.clear()
    def cancel(*a):state['now']+=timedelta(seconds=1);return 11
    monkeypatch.setattr(h.repo,'cancel',cancel)
    with pytest.raises(ValueError,match='H-3'):h.save_cancel(ADMIN,p,confirmed=True)
    assert events[-1]=='rollback' and 'notify' not in events


def test_persisted_holiday_skips_general_generator():
    begin,end=week_bounds(DAY)
    window=ShiftWindow(DAY,time(20),END_OF_DAY)
    slot=inp.DemandSlot(DAY,'LOKET',1,1,1,'MINGGUAN',1,'Malam','Loket',window,(),(2,))
    data=inp.WeekInputs(begin,end,(slot,),1,0,0,(DAY,))
    now=NOW-timedelta(days=1)
    result=gen.build_schedule_preview(data,now=now)
    assert result.slots[0].state=='TUTUP' and not result.slots[0].proposed_ids
    result=gen.build_schedule_preview(replace(data,holidays=()),now=now)
    assert result.slots[0].state=='USULAN' and result.slots[0].proposed_ids==(2,)


def test_holiday_no_conflict_from_unused_pattern():
    begin,end=week_bounds(DAY);other=DAY+timedelta(days=1)
    a=inp.DemandSlot(DAY,'LOKET',1,1,1,'MINGGUAN',1,'Malam','Loket',ShiftWindow(DAY,time(20),END_OF_DAY),(),(2,))
    b=replace(a,day=other,shift_id=2,window=ShiftWindow(other,time(0),time(5)))
    data=inp.WeekInputs(begin,end,(a,b),2,0,0,(DAY,))
    result=gen.build_schedule_preview(data,now=NOW-timedelta(days=1))
    assert [x.state for x in result.slots]==['TUTUP','USULAN']


def test_schema_requires_holiday():
    assert 'operational_holidays' in schema.EXPECTED_TABLES
    assert 'holiday_cancel_clear_rev006' in schema.EXPECTED_FUNCTIONS
    assert 'block_holiday_ticket_rev006' in schema.EXPECTED_TRIGGERS
